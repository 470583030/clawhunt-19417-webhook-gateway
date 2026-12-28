"""Serverless Webhook gateway - initial workspace (candidate starting point).

Implement ``create_handler`` per the task statement in ../README.md.
Dependencies are injected so the same code runs as a cloud function and
under the local verifier:

- ``secret``:    shared HMAC secret (str)
- ``store``:     dict-like idempotency store (``in`` / ``__setitem__``)
- ``forwarder``: callable(payload: dict, headers: dict) -> int HTTP status
- ``clock``:     callable() -> current unix time in seconds (float)
- ``sleeper``:   callable(seconds) used between retries
- ``audit``:     list that receives one dict per processed delivery
- ``routes``:    set of event types to forward; others are acknowledged
                 and ignored. ``None`` forwards every event type.

Signature scheme: header ``X-Signature: sha256=<hex>`` where <hex> is
HMAC-SHA256(secret, "<X-Timestamp>.<raw body>").
"""
from __future__ import annotations

import json
import time


def _response(status: int, payload: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


def create_handler(secret, store, forwarder, clock=time.time,
                   sleeper=lambda seconds: None, audit=None, routes=None,
                   tolerance_seconds=300, max_attempts=3,
                   backoff_seconds=(0.5, 1.0, 2.0)):
    audit = audit if audit is not None else []

    def handler(event):
        # TODO 1: read headers case-insensitively; require X-Delivery-Id,
        #         X-Timestamp, X-Signature (missing -> 400).
        # TODO 2: reject timestamps outside +/- tolerance_seconds (401).
        # TODO 3: verify the HMAC signature over "<timestamp>.<raw body>"
        #         with a constant-time compare (bad -> 401).
        # TODO 4: parse the JSON body; require a dict with a "type"
        #         field (bad -> 400).
        # TODO 5: if the delivery id is already in ``store``, return
        #         200 {"ok": true, "duplicate": true} without forwarding.
        # TODO 6: if ``routes`` is set and the type is not in it, mark
        #         the delivery processed and return
        #         200 {"ok": true, "ignored": true}.
        # TODO 7: forward with X-Delivery-Id / X-Event-Type headers.
        #         Retry 5xx and exceptions up to ``max_attempts`` with
        #         ``sleeper(backoff)`` between attempts; never retry 4xx.
        #         Only mark the delivery processed after a 2xx.
        # TODO 8: append an audit dict for every outcome.
        return _response(501, {"ok": False, "error": "not_implemented"})

    return handler
