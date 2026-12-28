"""Serverless Webhook gateway - reference solution.

Pure Python 3.10+ standard library. No network, no real credentials.
The handler is built by ``create_handler`` with injected dependencies so it
can run unchanged as a cloud function and in a local verifier:

- ``secret``:    shared HMAC secret (str)
- ``store``:     dict-like idempotency store (``in`` / ``__setitem__``)
- ``forwarder``: callable(payload: dict, headers: dict) -> int HTTP status
- ``clock``:     callable() -> current unix time in seconds (float)
- ``sleeper``:   callable(seconds) used between retries (default: no-op)
- ``audit``:     list that receives one dict per processed delivery
- ``routes``:    set of event types to forward; others are acknowledged
                 and ignored. ``None`` forwards every event type.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time

DEFAULT_TOLERANCE_SECONDS = 300
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = (0.5, 1.0, 2.0)


def _response(status: int, payload: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


def _lower_headers(event: dict) -> dict:
    headers = event.get("headers") or {}
    return {str(k).lower(): str(v) for k, v in headers.items()}


def _raw_body(event: dict) -> bytes:
    body = event.get("body", "")
    if body is None:
        return b""
    if isinstance(body, bytes):
        return body
    return str(body).encode("utf-8")


def create_handler(secret, store, forwarder, clock=time.time,
                   sleeper=lambda seconds: None, audit=None, routes=None,
                   tolerance_seconds=DEFAULT_TOLERANCE_SECONDS,
                   max_attempts=DEFAULT_MAX_ATTEMPTS,
                   backoff_seconds=DEFAULT_BACKOFF_SECONDS):
    if not secret:
        raise ValueError("secret must be a non-empty string")
    secret_bytes = secret.encode("utf-8")
    audit = audit if audit is not None else []

    def handler(event):
        headers = _lower_headers(event)
        delivery_id = headers.get("x-delivery-id", "").strip()
        timestamp_raw = headers.get("x-timestamp", "").strip()
        signature = headers.get("x-signature", "").strip()
        raw = _raw_body(event)

        def log(outcome, **extra):
            audit.append({"delivery_id": delivery_id or None,
                          "outcome": outcome, **extra})

        if not delivery_id or not timestamp_raw or not signature:
            log("rejected_missing_headers")
            return _response(400, {"ok": False, "error": "missing_headers"})

        try:
            timestamp = int(timestamp_raw)
        except ValueError:
            log("rejected_bad_timestamp")
            return _response(400, {"ok": False, "error": "bad_timestamp"})

        if abs(clock() - timestamp) > tolerance_seconds:
            log("rejected_stale_timestamp")
            return _response(401, {"ok": False, "error": "stale_timestamp"})

        expected = "sha256=" + hmac.new(
            secret_bytes,
            timestamp_raw.encode("utf-8") + b"." + raw,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            log("rejected_bad_signature")
            return _response(401, {"ok": False, "error": "bad_signature"})

        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            log("rejected_bad_json")
            return _response(400, {"ok": False, "error": "bad_json"})
        if not isinstance(payload, dict) or not payload.get("type"):
            log("rejected_bad_payload")
            return _response(400, {"ok": False, "error": "bad_payload"})

        event_type = payload["type"]

        if delivery_id in store:
            log("duplicate", event_type=event_type)
            return _response(200, {"ok": True, "duplicate": True})

        if routes is not None and event_type not in routes:
            store[delivery_id] = {"event_type": event_type, "ignored": True}
            log("ignored", event_type=event_type)
            return _response(200, {"ok": True, "ignored": True})

        forward_headers = {
            "X-Delivery-Id": delivery_id,
            "X-Event-Type": event_type,
        }
        last_error = None
        for attempt in range(1, max_attempts + 1):
            try:
                status = forwarder(payload, dict(forward_headers))
            except Exception as exc:  # downstream raised: retryable
                status = None
                last_error = type(exc).__name__
            if status is not None and 200 <= status < 300:
                store[delivery_id] = {"event_type": event_type,
                                      "attempts": attempt}
                log("forwarded", event_type=event_type, attempts=attempt)
                return _response(200, {"ok": True, "duplicate": False,
                                       "attempts": attempt})
            if status is not None and 400 <= status < 500:
                # Downstream says the payload itself is bad: do not retry,
                # do not mark processed, surface as a gateway error.
                log("downstream_rejected", event_type=event_type,
                    attempts=attempt, downstream_status=status)
                return _response(502, {"ok": False,
                                       "error": "downstream_rejected",
                                       "attempts": attempt})
            last_error = last_error or f"status_{status}"
            if attempt < max_attempts:
                delay = backoff_seconds[min(attempt - 1,
                                            len(backoff_seconds) - 1)]
                sleeper(delay)

        # Retries exhausted: leave the delivery unmarked so the sender's
        # redelivery can succeed later.
        log("downstream_unavailable", event_type=event_type,
            attempts=max_attempts, last_error=last_error)
        return _response(502, {"ok": False,
                               "error": "downstream_unavailable",
                               "attempts": max_attempts})

    return handler
