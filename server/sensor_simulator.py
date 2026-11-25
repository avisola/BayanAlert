#!/usr/bin/env python3
"""
BayanAlert - Ultrasonic Water Level Sensor Simulator
Batangas State University - CS 312 Mobile Computing
Developer: Gian Christian V. Vitug (Group Leader - Member 1)

Responsibilities implemented:
- MQTT Publisher (paho-mqtt) with QoS 1 and Last Will & Testament (LWT)
- Wi-Fi Link simulation with configurable Packet Dropout & Noise settings
- Ultrasonic anomaly spikes (surface reflection error simulation)
- Scenarios: normal, rising, flash_flood, receding
- Dual-mode: Publishes to MQTT broker; falls back to HTTP POST if broker unavailable
"""

import time
import random
import json
import sys
import argparse

# Optional MQTT import (falls back to HTTP if paho-mqtt is not installed)
try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except ImportError:
    MQTT_AVAILABLE = False

# Network Configuration
DEFAULT_MQTT_BROKER = "localhost"
DEFAULT_MQTT_PORT = 1883
DEFAULT_MQTT_TOPIC = "bayanalert/node1/level"
DEFAULT_LWT_TOPIC = "bayanalert/node1/status"
DEFAULT_HTTP_URL = "http://localhost:5000/api/sensor_reading"
NODE_ID = "node1_pallocan_west"

class SensorSimulator:
    def __init__(self, broker=DEFAULT_MQTT_BROKER, port=DEFAULT_MQTT_PORT,
                 http_url=DEFAULT_HTTP_URL, noise=0.03, dropout=0.05,
                 spikes=False, scenario="rising"):
        self.broker = broker
        self.port = port
        self.http_url = http_url
        self.noise = noise              # Noise in meters (+/-)
        self.dropout_rate = dropout      # Packet loss rate (0.05 = 5% dropout)
        self.enable_spikes = spikes      # Simulate ultrasonic surface bounce spikes
        self.scenario = scenario
        self.seq = 1
        self.base_level = 0.25
        self.mqtt_client = None
        self.mqtt_connected = False

        self._setup_mqtt()

    def _setup_mqtt(self):
        if not MQTT_AVAILABLE:
            print("[INFO] paho-mqtt not installed. Operating in HTTP fallback mode.")
            return

        try:
            self.mqtt_client = mqtt.Client(client_id=f"BayanAlert_{NODE_ID}")

            # Last Will and Testament (LWT): Notifies server if node drops offline
            lwt_payload = json.dumps({"node_id": NODE_ID, "status": "OFFLINE", "timestamp": int(time.time())})
            self.mqtt_client.will_set(DEFAULT_LWT_TOPIC, payload=lwt_payload, qos=1, retain=True)

            self.mqtt_client.connect(self.broker, self.port, keepalive=15)
            self.mqtt_client.loop_start()
            self.mqtt_connected = True
            print(f"[MQTT] Connected to Mosquitto broker at {self.broker}:{self.port}")
            print(f"[MQTT] LWT configured on topic '{DEFAULT_LWT_TOPIC}'")
        except Exception as e:
            print(f"[WARN] MQTT connection to {self.broker}:{self.port} failed ({e}). Using HTTP fallback.")
            self.mqtt_connected = False

    def publish_mqtt(self, payload_str):
        if self.mqtt_connected and self.mqtt_client:
            # Publish with QoS 1 as specified in Proposal Part 3 & 4
            info = self.mqtt_client.publish(DEFAULT_MQTT_TOPIC, payload_str, qos=1)
            info.wait_for_publish(timeout=2.0)
            return info.is_published()
        return False

    def publish_http(self, payload_dict):
        import urllib.request
        try:
            data = json.dumps(payload_dict).encode("utf-8")
            req = urllib.request.Request(
                self.http_url,
                data=data,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=3) as resp:
                return resp.status in (200, 201)
        except Exception as e:
            return False

    def generate_reading(self):
        # 1. Base scenario progression
        if self.scenario == "rising":
            self.base_level += 0.08
            if self.base_level > 2.1:
                self.base_level = 0.25  # loop cycle
        elif self.scenario == "flash_flood":
            self.base_level = 1.75
        elif self.scenario == "receding":
            self.base_level = max(0.20, self.base_level - 0.07)
        else: # normal
            self.base_level = 0.25

        # 2. Add realistic ultrasonic noise
        noise_offset = random.uniform(-self.noise, self.noise)
        level = max(0.10, self.base_level + noise_offset)

        # 3. Simulate ultrasonic reflection spike anomaly
        if self.enable_spikes and random.random() < 0.10:
            spike = random.choice([0.40, -0.30])
            level = max(0.10, level + spike)
            print(f"  [ANOMALY] Ultrasonic reflection spike injected: {spike:+.2f}m")

        return round(level, 2)

    def run(self, interval=5):
        print("=" * 65)
        print(f" BayanAlert - Ultrasonic Sensor Node ({NODE_ID})")
        print(f" Scenario: {self.scenario.upper()} | Interval: {interval}s")
        print(f" Settings: Noise: +/-{self.noise}m | Dropout Rate: {self.dropout_rate * 100:.1f}%")
        print(f" Spikes: {'Enabled' if self.enable_spikes else 'Disabled'}")
        print(f" MQTT Topic: {DEFAULT_MQTT_TOPIC} (QoS 1)")
        print(f" HTTP Fallback: {self.http_url}")
        print("=" * 65)

        try:
            while True:
                level = self.generate_reading()
                payload = {
                    "node_id": NODE_ID,
                    "seq": self.seq,
                    "level": level,
                    "timestamp": int(time.time())
                }
                payload_json = json.dumps(payload)

                # Simulate Wi-Fi dropout / packet loss during typhoon storm conditions
                if random.random() < self.dropout_rate:
                    print(f"[DROPOUT] Seq #{self.seq}: Wi-Fi packet dropped (Simulating storm interference)")
                else:
                    sent_mqtt = self.publish_mqtt(payload_json) if self.mqtt_connected else False
                    if sent_mqtt:
                        print(f"[MQTT QoS 1] Seq #{self.seq}: Sent level = {level:.2f}m to '{DEFAULT_MQTT_TOPIC}'")
                    else:
                        sent_http = self.publish_http(payload)
                        status = "HTTP 200 OK" if sent_http else "Offline / Queued"
                        print(f"[HTTP] Seq #{self.seq}: Sent level = {level:.2f}m -> {status}")

                self.seq += 1
                time.sleep(interval)
        except KeyboardInterrupt:
            print("\n[STOP] Sensor simulator stopped by user.")
            if self.mqtt_client:
                self.mqtt_client.loop_stop()
                self.mqtt_client.disconnect()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BayanAlert Sensor Simulator (Gian Vitug - Member 1)")
    parser.add_argument("--scenario", choices=["normal", "rising", "flash_flood", "receding"], default="rising",
                        help="Flood scenario pattern")
    parser.add_argument("--noise", type=float, default=0.03, help="Ultrasonic sensor noise in meters (+/-)")
    parser.add_argument("--dropout", type=float, default=0.05, help="Simulated Wi-Fi dropout probability (0.0 to 1.0)")
    parser.add_argument("--spikes", action="store_true", help="Enable ultrasonic surface reflection spikes")
    parser.add_argument("--broker", default=DEFAULT_MQTT_BROKER, help="Mosquitto broker address")
    parser.add_argument("--port", type=int, default=DEFAULT_MQTT_PORT, help="MQTT broker port")
    parser.add_argument("--interval", type=int, default=5, help="Publish interval in seconds")

    args = parser.parse_args()
    sim = SensorSimulator(
        broker=args.broker,
        port=args.port,
        noise=args.noise,
        dropout=args.dropout,
        spikes=args.spikes,
        scenario=args.scenario
    )
    sim.run(interval=args.interval)
