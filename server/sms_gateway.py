"""Authenticated Android SMS relay and lab providers."""

import json
import time
import urllib.error
import urllib.parse
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(NoRedirect())
GSM_BASIC = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 :,.")
# Relay messages use only this subset of the GSM-7 basic alphabet.


class SmsGateway:
    def __init__(self, provider="mock", api_key="", sender_name="BayanAlert",
                 android_gateway_url="", android_gateway_key="", timeout=10):
        self.provider = provider
        self.api_key = api_key
        self.sender_name = sender_name
        self.android_gateway_url = android_gateway_url
        self.android_gateway_key = android_gateway_key
        self.timeout = timeout

    def send_sms(self, recipient_number, message_text):
        start = time.monotonic()
        error = None
        try:
            if not 0 < len(message_text) <= 160 or not set(message_text) <= GSM_BASIC:
                raise ValueError("invalid_gsm_message")
            if self.provider == "android_gateway":
                if not self.android_gateway_key:
                    raise ValueError("missing_gateway_key")
                self._post(
                    self.android_gateway_url,
                    json.dumps({"phone": recipient_number, "text": message_text}).encode("utf-8"),
                    {"Content-Type": "application/json", "X-API-Key": self.android_gateway_key},
                )
            elif self.provider == "semaphore":
                if not self.api_key:
                    raise ValueError("missing_semaphore_key")
                fields = {"apikey": self.api_key, "number": recipient_number,
                          "message": message_text, "sendername": self.sender_name}
                self._post("https://api.semaphore.co/api/v4/messages",
                           urllib.parse.urlencode(fields).encode("ascii"), {})
            elif self.provider != "mock":
                raise ValueError("unknown_provider")
        except urllib.error.HTTPError as exc:
            error = f"http_{exc.code}"
            exc.close()
        except ValueError as exc:
            error = str(exc)
        except OSError as exc:
            error = type(exc).__name__

        return {
            "provider": self.provider,
            "success": error is None,
            "latency_seconds": time.monotonic() - start,
            "error": error,
        }

    def _post(self, url, data, headers):
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with _opener.open(request, timeout=self.timeout):
            pass
