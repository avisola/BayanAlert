"""Authenticated QoS 1 Mosquitto subscriber with reconnect and node LWT routing."""

import json
import logging
import time

import config
import db_store

log = logging.getLogger("BayanAlert.MQTT")


def configure_client(client, *, tls, ca_file, username, password):
    if username or password:
        client.username_pw_set(username, password)
    if tls:
        client.tls_set(ca_certs=ca_file)


class MqttSubscriber:
    def __init__(self, engine):
        self.engine = engine
        self.client = None
        self.connected = False

    def start(self):
        if not config.MQTT_ENABLED:
            return
        if not config.MQTT_PASSWORD and config.MODE == "mock":
            log.info("Set MQTT_PASSWORD to enable the broker subscriber, or use HTTP sensor input")
            return
        import paho.mqtt.client as mqtt

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID,
                             protocol=mqtt.MQTTv311, clean_session=False, manual_ack=True)
        configure_client(client, tls=config.MQTT_TLS, ca_file=config.MQTT_CA_FILE,
                         username=config.MQTT_USERNAME, password=config.MQTT_PASSWORD)
        client.on_connect = self._on_connect
        client.on_subscribe = self._on_subscribe
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.connect_async(config.MQTT_BROKER, config.MQTT_PORT, keepalive=30)
        client.loop_start()
        self.client = client

    def stop(self):
        if self.client:
            self.client.disconnect()
            self.client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason, properties):
        if reason.is_failure:
            log.warning("MQTT connection refused: %s", reason)
            return
        client.subscribe([(config.MQTT_TOPIC_LEVEL, 1), (config.MQTT_TOPIC_STATUS, 1)])

    def _on_subscribe(self, client, userdata, mid, reasons, properties):
        self.connected = len(reasons) == 2 and all(reason == 1 for reason in reasons)
        log.info("MQTT subscriptions: %s", "QoS 1 ready" if self.connected else reasons)

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        self.connected = False
        if reason.is_failure:
            log.warning("MQTT disconnected: %s", reason)

    def _on_message(self, client, userdata, message):
        received_ns = time.time_ns()
        try:
            payload = json.loads(message.payload)
            if message.topic == config.MQTT_TOPIC_LEVEL:
                self.engine.reading(payload, "mqtt", received_ns,
                                    retained=message.retain, duplicate=message.dup)
            elif message.topic == config.MQTT_TOPIC_STATUS:
                self.engine.node_status(payload, received_ns, message.retain)
        except (TypeError, ValueError, OverflowError, RecursionError):
            db_store.record("sensor_rejected", at_ns=received_ns, source="mqtt", topic=message.topic)
        except Exception:
            log.exception("Could not process MQTT message on %s", message.topic)
            return
        if message.qos:
            client.ack(message.mid, message.qos)
