"""Local simulation: sign a sample delivery and run it through a handler.

Usage:
    python3 examples/simulate.py [path-to-handler.py]

Defaults to ../solution/handler.py. Uses a throwaway demo secret; no
network and no real credentials are involved.
"""
from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import sys
import time
from pathlib import Path

SECRET = "demo-secret-do-not-use-in-production"


def sign(secret: str, timestamp: int, body: str) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body.encode(),
                      hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def main():
    default = Path(__file__).resolve().parent.parent / "solution" / "handler.py"
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else default
    spec = importlib.util.spec_from_file_location("handler", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    audit = []
    forwarded = []

    def forwarder(payload, headers):
        forwarded.append((payload, headers))
        print(f"  -> forwarded {payload['type']} headers={headers}")
        return 200

    handler = module.create_handler(
        secret=SECRET, store={}, forwarder=forwarder, audit=audit,
        routes={"order.created", "order.paid"})

    now = int(time.time())
    payload = {"type": "order.created",
               "data": {"order_id": "A-100", "amount_cents": 2599}}
    body = json.dumps(payload)
    event = {"headers": {"X-Delivery-Id": "demo-1",
                         "X-Timestamp": str(now),
                         "X-Signature": sign(SECRET, now, body)},
             "body": body}

    print("First delivery:")
    print(" ", handler(event))
    print("Redelivery (same delivery id):")
    print(" ", handler(event))
    print("Audit trail:")
    for entry in audit:
        print(" ", entry)


if __name__ == "__main__":
    main()
