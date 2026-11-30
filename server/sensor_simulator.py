"""Publish lab readings over authenticated MQTT, with an optional HTTP fallback."""

import argparse
import json
import random
import time
import urllib.request
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from uuid import uuid4

import config
from mqtt_subscriber import configure_client

NODE_ID = "node1_pallocan_west"


class SensorSimulator:
    def __init__(self, args):
        self.args = args
        self.noise = args.noise
        self.enable_spikes = args.spikes
        self.scenario = args.scenario
        self.base_level = 0.25
        self.session_id = uuid4().hex
        self.connected = Event()
        self.client = None
        if not args.http_only:
            self._setup_mqtt()

    def _status(self, status):
        return json.dumps({"node_id": NODE_ID, "status": status, "timestamp": time.time_ns()})

    def _setup_mqtt(self):
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            if self.args.require_mqtt:
                raise
            print("paho-mqtt unavailable. Using HTTP.")
            return

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"BayanAlert_{NODE_ID}")
        configure_client(client, tls=self.args.port != 1883 or config.MQTT_TLS,
                         ca_file=config.MQTT_CA_FILE, username=config.MQTT_SENSOR_USERNAME,
                         password=config.MQTT_SENSOR_PASSWORD)
        client.will_set(config.MQTT_TOPIC_STATUS, self._status("OFFLINE"), qos=1, retain=True)
        client.on_connect = self._on_connect
        client.on_disconnect = lambda *_: self.connected.clear()
        client.connect_async(self.args.broker, self.args.port, keepalive=15)
        client.loop_start()
        self.client = client
        if not self.connected.wait(5):
            print("MQTT not connected. Waiting to reconnect." if self.args.require_mqtt else
                  "MQTT not connected. HTTP fallback is available.")

    def _on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            print(f"MQTT connection rejected: {reason}")
            return
        client.publish(config.MQTT_TOPIC_STATUS, self._status("ONLINE"), qos=1, retain=True)
        self.connected.set()

    def publish_mqtt(self, payload):
        if not self.connected.is_set():
            return False
        try:
            info = self.client.publish(config.MQTT_TOPIC_LEVEL, json.dumps(payload), qos=1)
            info.wait_for_publish(timeout=2)
            return info.is_published()
        except (RuntimeError, ValueError):
            return False

    def publish_http(self, payload):
        request = urllib.request.Request(
            self.args.http_url, data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-API-Key": config.SENSOR_API_KEY},
        )
        try:
            with urllib.request.urlopen(request, timeout=3) as response:
                return response.status == 200
        except OSError:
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


    def run(self, send_log):
        args = self.args
        seq = 1
        try:
            while args.count is None or seq <= args.count:
                level = self.generate_reading()
                payload = {"node_id": NODE_ID, "seq": seq, "level": level,
                           "timestamp": time.time_ns(), "session_id": self.session_id}
                dropped = random.random() < args.dropout
                if send_log:
                    send_log.write(json.dumps({**payload, "dropped": dropped}) + "\n")
                    send_log.flush()
                if dropped:
                    outcome = "simulated dropout"
                elif self.publish_mqtt(payload):
                    outcome = "MQTT QoS 1"
                elif not args.require_mqtt and self.publish_http(payload):
                    outcome = "HTTP 200"
                else:
                    outcome = "not confirmed"
                print(f"{NODE_ID} seq={seq} level={level:.2f} m: {outcome}", flush=True)
                seq += 1
                if args.count is None or seq <= args.count:
                    time.sleep(args.interval)
        except KeyboardInterrupt:
            pass
        finally:
            if self.client:
                if self.connected.is_set():
                    try:
                        info = self.client.publish(config.MQTT_TOPIC_STATUS, self._status("OFFLINE"),
                                                   qos=1, retain=True)
                        info.wait_for_publish(timeout=2)
                    except RuntimeError:
                        pass
                self.client.disconnect()
                self.client.loop_stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scenarios = ("normal", "rising", "flash_flood", "receding")
    parser.add_argument("scenario_name", nargs="?", choices=scenarios)
    parser.add_argument("--scenario", choices=scenarios)
    parser.add_argument("--noise", type=float, default=0.03)
    parser.add_argument("--dropout", type=float, default=0.05)
    parser.add_argument("--spikes", action="store_true")
    parser.add_argument("--broker", default=config.MQTT_BROKER)
    parser.add_argument("--port", type=int, default=config.MQTT_PORT)
    parser.add_argument("--http-url", default=f"http://localhost:{config.PORT}/api/sensor_reading")
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--count", type=int)
    parser.add_argument("--send-log", type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--http-only", action="store_true")
    source.add_argument("--require-mqtt", action="store_true")
    args = parser.parse_args()
    args.scenario = args.scenario or args.scenario_name or "rising"
    if not 0 <= args.dropout <= 1 or args.interval <= 0 or (args.count is not None and args.count <= 0):
        parser.error("Set a dropout between 0 and 1 and a positive count and interval")
    if args.send_log:
        args.send_log.parent.mkdir(parents=True, exist_ok=True)
    with args.send_log.open("a", encoding="utf-8") if args.send_log else nullcontext() as output:
        SensorSimulator(args).run(output)


if __name__ == "__main__":
    main()
