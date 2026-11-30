"""Copy broker authorization denials into the requirements event log."""

import logging
import os
import re
import sqlite3
from threading import Event, Thread

import config
import db_store

log = logging.getLogger("BayanAlert.BrokerAudit")
_denials = {
    "publish": re.compile(r"^Denied PUBLISH from "),
    "subscribe": re.compile(r"^Denied SUBSCRIBE from "),
    "connect": re.compile(
        r"^Client .* disconnected[:,] (?:not authori[sz]ed|bad username or password)\.?$"
    ),
}


class BrokerAudit:
    def __init__(self):
        self.stop_requested = Event()
        self.thread = Thread(target=self._watch, daemon=True)

    def _watch(self):
        while not self.stop_requested.is_set():
            try:
                self.poll()
            except FileNotFoundError:
                pass
            except (OSError, sqlite3.Error):
                log.exception("Cannot read Mosquitto authorization log")
            self.stop_requested.wait(0.5)

    def poll(self):
        path = config.BROKER_LOG_PATH.resolve()
        with path.open("rb") as source, db_store.write() as db:
            stat = os.fstat(source.fileno())
            identity = f"{stat.st_dev}:{stat.st_ino}"
            cursor = db.execute("SELECT * FROM broker_log_cursor WHERE path=?", (str(path),)).fetchone()
            if cursor and cursor["file_identity"] == identity and cursor["byte_offset"] <= stat.st_size:
                source.seek(cursor["byte_offset"])
            for _ in range(1000):
                offset = source.tell()
                line = source.readline(65536)
                if not line.endswith(b"\n"):
                    if len(line) < 65536:
                        source.seek(offset)
                    break
                stamp, _, message = line.decode("utf-8", errors="replace").rstrip().partition(": ")
                for operation, pattern in _denials.items():
                    if pattern.match(message):
                        db_store.event(db, "mqtt_rejected", operation=operation,
                                       broker_timestamp=int(stamp) if stamp.isdecimal() else None)
                        break
            db.execute("""
                INSERT INTO broker_log_cursor VALUES (?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET file_identity=excluded.file_identity,
                    byte_offset=excluded.byte_offset
                """, (str(path), identity, source.tell()))

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_requested.set()
        self.thread.join()
