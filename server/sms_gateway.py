#!/usr/bin/env python3
"""
BayanAlert - SMS Fallback Gateway (v2)
Batangas State University - CS 312 Mobile Computing

Dispatches emergency SMS alerts when the resident Android app fails to
acknowledge a push notification within the 15-second ACK window.

Multi-provider support
----------------------
  "mock"             — Prints + logs the SMS; no real network call. Default for dev/testing.
  "semaphore"        — Semaphore Philippine SMS API (Globe / Smart / Dito).
  "android_gateway"  — HTTP relay to a spare Android phone with a SIM card running
                       an SMS relay app (e.g. SMS Gateway app on port 8080).

Usage from alert_server.py
---------------------------
  from sms_gateway import SmsGateway
  gw = SmsGateway(provider="semaphore", api_key="YOUR_KEY")
  result = gw.send_sms("+639171234567", "BayanAlert: LEVEL 2 ...")
  # result dict: {"success": True, "latency_seconds": 1.2, "provider": "semaphore", ...}
"""

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime


class SmsGateway:
    def __init__(
        self,
        provider: str = "mock",
        api_key: str = "",
        sender_name: str = "BayanAlert",
        android_gateway_url: str = "http://192.168.1.100:8080/send_sms",
    ):
        self.provider            = provider
        self.api_key             = api_key
        self.sender_name         = sender_name
        self.android_gateway_url = android_gateway_url
        self.sent_log: list[dict] = []

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def send_sms(self, recipient_number: str, message_text: str) -> dict:
        """
        Dispatch an emergency SMS.

        Returns a result dict with keys:
          timestamp, recipient, message, provider, success, latency_seconds, error
        """
        start_ts   = time.time()
        timestamp  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        success    = False
        error_msg  = None

        print("\n" + "=" * 65)
        print(f"[SMS GATEWAY] Provider={self.provider.upper()}  Recipient={recipient_number}")
        print(f"Message ({len(message_text)} chars): {message_text}")
        print("=" * 65)

        if self.provider == "semaphore":
            success, error_msg = self._send_semaphore(recipient_number, message_text)

        elif self.provider == "android_gateway":
            success, error_msg = self._send_android_gateway(recipient_number, message_text)

        else:  # mock / fallback
            time.sleep(0.3)   # simulate network round-trip
            success = True
            print("[SMS MOCK] SMS transmission simulated (mock mode — no real message sent).")

        latency = round(time.time() - start_ts, 2)

        record = {
            "timestamp":        timestamp,
            "recipient":        recipient_number,
            "message":          message_text,
            "provider":         self.provider,
            "success":          success,
            "latency_seconds":  latency,
            "error":            error_msg,
        }
        self.sent_log.append(record)

        if success:
            print(f"[SMS OK] Delivered in {latency}s\n")
        else:
            print(f"[SMS FAIL] {error_msg}\n")

        return record

    # ------------------------------------------------------------------
    # Provider implementations
    # ------------------------------------------------------------------

    def _send_semaphore(self, number: str, message: str) -> tuple[bool, str | None]:
        """
        Semaphore SMS API  —  https://semaphore.co/docs
        POST https://api.semaphore.co/api/v4/messages
        """
        if not self.api_key:
            return False, "SEMAPHORE_API_KEY not configured"

        url    = "https://api.semaphore.co/api/v4/messages"
        params = {
            "apikey":     self.api_key,
            "number":     number,
            "message":    message,
            "sendername": self.sender_name,
        }
        try:
            data = urllib.parse.urlencode(params).encode("utf-8")
            req  = urllib.request.Request(url, data=data, method="POST")
            with urllib.request.urlopen(req, timeout=12) as resp:
                body = resp.read().decode("utf-8")
                if resp.status == 200:
                    return True, None
                return False, f"HTTP {resp.status}: {body[:120]}"
        except Exception as exc:
            return False, str(exc)

    def _send_android_gateway(self, number: str, message: str) -> tuple[bool, str | None]:
        """
        HTTP relay to an Android phone running an SMS relay app.
        The relay app must accept POST with JSON body {"phone": "...", "text": "..."}.
        """
        payload = json.dumps({"phone": number, "text": message}).encode("utf-8")
        try:
            req = urllib.request.Request(
                self.android_gateway_url,
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    return True, None
                return False, f"HTTP {resp.status}"
        except Exception as exc:
            return False, str(exc)


# ---------------------------------------------------------------------------
# Quick self-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    gw  = SmsGateway(provider="mock")
    msg = "FLOOD LEVEL 2: 1.2 m rising. Prepare evacuation documents. — BayanAlert Batangas"
    gw.send_sms("+639171234567", msg)
