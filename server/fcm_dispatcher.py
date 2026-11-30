"""High-priority, data-only FCM messages for the resident Android app."""

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import timedelta
from threading import Lock

import config
import db_store

log = logging.getLogger("BayanAlert.FCM")
_app = None
_init_lock = Lock()
_workers = ThreadPoolExecutor(max_workers=16, thread_name_prefix="fcm-http")


def provider():
    if config.MODE == "broker" or (
        config.MODE == "mock" and config.enabled("BAYAN_FCM_MOCK", not config.FIREBASE_ENABLED)
    ):
        return "mock"
    return "fcm"


def initialize():
    global _app
    with _init_lock:
        if _app is None:
            import firebase_admin
            from firebase_admin import credentials

            certificate = credentials.Certificate(config.FIREBASE_SA_PATH)
            _app = firebase_admin.initialize_app(
                certificate, options={"httpTimeout": config.FCM_TIMEOUT_SECS}, name="bayanalert"
            )
        return _app


def _send(app, alert_id, data, token):
    from firebase_admin import messaging

    try:
        message = messaging.Message(
            data=data, token=token,
            android=messaging.AndroidConfig(priority="high", ttl=timedelta(seconds=60)),
        )
        db_store.record("fcm_send_attempt", alert_id=alert_id, provider="fcm")
        messaging.send(message, app=app)
        accepted_ns = time.time_ns()
        db_store.record("fcm_accepted", at_ns=accepted_ns, alert_id=alert_id, provider="fcm")
        return True
    except Exception as error:
        log.warning("FCM request failed for %s (%s)", alert_id, type(error).__name__)
        db_store.record("fcm_failed", alert_id=alert_id, provider="fcm", error=type(error).__name__)
        return False


def dispatch_alert(alert, tokens):
    alert_id = alert["alert_id"]
    if not tokens:
        db_store.record("fcm_skipped", alert_id=alert_id, provider=provider(), reason="no_tokens")
        return 0, 0
    if provider() == "mock":
        db_store.record("fcm_send_attempt", alert_id=alert_id, provider="mock", recipients=len(tokens))
        db_store.record("fcm_accepted", alert_id=alert_id, provider="mock", recipients=len(tokens))
        return len(tokens), 0
    try:
        app = initialize()
    except Exception as error:
        log.error("FCM initialization failed for %s (%s)", alert_id, type(error).__name__)
        db_store.record("fcm_failed", alert_id=alert_id, provider="fcm", error=type(error).__name__)
        return 0, len(tokens)

    data = {
        "alert_id": alert_id,
        "alert_level": alert["status"],
        "level": str(alert["level"]),
        "message": alert["message"],
        "title": f"BayanAlert: {alert['status']}",
        "timestamp": str(time.time_ns() // 1_000_000),
        "ack_deadline_ms": str(alert["deadline_ns"] // 1_000_000),
    }
    futures = [_workers.submit(_send, app, alert_id, data, token) for token in tokens]
    success = sum(future.result() for future in as_completed(futures))
    return success, len(tokens) - success
