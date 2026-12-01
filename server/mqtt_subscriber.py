#!/usr/bin/env python3
"""
BayanAlert - MQTT Subscriber
Subscribes to the Mosquitto broker and routes incoming sensor readings
to the alert engine's evaluate_water_level() callback.

Topic layout
------------
  bayanalert/node1/level    {"node_id":"...", "seq":N, "level":0.85, "timestamp":...}
  bayanalert/node1/status   {"node_id":"...", "status":"OFFLINE"|"ONLINE", "timestamp":...}

The subscriber runs in its own daemon thread so it never blocks the HTTP server.
If Mosquitto is unreachable, it logs a warning and returns False; sensor readings
still arrive via the HTTP fallback POST /api/sensor_reading.
"""

import json
import logging
import threading
import time
from typing import Callable

import config

log = logging.getLogger("BayanAlert.MQTT")

# Callback signature: (level: float, node_id: str, seq: int) -> None
_reading_callback: Callable[[float, str, int], None] | None = None

# Public handle to the paho client (so the server can inspect connection state)
mqtt_client = None
mqtt_connected = False


def set_reading_callback(fn: Callable[[float, str, int], None]) -> None:
    """Register the function that alert_server.evaluate_water_level() satisfies."""
    global _reading_callback
    _reading_callback = fn


# ---------------------------------------------------------------------------
# Internal paho callbacks
# ---------------------------------------------------------------------------

def _on_connect(client, userdata, flags, rc: int) -> None:
    global mqtt_connected
    if rc == 0:
        mqtt_connected = True
        client.subscribe(config.MQTT_TOPIC_LEVEL,  qos=1)
        client.subscribe(config.MQTT_TOPIC_STATUS, qos=1)
        log.info(
            "MQTT subscriber connected to %s:%d — subscribed to [%s, %s]",
            config.MQTT_BROKER, config.MQTT_PORT,
            config.MQTT_TOPIC_LEVEL, config.MQTT_TOPIC_STATUS,
        )
    else:
        mqtt_connected = False
        log.error("MQTT connection refused (rc=%d). Check broker address/port.", rc)


def _on_disconnect(client, userdata, rc: int) -> None:
    global mqtt_connected
    mqtt_connected = False
    if rc != 0:
        log.warning(
            "MQTT subscriber disconnected unexpectedly (rc=%d). "
            "paho will auto-reconnect.",
            rc,
        )


def _on_message(client, userdata, msg) -> None:
    """Route an incoming MQTT message to the appropriate handler."""
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        log.error("MQTT message decode failed on topic %s: %s", msg.topic, exc)
        return

    if msg.topic == config.MQTT_TOPIC_LEVEL:
        _handle_level_reading(payload)
    elif msg.topic == config.MQTT_TOPIC_STATUS:
        _handle_node_status(payload)


def _handle_level_reading(payload: dict) -> None:
    """Parse and forward a sensor level reading to the alert engine."""
    try:
        level   = float(payload.get("level",   0.0))
        node_id = str(payload.get("node_id",   "mqtt_node"))
        seq     = int(payload.get("seq",        0))
    except (TypeError, ValueError) as exc:
        log.error("Invalid MQTT level payload: %s — %s", payload, exc)
        return

    log.info("[MQTT ← %s] seq=%d  level=%.2f m", node_id, seq, level)

    if _reading_callback is not None:
        try:
            _reading_callback(level, node_id, seq)
        except Exception as exc:
            log.error("Error in reading callback: %s", exc)
    else:
        log.warning("No reading callback registered — MQTT reading ignored.")


def _handle_node_status(payload: dict) -> None:
    """Log node online/offline status changes."""
    node_id = payload.get("node_id", "unknown")
    status  = payload.get("status",  "UNKNOWN")
    log.warning("[MQTT NODE STATUS] %s → %s", node_id, status)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def start_mqtt_subscriber() -> bool:
    """
    Connect to the Mosquitto broker and start the paho background loop.
    Returns True if the connection attempt was initiated, False if
    paho-mqtt is not installed or the broker is immediately unreachable.
    """
    global mqtt_client, mqtt_connected

    if not config.MQTT_ENABLED:
        log.info("MQTT subscriber disabled via config (MQTT_ENABLED=false).")
        return False

    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        log.warning(
            "paho-mqtt not installed — MQTT subscriber disabled. "
            "Run:  pip install paho-mqtt"
        )
        return False

    client = mqtt.Client(client_id="BayanAlert_Server_Sub", clean_session=True)
    client.on_connect    = _on_connect
    client.on_disconnect = _on_disconnect
    client.on_message    = _on_message

    # Reconnect automatically on network blips
    client.reconnect_delay_set(min_delay=2, max_delay=30)

    try:
        client.connect(config.MQTT_BROKER, config.MQTT_PORT, keepalive=30)
    except Exception as exc:
        log.warning(
            "MQTT broker unreachable at %s:%d (%s). "
            "HTTP fallback (/api/sensor_reading) is still active.",
            config.MQTT_BROKER, config.MQTT_PORT, exc,
        )
        return False

    client.loop_start()       # runs paho I/O in its own daemon thread
    mqtt_client = client
    return True


def is_connected() -> bool:
    return mqtt_connected
