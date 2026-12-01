#!/usr/bin/env python3
"""
BayanAlert - SQLite Persistence Layer
Replaces all in-memory lists with durable storage so registered tokens,
alert history, and SMS logs survive server restarts.
"""

import sqlite3
import threading
import logging
from datetime import datetime

import config

log = logging.getLogger("BayanAlert.DB")
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Connection helper
# ---------------------------------------------------------------------------

def _conn() -> sqlite3.Connection:
    """Return a SQLite connection with row-factory set."""
    c = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


# ---------------------------------------------------------------------------
# Schema initialisation  (called once at server start)
# ---------------------------------------------------------------------------

def init_db() -> None:
    with _lock, _conn() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS registered_devices (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id     TEXT    UNIQUE NOT NULL,
                fcm_token     TEXT,
                phone_number  TEXT,
                device_model  TEXT,
                registered_at TEXT    NOT NULL,
                updated_at    TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alert_history (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT    NOT NULL,
                level     REAL    NOT NULL,
                status    TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS active_alerts (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id         TEXT    UNIQUE NOT NULL,
                status           TEXT    NOT NULL,
                level            REAL    NOT NULL,
                message          TEXT    NOT NULL,
                triggered_at     TEXT    NOT NULL,
                acknowledged     INTEGER NOT NULL DEFAULT 0,
                ack_time         TEXT,
                ack_device_id    TEXT,
                sms_fallback_fired INTEGER NOT NULL DEFAULT 0,
                fcm_sent         INTEGER NOT NULL DEFAULT 0,
                fcm_success      INTEGER NOT NULL DEFAULT 0,
                fcm_failed       INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS sms_log (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id        TEXT    NOT NULL,
                level           TEXT    NOT NULL,
                water_height    TEXT    NOT NULL,
                sent_at         TEXT    NOT NULL,
                recipient       TEXT    NOT NULL,
                message_text    TEXT    NOT NULL,
                provider        TEXT    NOT NULL,
                success         INTEGER NOT NULL DEFAULT 0,
                latency_seconds REAL    NOT NULL DEFAULT 0
            );
        """)
        db.commit()
    log.info(f"Database ready: {config.DB_PATH}")


# ---------------------------------------------------------------------------
# Device / Token management
# ---------------------------------------------------------------------------

def upsert_device(
    device_id: str,
    fcm_token: str | None = None,
    phone_number: str | None = None,
    device_model: str | None = None,
) -> None:
    """Insert or update a resident device record."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _lock, _conn() as db:
        existing = db.execute(
            "SELECT id FROM registered_devices WHERE device_id = ?", (device_id,)
        ).fetchone()

        if existing:
            sets, params = ["updated_at = ?"], [now]
            if fcm_token    is not None: sets.append("fcm_token = ?");    params.append(fcm_token)
            if phone_number is not None: sets.append("phone_number = ?"); params.append(phone_number)
            if device_model is not None: sets.append("device_model = ?"); params.append(device_model)
            params.append(device_id)
            db.execute(f"UPDATE registered_devices SET {', '.join(sets)} WHERE device_id = ?", params)
        else:
            db.execute(
                """INSERT INTO registered_devices
                   (device_id, fcm_token, phone_number, device_model, registered_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (device_id, fcm_token, phone_number, device_model, now, now),
            )
        db.commit()


def get_all_tokens() -> list[str]:
    """Return every non-null, non-empty FCM token."""
    with _conn() as db:
        rows = db.execute(
            "SELECT fcm_token FROM registered_devices WHERE fcm_token IS NOT NULL AND fcm_token != ''"
        ).fetchall()
    return [r["fcm_token"] for r in rows]


def get_all_phone_numbers() -> list[str]:
    """Return every stored resident phone number for SMS fallback."""
    with _conn() as db:
        rows = db.execute(
            "SELECT phone_number FROM registered_devices WHERE phone_number IS NOT NULL AND phone_number != ''"
        ).fetchall()
    return [r["phone_number"] for r in rows]


def get_device_count() -> int:
    with _conn() as db:
        return db.execute("SELECT COUNT(*) FROM registered_devices").fetchone()[0]


def get_devices_summary() -> list[dict]:
    """Safe summary — no FCM tokens exposed."""
    with _conn() as db:
        rows = db.execute(
            "SELECT device_id, device_model, registered_at, updated_at FROM registered_devices ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Alert history
# ---------------------------------------------------------------------------

def add_history(timestamp: str, level: float, status: str) -> None:
    with _lock, _conn() as db:
        db.execute(
            "INSERT INTO alert_history (timestamp, level, status) VALUES (?, ?, ?)",
            (timestamp, level, status),
        )
        # Keep only the most recent 100 rows
        db.execute(
            "DELETE FROM alert_history WHERE id NOT IN "
            "(SELECT id FROM alert_history ORDER BY id DESC LIMIT 100)"
        )
        db.commit()


def get_history(limit: int = 30) -> list[dict]:
    with _conn() as db:
        rows = db.execute(
            "SELECT timestamp, level, status FROM alert_history ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


# ---------------------------------------------------------------------------
# Active alert persistence
# ---------------------------------------------------------------------------

def save_alert(alert: dict) -> None:
    """Upsert the full alert record."""
    with _lock, _conn() as db:
        db.execute(
            """INSERT INTO active_alerts
               (alert_id, status, level, message, triggered_at,
                acknowledged, ack_time, ack_device_id,
                sms_fallback_fired, fcm_sent, fcm_success, fcm_failed)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(alert_id) DO UPDATE SET
                   acknowledged      = excluded.acknowledged,
                   ack_time          = excluded.ack_time,
                   ack_device_id     = excluded.ack_device_id,
                   sms_fallback_fired= excluded.sms_fallback_fired,
                   fcm_sent          = excluded.fcm_sent,
                   fcm_success       = excluded.fcm_success,
                   fcm_failed        = excluded.fcm_failed
            """,
            (
                alert["alert_id"],
                alert["status"],
                alert["level"],
                alert["message"],
                alert["triggered_at"],
                1 if alert.get("acknowledged") else 0,
                alert.get("ack_time"),
                alert.get("ack_device_id"),
                1 if alert.get("sms_fallback_fired") else 0,
                alert.get("fcm_sent", 0),
                alert.get("fcm_success", 0),
                alert.get("fcm_failed", 0),
            ),
        )
        db.commit()


def get_last_alert() -> dict | None:
    with _conn() as db:
        row = db.execute(
            "SELECT * FROM active_alerts ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


# ---------------------------------------------------------------------------
# SMS log
# ---------------------------------------------------------------------------

def log_sms(
    alert_id: str,
    level: str,
    water_height: str,
    recipient: str,
    message_text: str,
    provider: str,
    success: bool,
    latency_seconds: float,
) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _lock, _conn() as db:
        db.execute(
            """INSERT INTO sms_log
               (alert_id, level, water_height, sent_at, recipient,
                message_text, provider, success, latency_seconds)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                alert_id, level, water_height, now, recipient,
                message_text, provider, 1 if success else 0, latency_seconds,
            ),
        )
        db.commit()


def get_sms_log(limit: int = 50) -> list[dict]:
    with _conn() as db:
        rows = db.execute(
            "SELECT * FROM sms_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get_sms_count() -> int:
    with _conn() as db:
        return db.execute("SELECT COUNT(*) FROM sms_log WHERE success = 1").fetchone()[0]
