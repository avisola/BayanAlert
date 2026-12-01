#!/usr/bin/env python3
"""
BayanAlert - Flood Level Alert Service & Web Dashboard  (v2 - complete)
Batangas State University - CS 312 Mobile Computing

What's new vs v1
----------------
  ✅ FCM push dispatch  — alert sent to every registered Android device via
                           Firebase Admin SDK when a threshold is crossed
  ✅ MQTT subscriber    — consumes sensor readings directly from Mosquitto
                           (HTTP POST /api/sensor_reading still works as fallback)
  ✅ SMS gateway wired  — sms_gateway.SmsGateway is called for real when the
                           15-second ACK timer expires
  ✅ Phone number registry — /api/register_token now accepts an optional
                             phone_number field for SMS fallback targeting
  ✅ SQLite persistence — tokens, SMS log, alert history survive restarts
  ✅ API-key auth       — sensor and ACK endpoints require X-API-Key header
  ✅ Sanitised /api/status — FCM tokens never returned to anonymous callers

Endpoints
---------
  GET  /                        Web dashboard (auto-refreshes every 3 s)
  GET  /api/status              JSON snapshot  (tokens omitted)
  POST /api/sensor_reading      Sensor node → alert engine  [requires SENSOR key]
  POST /api/register_token      Android app registers FCM token + phone number
  POST /api/ack                 Android app ACKs an alert  [requires SENSOR key]
  GET  /api/simulate/<level>    Quick test trigger: normal | 1 | 2 | 3 [admin key]

Authentication
--------------
  Pass key in HTTP header:   X-API-Key: <key>
  Keys defined in config.py / environment variables.
  Set AUTH_ENABLED=false to disable during local dev.
"""

import http.server
import json
import logging
import socketserver
import threading
import time
from datetime import datetime
from urllib.parse import urlparse, parse_qs

import config
import db_store
import fcm_dispatcher
import mqtt_subscriber
from sms_gateway import SmsGateway

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
log = logging.getLogger("BayanAlert")

# ---------------------------------------------------------------------------
# SMS gateway (single shared instance)
# ---------------------------------------------------------------------------
sms_gw = SmsGateway(
    provider=config.SMS_PROVIDER,
    api_key=config.SMS_API_KEY,
    sender_name=config.SMS_SENDER_NAME,
)

# ---------------------------------------------------------------------------
# In-memory fast-state  (backed by SQLite for persistence)
# ---------------------------------------------------------------------------
state = {
    "current_level":     0.25,
    "last_node_id":      "node1_pallocan_west",
    "last_seq":          0,
    "last_sensor_update": None,
    "current_status":    "NORMAL",
    "active_alert":      None,   # dict or None
}

lock = threading.Lock()


# ---------------------------------------------------------------------------
# Alert engine
# ---------------------------------------------------------------------------

def evaluate_water_level(level: float, node_id: str, seq: int) -> None:
    """Classify water level and trigger an alert if a threshold is crossed."""
    with lock:
        state["current_level"]     = round(level, 2)
        state["last_node_id"]      = node_id
        state["last_seq"]          = seq
        state["last_sensor_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if level >= config.THRESHOLD_LEVEL_3:
            new_status = "LEVEL 3"
            msg = (
                f"CRITICAL FLOOD WARNING ({config.THRESHOLD_LEVEL_3}m+): "
                "Immediate evacuation required in low-lying areas!"
            )
        elif level >= config.THRESHOLD_LEVEL_2:
            new_status = "LEVEL 2"
            msg = (
                f"WARNING ({config.THRESHOLD_LEVEL_2}m+): "
                "Floodwaters rising rapidly. Prepare belongings and evacuation documents."
            )
        elif level >= config.THRESHOLD_LEVEL_1:
            new_status = "LEVEL 1"
            msg = (
                f"ADVISORY ({config.THRESHOLD_LEVEL_1}m+): "
                "Rising river level detected. Stay alert for official updates."
            )
        else:
            new_status = "NORMAL"
            msg = "Water level within safe limits."

        state["current_status"] = new_status
        ts = datetime.now().strftime("%H:%M:%S")

        db_store.add_history(ts, level, new_status)

        # Trigger only if crossing into a new alert status
        if new_status != "NORMAL":
            cur = state["active_alert"]
            if cur is None or cur["status"] != new_status:
                _trigger_alert(new_status, level, msg)


def _trigger_alert(alert_level: str, level: float, message: str) -> None:
    """
    Create an active alert, dispatch FCM push to all registered devices,
    and start the 15-second ACK countdown.

    NOTE: must be called while holding `lock`.
    """
    alert_id  = f"alert_{int(time.time())}"
    triggered = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    alert = {
        "alert_id":          alert_id,
        "status":            alert_level,
        "level":             level,
        "message":           message,
        "triggered_at":      triggered,
        "acknowledged":      False,
        "ack_time":          None,
        "ack_device_id":     None,
        "sms_fallback_fired": False,
        "timer_remaining":   config.ACK_TIMEOUT_SECS,
        "fcm_sent":          0,
        "fcm_success":       0,
        "fcm_failed":        0,
    }
    state["active_alert"] = alert
    db_store.save_alert(alert)

    log.warning(
        "[ALERT TRIGGERED] %s  level=%.2f m  |  %ds ACK window started",
        alert_level, level, config.ACK_TIMEOUT_SECS,
    )

    # --- 1. FCM push (runs in a thread so the lock is released quickly) ---
    threading.Thread(
        target=_dispatch_fcm_push,
        args=(alert,),
        daemon=True,
    ).start()

    # --- 2. ACK countdown timer ---
    threading.Thread(
        target=_run_ack_timer,
        args=(alert_id,),
        daemon=True,
    ).start()


def _dispatch_fcm_push(alert: dict) -> None:
    """
    Fetch registered tokens from DB and send FCM push.
    Runs in a background thread (no lock held).
    """
    tokens = db_store.get_all_tokens()
    if not tokens:
        log.info("[FCM] No registered tokens — push skipped.")
        return

    log.info("[FCM] Sending alert %s to %d device(s)…", alert["alert_id"], len(tokens))
    success, failed = fcm_dispatcher.dispatch_alert(alert, tokens)

    with lock:
        if state["active_alert"] and state["active_alert"]["alert_id"] == alert["alert_id"]:
            state["active_alert"]["fcm_sent"]    = len(tokens)
            state["active_alert"]["fcm_success"] = success
            state["active_alert"]["fcm_failed"]  = failed
            db_store.save_alert(state["active_alert"])


def _run_ack_timer(alert_id: str) -> None:
    """
    Count down ACK_TIMEOUT_SECS.  If the resident Android app does not POST
    /api/ack in time, dispatch SMS fallback to every stored phone number.
    """
    for remaining in range(config.ACK_TIMEOUT_SECS - 1, -1, -1):
        time.sleep(1)
        with lock:
            cur = state["active_alert"]
            if cur is None or cur["alert_id"] != alert_id:
                return   # alert was superseded or cleared
            if cur["acknowledged"]:
                log.info(
                    "[ACK SUCCESS] Alert %s acknowledged before timeout. SMS aborted.",
                    alert_id,
                )
                return
            cur["timer_remaining"] = remaining

    # --- Timer expired without ACK → trigger SMS fallback ---
    with lock:
        cur = state["active_alert"]
        if cur is None or cur["alert_id"] != alert_id:
            return
        if cur["acknowledged"]:
            return

        cur["sms_fallback_fired"] = True
        db_store.save_alert(cur)
        # Snapshot values before releasing lock
        sms_level   = cur["status"]
        sms_height  = f"{cur['level']}m"
        sms_text    = (
            f"BayanAlert SMS: {cur['status']} — "
            f"River at {cur['level']}m. {cur['message']}"
        )

    log.warning(
        "[SMS FALLBACK] 15s ACK timeout expired for alert %s. Dispatching SMS…",
        alert_id,
    )

    _dispatch_sms_fallback(alert_id, sms_level, sms_height, sms_text)


def _dispatch_sms_fallback(
    alert_id: str, level: str, water_height: str, message: str
) -> None:
    """
    Send emergency SMS to every registered phone number.
    Logs each result to the SQLite sms_log table.
    Runs in the ACK timer thread (no lock held).
    """
    phone_numbers = db_store.get_all_phone_numbers()

    if not phone_numbers:
        # No personal numbers stored — log a placeholder so the dashboard shows something
        log.warning(
            "[SMS] No phone numbers registered. "
            "Residents must supply phone_number during token registration."
        )
        db_store.log_sms(
            alert_id=alert_id,
            level=level,
            water_height=water_height,
            recipient="(no recipients registered)",
            message_text=message,
            provider=config.SMS_PROVIDER,
            success=False,
            latency_seconds=0.0,
        )
        return

    for number in phone_numbers:
        result = sms_gw.send_sms(number, message)
        db_store.log_sms(
            alert_id=alert_id,
            level=level,
            water_height=water_height,
            recipient=number,
            message_text=message,
            provider=result.get("provider", config.SMS_PROVIDER),
            success=result.get("success", False),
            latency_seconds=result.get("latency_seconds", 0.0),
        )


# ---------------------------------------------------------------------------
# Authentication helper
# ---------------------------------------------------------------------------

def _check_auth(handler: "AlertRequestHandler", required_key: str) -> bool:
    """
    Return True if the request carries the correct API key.
    Sends a 401 response and returns False if authentication fails.
    Auth is skipped entirely when config.AUTH_ENABLED is False.
    """
    if not config.AUTH_ENABLED:
        return True

    # Accept key from X-API-Key header or ?api_key= query param
    key_from_header = handler.headers.get("X-API-Key", "")
    parsed = urlparse(handler.path)
    key_from_query  = parse_qs(parsed.query).get("api_key", [""])[0]

    provided = key_from_header or key_from_query

    if provided == required_key:
        return True

    handler._set_headers(401)
    handler.wfile.write(json.dumps({"error": "Unauthorised — invalid or missing API key"}).encode())
    return False


# ---------------------------------------------------------------------------
# HTTP request handler
# ---------------------------------------------------------------------------

class AlertRequestHandler(http.server.BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        # Route to Python logging instead of stderr
        log.debug("HTTP %s %s", self.address_string(), fmt % args)

    def _set_headers(self, status: int = 200, content_type: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin",  "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")
        self.end_headers()

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw    = self.rfile.read(length) if length else b""
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    # ------------------------------------------------------------------
    # OPTIONS  (CORS preflight)
    # ------------------------------------------------------------------

    def do_OPTIONS(self) -> None:
        self._set_headers(204)

    # ------------------------------------------------------------------
    # GET
    # ------------------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip("/") or "/"

        if path in ("", "/", "/dashboard"):
            self._render_dashboard()

        elif path == "/api/status":
            self._handle_status()

        elif path.startswith("/api/simulate"):
            self._handle_simulate(path)

        else:
            self._set_headers(404)
            self.wfile.write(b'{"error": "endpoint not found"}')

    # ------------------------------------------------------------------
    # POST
    # ------------------------------------------------------------------

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path   = parsed.path.rstrip("/")
        body   = self._read_json_body()

        if path == "/api/sensor_reading":
            self._handle_sensor_reading(body)

        elif path == "/api/register_token":
            self._handle_register_token(body)

        elif path == "/api/ack":
            self._handle_ack(body)

        else:
            self._set_headers(404)
            self.wfile.write(b'{"error": "endpoint not found"}')

    # ------------------------------------------------------------------
    # Endpoint handlers
    # ------------------------------------------------------------------

    def _handle_status(self) -> None:
        """Return a sanitised JSON snapshot — FCM tokens are never included."""
        with lock:
            alert_snapshot = dict(state["active_alert"]) if state["active_alert"] else None

        payload = {
            "current_level":      state["current_level"],
            "last_node_id":       state["last_node_id"],
            "last_seq":           state["last_seq"],
            "last_sensor_update": state["last_sensor_update"],
            "current_status":     state["current_status"],
            "active_alert":       alert_snapshot,
            "device_count":       db_store.get_device_count(),
            "sms_fallback_count": db_store.get_sms_count(),
            "mqtt_connected":     mqtt_subscriber.is_connected(),
            "history":            db_store.get_history(30),
        }
        self._set_headers(200)
        self.wfile.write(json.dumps(payload).encode())

    def _handle_sensor_reading(self, body: dict) -> None:
        """
        POST /api/sensor_reading
        Body: {"level": 1.2, "node_id": "node1_pallocan_west", "seq": 42}
        Requires: X-API-Key: <SENSOR_API_KEY>
        """
        if not _check_auth(self, config.SENSOR_API_KEY):
            return

        try:
            level   = float(body.get("level",   0.0))
            node_id = str(body.get("node_id",   "http_node"))
            seq     = int(body.get("seq",        0))
        except (TypeError, ValueError) as exc:
            self._set_headers(400)
            self.wfile.write(json.dumps({"error": f"Invalid payload: {exc}"}).encode())
            return

        evaluate_water_level(level, node_id, seq)
        self._set_headers(200)
        self.wfile.write(b'{"status": "received"}')

    def _handle_register_token(self, body: dict) -> None:
        """
        POST /api/register_token
        Body: {
          "token":        "<FCM token>",
          "device_id":    "resident_android_1",
          "device_model": "Samsung Galaxy A23",   (optional)
          "phone_number": "+639171234567"          (optional — used for SMS fallback)
        }
        No auth required so the app can register even before the user has a session.
        """
        token        = body.get("token",        "").strip()
        device_id    = body.get("device_id",    "resident_device").strip()
        device_model = body.get("device_model", "").strip() or None
        phone_number = body.get("phone_number", "").strip() or None

        if not token:
            self._set_headers(400)
            self.wfile.write(b'{"error": "token is required"}')
            return

        db_store.upsert_device(
            device_id    = device_id,
            fcm_token    = token,
            phone_number = phone_number,
            device_model = device_model,
        )

        log.info(
            "[REGISTER] device_id=%s  phone=%s  token=%.16s…",
            device_id,
            phone_number or "(none)",
            token,
        )

        resp: dict = {"status": "registered", "device_id": device_id}
        if phone_number:
            resp["sms_fallback"] = "enabled"
        else:
            resp["sms_fallback"] = "disabled — supply phone_number to enable"

        self._set_headers(200)
        self.wfile.write(json.dumps(resp).encode())

    def _handle_ack(self, body: dict) -> None:
        """
        POST /api/ack
        Body: {"alert_id": "alert_1234", "device_id": "resident_android_1"}
        Requires: X-API-Key: <SENSOR_API_KEY>
        """
        if not _check_auth(self, config.SENSOR_API_KEY):
            return

        alert_id  = body.get("alert_id",  "")
        device_id = body.get("device_id", "resident")

        with lock:
            cur = state["active_alert"]
            if cur and not cur["acknowledged"]:
                cur["acknowledged"]  = True
                cur["ack_time"]      = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cur["ack_device_id"] = device_id
                db_store.save_alert(cur)
                log.info(
                    "[ACK] alert_id=%s  device=%s  at=%s",
                    alert_id, device_id, cur["ack_time"],
                )
                self._set_headers(200)
                self.wfile.write(b'{"status": "ack_confirmed"}')
            elif cur and cur["acknowledged"]:
                self._set_headers(200)
                self.wfile.write(b'{"status": "already_acknowledged"}')
            else:
                self._set_headers(200)
                self.wfile.write(b'{"status": "no_active_alert"}')

    def _handle_simulate(self, path: str) -> None:
        """
        GET /api/simulate/<normal|1|2|3>
        Requires: X-API-Key: <ADMIN_API_KEY>  (or ?api_key=...)
        """
        if not _check_auth(self, config.ADMIN_API_KEY):
            return

        sim_type = path.split("/")[-1]
        level_map = {
            "normal": 0.25,
            "1":      0.65,
            "2":      1.20,
            "3":      1.85,
        }

        if sim_type not in level_map:
            self._set_headers(400)
            self.wfile.write(b'{"error": "unknown simulation type"}')
            return

        level = level_map[sim_type]
        log.info("[SIMULATE] Injecting level=%.2f m (type=%s)", level, sim_type)
        evaluate_water_level(level, "sim_node", 999)

        self._set_headers(200)
        self.wfile.write(json.dumps({"status": "ok", "simulated_level": level}).encode())

    # ------------------------------------------------------------------
    # Web dashboard (HTML)
    # ------------------------------------------------------------------

    def _render_dashboard(self) -> None:
        self._set_headers(200, "text/html; charset=utf-8")

        with lock:
            cur_level    = state["current_level"]
            status       = state["current_status"]
            alert        = state["active_alert"]
            last_sensor  = state["last_sensor_update"] or "None"
            last_node    = state["last_node_id"]

        tokens_count = db_store.get_device_count()
        sms_count    = db_store.get_sms_count()
        sms_log      = db_store.get_sms_log(10)
        history      = db_store.get_history(30)
        mqtt_ok      = mqtt_subscriber.is_connected()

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
                    f"<b>ACTIVE ALERT: {alert['status']} ({alert['level']}m)</b><br>"
                    f"{alert['message']}<br><br>"
                    f"<b>&#9989; ACKNOWLEDGED</b> by {alert.get('ack_device_id','resident')} "
                    f"at {alert['ack_time']} (SMS cancelled)"
                    f"<br>FCM: {alert.get('fcm_success',0)} delivered / "
                    f"{alert.get('fcm_failed',0)} failed</div>"
                )
            elif alert["sms_fallback_fired"]:
                alert_html = (
                    f"<div class='alert-box' style='background:{badge_color}'>"
                    f"<b>ACTIVE ALERT: {alert['status']} ({alert['level']}m)</b><br>"
                    f"{alert['message']}<br><br>"
                    f"<b>&#9888;&#65039; ACK TIMEOUT — SMS Fallback dispatched!</b>"
                    f"<br>FCM: {alert.get('fcm_success',0)} delivered / "
                    f"{alert.get('fcm_failed',0)} failed</div>"
                )
            else:
                alert_html = (
                    f"<div class='alert-box' style='background:{badge_color}'>"
                    f"<b>ACTIVE ALERT: {alert['status']} ({alert['level']}m)</b><br>"
                    f"{alert['message']}<br><br>"
                    f"<b>&#9203; {alert['timer_remaining']}s remaining</b> for resident ACK"
                    f"<br>FCM: {alert.get('fcm_success',0)} delivered / "
                    f"{alert.get('fcm_failed',0)} failed</div>"
                )
        else:
            alert_html = "<p style='color:#64748b'>No active emergency alert.</p>"

        # --- History rows ---
        hist_rows = "".join(
            f"<tr><td>{h['timestamp']}</td>"
            f"<td>{h['level']:.2f} m</td>"
            f"<td><b style='color:{color_map.get(h['status'], '#555')}'>{h['status']}</b></td></tr>"
            for h in reversed(history)
        )

        # --- SMS log rows ---
        sms_rows = "".join(
            f"<tr>"
            f"<td>{s['sent_at']}</td>"
            f"<td><b>{s['level']}</b></td>"
            f"<td>{s['water_height']}</td>"
            f"<td>{s['recipient']}</td>"
            f"<td>{'&#9989;' if s['success'] else '&#10060;'}</td>"
            f"<td style='font-size:11px'>{s['message_text'][:80]}…</td>"
            f"</tr>"
            for s in sms_log
        ) or "<tr><td colspan='6' style='color:#64748b;text-align:center'>No SMS sent yet.</td></tr>"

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
  <meta http-equiv="refresh" content="3">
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
    <p style="margin:4px 0 0;font-size:13px">{mqtt_badge} &nbsp;|&nbsp; Sensor node: {last_node} &nbsp;|&nbsp; Last update: {last_sensor}</p>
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
      <span style="font-size:12px;color:#64748b;font-weight:600">SMS FALLBACKS FIRED</span>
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
    <p style="font-size:12px;color:#64748b;margin-top:0">
      Append <code>?api_key={config.ADMIN_API_KEY}</code> or set <code>X-API-Key</code> header.
    </p>
    <a href="/api/simulate/normal?api_key={config.ADMIN_API_KEY}" class="btn btn-green">Normal (0.25 m)</a>
    <a href="/api/simulate/1?api_key={config.ADMIN_API_KEY}"      class="btn btn-amber">Level 1 (0.65 m)</a>
    <a href="/api/simulate/2?api_key={config.ADMIN_API_KEY}"      class="btn btn-orange">Level 2 (1.20 m)</a>
    <a href="/api/simulate/3?api_key={config.ADMIN_API_KEY}"      class="btn btn-red">Level 3 (1.85 m)</a>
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
      <tr><td>POST</td><td><code>/api/ack</code></td>                <td>SENSOR</td> <td>Resident acknowledges alert</td></tr>
      <tr><td>GET</td> <td><code>/api/simulate/&lt;level&gt;</code></td><td>ADMIN</td><td>Inject test water level</td></tr>
    </table>
  </div>

</div>
</body>
</html>"""
        self.wfile.write(html.encode("utf-8"))


# ---------------------------------------------------------------------------
# Server startup
# ---------------------------------------------------------------------------

def run_server() -> None:
    # 1. Initialise SQLite schema
    db_store.init_db()

    # 2. Start MQTT subscriber (wires sensor readings directly from Mosquitto)
    mqtt_subscriber.set_reading_callback(evaluate_water_level)
    mqtt_ok = mqtt_subscriber.start_mqtt_subscriber()
    if not mqtt_ok:
        log.info("MQTT subscriber offline — HTTP fallback (/api/sensor_reading) active.")

    # 3. Start HTTP server
    with socketserver.TCPServer(("", config.PORT), AlertRequestHandler) as httpd:
        httpd.allow_reuse_address = True

        log.info("=" * 65)
        log.info(" BayanAlert v2 running on http://localhost:%d", config.PORT)
        log.info(" Auth enabled : %s", config.AUTH_ENABLED)
        log.info(" FCM enabled  : %s", config.FIREBASE_ENABLED)
        log.info(" SMS provider : %s", config.SMS_PROVIDER)
        log.info(" DB           : %s", config.DB_PATH)
        log.info(" MQTT         : %s:%d  connected=%s", config.MQTT_BROKER, config.MQTT_PORT, mqtt_ok)
        log.info("=" * 65)
        log.info(" Endpoints:")
        log.info("   GET  /api/status            (public)")
        log.info("   POST /api/sensor_reading    (X-API-Key: SENSOR)")
        log.info("   POST /api/register_token    (public — include phone_number!)")
        log.info("   POST /api/ack               (X-API-Key: SENSOR)")
        log.info("   GET  /api/simulate/<level>  (X-API-Key: ADMIN)")
        log.info("=" * 65)

        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            log.info("Server stopped by user.")


if __name__ == "__main__":
    run_server()