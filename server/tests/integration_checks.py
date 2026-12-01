"""Isolated integration checks used by verify_requirements.py --self-test."""

import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

import config
import db_store
import fcm_dispatcher
from alert_engine import AlertEngine, DEFAULT_NODE
from alert_server import AlertHttpServer
from broker_audit import BrokerAudit
from mosquitto.generate_certificates import generate
from mqtt_subscriber import MqttSubscriber, configure_client

ROOT = Path(__file__).resolve().parents[2]
LEVEL_TOPIC = "bayanalert/node1/level"
STATUS_TOPIC = "bayanalert/node1/status"
SERVER_PASSWORD = "integration-server-password"
SENSOR_PASSWORD = "integration-sensor-password"
GATEWAY_KEY = "integration-gateway-key"
PHONE = "+639170000000"


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def wait_for(predicate, description, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = predicate()
        if result:
            return result
        time.sleep(0.025)
    raise AssertionError(f"Timed out waiting for {description}")


@contextmanager
def serve(server):
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def request(base, path, body=None, key=None):
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["X-API-Key"] = key
    req = urllib.request.Request(base + path, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        with error:
            return error.code, json.load(error)


class Relay(http.server.BaseHTTPRequestHandler):
    accepted = []

    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        gate_key = self.headers.get("X-API-Key")
        if self.path != "/send_sms" or gate_key != GATEWAY_KEY:
            self.send_response(401)
        else:
            self.accepted.append(body)
            self.send_response(200)
        self.end_headers()


def reserve_ports():
    with socket.socket() as tls, socket.socket() as plaintext:
        tls.bind(("127.0.0.1", 0))
        plaintext.bind(("127.0.0.1", 0))
        return tls.getsockname()[1], plaintext.getsockname()[1]


def stop_process(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def start_broker(work, executable, stack):
    source = ROOT / "server" / "mosquitto"
    directory = work / "server" / "mosquitto"
    logs = work / "server" / "logs"
    logs.mkdir(parents=True)
    directory.mkdir()
    ca = directory / "certs" / "ca.crt"
    generate(ca.parent, ["DNS:localhost", "IP:127.0.0.1"])
    shutil.copy(source / "acl", directory)
    password_tool = executable.with_name("mosquitto_passwd" + executable.suffix)
    passwords = directory / "passwords"
    for flags, user, password in (
        (["-c", "-b"], "bayan-sensor", SENSOR_PASSWORD), (["-b"], "bayan-server", SERVER_PASSWORD)
    ):
        subprocess.run([str(password_tool), *flags, str(passwords), user, password], check=True)
    tls, plaintext = reserve_ports()
    conf = (source / "mosquitto.conf").read_text(encoding="utf-8")
    conf = conf.replace("listener 8883", f"listener {tls} 127.0.0.1")
    conf = conf.replace("listener 1883", f"listener {plaintext}")
    broker_config = directory / "mosquitto.conf"
    broker_config.write_text(conf + "\nlog_type information\n", encoding="utf-8")
    stderr = stack.enter_context((logs / "broker-startup.log").open("w+", encoding="utf-8"))
    broker = subprocess.Popen([str(executable), "-c", str(broker_config)], cwd=work, stderr=stderr)
    stack.callback(stop_process, broker)

    def ready():
        if broker.poll() is not None:
            stderr.seek(0)
            log_path = logs / "mosquitto.log"
            output = log_path.read_text() if log_path.exists() else ""
            raise RuntimeError(stderr.read() + output)
        try:
            with socket.create_connection(("127.0.0.1", tls), timeout=0.1):
                return True
        except OSError:
            return False

    wait_for(ready, "broker listener")
    broker_log = logs / "mosquitto.log"
    check("listen socket on port 1883." not in broker_log.read_text(encoding="utf-8"),
          "Mosquitto opened an implicit listener on port 1883")
    return tls, plaintext, ca, broker_log


class Peer:
    def __init__(self, port, user=None, password=None, ca=None):
        import paho.mqtt.client as mqtt

        self.ready = Event()
        self.reason = None
        self.published = {}
        self.subscribed = {}
        self.messages = []
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
        self.client.on_connect = self._connected
        self.client.on_publish = lambda client, data, mid, reason, props: self.published.update({mid: reason})
        self.client.on_subscribe = lambda client, data, mid, reasons, props: self.subscribed.update({mid: reasons[0]})
        self.client.on_message = lambda client, data, message: self.messages.append(message)
        configure_client(self.client, tls=ca is not None, ca_file=str(ca) if ca else None,
                         username=user, password=password)
        self.client.connect("127.0.0.1", port, keepalive=5)
        self.client.loop_start()

    def _connected(self, client, data, flags, reason, props):
        self.reason = reason
        self.ready.set()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.client is not None:
            self.client.disconnect()
            self.client.loop_stop()
            self.client = None

    def connected(self):
        check(self.ready.wait(5), "Broker did not return a CONNACK")
        return not self.reason.is_failure

    def publish(self, topic, body):
        packet = self.client.publish(topic, json.dumps(body), qos=1)
        return wait_for(lambda: self.published.get(packet.mid), "PUBACK")

    def subscribe(self, topic):
        _, mid = self.client.subscribe(topic, qos=1)
        return wait_for(lambda: self.subscribed.get(mid), "SUBACK")


def test_broker_policy(tls, plaintext, ca):
    for port, trust in ((tls, ca), (plaintext, None)):
        with Peer(port, ca=trust) as peer:
            check(not peer.connected(), "Anonymous broker connection accepted")
        with Peer(port, "bayan-server", "wrong-password", trust) as peer:
            check(not peer.connected(), "Invalid MQTT password accepted")
        with Peer(port, "bayan-server", SERVER_PASSWORD, trust) as peer:
            check(peer.connected(), "Server broker credentials rejected")
            check(peer.publish(LEVEL_TOPIC, {}).is_failure, "Read-only server could publish levels")
        with Peer(port, "bayan-sensor", SENSOR_PASSWORD, trust) as peer:
            check(peer.connected(), "Sensor broker credentials rejected")
            check(peer.publish("bayanalert/node2/level", {}).is_failure, "Sensor could publish for another node")
            if not peer.subscribe(LEVEL_TOPIC).is_failure:
                check(not peer.publish(LEVEL_TOPIC, {"level": 0.25}).is_failure, "Sensor publish rejected")
                time.sleep(0.2)
                check(not peer.messages, "Write-only account received level data")


def read_events():
    with db_store.read() as db:
        return list(db_store.event_rows(db))


def check_firebase_payload():
    try:
        from firebase_admin import messaging
    except ImportError:
        return
    alert = {"alert_id": "firebase-payload-test", "status": "LEVEL 2", "level": 1.0,
             "message": "Warning", "deadline_ns": 1_800_000_000_123_000_000}
    with patch.object(fcm_dispatcher, "provider", return_value="fcm"), \
            patch.object(fcm_dispatcher, "initialize"), patch.object(messaging, "send") as send:
        check(fcm_dispatcher.dispatch_alert(alert, ["test-token"]) == (1, 0), "FCM adapter failed")
        message = send.call_args.args[0]
        check(message.android.priority == "high" and message.notification is None, "FCM message type changed")
        check(set(message.data) == {"alert_id", "alert_level", "level", "message", "title", "timestamp", "ack_deadline_ms"}
              and message.data["ack_deadline_ms"] == "1800000000123"
              and message.data["alert_id"] == alert["alert_id"] and message.token == "test-token",
              "FCM payload incompatible with the Android app")
    print("Firebase Admin SDK message construction passed (delivery stubbed)")


def run_checks(mosquitto_path, evaluate):
    Relay.accepted.clear()
    with TemporaryDirectory(prefix="bayan-verifier-") as temporary, ExitStack() as stack:
        work = Path(temporary)
        database = work / "bayan.db"
        settings = {"DB_PATH": database, "LOG_DIR": work / "events", "MQTT_ENABLED": False,
                    "MODE": "mock", "AUTH_ENABLED": True, "ACK_TIMEOUT_SECS": 15,
                    "ALERT_COOLDOWN_SECS": 30, "SMS_PROVIDER": "android_gateway", "MQTT_BROKER": "127.0.0.1",
                    "THRESHOLD_LEVEL_1": 0.5, "THRESHOLD_LEVEL_2": 1.0, "THRESHOLD_LEVEL_3": 1.5,
                    "MQTT_TOPIC_LEVEL": LEVEL_TOPIC, "MQTT_TOPIC_STATUS": STATUS_TOPIC,
                    "ANDROID_GW_API_KEY": GATEWAY_KEY}
        if mosquitto_path:
            tls, plaintext, ca, broker_log = start_broker(work, mosquitto_path.resolve(), stack)
            test_broker_policy(tls, plaintext, ca)
            settings.update(MQTT_ENABLED=True, MQTT_PORT=tls, MQTT_CA_FILE=str(ca), MQTT_TLS=True,
                            MQTT_USERNAME="bayan-server", MQTT_PASSWORD=SERVER_PASSWORD, BROKER_LOG_PATH=broker_log)
        settings["ANDROID_GW_URL"] = stack.enter_context(serve(http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay))) + "/send_sms"
        stack.enter_context(patch.multiple(config, **settings))
        stack.enter_context(patch.object(fcm_dispatcher, "provider", return_value="mock"))
        db_store.init_db()
        db_store.upsert_device("preexisting", "test-token", PHONE)
        db_store.init_db()

        engine = AlertEngine()
        stack.callback(engine.close)
        mqtt = MqttSubscriber(engine)
        mqtt.start()
        stack.callback(mqtt.stop)
        httpd = AlertHttpServer(("127.0.0.1", 0), engine, mqtt)
        base = stack.enter_context(serve(httpd))
        if mosquitto_path:
            audit = BrokerAudit()
            audit.start()
            stack.callback(audit.stop)
            wait_for(lambda: request(base, "/api/status")[1]["mqtt_connected"], "QoS 1 subscriptions")
            peer = stack.enter_context(Peer(tls, "bayan-sensor", SENSOR_PASSWORD, ca))
            check(peer.connected(), "Sensor could not connect over verified TLS")
        else:
            peer = None

        unauthorized = (
            ("/api/ack", {}, None), ("/api/ack", {}, "wrong"),
            ("/api/sensor_reading", {}, None), ("/api/simulate/2", None, "wrong"),
        )
        for path, body, key in unauthorized:
            check(request(base, path, body, key)[0] == 401, f"Protected endpoint accepted {path}")
        check(request(base, "/api/status")[1]["device_count"] == 1, "Existing devices were not preserved")
        check(request(base, "/api/register_token", {"token": "test-token", "device_id": "preexisting"})[0] == 200,
              "App registration failed")
        check(request(base, "/api/sensor_reading", {"level": "NaN"}, config.SENSOR_API_KEY)[0] == 400,
              "Nonfinite sensor input accepted")

        sends = []

        def reading(seq, level, duplicate=False):
            payload = {"level": level, "seq": seq, "node_id": DEFAULT_NODE,
                       "timestamp": time.time_ns(), "session_id": "integration"}
            if not duplicate:
                sends.append(payload)
            if peer:
                check(not peer.publish(LEVEL_TOPIC, payload).is_failure, "Authorized sensor publish failed")
            else:
                check(request(base, "/api/sensor_reading", payload, config.SENSOR_API_KEY)[0] == 200,
                      "HTTP sensor input failed")
            if not duplicate:
                return wait_for(
                    lambda: (data if (data := request(base, "/api/status")[1])["last_seq"] == seq else None),
                    f"sensor seq {seq}",
                )["active_alert"]

        first = reading(1, 0.5)
        second = reading(2, 1.0)
        reading(2, 0.2, duplicate=True)
        check(first["status"] == "LEVEL 1" and second["status"] == "LEVEL 2", "Incorrect threshold mapping")
        check(first["alert_id"] != second["alert_id"], "Simultaneous alerts share an ID")
        check(request(base, "/api/ack", {"alert_id": "unknown"}, config.ACK_API_KEY)[0] == 404,
              "ACK for unknown alert accepted")
        ack = {"alert_id": first["alert_id"], "device_id": "preexisting", "timestamp": time.time_ns() // 1_000_000}
        check(request(base, "/api/ack", ack, config.ACK_API_KEY)[1]["status"] == "ack_confirmed",
              "The older alert could not be acknowledged")
        current = request(base, "/api/status")[1]["active_alert"]
        check(current["alert_id"] == second["alert_id"] and not current["acknowledged"],
              "ACK modified the newer alert")
        third = reading(3, 1.5)
        check(third["status"] == "LEVEL 3", "Level 3 boundary did not alert")
        check(reading(4, 1.7)["alert_id"] == third["alert_id"], "Repeated level spammed a new alert")
        ack["alert_id"] = third["alert_id"]
        request(base, "/api/ack", ack, config.ACK_API_KEY)
        reading(5, 0.25)
        check(reading(6, 1.5) is None, "Recrossing during cooldown generated an alert")

        wait_for(lambda: sum(e["kind"] == "fcm_completed" for e in read_events()) == 3, "FCM completion")
        engine.close()
        restored = AlertEngine()
        stack.callback(restored.close)
        httpd.engine = mqtt.engine = restored
        restored.restore()

        if peer:
            peer.close()
            process_env = {**os.environ, "MQTT_CA_FILE": str(ca), "MQTT_SENSOR_USERNAME": "bayan-sensor",
                           "MQTT_SENSOR_PASSWORD": SENSOR_PASSWORD}
            sensor = subprocess.Popen([sys.executable, str(ROOT / "server" / "sensor_simulator.py"), "normal",
                                       "--broker", "127.0.0.1", "--port", str(tls), "--require-mqtt",
                                       "--dropout", "0"], env=process_env, stdout=subprocess.DEVNULL)
            stack.callback(stop_process, sensor)
            wait_for(lambda: any(e["kind"] == "sensor_status" and e["details"]["status"] == "ONLINE"
                                 for e in read_events()), "sensor online status")
            stop_process(sensor)
            wait_for(lambda: request(base, "/api/status")[1]["sensor_online"] is False, "offline LWT")
            with db_store.read() as db:
                check(db.execute("SELECT status FROM sensor_nodes WHERE node_id=?", (DEFAULT_NODE,)).fetchone()[0]
                      == "OFFLINE", "LWT not persisted in SQLite")

        wait_for(lambda: Relay.accepted, "authenticated relay request after the 15s deadline", timeout=18)
        wait_for(lambda: db_store.get_sms_count() == 1, "SMS result persistence")
        check(Relay.accepted == [{"phone": PHONE, "text": "FLOOD LEVEL 2: 1.0m, rising. Evacuate."}],
              "SMS payload differed or an acknowledged alert sent SMS")
        ack["alert_id"] = second["alert_id"]
        check(request(base, "/api/ack", ack, config.ACK_API_KEY)[0] == 409, "Late ACK reported as confirmed")
        check_firebase_payload()
        rows = read_events()
        check(sum(row["kind"] == "http_rejected" for row in rows) == len(unauthorized),
              "HTTP denials were not persisted")
        results = evaluate(rows, sends=sends, source="mqtt" if peer else "http",
                           allow_mock=True, expect_no_ack=[second["alert_id"]],
                           http_attempts=len(unauthorized), mqtt_attempts=8 if peer else None)
        for requirement, (passed, details) in results.items():
            label = {True: "PASS", False: "FAIL", None: "INCOMPLETE"}[passed]
            print(f"{requirement} {label} - {details}")
            if requirement != "R4" or peer:
                check(passed, f"{requirement}: {details}")
        missing_send = {**sends[-1], "seq": sends[-1]["seq"] + 1}
        loss = evaluate(rows, sends=[*sends, missing_send], source="mqtt" if peer else "http")["R1"]
        check(loss[0] is False, "R1 ignored a trailing loss in the sender log")
        mirror = [json.loads(line) for line in (config.LOG_DIR / "events.jsonl").read_text(encoding="utf-8").splitlines()]
        check(mirror == rows, "SQLite and JSONL ledgers differ")

    print("Integration checks passed" + (" with Mosquitto TLS, ACL, and LWT" if mosquitto_path else " (HTTP path)"))
    return 0
