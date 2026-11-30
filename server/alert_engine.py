"""Alert evaluation and durable per-alert acknowledgement deadlines."""

import json
import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from decimal import Decimal, InvalidOperation
from threading import Lock, Timer
from uuid import uuid4

import config
import db_store as store
import fcm_dispatcher
from sms_gateway import SmsGateway

log = logging.getLogger("BayanAlert.Engine")
SECOND = 1_000_000_000
DEFAULT_NODE = "node1_pallocan_west"
DEFAULT_STATE = {
    "current_level": 0.25,
    "last_node_id": DEFAULT_NODE,
    "last_seq": 0,
    "last_sensor_update": None,
    "current_status": "NORMAL",
}


def timestamp_ns(value):
    """Accept existing Unix seconds plus fractional seconds, ms or ISO-8601."""
    if value is None:
        return None
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            return None
        if number >= 10**17:
            scaled = number
        elif number >= 10**11:
            scaled = number * 1_000_000
        else:
            scaled = number * SECOND
        return int(scaled) if 0 < scaled <= 2**63 - 1 else None
    except InvalidOperation:
        try:
            date = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return timestamp_ns(date.timestamp()) if date.tzinfo is not None else None
        except (OverflowError, ValueError):
            return None


def node_name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError("node_id must contain 1 to 128 characters")
    return value.strip()


def classify(level):
    if level >= config.THRESHOLD_LEVEL_3:
        return "LEVEL 3", (
            f"CRITICAL FLOOD WARNING ({config.THRESHOLD_LEVEL_3}m+): "
            "Immediate evacuation required in low-lying areas!"
        )
    if level >= config.THRESHOLD_LEVEL_2:
        return "LEVEL 2", (
            f"WARNING ({config.THRESHOLD_LEVEL_2}m+): "
            "Floodwaters rising rapidly. Prepare belongings and evacuation documents."
        )
    if level >= config.THRESHOLD_LEVEL_1:
        return "LEVEL 1", (
            f"ADVISORY ({config.THRESHOLD_LEVEL_1}m+): "
            "Rising river level detected. Stay alert for official updates."
        )
    return "NORMAL", "Water level within safe limits."


def _update_node(db, node_id, status, received_ns, sent_ns):
    db.execute("""
        INSERT INTO sensor_nodes (node_id, status, observed_ns, sensor_timestamp_ns)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(node_id) DO UPDATE SET status=excluded.status,
            observed_ns=excluded.observed_ns, sensor_timestamp_ns=excluded.sensor_timestamp_ns
        WHERE excluded.observed_ns >= sensor_nodes.observed_ns
        """, (node_id, status, received_ns, sent_ns))


class AlertEngine:
    def __init__(self):
        self.sms = SmsGateway(config.SMS_PROVIDER, config.SMS_API_KEY, config.SMS_SENDER_NAME,
                              config.ANDROID_GW_URL, config.ANDROID_GW_API_KEY, config.SMS_TIMEOUT_SECS)
        self.fcm_workers = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fcm")
        self.sms_workers = ThreadPoolExecutor(max_workers=8, thread_name_prefix="sms")
        self.timers = {}
        self.timer_lock = Lock()
        self.stopped = False

    def restore(self):
        with store.write() as db:
            pending = db.execute("""
                SELECT alert_runtime.* FROM alert_runtime JOIN active_alerts USING (alert_id)
                WHERE acknowledged = 0 AND sms_fallback_fired = 0
                """).fetchall()
            unsent_pushes = db.execute("""
                SELECT alert_id FROM alert_runtime r WHERE deadline_ns > ?
                AND NOT EXISTS (
                    SELECT 1 FROM evaluation_events e WHERE e.alert_id=r.alert_id AND kind='fcm_started'
                )
                """, (time.time_ns(),)).fetchall()
            queued_sms = db.execute("""
                SELECT q.recipient, a.alert_id, a.status, a.level FROM sms_outbox q
                JOIN active_alerts a USING (alert_id) WHERE q.state='pending'
                """).fetchall()
            uncertain = db.execute("""
                UPDATE sms_outbox SET state='unknown' WHERE state='sending' RETURNING alert_id
                """).fetchall()
            for row in uncertain:
                store.event(db, "sms_result", alert_id=row["alert_id"], provider=config.SMS_PROVIDER,
                            success=False, error="interrupted_with_unknown_delivery")
        for row in unsent_pushes:
            self._queue_fcm(row["alert_id"])
        for row in pending:
            self.schedule(row["alert_id"], row["deadline_ns"])
        for row in queued_sms:
            self._queue_sms(row["alert_id"], row["status"], row["level"], (row["recipient"],))

    def close(self):
        with self.timer_lock:
            self.stopped = True
            for timer in self.timers.values():
                timer.cancel()
            self.timers.clear()
        self.fcm_workers.shutdown(wait=False, cancel_futures=True)
        self.sms_workers.shutdown(wait=False, cancel_futures=True)

    def reading(self, payload, source, received_ns, *, retained=False, duplicate=False):
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
        raw_level = payload.get("level")
        if isinstance(raw_level, bool):
            raise ValueError("Invalid level")
        level = float(raw_level)
        if not math.isfinite(level) or level < 0:
            raise ValueError("Level must be finite and nonnegative")
        node_id = node_name(payload.get("node_id", f"{source}_node"))
        raw_seq = payload.get("seq", 0)
        seq = int(raw_seq)
        if isinstance(raw_seq, bool) or (isinstance(raw_seq, float) and raw_seq != seq) or not 0 <= seq < 2**63:
            raise ValueError("Sequence must be a nonnegative integer")
        session_id = payload.get("session_id")
        if session_id is not None and (not isinstance(session_id, str) or not 0 < len(session_id) <= 128):
            raise ValueError("Invalid session_id")
        sent_ns = timestamp_ns(payload.get("timestamp"))
        status, message = classify(level)
        with store.write() as db:
            current = db.execute("SELECT * FROM monitor_state WHERE singleton=1").fetchone()
            stream_id, disposition, gap = None, "accepted", 0
            if retained:
                disposition = "retained"
            elif source != "simulate":
                _update_node(db, node_id, "ONLINE", received_ns, sent_ns)
                if "seq" in payload:
                    stream_id, disposition, gap = self._sequence(
                        db, node_id, seq, sent_ns, session_id, duplicate
                    )
            store.event(db, "sensor_received", at_ns=received_ns, node_id=node_id, source=source,
                        seq=seq, sensor_sent_ns=sent_ns, level=level, stream_id=stream_id,
                        sequence_gap=gap, disposition=disposition, qos_duplicate=duplicate)
            if disposition != "accepted":
                return None

            store.add_history(db, store.display_time(received_ns).split(" ")[1], level, status)
            previous_status = current["current_status"] if current else "NORMAL"
            alert_id = current["alert_id"] if current and status == previous_status else None
            trigger_ns = time.time_ns()
            runtime = None
            if status != "NORMAL" and status != previous_status:
                previous = db.execute("""
                    SELECT e.timestamp_ns FROM evaluation_events e
                    JOIN active_alerts a ON a.alert_id=e.alert_id
                    WHERE e.kind='alert_triggered' AND e.node_id=? AND a.status=?
                    ORDER BY e.id DESC LIMIT 1
                    """, (node_id, status)).fetchone()
                if previous is None or trigger_ns - previous[0] >= config.ALERT_COOLDOWN_SECS * SECOND:
                    alert_id = "alert_" + uuid4().hex
                    deadline_ns = trigger_ns + config.ACK_TIMEOUT_SECS * SECOND
                    self._create_alert(db, alert_id, node_id, status, level, message, trigger_ns, deadline_ns, source)
                    runtime = (alert_id, deadline_ns)
                else:
                    store.event(db, "alert_suppressed", node_id=node_id, reason="cooldown", status=status)

            db.execute("""
                INSERT INTO monitor_state VALUES (1, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(singleton) DO UPDATE SET current_level=excluded.current_level,
                    last_node_id=excluded.last_node_id, last_seq=excluded.last_seq,
                    last_sensor_update=excluded.last_sensor_update,
                    current_status=excluded.current_status, alert_id=excluded.alert_id
                """, (round(level, 2), node_id, seq, store.display_time(received_ns), status, alert_id))
        if runtime:
            self.schedule(*runtime)
            self._queue_fcm(runtime[0])
        return runtime[0] if runtime else None

    def _sequence(self, db, node_id, seq, sent_ns, session_id, duplicate):
        node = db.execute("SELECT * FROM sensor_nodes WHERE node_id=?", (node_id,)).fetchone()
        last_stream = node["stream_id"]
        last_seq = node["last_seq"]
        last_sent = node["last_sent_ns"]
        stream_id = f"session:{session_id}" if session_id else last_stream or "legacy:0"
        if not session_id and last_stream and not last_stream.startswith("legacy:"):
            stream_id = "legacy:0"
        if (
            not session_id and stream_id == last_stream and seq <= 1 and last_seq is not None and last_seq > 1
            and sent_ns is not None and last_sent is not None and sent_ns > last_sent and not duplicate
        ):
            stream_id = f"legacy:{sent_ns}"

        prior_stream = stream_id != last_stream and last_stream is not None and db.execute(
            "SELECT 1 FROM sensor_sequences WHERE node_id=? AND stream_id=? LIMIT 1", (node_id, stream_id)
        ).fetchone()
        result = db.execute("INSERT OR IGNORE INTO sensor_sequences VALUES (?, ?, ?)", (node_id, stream_id, seq))
        if result.rowcount == 0:
            return stream_id, "duplicate", 0
        if stream_id == last_stream and last_seq is not None and seq < last_seq:
            return stream_id, "out_of_order", 0
        if prior_stream or (stream_id != last_stream and sent_ns and last_sent and sent_ns < last_sent):
            return stream_id, "out_of_order", 0

        gap = max(0, seq - last_seq - 1) if stream_id == last_stream and last_seq is not None else 0
        db.execute("UPDATE sensor_nodes SET stream_id=?, last_seq=?, last_sent_ns=? WHERE node_id=?",
                   (stream_id, seq, sent_ns, node_id))
        return stream_id, "accepted", gap

    def node_status(self, payload, received_ns, retained):
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object")
        node_id = node_name(payload.get("node_id", DEFAULT_NODE))
        status = payload.get("status")
        if status not in ("ONLINE", "OFFLINE"):
            raise ValueError("Status must be ONLINE or OFFLINE")
        sent_ns = timestamp_ns(payload.get("timestamp"))
        with store.write() as db:
            _update_node(db, node_id, status, received_ns, sent_ns)
            store.event(db, "sensor_status", at_ns=received_ns, node_id=node_id, status=status,
                        sensor_sent_ns=sent_ns, retained=retained)
        log.info("Sensor %s is %s", node_id, status)

    def _create_alert(self, db, alert_id, node_id, status, level, message, triggered_ns, deadline_ns, source):
        db.execute("""
            INSERT INTO active_alerts (alert_id, status, level, message, triggered_at)
            VALUES (?, ?, ?, ?, ?)
            """, (alert_id, status, level, message, store.display_time(triggered_ns)))
        db.execute("INSERT INTO alert_runtime VALUES (?, ?, ?)", (alert_id, triggered_ns, deadline_ns))
        store.event(db, "alert_triggered", at_ns=triggered_ns, alert_id=alert_id, node_id=node_id,
                    status=status, level=level, source=source, deadline_ns=deadline_ns, mode=config.MODE)
        log.warning("%s triggered for %s at %.2f m", status, node_id, level)

    def snapshot(self):
        with store.read() as db:
            db.execute("BEGIN")
            current = db.execute("SELECT * FROM monitor_state WHERE singleton=1").fetchone()
            payload = dict(DEFAULT_STATE) if current is None else {key: current[key] for key in DEFAULT_STATE}
            alert = db.execute("""
                SELECT a.*, r.deadline_ns FROM active_alerts a
                LEFT JOIN alert_runtime r USING (alert_id) WHERE a.alert_id=?
                """, (current["alert_id"] if current else None,)).fetchone()
            node = db.execute("SELECT status FROM sensor_nodes WHERE node_id=?",
                              (payload["last_node_id"],)).fetchone()
        payload["sensor_online"] = None if node is None else node["status"] == "ONLINE"
        payload["active_alert"] = None
        if alert:
            alert = dict(alert)
            deadline = alert.pop("deadline_ns")
            alert["acknowledged"] = bool(alert["acknowledged"])
            alert["sms_fallback_fired"] = bool(alert["sms_fallback_fired"])
            alert["timer_remaining"] = (
                max(0, math.ceil((deadline - time.time_ns()) / SECOND))
                if deadline and not alert["acknowledged"] and not alert["sms_fallback_fired"] else 0
            )
            payload["active_alert"] = alert
        return payload

    def acknowledge(self, alert_id, device_id, client_timestamp):
        with store.write() as db:
            now = time.time_ns()
            row = db.execute("""
                SELECT a.acknowledged, a.sms_fallback_fired, r.deadline_ns FROM active_alerts a
                LEFT JOIN alert_runtime r USING (alert_id) WHERE a.alert_id=?
                """, (alert_id,)).fetchone()
            if row is None:
                status, code = "no_active_alert", 404
            elif row["acknowledged"]:
                status, code = "already_acknowledged", 200
            elif row["sms_fallback_fired"] or (row["deadline_ns"] and now >= row["deadline_ns"]):
                status, code = "ack_too_late", 409
            else:
                status, code = "ack_confirmed", 200
                db.execute("UPDATE active_alerts SET acknowledged=1, ack_time=?, ack_device_id=? WHERE alert_id=?",
                           (store.display_time(now), device_id, alert_id))
            store.event(db, "ack_received", at_ns=now, alert_id=alert_id,
                        outcome=status, app_timestamp_ns=timestamp_ns(client_timestamp))
        if status == "ack_confirmed":
            with self.timer_lock:
                timer = self.timers.pop(alert_id, None)
                if timer:
                    timer.cancel()
        return status, code

    def schedule(self, alert_id, deadline_ns):
        with self.timer_lock:
            if self.stopped:
                return
            timer = Timer(max(0, (deadline_ns - time.time_ns()) / SECOND), self._fallback,
                          args=(alert_id, deadline_ns))
            timer.daemon = True
            self.timers[alert_id] = timer
            timer.start()

    def _fallback(self, alert_id, deadline_ns):
        with self.timer_lock:
            self.timers.pop(alert_id, None)
        if time.time_ns() < deadline_ns:
            self.schedule(alert_id, deadline_ns)
            return
        with store.write() as db:
            claim = db.execute("""
                UPDATE active_alerts SET sms_fallback_fired=1
                WHERE alert_id=? AND acknowledged=0 AND sms_fallback_fired=0
                RETURNING status, level
                """, (alert_id,)).fetchone()
            if claim is None:
                return
            recipients = [row[0] for row in db.execute("""
                SELECT DISTINCT phone_number FROM registered_devices WHERE phone_number != ''
                """)]
            db.executemany("INSERT INTO sms_outbox (alert_id, recipient) VALUES (?, ?)",
                           ((alert_id, number) for number in recipients))
            store.event(db, "sms_fallback_triggered", alert_id=alert_id, provider=config.SMS_PROVIDER,
                        recipients=len(recipients), deadline_ns=deadline_ns)
        log.warning("ACK timed out for %s. SMS recipients: %d", alert_id, len(recipients))
        self._queue_sms(alert_id, claim["status"], claim["level"], recipients)

    def _queue_sms(self, alert_id, level, water_level, recipients):
        height = f"{water_level:.1f}m"
        message = f"FLOOD {level}: {height}, rising. Evacuate."
        if len(message) > 160:
            message = f"FLOOD {level}: water rising. Evacuate."
        if not recipients:
            store.log_sms(alert_id, level, height, "(no recipients registered)", message,
                          {"provider": config.SMS_PROVIDER, "success": False,
                           "latency_seconds": 0.0, "error": "no_recipients"})
        for number in recipients:
            with self.timer_lock:
                if not self.stopped:
                    self.sms_workers.submit(self._send_sms, alert_id, level, height, message, number)

    def _send_sms(self, alert_id, level, height, message, number):
        with store.write() as db:
            found = db.execute("""
                UPDATE sms_outbox SET state='sending' WHERE alert_id=? AND recipient=? AND state='pending'
                """, (alert_id, number))
            if not found.rowcount:
                return
            store.event(db, "sms_request", alert_id=alert_id, provider=config.SMS_PROVIDER)
        result = self.sms.send_sms(number, message)
        store.log_sms(alert_id, level, height, number, message, result)

    def _queue_fcm(self, alert_id):
        with self.timer_lock:
            if not self.stopped:
                self.fcm_workers.submit(self._dispatch_fcm, alert_id)

    def _dispatch_fcm(self, alert_id):
        with store.write() as db:
            if db.execute("SELECT 1 FROM evaluation_events WHERE alert_id=? AND kind='fcm_started'",
                          (alert_id,)).fetchone():
                return
            store.event(db, "fcm_started", alert_id=alert_id, provider=fcm_dispatcher.provider())
            alert = dict(db.execute(
                "SELECT a.*, r.deadline_ns FROM active_alerts a JOIN alert_runtime r USING (alert_id) "
                "WHERE alert_id=?", (alert_id,)
            ).fetchone())
        tokens = store.get_all_tokens()
        success, failed = fcm_dispatcher.dispatch_alert(alert, tokens)
        with store.write() as db:
            db.execute("UPDATE active_alerts SET fcm_sent=?, fcm_success=?, fcm_failed=? WHERE alert_id=?",
                       (len(tokens), success, failed, alert_id))
            store.event(db, "fcm_completed", alert_id=alert_id, success=success, failed=failed,
                        recipients=len(tokens), provider=fcm_dispatcher.provider())
