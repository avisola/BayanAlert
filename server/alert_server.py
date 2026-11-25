#!/usr/bin/env python3
"""
BayanAlert - Flood Level Alert Service & Web Dashboard
Batangas State University - CS 312 Mobile Computing
Supports:
- Threshold detection (Level 1: 0.5m, Level 2: 1.0m, Level 3: 1.5m)
- 15-second resident acknowledgement timer
- SMS Fallback dispatch when ACK timeout expires
- Real-time Web Dashboard (http://localhost:5000)
- REST API for Resident Android App and Sensor Simulator
"""

import http.server
import socketserver
import json
import time
import threading
from datetime import datetime

PORT = 5000

# System State
state = {
    "current_level": 0.25,
    "last_node_id": "node1_pallocan_west",
    "last_seq": 0,
    "last_sensor_update": None,
    "current_status": "NORMAL",
    "registered_tokens": [],
    "active_alert": None,
    "history": [],
    "sms_log": []
}

lock = threading.Lock()

def evaluate_water_level(level, node_id, seq):
    with lock:
        state["current_level"] = round(level, 2)
        state["last_node_id"] = node_id
        state["last_seq"] = seq
        state["last_sensor_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # Thresholds from Proposal Part 4
        new_status = "NORMAL"
        msg = "Water level within safe limits."

        if level >= 1.5:
            new_status = "LEVEL 3"
            msg = "CRITICAL FLOOD WARNING (1.5m+): Immediate evacuation required in low-lying areas!"
        elif level >= 1.0:
            new_status = "LEVEL 2"
            msg = "WARNING (1.0m+): Floodwaters rising rapidly. Prepare belongings and evacuation documents."
        elif level >= 0.5:
            new_status = "LEVEL 1"
            msg = "ADVISORY (0.5m+): Rising river level detected. Stay alert for official updates."

        state["current_status"] = new_status
        timestamp_str = datetime.now().strftime("%H:%M:%S")

        state["history"].append({
            "timestamp": timestamp_str,
            "level": level,
            "status": new_status
        })
        if len(state["history"]) > 30:
            state["history"].pop(0)

        # Trigger alert if threshold crossed
        if new_status != "NORMAL":
            if state["active_alert"] is None or state["active_alert"]["status"] != new_status:
                trigger_alert(new_status, level, msg)

def trigger_alert(alert_level, level, message):
    alert_id = f"alert_{int(time.time())}"
    alert_info = {
        "alert_id": alert_id,
        "status": alert_level,
        "level": level,
        "message": message,
        "triggered_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "acknowledged": False,
        "ack_time": None,
        "sms_fallback_fired": False,
        "timer_remaining": 15
    }
    state["active_alert"] = alert_info
    print(f"\n[ALERT TRIGGERED] {alert_level} (Level: {level}m) - 15s Acknowledgement Timer started!")

    # Start 15-second ACK countdown timer in background thread
    threading.Thread(target=run_ack_timer, args=(alert_id,), daemon=True).start()

def run_ack_timer(alert_id):
    """Counts down 15 seconds. If not acknowledged by Android app, triggers SMS fallback!"""
    for sec in range(15, 0, -1):
        time.sleep(1)
        with lock:
            if state["active_alert"] and state["active_alert"]["alert_id"] == alert_id:
                state["active_alert"]["timer_remaining"] = sec - 1
                if state["active_alert"]["acknowledged"]:
                    print(f"[ACK SUCCESS] Alert {alert_id} acknowledged by resident in time! SMS fallback aborted.")
                    return

    # Timer expired without resident ACK
    with lock:
        if state["active_alert"] and state["active_alert"]["alert_id"] == alert_id:
            if not state["active_alert"]["acknowledged"]:
                state["active_alert"]["sms_fallback_fired"] = True
                sms_entry = {
                    "alert_id": alert_id,
                    "level": state["active_alert"]["status"],
                    "water_height": f"{state['active_alert']['level']}m",
                    "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "recipient": "Registered Residents (+63 9xx xxx xxxx)",
                    "message_text": f"BayanAlert SMS: {state['active_alert']['status']} - River at {state['active_alert']['level']}m. {state['active_alert']['message']}"
                }
                state["sms_log"].append(sms_entry)
                print("\n=======================================================")
                print("[SMS FALLBACK FIRED] 15s timer expired with NO resident ACK!")
                print(f"SMS Content: {sms_entry['message_text']}")
                print("=======================================================\n")

class AlertRequestHandler(http.server.BaseHTTPRequestHandler):

    def _set_headers(self, status=200, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_OPTIONS(self):
        self._set_headers(200)

    def do_GET(self):
        if self.path == "/" or self.path == "/dashboard":
            self._render_dashboard()
        elif self.path == "/api/status":
            self._set_headers(200)
            with lock:
                self.wfile.write(json.dumps(state).encode("utf-8"))
        elif self.path.startswith("/api/simulate/"):
            # Quick simulate trigger via GET URL: /api/simulate/normal, /api/simulate/1, 2, 3
            sim_type = self.path.split("/")[-1]
            if sim_type == "normal":
                evaluate_water_level(0.25, "sim_node", 999)
            elif sim_type == "1":
                evaluate_water_level(0.65, "sim_node", 999)
            elif sim_type == "2":
                evaluate_water_level(1.20, "sim_node", 999)
            elif sim_type == "3":
                evaluate_water_level(1.85, "sim_node", 999)
            self._set_headers(200)
            self.wfile.write(b'{"status": "ok"}')
        else:
            self._set_headers(404, "text/plain")
            self.wfile.write(b"Not Found")

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        post_data = self.rfile.read(content_length)

        try:
            body = json.loads(post_data.decode("utf-8")) if post_data else {}
        except Exception:
            body = {}

        if self.path == "/api/sensor_reading":
            # Incoming reading from sensor simulator or ESP32 node
            level = float(body.get("level", 0.0))
            node_id = str(body.get("node_id", "node1"))
            seq = int(body.get("seq", 0))
            evaluate_water_level(level, node_id, seq)
            self._set_headers(200)
            self.wfile.write(b'{"status": "received"}')

        elif self.path == "/api/register_token":
            # Resident app registering FCM token
            token = body.get("token", "")
            device_id = body.get("device_id", "resident_device")
            with lock:
                exists = False
                for d in state["registered_tokens"]:
                    if d.get("token") == token:
                        exists = True
                        break
                if not exists and token:
                    state["registered_tokens"].append({
                        "device_id": device_id,
                        "token": token,
                        "registered_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    })
                    print(f"[DEVICE REGISTERED] Device: {device_id}, Token: {token[:12]}...")
            self._set_headers(200)
            self.wfile.write(b'{"status": "registered"}')

        elif self.path == "/api/ack":
            # Resident app sending ACK
            alert_id = body.get("alert_id")
            device_id = body.get("device_id", "resident")
            with lock:
                if state["active_alert"]:
                    state["active_alert"]["acknowledged"] = True
                    state["active_alert"]["ack_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(f"[ACK RECEIVED] From {device_id} for alert {alert_id} at {state['active_alert']['ack_time']}")
                    self._set_headers(200)
                    self.wfile.write(b'{"status": "ack_confirmed"}')
                else:
                    self._set_headers(200)
                    self.wfile.write(b'{"status": "no_active_alert"}')
        else:
            self._set_headers(404)
            self.wfile.write(b'{"error": "endpoint not found"}')

    def _render_dashboard(self):
        self._set_headers(200, "text/html; charset=utf-8")
        with lock:
            cur_level = state["current_level"]
            status = state["current_status"]
            alert = state["active_alert"]
            tokens_count = len(state["registered_tokens"])
            sms_count = len(state["sms_log"])
            last_sensor = state["last_sensor_update"] or "None"

        # Badge color
        color_map = {
            "NORMAL": "#2E7D32",
            "LEVEL 1": "#F57F17",
            "LEVEL 2": "#E65100",
            "LEVEL 3": "#C62828"
        }
        badge_color = color_map.get(status, "#757575")

        html = f"""<!DOCTYPE html>
<html>
<head>
    <title>BayanAlert - Flood Level Alert Service</title>
    <meta http-equiv="refresh" content="3">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #eef2f6; margin: 0; padding: 20px; }}
        .container {{ max-width: 900px; margin: 0 auto; }}
        .header {{ background: #0D47A1; color: white; padding: 20px 24px; border-radius: 12px; margin-bottom: 20px; }}
        .card {{ background: white; padding: 20px; border-radius: 12px; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); }}
        .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; margin-bottom: 20px; }}
        .metric-box {{ background: #f8fafc; border-left: 5px solid #0288D1; padding: 16px; border-radius: 8px; }}
        .metric-value {{ font-size: 32px; font-weight: bold; color: #1e293b; margin: 6px 0; }}
        .badge {{ display: inline-block; padding: 6px 14px; border-radius: 20px; font-weight: bold; color: white; background: {badge_color}; }}
        .btn {{ display: inline-block; padding: 8px 16px; margin: 4px; border: none; border-radius: 6px; cursor: pointer; font-weight: bold; text-decoration: none; color: white; }}
        .btn-green {{ background: #2E7D32; }}
        .btn-amber {{ background: #F57F17; }}
        .btn-orange {{ background: #E65100; }}
        .btn-red {{ background: #C62828; }}
        .btn-blue {{ background: #0288D1; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
        th, td {{ text-align: left; padding: 8px 12px; border-bottom: 1px solid #e2e8f0; font-size: 13px; }}
        th {{ background: #f1f5f9; }}
        .alert-box {{ padding: 16px; border-radius: 8px; background: {badge_color}; color: white; margin-bottom: 16px; }}
    </style>
</head>
<body>
<div class="container">
    <div class="header">
        <h1 style="margin: 0; font-size: 24px;">BayanAlert: Flood Level Monitoring Server</h1>
        <p style="margin: 5px 0 0 0; opacity: 0.85;">Batangas State University • CS 312 Mobile Computing • Group 7 (Pallocan West Node)</p>
    </div>

    <div class="grid">
        <div class="metric-box">
            <span style="font-size: 13px; color: #64748b; font-weight: 600;">RIVER WATER LEVEL</span>
            <div class="metric-value">{cur_level} m</div>
            <span class="badge">{status}</span>
        </div>
        <div class="metric-box">
            <span style="font-size: 13px; color: #64748b; font-weight: 600;">ACTIVE RESIDENT APPS</span>
            <div class="metric-value">{tokens_count}</div>
            <span style="font-size: 12px; color: #64748b;">Registered Android Devices</span>
        </div>
        <div class="metric-box">
            <span style="font-size: 13px; color: #64748b; font-weight: 600;">SMS FALLBACKS FIRED</span>
            <div class="metric-value">{sms_count}</div>
            <span style="font-size: 12px; color: #64748b;">Triggered on 15s ACK timeout</span>
        </div>
    </div>

    <!-- Active Alert / 15s ACK Timer -->
    <div class="card">
        <h3 style="margin-top:0;">15-Second Push Alert &amp; Acknowledgement Status</h3>
        {"<div class='alert-box'><b>ACTIVE ALERT: " + alert['status'] + " (" + str(alert['level']) + "m)</b><br>" + alert['message'] + "<br><br>" +
          ("<b>&#9989; ACKNOWLEDGED BY RESIDENT!</b> at " + str(alert['ack_time']) + " (SMS Fallback Cancelled)" if alert['acknowledged'] else
           ("<b>&#9888;&#65039; 15s TIMEOUT EXPIRED!</b> SMS Fallback dispatched!" if alert['sms_fallback_fired'] else
            "<b>&#9203; COUNTDOWN: " + str(alert['timer_remaining']) + " seconds remaining</b> for resident to tap Acknowledge on phone!"))
          + "</div>" if alert else "<p style='color: #64748b;'>No active emergency alert. Status is normal.</p>"}
    </div>

    <!-- Quick Simulation Controls -->
    <div class="card">
        <h3 style="margin-top:0;">Interactive Test Trigger Controls</h3>
        <p style="font-size: 13px; color: #64748b;">Click a button below to simulate crossing thresholds and test the 15s ACK timer:</p>
        <a href="/api/simulate/normal" class="btn btn-green">Simulate Normal (0.25m)</a>
        <a href="/api/simulate/1" class="btn btn-amber">Trigger Level 1 (0.65m)</a>
        <a href="/api/simulate/2" class="btn btn-orange">Trigger Level 2 (1.20m)</a>
        <a href="/api/simulate/3" class="btn btn-red">Trigger Level 3 (1.85m)</a>
    </div>

    <!-- SMS Gateway Fallback Log -->
    <div class="card">
        <h3 style="margin-top:0;">SMS Gateway Fallback Transmissions</h3>
        <table>
            <tr><th>Timestamp</th><th>Level</th><th>Height</th><th>Recipient</th><th>SMS Content</th></tr>
            {"".join(f"<tr><td>{x['sent_at']}</td><td><b>{x['level']}</b></td><td>{x['water_height']}</td><td>{x['recipient']}</td><td>{x['message_text']}</td></tr>" for x in reversed(state["sms_log"])) if state["sms_log"] else "<tr><td colspan='5' style='color:#64748b; text-align:center;'>No SMS fallback messages sent yet. (Fires only if 15s ACK timeout is reached)</td></tr>"}
        </table>
    </div>
</div>
</body>
</html>"""
        self.wfile.write(html.encode("utf-8"))

def run_server():
    server_address = ("", PORT)
    with socketserver.TCPServer(server_address, AlertRequestHandler) as httpd:
        print(f"=======================================================")
        print(f" BayanAlert Alert Server running on http://localhost:{PORT}")
        print(f" Web Dashboard: http://localhost:{PORT}")
        print(f" API Endpoints:")
        print(f"   - POST /api/sensor_reading  (from sensor simulator)")
        print(f"   - POST /api/register_token  (from Android app)")
        print(f"   - POST /api/ack             (from Android app)")
        print(f"   - GET  /api/status          (JSON status)")
        print(f"=======================================================")
        httpd.serve_forever()

if __name__ == "__main__":
    run_server()
