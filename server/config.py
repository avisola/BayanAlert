#!/usr/bin/env python3
"""
BayanAlert - Centralized Configuration
All environment-variable-driven settings for the alert backend.
Set these via environment variables or a .env loader before starting.
"""

import os

# ---------------------------------------------------------------------------
# HTTP Server
# ---------------------------------------------------------------------------
PORT = int(os.environ.get("PORT", "5000"))

# ---------------------------------------------------------------------------
# API Security
#   Sensor nodes and admin clients must pass the correct key in the
#   X-API-Key header (or ?api_key= query param for GET simulate endpoints).
# ---------------------------------------------------------------------------
SENSOR_API_KEY  = os.environ.get("BAYAN_SENSOR_API_KEY",  "bayan-sensor-key-2026")
ADMIN_API_KEY   = os.environ.get("BAYAN_ADMIN_API_KEY",   "bayan-admin-key-2026")
# Leave blank to disable auth (not recommended in production)
AUTH_ENABLED    = os.environ.get("BAYAN_AUTH_ENABLED", "true").lower() not in ("false", "0", "no")

# ---------------------------------------------------------------------------
# Firebase / FCM
#   Place your Firebase service account JSON at the path below, or point
#   FIREBASE_SA_PATH at any absolute path.
# ---------------------------------------------------------------------------
FIREBASE_SA_PATH   = os.environ.get("FIREBASE_SA_PATH", os.path.join(os.path.dirname(__file__), "serviceAccountKey.json"))
FIREBASE_ENABLED   = os.path.isfile(FIREBASE_SA_PATH)

# ---------------------------------------------------------------------------
# MQTT Broker  (Mosquitto)
# ---------------------------------------------------------------------------
MQTT_BROKER        = os.environ.get("MQTT_BROKER",       "localhost")
MQTT_PORT          = int(os.environ.get("MQTT_PORT",     "1883"))
MQTT_TOPIC_LEVEL   = os.environ.get("MQTT_TOPIC_LEVEL",  "bayanalert/node1/level")
MQTT_TOPIC_STATUS  = os.environ.get("MQTT_TOPIC_STATUS", "bayanalert/node1/status")
MQTT_ENABLED       = os.environ.get("MQTT_ENABLED",      "true").lower() not in ("false", "0", "no")

# ---------------------------------------------------------------------------
# SQLite persistence
# ---------------------------------------------------------------------------
DB_PATH = os.environ.get("BAYAN_DB_PATH", os.path.join(os.path.dirname(__file__), "bayanalert.db"))

# ---------------------------------------------------------------------------
# SMS Gateway
#   provider: "mock" | "semaphore" | "android_gateway"
# ---------------------------------------------------------------------------
SMS_PROVIDER      = os.environ.get("SMS_PROVIDER",      "mock")
SMS_API_KEY       = os.environ.get("SEMAPHORE_API_KEY", "")
SMS_SENDER_NAME   = os.environ.get("SMS_SENDER_NAME",   "BayanAlert")
# Android SMS relay gateway URL (used when provider == "android_gateway")
ANDROID_GW_URL    = os.environ.get("ANDROID_GW_URL",   "http://192.168.1.100:8080/send_sms")

# ---------------------------------------------------------------------------
# Alert thresholds  (metres)
# ---------------------------------------------------------------------------
THRESHOLD_LEVEL_1 = float(os.environ.get("THRESHOLD_L1", "0.5"))
THRESHOLD_LEVEL_2 = float(os.environ.get("THRESHOLD_L2", "1.0"))
THRESHOLD_LEVEL_3 = float(os.environ.get("THRESHOLD_L3", "1.5"))

# ACK window before SMS fallback fires (seconds)
ACK_TIMEOUT_SECS  = int(os.environ.get("ACK_TIMEOUT", "15"))
