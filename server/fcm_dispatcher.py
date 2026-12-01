#!/usr/bin/env python3
"""
BayanAlert - Firebase Cloud Messaging (FCM) Dispatcher
Sends high-priority data push messages to every registered Android resident
device when a flood alert threshold is crossed.

Requires:
  pip install firebase-admin
  serviceAccountKey.json  (download from Firebase Console → Project Settings → Service Accounts)
"""

import datetime
import logging
import time

import config

log = logging.getLogger("BayanAlert.FCM")

# Lazily initialised once
_firebase_ready = False


def _ensure_firebase() -> bool:
    """Initialise Firebase Admin SDK exactly once. Returns True if ready."""
    global _firebase_ready
    if _firebase_ready:
        return True

    if not config.FIREBASE_ENABLED:
        log.warning(
            "serviceAccountKey.json not found at '%s'. "
            "FCM push notifications are DISABLED. "
            "Download it from Firebase Console → Project Settings → Service Accounts.",
            config.FIREBASE_SA_PATH,
        )
        return False

    try:
        import firebase_admin
        from firebase_admin import credentials

        # Only initialise if no app exists yet (guard against double-init)
        if not firebase_admin._apps:
            cred = credentials.Certificate(config.FIREBASE_SA_PATH)
            firebase_admin.initialize_app(cred)

        _firebase_ready = True
        log.info("Firebase Admin SDK initialised (project: %s)", _get_project_id())
        return True

    except ImportError:
        log.error(
            "firebase-admin package not installed. Run:  pip install firebase-admin"
        )
        return False
    except Exception as exc:
        log.error("Firebase Admin SDK init failed: %s", exc)
        return False


def _get_project_id() -> str:
    try:
        import firebase_admin
        return firebase_admin.get_app().project_id or "unknown"
    except Exception:
        return "unknown"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def dispatch_alert(alert_info: dict, fcm_tokens: list[str]) -> tuple[int, int]:
    """
    Send a high-priority FCM data message to all registered devices.

    Parameters
    ----------
    alert_info : dict   The active alert dict (alert_id, status, level, message, …)
    fcm_tokens : list   List of FCM registration tokens from db_store.get_all_tokens()

    Returns
    -------
    (success_count, failure_count)
    """
    if not fcm_tokens:
        log.info("No registered FCM tokens — push skipped.")
        return 0, 0

    if not _ensure_firebase():
        log.warning(
            "FCM unavailable — push skipped for alert %s. "
            "Residents will only receive SMS fallback.",
            alert_info.get("alert_id"),
        )
        return 0, len(fcm_tokens)

    try:
        from firebase_admin import messaging

        data_payload = {
            "alert_id":    alert_info["alert_id"],
            "alert_level": alert_info["status"],
            "level":       str(alert_info["level"]),
            "message":     alert_info["message"],
            "title":       f"BayanAlert: {alert_info['status']}",
            # Millisecond epoch so the Android app can compute delivery latency
            "timestamp":   str(int(time.time() * 1000)),
        }

        android_cfg = messaging.AndroidConfig(
            priority="high",
            ttl=datetime.timedelta(seconds=60),   # discard if undelivered after 60 s
        )

        # Build one Message per token
        messages = [
            messaging.Message(data=data_payload, token=tok, android=android_cfg)
            for tok in fcm_tokens
        ]

        success_count = 0
        failure_count = 0

        # Firebase allows max 500 messages per send_each() call
        for batch_start in range(0, len(messages), 500):
            batch = messages[batch_start: batch_start + 500]
            response = messaging.send_each(batch)
            success_count += response.success_count
            failure_count += response.failure_count

            # Log individual failures for debugging
            for idx, resp in enumerate(response.responses):
                if not resp.success:
                    token_preview = fcm_tokens[batch_start + idx][:16] + "…"
                    log.warning(
                        "FCM send failed — token %s: %s",
                        token_preview,
                        resp.exception,
                    )

        log.info(
            "FCM batch for alert %s: %d sent, %d failed (of %d devices).",
            alert_info["alert_id"],
            success_count,
            failure_count,
            len(fcm_tokens),
        )
        return success_count, failure_count

    except Exception as exc:
        log.error("Unexpected FCM dispatch error for alert %s: %s", alert_info.get("alert_id"), exc)
        return 0, len(fcm_tokens)
