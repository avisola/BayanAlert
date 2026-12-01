"""Central configuration for the live service, broker lab and offline demo."""

import math
import os
from pathlib import Path
from urllib.parse import urlsplit

SERVER_DIR = Path(__file__).resolve().parent


def enabled(name, default=True):
    return os.environ.get(name, str(default)).lower() not in ("false", "0", "no")


MODE = os.environ.get("BAYAN_MODE", "mock")
HOST = os.environ.get("BAYAN_HTTP_HOST", "127.0.0.1" if MODE == "live" else "0.0.0.0")
PORT = int(os.environ.get("PORT", "5000"))
DEV_SENSOR_KEY = "bayan-sensor-key-2026"
DEV_ADMIN_KEY = "bayan-admin-key-2026"
SENSOR_API_KEY = os.environ.get("BAYAN_SENSOR_API_KEY", DEV_SENSOR_KEY)
ACK_API_KEY = os.environ.get("BAYAN_ACK_API_KEY", SENSOR_API_KEY)
ADMIN_API_KEY = os.environ.get("BAYAN_ADMIN_API_KEY", DEV_ADMIN_KEY)
AUTH_ENABLED = enabled("BAYAN_AUTH_ENABLED")

FIREBASE_SA_PATH = (
    os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    or os.environ.get("FIREBASE_SA_PATH")
    or str(SERVER_DIR / "serviceAccountKey.json")
)
FIREBASE_ENABLED = Path(FIREBASE_SA_PATH).is_file() and MODE != "broker"
FCM_TIMEOUT_SECS = float(os.environ.get("FCM_HTTP_TIMEOUT", "10"))

MQTT_BROKER = os.environ.get("MQTT_BROKER", "localhost")
MQTT_PORT = int(os.environ.get("MQTT_PORT", "1883" if MODE == "mock" else "8883"))
MQTT_TLS = enabled("MQTT_TLS", MQTT_PORT != 1883)
MQTT_CA_FILE = os.environ.get("MQTT_CA_FILE")
MQTT_USERNAME = os.environ.get("MQTT_USERNAME", "bayan-server")
MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD", "")
MQTT_SENSOR_USERNAME = os.environ.get("MQTT_SENSOR_USERNAME", "bayan-sensor")
MQTT_SENSOR_PASSWORD = os.environ.get("MQTT_SENSOR_PASSWORD", "")
MQTT_CLIENT_ID = os.environ.get("MQTT_CLIENT_ID", "BayanAlert_Server_Sub")
MQTT_TOPIC_LEVEL = os.environ.get("MQTT_TOPIC_LEVEL", "bayanalert/node1/level")
MQTT_TOPIC_STATUS = os.environ.get("MQTT_TOPIC_STATUS", "bayanalert/node1/status")
MQTT_ENABLED = enabled("MQTT_ENABLED")

DB_PATH = Path(os.environ.get("BAYAN_DB_PATH", SERVER_DIR / "bayanalert.db"))
LOG_DIR = Path(os.environ.get("BAYAN_LOG_DIR", SERVER_DIR / "logs"))
BROKER_LOG_PATH = Path(os.environ.get("BAYAN_BROKER_LOG", LOG_DIR / "mosquitto.log"))

SMS_PROVIDER = os.environ.get("SMS_PROVIDER", "android_gateway" if MODE == "live" else "mock")
SMS_API_KEY = os.environ.get("SEMAPHORE_API_KEY", "")
SMS_SENDER_NAME = os.environ.get("SMS_SENDER_NAME", "BayanAlert")
ANDROID_GW_URL = os.environ.get("ANDROID_GW_URL", "")
ANDROID_GW_API_KEY = os.environ.get("ANDROID_GW_API_KEY", "")
SMS_TIMEOUT_SECS = float(os.environ.get("SMS_HTTP_TIMEOUT", "10"))

THRESHOLD_LEVEL_1 = float(os.environ.get("THRESHOLD_L1", "0.5"))
THRESHOLD_LEVEL_2 = float(os.environ.get("THRESHOLD_L2", "1.0"))
THRESHOLD_LEVEL_3 = float(os.environ.get("THRESHOLD_L3", "1.5"))
ACK_TIMEOUT_SECS = int(os.environ.get("ACK_TIMEOUT", "15"))
ALERT_COOLDOWN_SECS = int(os.environ.get("ALERT_COOLDOWN", "30"))

OPEN_METEO_ENABLED = enabled("OPEN_METEO_ENABLED", False)
OPEN_METEO_LAT = float(os.environ.get("OPEN_METEO_LAT", "13.7565"))
OPEN_METEO_LON = float(os.environ.get("OPEN_METEO_LON", "121.0583"))
OPEN_METEO_INTERVAL_SECS = float(os.environ.get("OPEN_METEO_INTERVAL_SECS", "120"))
OPEN_METEO_NODE_ID = os.environ.get("OPEN_METEO_NODE_ID", "open_meteo_batangas")


def validate():
    thresholds = (THRESHOLD_LEVEL_1, THRESHOLD_LEVEL_2, THRESHOLD_LEVEL_3)
    if not 0 < thresholds[0] < thresholds[1] < thresholds[2] < math.inf:
        raise ValueError("Flood thresholds must be positive, finite and strictly increasing")
    if ACK_TIMEOUT_SECS <= 0 or ALERT_COOLDOWN_SECS < 0:
        raise ValueError("ACK_TIMEOUT must be positive and ALERT_COOLDOWN must be nonnegative")
    if any(not 0 < timeout < math.inf for timeout in (FCM_TIMEOUT_SECS, SMS_TIMEOUT_SECS)):
        raise ValueError("Provider HTTP timeouts must be positive and finite")
    if not (math.isfinite(OPEN_METEO_LAT) and math.isfinite(OPEN_METEO_LON) and 0 < OPEN_METEO_INTERVAL_SECS < math.inf):
        raise ValueError("Open-Meteo coordinates and interval must be positive/finite")
    if MODE not in ("mock", "broker", "live"):
        raise ValueError("BAYAN_MODE must be mock, broker or live")
    if SMS_PROVIDER not in ("mock", "android_gateway", "semaphore"):
        raise ValueError("Unknown SMS_PROVIDER")
    if SMS_PROVIDER == "android_gateway":
        url = urlsplit(ANDROID_GW_URL)
        if (not ANDROID_GW_API_KEY or url.scheme not in ("http", "https") or not url.hostname
                or url.username is not None or url.password is not None):
            raise ValueError("Set ANDROID_GW_URL and ANDROID_GW_API_KEY for the Android SMS gateway")
    if SMS_PROVIDER == "semaphore" and not SMS_API_KEY:
        raise ValueError("Set SEMAPHORE_API_KEY for the Semaphore provider")
    if AUTH_ENABLED and not all((SENSOR_API_KEY, ACK_API_KEY, ADMIN_API_KEY)):
        raise ValueError("HTTP API keys cannot be empty when authentication is enabled")
    if MODE in ("broker", "live") and (not MQTT_ENABLED or not MQTT_USERNAME or not MQTT_PASSWORD):
        raise ValueError("Broker and live modes require MQTT and server credentials")
    if MODE == "broker" and (not AUTH_ENABLED or SMS_PROVIDER != "mock"):
        raise ValueError("Broker mode requires HTTP authentication and the mock SMS provider")
    if MODE == "live":
        if not MQTT_TLS or not FIREBASE_ENABLED or SMS_PROVIDER != "android_gateway":
            raise ValueError("Live mode requires MQTT TLS, Firebase credentials and the Android SMS gateway")
        keys = (SENSOR_API_KEY, ACK_API_KEY, ADMIN_API_KEY)
        if (
            not AUTH_ENABLED or len(set(keys)) != 3
            or any(len(key) < 16 or key in (DEV_SENSOR_KEY, DEV_ADMIN_KEY) for key in keys)
        ):
            raise ValueError("Live mode requires three distinct non-default HTTP API keys of at least 16 characters")
