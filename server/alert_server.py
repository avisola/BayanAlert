#!/usr/bin/env python3
"""BayanAlert HTTP API and web dashboard."""

import hmac
import http.server
import json
import logging
import re
import time
from html import escape
from urllib.parse import parse_qs, urlsplit

import config
import db_store
import fcm_dispatcher
from alert_engine import AlertEngine, classify
from broker_audit import BrokerAudit
from mqtt_subscriber import MqttSubscriber
from weather_poller import WeatherPoller

log = logging.getLogger("BayanAlert")
POST_ROUTES = {
    "/api/sensor_reading": ("_handle_sensor_reading", config.SENSOR_API_KEY),
    "/api/register_token": ("_handle_register_token", None),
    "/api/ack": ("_handle_ack", config.ACK_API_KEY),
    "/api/help": ("_handle_help", None),
    "/api/trigger_alert": ("_handle_trigger", config.ADMIN_API_KEY),
}


def text_field(body, key, default, limit):
    value = body.get(key, default)
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"Invalid {key}")
    return value.strip()


def mask_recipient(number):
    return "••••" + number[-4:] if any(char.isdigit() for char in number) else number


class AlertRequestHandler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def log_message(self, fmt, *args):
        # Request URLs can contain legacy simulation keys.
        log.debug("HTTP request from %s", self.client_address[0])

    def _respond(self, code, payload=b"", content_type="application/json"):
        if isinstance(payload, dict):
            payload = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def _auth(self, path, required_key, query=""):
        if required_key is None or not config.AUTH_ENABLED:
            return True
        provided = self.headers.get("X-API-Key") or parse_qs(query).get("api_key", [""])[0]
        if hmac.compare_digest(provided.encode("utf-8"), required_key.encode("utf-8")):
            return True
        db_store.record("http_rejected", method=self.command, path=path, status=401,
                        remote=self.client_address[0], reason="invalid_or_missing_api_key")
        self._respond(401, {"error": "Unauthorised — invalid or missing API key"})
        return False

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0))
        if not 0 <= length <= 16_384:
            raise ValueError("Invalid request body length")
        payload = json.loads(self.rfile.read(length)) if length else {}
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
        return payload

    def do_OPTIONS(self):
        self._respond(204)

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path.rstrip("/") or "/"
        if path in ("/", "/dashboard"):
            self._render_dashboard()
        elif path == "/api/status":
            payload = self.server.engine.snapshot()
            payload.update(device_count=db_store.get_device_count(), sms_fallback_count=db_store.get_sms_count(),
                           mqtt_connected=self.server.mqtt.connected, history=db_store.get_history(30))
            self._respond(200, payload)
        elif path == "/api/simulate" or path.startswith("/api/simulate/"):
            if self._auth(path, config.ADMIN_API_KEY, url.query):
                self._handle_simulate(path)
        else:
            self._respond(404, {"error": "endpoint not found"})

    def do_POST(self):
        path = urlsplit(self.path).path.rstrip("/")
        route = POST_ROUTES.get(path)
        if route is None:
            self._respond(404, {"error": "endpoint not found"})
            return
        name, key = route
        if not self._auth(path, key):
            return
        try:
            body = self._read_json()
            getattr(self, name)(body, time.time_ns())
        except (TypeError, ValueError, OverflowError, RecursionError):
            if path == "/api/sensor_reading":
                db_store.record("sensor_rejected", source="http", reason="invalid_payload")
            self._respond(400, {"error": "Invalid payload"})
        except TimeoutError:
            self._respond(408, {"error": "Request body timed out"})

    def _handle_sensor_reading(self, body, received_ns):
        self.server.engine.reading(body, "http", received_ns)
        self._respond(200, {"status": "received"})

    def _handle_register_token(self, body, received_ns):
        token = text_field(body, "token", "", 4096)
        device_id = text_field(body, "device_id", "resident_device", 256)
        device_model = text_field(body, "device_model", "", 256) or None
        phone_number = text_field(body, "phone_number", "", 32)
        if not token or not device_id:
            self._respond(400, {"error": "token and device_id are required"})
            return
        if phone_number:
            phone_number = re.sub(r"[ ().-]", "", phone_number)
            if not re.fullmatch(r"\+?[0-9]{7,15}", phone_number):
                raise ValueError("Invalid phone number")
        db_store.upsert_device(device_id, token, phone_number or None, device_model)
        self._respond(200, {"status": "registered", "device_id": device_id,
                            "sms_fallback": "enabled" if phone_number else "disabled — supply phone_number to enable"})

    def _handle_ack(self, body, received_ns):
        alert_id = text_field(body, "alert_id", "", 128)
        device_id = text_field(body, "device_id", "resident", 256)
        status, code = self.server.engine.acknowledge(alert_id, device_id, body.get("timestamp"))
        self._respond(code, {"status": status})

    def _handle_help(self, body, received_ns):
        device_id = text_field(body, "device_id", "resident_device", 256)
        full_name = text_field(body, "full_name", "Resident", 128)
        barangay = text_field(body, "barangay", "Pallocan West", 128)
        phone_number = text_field(body, "phone_number", "", 32)
        if phone_number:
            phone_number = re.sub(r"[ ().-]", "", phone_number)
            if not re.fullmatch(r"\+?[0-9]{7,15}", phone_number):
                raise ValueError("Invalid phone number")
        requested_at = db_store.add_help_request(device_id, full_name, barangay, phone_number or None)
        log.warning("[HELP REQUEST] %s at %s (phone=%s device=%s)", full_name, barangay, phone_number or "(none)", device_id)
        self._respond(200, {
            "status": "help_requested",
            "requested_at": requested_at,
            "message": f"Help request sent for {barangay}.",
        })

    def _handle_simulate(self, path):
        levels = {"normal": 0.25, "1": 0.65, "2": 1.20, "3": 1.85}
        level = levels.get(path.rsplit("/", 1)[-1])
        if level is None:
            self._respond(400, {"error": "unknown simulation type"})
            return
        self.server.engine.reading({"level": level, "node_id": "sim_node", "seq": 999}, "simulate", time.time_ns())
        self._respond(200, {"status": "ok", "simulated_level": level})

    def _handle_trigger(self, body, received_ns):
        level = float(body.get("level", 1.2))
        alert_id = self.server.engine.reading({"level": level, "node_id": "sim_node", "seq": 999},
                                              "simulate", received_ns)
        if alert_id is None:
            active = self.server.engine.snapshot()["active_alert"]
            alert_id = active["alert_id"] if active else None
        self._respond(200, {"status": "alert_triggered", "alert_id": alert_id,
                            "water_level": level, "level": classify(level)[0]})

    def _render_dashboard(self) -> None:
        snapshot = self.server.engine.snapshot()
        cur_level = snapshot["current_level"]
        status = snapshot["current_status"]
        alert = snapshot["active_alert"]
        last_sensor = escape(snapshot["last_sensor_update"] or "None")
        last_node = escape(snapshot["last_node_id"])
        node_health = {True: "Online", False: "Offline", None: "Unknown"}[snapshot["sensor_online"]]

        tokens_count = db_store.get_device_count()
        sms_count    = db_store.get_sms_count()
        sms_log      = db_store.get_sms_log(10)
        history      = db_store.get_history(30)
        mqtt_ok      = self.server.mqtt.connected

        color_map = {
            "NORMAL":  "#2E7D32",
            "LEVEL 1": "#F57F17",
            "LEVEL 2": "#E65100",
            "LEVEL 3": "#C62828",
        }
        badge_color = color_map.get(status, "#757575")

        # --- Alert box ---
        if alert:
            if alert["acknowledged"]:
                alert_html = (
                    f"<div class='alert-box' style='background:{badge_color}'>"
                    f"<b>ACTIVE ALERT: {escape(alert['status'])} ({alert['level']}m)</b><br>"
                    f"{escape(alert['message'])}<br><br>"
                    f"<b>&#9989; ACKNOWLEDGED</b> by {escape(alert.get('ack_device_id') or 'resident')} "
                    f"at {escape(alert['ack_time'] or '')} (SMS cancelled)"
                    f"<br>FCM: {alert.get('fcm_success',0)} accepted / "
                    f"{alert.get('fcm_failed',0)} failed</div>"
                )
            elif alert["sms_fallback_fired"]:
                alert_html = (
                    f"<div class='alert-box' style='background:{badge_color}'>"
                    f"<b>ACTIVE ALERT: {escape(alert['status'])} ({alert['level']}m)</b><br>"
                    f"{escape(alert['message'])}<br><br>"
                    f"<b>&#9888;&#65039; ACK TIMEOUT — SMS fallback triggered!</b>"
                    f"<br>FCM: {alert.get('fcm_success',0)} accepted / "
                    f"{alert.get('fcm_failed',0)} failed</div>"
                )
            else:
                alert_html = (
                    f"<div class='alert-box' style='background:{badge_color}'>"
                    f"<b>ACTIVE ALERT: {escape(alert['status'])} ({alert['level']}m)</b><br>"
                    f"{escape(alert['message'])}<br><br>"
                    f"<b>&#9203; {alert['timer_remaining']}s remaining</b> for resident ACK"
                    f"<br>FCM: {alert.get('fcm_success',0)} accepted / "
                    f"{alert.get('fcm_failed',0)} failed</div>"
                )
        else:
            alert_html = "<p style='color:#64748b'>No active emergency alert.</p>"

        # --- History rows ---
        hist_rows = "".join(
            f"<tr><td>{escape(h['timestamp'])}</td>"
            f"<td>{h['level']:.2f} m</td>"
            f"<td><b style='color:{color_map.get(h['status'], '#555')}'>{escape(h['status'])}</b></td></tr>"
            for h in reversed(history)
        )

        # --- SMS log rows ---
        sms_rows = "".join(
            f"<tr>"
            f"<td>{escape(s['sent_at'])}</td>"
            f"<td><b>{escape(s['level'])}</b></td>"
            f"<td>{escape(s['water_height'])}</td>"
            f"<td>{escape(mask_recipient(s['recipient']))}</td>"
            f"<td>{'&#9989;' if s['success'] else '&#10060;'}</td>"
            f"<td style='font-size:11px'>{escape(s['message_text'][:80])}…</td>"
            f"</tr>"
            for s in sms_log
        ) or "<tr><td colspan='6' style='color:#64748b;text-align:center'>No SMS sent yet.</td></tr>"

        help_rows = "".join(
            f"<tr>"
            f"<td>{escape(r['requested_at'])}</td>"
            f"<td><b>{escape(r['barangay'])}</b></td>"
            f"<td>{escape(r['full_name'])}</td>"
            f"<td>{escape(mask_recipient(r['phone_number']) if r['phone_number'] else '(none)')}</td>"
            f"<td style='font-size:11px'>{escape(r['device_id'])}</td>"
            f"</tr>"
            for r in db_store.get_help_requests(20)
        ) or "<tr><td colspan='5' style='color:#64748b;text-align:center'>No help requests yet.</td></tr>"

        # --- MQTT badge ---
        mqtt_badge = (
            "<span style='color:#2E7D32;font-weight:bold'>&#128994; MQTT Connected</span>"
            if mqtt_ok else
            "<span style='color:#C62828;font-weight:bold'>&#128308; MQTT Offline (HTTP fallback active)</span>"
        )

        html = f"""<!DOCTYPE html>
<html>
<head>
  <title>BayanAlert - Flood Level Alert Service</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#eef2f6;margin:0;padding:20px}}
    .container{{max-width:960px;margin:0 auto}}
    .header{{background:#0D47A1;color:white;padding:20px 24px;border-radius:12px;margin-bottom:20px}}
    .card{{background:white;padding:20px;border-radius:12px;margin-bottom:20px;box-shadow:0 2px 8px rgba(0,0,0,.06)}}
    .grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;margin-bottom:20px}}
    .metric-box{{background:#f8fafc;border-left:5px solid #0288D1;padding:16px;border-radius:8px}}
    .metric-value{{font-size:30px;font-weight:bold;color:#1e293b;margin:6px 0}}
    .badge{{display:inline-block;padding:6px 14px;border-radius:20px;font-weight:bold;color:white;background:{badge_color}}}
    .btn{{display:inline-block;padding:8px 16px;margin:4px;border:none;border-radius:6px;cursor:pointer;font-weight:bold;text-decoration:none;color:white}}
    .btn-green{{background:#2E7D32}}.btn-amber{{background:#F57F17}}
    .btn-orange{{background:#E65100}}.btn-red{{background:#C62828}}
    table{{width:100%;border-collapse:collapse;margin-top:10px}}
    th,td{{text-align:left;padding:7px 10px;border-bottom:1px solid #e2e8f0;font-size:12px}}
    th{{background:#f1f5f9;font-size:11px;text-transform:uppercase}}
    .alert-box{{padding:16px;border-radius:8px;color:white;margin-bottom:16px}}
    code{{background:#f1f5f9;padding:2px 6px;border-radius:4px;font-size:12px}}
  </style>
</head>
<body>
<div class="container">

  <div class="header">
    <h1 style="margin:0;font-size:22px">BayanAlert: Flood Level Monitoring Server v2</h1>
    <p style="margin:5px 0 0;opacity:.85">
      Batangas State University &bull; CS 312 Mobile Computing &bull; Group 7 (Pallocan West)
    </p>
    <p style="margin:4px 0 0;font-size:13px">{mqtt_badge} &nbsp;|&nbsp; Sensor node: {last_node} ({node_health}) &nbsp;|&nbsp; Last update: {last_sensor}</p>
  </div>

  <!-- Metrics -->
  <div class="grid">
    <div class="metric-box">
      <span style="font-size:12px;color:#64748b;font-weight:600">RIVER WATER LEVEL</span>
      <div class="metric-value">{cur_level} m</div>
      <span class="badge">{status}</span>
    </div>
    <div class="metric-box">
      <span style="font-size:12px;color:#64748b;font-weight:600">REGISTERED DEVICES</span>
      <div class="metric-value">{tokens_count}</div>
      <span style="font-size:12px;color:#64748b">Android apps (FCM + SMS)</span>
    </div>
    <div class="metric-box">
      <span style="font-size:12px;color:#64748b;font-weight:600">SMS SENDS ACCEPTED</span>
      <div class="metric-value">{sms_count}</div>
      <span style="font-size:12px;color:#64748b">Triggered on 15s ACK timeout</span>
    </div>
  </div>

  <!-- Active alert / ACK timer -->
  <div class="card">
    <h3 style="margin-top:0">15-Second Push Alert &amp; Acknowledgement</h3>
    {alert_html}
  </div>

  <!-- Simulation controls (admin key required) -->
  <div class="card">
    <h3 style="margin-top:0">Test Trigger Controls <small style="font-weight:normal;color:#64748b">(Admin API key required)</small></h3>
    <button type="button" onclick="simulate('normal')" class="btn btn-green">Normal (0.25 m)</button>
    <button type="button" onclick="simulate('1')" class="btn btn-amber">Level 1 (0.65 m)</button>
    <button type="button" onclick="simulate('2')" class="btn btn-orange">Level 2 (1.20 m)</button>
    <button type="button" onclick="simulate('3')" class="btn btn-red">Level 3 (1.85 m)</button>
    <p id="simulation-result" role="status"></p>
  </div>

  <!-- Help requests -->
  <div class="card">
    <h3 style="margin-top:0">Resident Help Requests</h3>
    <table>
      <tr><th>Time</th><th>Location / Barangay</th><th>Resident</th><th>Phone</th><th>Device</th></tr>
      {help_rows}
    </table>
  </div>

  <!-- SMS log -->
  <div class="card">
    <h3 style="margin-top:0">SMS Gateway Fallback Log</h3>
    <table>
      <tr><th>Sent At</th><th>Level</th><th>Height</th><th>Recipient</th><th>OK?</th><th>Message</th></tr>
      {sms_rows}
    </table>
  </div>

  <!-- Sensor history -->
  <div class="card">
    <h3 style="margin-top:0">Recent Sensor Readings</h3>
    <table>
      <tr><th>Time</th><th>Level</th><th>Status</th></tr>
      {hist_rows or "<tr><td colspan='3' style='color:#64748b;text-align:center'>No readings yet.</td></tr>"}
    </table>
  </div>

  <!-- API reference -->
  <div class="card">
    <h3 style="margin-top:0">API Quick Reference</h3>
    <table>
      <tr><th>Method</th><th>Endpoint</th><th>Auth Key</th><th>Description</th></tr>
      <tr><td>GET</td> <td><code>/api/status</code></td>             <td>none</td>   <td>JSON snapshot (tokens hidden)</td></tr>
      <tr><td>POST</td><td><code>/api/sensor_reading</code></td>     <td>SENSOR</td> <td>Ingest sensor level reading</td></tr>
      <tr><td>POST</td><td><code>/api/register_token</code></td>     <td>none</td>   <td>Register FCM token + phone number</td></tr>
      <tr><td>POST</td><td><code>/api/ack</code></td>                <td>ACK</td> <td>Resident acknowledges alert</td></tr>
      <tr><td>GET</td> <td><code>/api/simulate/&lt;level&gt;</code></td><td>ADMIN</td><td>Inject test water level</td></tr>
    </table>
  </div>

</div>
<script>
  let simulationPending = false;
  setInterval(() => {{ if (!simulationPending) window.location.reload(); }}, 3000);
  async function simulate(level) {{
    simulationPending = true;
    const key = window.prompt("Admin API key");
    if (key === null) {{ simulationPending = false; return; }}
    const output = document.getElementById("simulation-result");
    try {{
      const result = await fetch("/api/simulate/" + level, {{headers: {{"X-API-Key": key}}}});
      if (result.ok) {{ window.location.reload(); return; }}
      output.textContent = "Simulation rejected (HTTP " + result.status + ")";
    }} catch {{
      output.textContent = "Simulation request failed";
    }}
    setTimeout(() => {{ simulationPending = false; }}, 3500);
  }}
</script>
</body>
</html>"""
        self._respond(200, html.encode("utf-8"), "text/html; charset=utf-8")



class AlertHttpServer(http.server.ThreadingHTTPServer):
    def __init__(self, address, engine, mqtt):
        super().__init__(address, AlertRequestHandler)
        self.engine = engine
        self.mqtt = mqtt


def run_server():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    config.validate()
    if config.MODE == "live":
        fcm_dispatcher.initialize()
    db_store.init_db()
    engine = AlertEngine()
    mqtt = MqttSubscriber(engine)
    audit = BrokerAudit() if config.MQTT_ENABLED and config.MQTT_PASSWORD else None
    weather = WeatherPoller(engine) if config.OPEN_METEO_ENABLED else None
    with AlertHttpServer((config.HOST, config.PORT), engine, mqtt) as httpd:
        try:
            engine.restore()
            mqtt.start()
            if audit:
                audit.start()
            if weather:
                weather.start()
            log.info("HTTP on %s:%d | mode=%s | FCM=%s | SMS=%s",
                     config.HOST, httpd.server_port, config.MODE, fcm_dispatcher.provider(), config.SMS_PROVIDER)
            httpd.serve_forever()
        except KeyboardInterrupt:
            log.info("Server stopped")
        finally:
            if weather:
                weather.stop()
            mqtt.stop()
            if audit and audit.thread.ident is not None:
                audit.stop()
            engine.close()


if __name__ == "__main__":
    run_server()
