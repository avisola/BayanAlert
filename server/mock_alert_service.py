#!/usr/bin/env python3
"""
BayanAlert - Minimal Backend Test Stub (CS 312 Project Proposal)
Intended for testing the Android client logic.

Group Responsibilities:
- Member 1 (Gian): MQTT Sensor publisher/subscriber link & GSM SMS Gateway integration
- Member 2 (Amber): Production Mosquitto broker, Alert Service logic & test data logging
- Member 3 (Eume): Android Resident App logic & Push/ACK integration
"""

import http.server
import socketserver
import json
import time
from datetime import datetime

PORT = 5000

# In-memory test store
state = {
    "status": "ONLINE",
    "current_water_level": 0.25,
    "current_flood_level": "NORMAL",
    "registered_tokens": [],
    "recent_acks": [],
    "active_alert_id": None
}

class MiniAlertHandler(http.server.BaseHTTPRequestHandler):

    def _set_headers(self, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_OPTIONS(self):
        self._set_headers(200)

    def do_GET(self):
        if self.path == "/api/status" or self.path == "/":
            self._set_headers(200)
            self.wfile.write(json.dumps(state).encode("utf-8"))
        else:
            self._set_headers(404)
            self.wfile.write(b'{"error": "not found"}')

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(content_length).decode("utf-8")) if content_length > 0 else {}

        # -------------------------------------------------------------
        # Endpoint 1: Register FCM Token from Resident App
        # -------------------------------------------------------------
        if self.path == "/api/register_token":
            token = body.get("token", "")
            device_id = body.get("device_id", "resident_android_1")
            state["registered_tokens"].append({
                "token": token,
                "device_id": device_id,
                "timestamp": datetime.now().strftime("%H:%M:%S")
            })
            print(f"[BACKEND TEST] Token registered for {device_id}: {token[:16]}...")
            self._set_headers(200)
            self.wfile.write(b'{"status": "registered"}')

        # -------------------------------------------------------------
        # Endpoint 2: Receive ACK from Resident App
        # (Cancels the 15-second SMS fallback countdown)
        # -------------------------------------------------------------
        elif self.path == "/api/ack":
            alert_id = body.get("alert_id")
            device_id = body.get("device_id")
            status = body.get("status", "ACKNOWLEDGED_SAFE")
            ack_time = datetime.now().strftime("%H:%M:%S")

            state["recent_acks"].append({
                "alert_id": alert_id,
                "device_id": device_id,
                "status": status,
                "time": ack_time
            })
            print(f"\n[BACKEND TEST] >>> ACK RECEIVED from {device_id} for alert '{alert_id}' at {ack_time}!")
            print(f"[BACKEND TEST] >>> Resident confirmed SAFE! 15s SMS Fallback CANCELLED.\n")
            self._set_headers(200)
            self.wfile.write(b'{"status": "ack_confirmed"}')

        # -------------------------------------------------------------
        # Endpoint 3: Simulate Triggering an Alert
        # -------------------------------------------------------------
        elif self.path == "/api/trigger_alert":
            level = float(body.get("level", 1.2))
            level_code = "LEVEL 2"
            if level >= 1.5:
                level_code = "LEVEL 3"
            elif level >= 1.0:
                level_code = "LEVEL 2"
            elif level >= 0.5:
                level_code = "LEVEL 1"

            state["current_water_level"] = level
            state["current_flood_level"] = level_code
            state["active_alert_id"] = f"alert_{int(time.time())}"

            print(f"\n[BACKEND TEST] Alert triggered: {level_code} ({level}m). Waiting for Resident ACK...")
            # TODO (Amber - Member 2): Wire this into production FCM Push & start 15s timer
            # TODO (Gian - Member 1): Trigger SMS Gateway phone if 15s timer expires without ACK
            self._set_headers(200)
            self.wfile.write(json.dumps({
                "status": "alert_triggered",
                "alert_id": state["active_alert_id"],
                "level": level_code,
                "water_level": level
            }).encode("utf-8"))
        else:
            self._set_headers(404)
            self.wfile.write(b'{"error": "unknown endpoint"}')

def run(port=PORT):
    server = socketserver.TCPServer(("", port), MiniAlertHandler)
    print("=" * 60)
    print(f" BayanAlert - Minimal Test Backend running on http://localhost:{port}")
    print(" Ready to receive ACK and Token registrations from Android app.")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBackend stopped.")

if __name__ == "__main__":
    run()
