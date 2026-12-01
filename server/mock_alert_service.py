"""Launch the full API with simulated push and SMS delivery."""

import os

os.environ.update(BAYAN_MODE="mock", MQTT_ENABLED="false", SMS_PROVIDER="mock", BAYAN_FCM_MOCK="true")

from alert_server import run_server

if __name__ == "__main__":
    run_server()
