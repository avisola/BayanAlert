"""Evaluate R1–R4 from an isolated run or run the backend smoke checks."""

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config
import db_store
from alert_engine import SECOND, timestamp_ns


def select_rows(rows, since, until):
    selected = []
    for row in rows:
        broker_seconds = row["details"].get("broker_timestamp") if row["kind"] == "mqtt_rejected" else None
        timestamp = broker_seconds * SECOND if broker_seconds is not None else row["timestamp_ns"]
        if since <= timestamp < until:
            selected.append(row)
    return selected


def read_jsonl(path):
    with path.open(encoding="utf-8-sig") as source:
        return [json.loads(line) for line in source if line.strip()]


def ratio(numerator, denominator):
    return f"{100 * numerator / denominator:.1f}% ({numerator}/{denominator})" if denominator else "no samples"


def within(start, end, seconds):
    return 0 <= end - start <= seconds * SECOND


def evaluate(rows, *, sends=None, source="mqtt", allow_mock=False, expect_no_ack=(),
             http_attempts=None, mqtt_attempts=None):
    readings = {}
    streams = defaultdict(set)
    for event in rows:
        detail = event["details"]
        if (
            event["kind"] == "sensor_received" and detail["source"] == source
            and detail["disposition"] in ("accepted", "out_of_order") and detail["stream_id"] is not None
        ):
            stream = (event["node_id"], detail["stream_id"])
            seq = detail["seq"]
            key = (*stream, seq)
            if key not in readings or event["timestamp_ns"] < readings[key]["timestamp_ns"]:
                readings[key] = event
            streams[stream].add(seq)

    if sends is None:
        expected = sum(max(sequences) - min(sequences) + 1 for sequences in streams.values())
        matched = [(event, event["details"]["sensor_sent_ns"]) for event in readings.values()]
        basis = "observed sequence bounds; losses outside bounds are unknown"
    else:
        expected_sends = {
            (sent["node_id"], "session:" + sent["session_id"], sent["seq"]): timestamp_ns(sent["timestamp"])
            for sent in sends
        }
        expected = len(expected_sends)
        matched = [(readings[key], sent) for key, sent in expected_sends.items() if key in readings]
        basis = "sender log, including simulated dropouts"
    missing = expected - len(matched)
    fast = sum(sent is not None and within(sent, event["timestamp_ns"], 3) for event, sent in matched)
    r1 = (
        None if not expected else bool(matched and fast / len(matched) >= 0.95 and missing / expected <= 0.02),
        f"within 3s {ratio(fast, len(matched))}; loss {ratio(missing, expected)} ({basis})",
    )

    alerts = {}
    by_alert = defaultdict(lambda: defaultdict(list))
    for event in rows:
        if event["alert_id"] is None:
            continue
        if event["kind"] == "alert_triggered":
            if allow_mock or event["details"]["mode"] == "live":
                alerts[event["alert_id"]] = event
        else:
            by_alert[event["alert_id"]][event["kind"]].append(event)

    skip_ack = set(expect_no_ack)
    unknown = skip_ack - alerts.keys()
    if unknown:
        raise ValueError(f"Expected no-ACK alert IDs are outside the selected run: {', '.join(sorted(unknown))}")
    push_ok = ack_ok = both_ok = fallback_ok = fallback_total = relay_ok = 0
    for alert_id, trigger in alerts.items():
        start, deadline = trigger["timestamp_ns"], trigger["details"]["deadline_ns"]
        related = by_alert[alert_id]
        accepted_acks = [event["timestamp_ns"] for event in related["ack_received"]
                         if event["details"]["outcome"] == "ack_confirmed"]
        acked_in_time = any(start <= ack < deadline for ack in accepted_acks)
        if alert_id in skip_ack and acked_in_time:
            raise ValueError(f"No-ACK trial {alert_id} was acknowledged before its deadline")
        if alert_id not in skip_ack:
            push_fast = any(
                within(start, event["timestamp_ns"], 10)
                and (allow_mock or event["details"]["provider"] == "fcm")
                for event in related["fcm_accepted"]
            )
            ack_fast = any(within(start, ack, 10) for ack in accepted_acks)
            push_ok += push_fast
            ack_ok += ack_fast
            both_ok += push_fast and ack_fast
        if not acked_in_time:
            fallback_total += 1
            triggered = any(
                event["timestamp_ns"] >= deadline and within(start, event["timestamp_ns"], 60)
                and (allow_mock or event["details"]["provider"] == "android_gateway")
                for event in related["sms_fallback_triggered"]
            )
            requested = any(
                event["timestamp_ns"] >= deadline and within(start, event["timestamp_ns"], 60)
                and (allow_mock or event["details"]["provider"] == "android_gateway")
                for event in related["sms_request"]
            )
            fallback_ok += triggered and requested
            relay_ok += any(
                event["details"]["success"] and (allow_mock or event["details"]["provider"] == "android_gateway")
                for event in related["sms_result"]
            )
    ack_total = len(alerts) - len(skip_ack)
    r2 = (
        None if not ack_total else both_ok / ack_total >= 0.90,
        f"FCM accepted and app ACK within 10s {ratio(both_ok, ack_total)} "
        f"(FCM {push_ok}, ACK {ack_ok}); planned no-ACK trials {len(skip_ack)}",
    )
    r3 = (
        None if not fallback_total else fallback_ok / fallback_total >= 0.90,
        f"fallback triggered and SMS requested within 60s {ratio(fallback_ok, fallback_total)}; "
        f"SMS provider accepted at least one request {ratio(relay_ok, fallback_total)}",
    )

    http_denials = sum(event["kind"] == "http_rejected" and event["details"]["status"] == 401
                       for event in rows)
    mqtt_denials = sum(event["kind"] == "mqtt_rejected" and event["details"]["operation"] in ("connect", "publish")
                       for event in rows)
    r4 = (
        None if not http_attempts or not mqtt_attempts else
        http_attempts == http_denials and mqtt_attempts == mqtt_denials,
        f"protected HTTP denials {http_denials}/{http_attempts or '?'}; "
        f"MQTT connection/publish denials {mqtt_denials}/{mqtt_attempts or '?'}",
    )
    return {"R1": r1, "R2": r2, "R3": r3, "R4": r4}


def time_bound(value):
    parsed = timestamp_ns(value)
    if parsed is None:
        raise argparse.ArgumentTypeError("Expected an ISO-8601 timestamp with a timezone, or a Unix timestamp")
    return parsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    data = parser.add_mutually_exclusive_group()
    data.add_argument("--db", type=Path, help="Read the SQLite event ledger (default: BAYAN_DB_PATH)")
    data.add_argument("--events", type=Path, help="Read an events.jsonl export")
    parser.add_argument("--csv", type=Path, help="Export the selected rows to this CSV")
    parser.add_argument("--sensor-sends", type=Path, help="Simulator sender JSONL for exact R1 loss")
    parser.add_argument("--source", choices=("mqtt", "http"), default="mqtt")
    parser.add_argument("--since", type=time_bound, default=0)
    parser.add_argument("--until", type=time_bound, default=2**63)
    parser.add_argument("--allow-mock", action="store_true", help="Include simulated push, ACK and SMS trials")
    parser.add_argument("--expect-no-ack", action="append", default=[], metavar="ALERT_ID")
    parser.add_argument("--r4-http-attempts", type=int)
    parser.add_argument("--r4-mqtt-attempts", type=int)
    parser.add_argument("--self-test", action="store_true", help="Run isolated HTTP, ACK, SMS and FCM checks")
    parser.add_argument("--mosquitto", type=Path, help="Add TLS, ACL and LWT integration to --self-test")
    args = parser.parse_args()

    if args.mosquitto and not args.self_test:
        parser.error("--mosquitto requires --self-test")
    if args.self_test:
        from integration_checks import run_checks

        return run_checks(args.mosquitto, evaluate)

    try:
        if args.since >= args.until or any(count is not None and count < 1 for count in
                                          (args.r4_http_attempts, args.r4_mqtt_attempts)):
            raise ValueError("Use a forward time window and positive rejection attempt counts")
        if args.events:
            rows = read_jsonl(args.events)
        else:
            path = args.db or config.DB_PATH
            if not path.is_file():
                raise FileNotFoundError(path)
            with db_store.read(path) as db:
                rows = list(db_store.event_rows(db))
        chosen = select_rows(rows, args.since, args.until)
        if args.csv:
            args.csv.parent.mkdir(parents=True, exist_ok=True)
            db_store.export_csv(chosen, args.csv)
        sends = read_jsonl(args.sensor_sends) if args.sensor_sends else None
        if sends is not None:
            sends = [row for row in sends if args.since <= (timestamp_ns(row["timestamp"]) or 0) < args.until]
        results = evaluate(chosen, sends=sends, source=args.source, allow_mock=args.allow_mock,
                           expect_no_ack=args.expect_no_ack, http_attempts=args.r4_http_attempts,
                           mqtt_attempts=args.r4_mqtt_attempts)
    except (OSError, KeyError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"{error}\n")

    print("Simulated evidence allowed" if args.allow_mock else "Live alert evidence only")
    for name, (passed, description) in results.items():
        label = {True: "PASS", False: "FAIL", None: "INCOMPLETE"}[passed]
        print(f"{name} {label} - {description}")
    return 0 if all(passed for passed, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
