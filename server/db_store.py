"""SQLite tables and the append-only requirements event log."""

import csv
import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone

import config

log = logging.getLogger("BayanAlert.DB")
_lock = threading.RLock()
_exported_id = 0
_rebuild_required = False


def utc_iso(at_ns):
    seconds, nanos = divmod(at_ns, 1_000_000_000)
    date = datetime.fromtimestamp(seconds, timezone.utc)
    return f"{date:%Y-%m-%dT%H:%M:%S}.{nanos:09d}Z"


def display_time(at_ns):
    return datetime.fromtimestamp(at_ns / 1_000_000_000).strftime("%Y-%m-%d %H:%M:%S.%f")


@contextmanager
def read(path=None):
    with closing(sqlite3.connect(path or config.DB_PATH, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        yield db


@contextmanager
def write():
    global _rebuild_required
    with _lock, read() as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            yield db
        try:
            _append_events(db)
        except OSError:
            _rebuild_required = True
            log.exception("JSONL export failed. Events remain in SQLite and will be exported on retry.")


def init_db():
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    with _lock, read() as db:
        db.execute("PRAGMA journal_mode=WAL")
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

        CREATE TABLE IF NOT EXISTS evaluation_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            timestamp_ns INTEGER NOT NULL,
            alert_id TEXT,
            node_id TEXT,
            details TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS evaluation_events_alert
            ON evaluation_events (alert_id, kind);
        CREATE INDEX IF NOT EXISTS evaluation_events_node
            ON evaluation_events (node_id, kind, id);

        CREATE TABLE IF NOT EXISTS alert_runtime (
            alert_id TEXT PRIMARY KEY REFERENCES active_alerts(alert_id),
            triggered_ns INTEGER NOT NULL,
            deadline_ns INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sms_outbox (
            alert_id TEXT NOT NULL REFERENCES active_alerts(alert_id),
            recipient TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending',
            PRIMARY KEY (alert_id, recipient)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS sensor_nodes (
            node_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            observed_ns INTEGER NOT NULL,
            sensor_timestamp_ns INTEGER,
            stream_id TEXT,
            last_seq INTEGER,
            last_sent_ns INTEGER
        );
        CREATE TABLE IF NOT EXISTS sensor_sequences (
            node_id TEXT NOT NULL,
            stream_id TEXT NOT NULL,
            seq INTEGER NOT NULL,
            PRIMARY KEY (node_id, stream_id, seq)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS monitor_state (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            current_level REAL NOT NULL,
            last_node_id TEXT NOT NULL,
            last_seq INTEGER NOT NULL,
            last_sensor_update TEXT NOT NULL,
            current_status TEXT NOT NULL,
            alert_id TEXT
        );
        CREATE TABLE IF NOT EXISTS help_requests (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            requested_at TEXT    NOT NULL,
            device_id    TEXT    NOT NULL,
            full_name    TEXT    NOT NULL,
            barangay     TEXT    NOT NULL,
            phone_number TEXT
        );
        CREATE TABLE IF NOT EXISTS broker_log_cursor (
            path TEXT PRIMARY KEY,
            file_identity TEXT NOT NULL,
            byte_offset INTEGER NOT NULL
        );
        """)
        _rebuild_jsonl(db)
    log.info("Database ready: %s", config.DB_PATH)


def event(db, kind, *, at_ns=None, alert_id=None, node_id=None, **details):
    db.execute(
        "INSERT INTO evaluation_events (kind, timestamp_ns, alert_id, node_id, details)"
        " VALUES (?, ?, ?, ?, ?)",
        (kind, time.time_ns() if at_ns is None else at_ns, alert_id, node_id,
         json.dumps(details, allow_nan=False, separators=(",", ":"))),
    )


def record(kind, **fields):
    with write() as db:
        event(db, kind, **fields)


def event_rows(db, after_id=0):
    for row in db.execute("SELECT * FROM evaluation_events WHERE id > ? ORDER BY id", (after_id,)):
        data = dict(row)
        data["timestamp_utc"] = utc_iso(data["timestamp_ns"])
        data["details"] = json.loads(data["details"])
        yield data


def _rebuild_jsonl(db):
    global _exported_id, _rebuild_required
    path = config.LOG_DIR / "events.jsonl"
    temporary = path.with_suffix(".jsonl.tmp")
    last_id = 0
    with temporary.open("w", encoding="utf-8", newline="\n") as output:
        for row in event_rows(db):
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
            last_id = row["id"]
    os.replace(temporary, path)
    _exported_id = last_id
    _rebuild_required = False


def _append_events(db):
    global _exported_id
    path = config.LOG_DIR / "events.jsonl"
    if _rebuild_required or not path.is_file():
        _rebuild_jsonl(db)
        return
    rows = list(event_rows(db, _exported_id))
    if rows:
        with path.open("a", encoding="utf-8", newline="\n") as output:
            output.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        _exported_id = rows[-1]["id"]


def export_csv(rows, destination):
    fields = ("id", "kind", "timestamp_ns", "timestamp_utc", "alert_id", "node_id", "details")
    with destination.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "details": json.dumps(row["details"], ensure_ascii=False)})


def upsert_device(device_id, fcm_token=None, phone_number=None, device_model=None):
    now = display_time(time.time_ns())
    with write() as db:
        db.execute("""
            INSERT INTO registered_devices
                (device_id, fcm_token, phone_number, device_model, registered_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(device_id) DO UPDATE SET
                fcm_token = COALESCE(excluded.fcm_token, fcm_token),
                phone_number = COALESCE(excluded.phone_number, phone_number),
                device_model = COALESCE(excluded.device_model, device_model),
                updated_at = excluded.updated_at
            """, (device_id, fcm_token, phone_number, device_model, now, now))
        event(db, "device_registered", has_phone=bool(phone_number))


def get_all_tokens():
    with read() as db:
        return [row[0] for row in db.execute(
            "SELECT DISTINCT fcm_token FROM registered_devices WHERE fcm_token != ''"
        )]


def get_all_phone_numbers():
    with read() as db:
        return [row[0] for row in db.execute(
            "SELECT DISTINCT phone_number FROM registered_devices WHERE phone_number != ''"
        )]


def add_history(db, timestamp, level, status):
    db.execute("INSERT INTO alert_history (timestamp, level, status) VALUES (?, ?, ?)",
               (timestamp, level, status))
    db.execute("DELETE FROM alert_history WHERE id <= ("
               "SELECT id FROM alert_history ORDER BY id DESC LIMIT 1 OFFSET 100)")


def get_history(limit=30):
    with read() as db:
        rows = db.execute(
            "SELECT timestamp, level, status FROM alert_history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def get_device_count():
    with read() as db:
        return db.execute("SELECT COUNT(*) FROM registered_devices").fetchone()[0]


def get_sms_count():
    with read() as db:
        return db.execute("SELECT COUNT(*) FROM sms_log WHERE success = 1").fetchone()[0]


def get_sms_log(limit=50):
    with read() as db:
        rows = db.execute("SELECT * FROM sms_log ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]


def log_sms(alert_id, level, water_height, recipient, message_text, result):
    now = time.time_ns()
    with write() as db:
        db.execute("""
            INSERT INTO sms_log
                (alert_id, level, water_height, sent_at, recipient, message_text,
                 provider, success, latency_seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (alert_id, level, water_height, display_time(now), recipient, message_text,
                  result["provider"], int(result["success"]), result["latency_seconds"]))
        event(db, "sms_result", at_ns=now, alert_id=alert_id, **result)
        db.execute("UPDATE sms_outbox SET state=? WHERE alert_id=? AND recipient=?",
                   ("accepted" if result["success"] else "failed", alert_id, recipient))


def add_help_request(device_id, full_name, barangay, phone_number=None):
    now = time.time_ns()
    requested_at = display_time(now)
    with write() as db:
        db.execute(
            "INSERT INTO help_requests (requested_at, device_id, full_name, barangay, phone_number) "
            "VALUES (?, ?, ?, ?, ?)",
            (requested_at, device_id, full_name, barangay, phone_number or ""),
        )
        event(db, "help_requested", at_ns=now, device_id=device_id, barangay=barangay)
    return requested_at


def get_help_requests(limit=20):
    with read() as db:
        rows = db.execute("SELECT * FROM help_requests ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(row) for row in rows]
