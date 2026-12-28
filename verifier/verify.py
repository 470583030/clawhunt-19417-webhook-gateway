"""Independent verifier for the Serverless Webhook gateway task.

Usage:
    python3 verifier/verify.py [path-to-candidate-handler.py]

Default candidate is ../solution/handler.py. The verifier computes
signatures itself and drives the candidate only through the public
``create_handler`` contract from the task statement, so any correct
implementation passes and a stub / partial implementation fails.
Exit code 0 = all checks passed, 1 = at least one failure.
"""
from __future__ import annotations

import hashlib
import hmac
import importlib.util
import json
import sys
from pathlib import Path

SECRET = "verifier-test-secret"
NOW = 1_800_000_000

results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(f"{'PASS' if condition else 'FAIL'}  {name}" +
          (f"  ({detail})" if detail and not condition else ""))


def load_candidate(path: Path):
    spec = importlib.util.spec_from_file_location("candidate_handler", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def signed_event(payload, delivery_id="d-1", timestamp=NOW, secret=SECRET,
                 raw_body=None, header_case="normal"):
    body = raw_body if raw_body is not None else json.dumps(payload)
    signature = "sha256=" + hmac.new(
        secret.encode(), f"{timestamp}.".encode() + body.encode(),
        hashlib.sha256).hexdigest()
    headers = {"X-Delivery-Id": delivery_id,
               "X-Timestamp": str(timestamp),
               "X-Signature": signature}
    if header_case == "lower":
        headers = {k.lower(): v for k, v in headers.items()}
    return {"headers": headers, "body": body}


def body_of(response):
    try:
        return json.loads(response["body"])
    except Exception:
        return {}


def make(module, forwarder=None, routes=None, store=None, audit=None,
         sleeps=None):
    calls = []

    def default_forwarder(payload, headers):
        calls.append((payload, headers))
        return 200

    handler = module.create_handler(
        secret=SECRET,
        store=store if store is not None else {},
        forwarder=forwarder or default_forwarder,
        clock=lambda: NOW,
        sleeper=(sleeps.append if sleeps is not None
                 else (lambda seconds: None)),
        audit=audit if audit is not None else [],
        routes=routes,
    )
    return handler, calls


def main():
    default = Path(__file__).resolve().parent.parent / "solution" / "handler.py"
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else default
    print(f"Candidate: {path}")
    try:
        module = load_candidate(path)
    except Exception as exc:
        check("candidate module loads", False, repr(exc))
        return finish()
    check("candidate module loads", True)
    check("exposes create_handler", hasattr(module, "create_handler"))
    if not hasattr(module, "create_handler"):
        return finish()

    payload = {"type": "order.created", "data": {"order_id": "A-100"}}

    # 1. Happy path forwards once with delivery headers.
    audit = []
    handler, calls = make(module, audit=audit)
    resp = handler(signed_event(payload))
    check("valid delivery returns 200 ok",
          resp["statusCode"] == 200 and body_of(resp).get("ok") is True,
          f"got {resp}")
    check("valid delivery forwarded exactly once", len(calls) == 1)
    check("forward carries delivery id and event type headers",
          calls and calls[0][1].get("X-Delivery-Id") == "d-1"
          and calls[0][1].get("X-Event-Type") == "order.created")
    check("audit records the forwarded delivery",
          any(e.get("delivery_id") == "d-1" and e.get("outcome") == "forwarded"
              for e in audit), f"audit={audit}")

    # 2. Duplicate delivery is acknowledged, not forwarded again.
    resp = handler(signed_event(payload))
    check("duplicate delivery returns 200 duplicate",
          resp["statusCode"] == 200 and body_of(resp).get("duplicate") is True)
    check("duplicate delivery is not forwarded again", len(calls) == 1)

    # 3. Lower-case header names work.
    handler, calls = make(module)
    resp = handler(signed_event(payload, delivery_id="d-lower",
                                header_case="lower"))
    check("lower-case headers accepted", resp["statusCode"] == 200
          and len(calls) == 1)

    # 4. Tampered body fails signature, nothing forwarded.
    handler, calls = make(module)
    event = signed_event(payload, delivery_id="d-tamper")
    event["body"] = json.dumps({"type": "order.created",
                                "data": {"order_id": "EVIL"}})
    resp = handler(event)
    check("tampered body rejected 401", resp["statusCode"] == 401)
    check("tampered body not forwarded", len(calls) == 0)

    # 5. Wrong secret rejected.
    handler, calls = make(module)
    resp = handler(signed_event(payload, delivery_id="d-secret",
                                secret="wrong-secret"))
    check("wrong secret rejected 401", resp["statusCode"] == 401
          and len(calls) == 0)

    # 6. Stale and future timestamps rejected (replay window).
    for label, ts in (("stale", NOW - 3600), ("future", NOW + 3600)):
        handler, calls = make(module)
        resp = handler(signed_event(payload, delivery_id=f"d-{label}",
                                    timestamp=ts))
        check(f"{label} timestamp rejected 401",
              resp["statusCode"] == 401 and len(calls) == 0)

    # 7. Missing headers / bad JSON / missing type -> 400, no forward.
    handler, calls = make(module)
    resp = handler({"headers": {}, "body": json.dumps(payload)})
    check("missing headers rejected 400", resp["statusCode"] == 400)
    resp = handler(signed_event(None, delivery_id="d-json",
                                raw_body="{not json"))
    check("malformed JSON rejected 400", resp["statusCode"] == 400)
    resp = handler(signed_event({"data": {}}, delivery_id="d-type"))
    check("payload without type rejected 400", resp["statusCode"] == 400)
    check("rejected payloads never forwarded", len(calls) == 0)

    # 8. Unknown event type with routes set: ack + ignore, no forward,
    #    and a redelivery counts as duplicate.
    handler, calls = make(module, routes={"order.created"})
    resp = handler(signed_event({"type": "ping"}, delivery_id="d-ping"))
    check("unrouted event type acknowledged as ignored",
          resp["statusCode"] == 200 and body_of(resp).get("ignored") is True
          and len(calls) == 0)
    resp = handler(signed_event({"type": "ping"}, delivery_id="d-ping"))
    check("redelivered ignored event is duplicate",
          body_of(resp).get("duplicate") is True)

    # 9. Downstream 5xx twice then success: retried with backoff, one 200.
    attempts = {"n": 0}
    sleeps = []

    def flaky(payload_, headers):
        attempts["n"] += 1
        return 503 if attempts["n"] < 3 else 200

    handler, _ = make(module, forwarder=flaky, sleeps=sleeps)
    resp = handler(signed_event(payload, delivery_id="d-flaky"))
    check("flaky downstream eventually succeeds",
          resp["statusCode"] == 200 and attempts["n"] == 3)
    check("backoff sleeper called between retries", len(sleeps) == 2
          and all(s > 0 for s in sleeps), f"sleeps={sleeps}")

    # 10. Downstream always failing: 502, and redelivery can still succeed
    #     (delivery must not be marked processed).
    state = {"fail": True}

    def sometimes(payload_, headers):
        return 500 if state["fail"] else 200

    handler, _ = make(module, forwarder=sometimes)
    resp = handler(signed_event(payload, delivery_id="d-down"))
    check("downstream outage returns 502", resp["statusCode"] == 502)
    state["fail"] = False
    resp = handler(signed_event(payload, delivery_id="d-down"))
    check("redelivery after outage succeeds (not marked processed)",
          resp["statusCode"] == 200
          and body_of(resp).get("duplicate") is not True)

    # 11. Downstream exception is retryable; downstream 4xx is not retried.
    attempts = {"n": 0}

    def raising(payload_, headers):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ConnectionError("boom")
        return 200

    handler, _ = make(module, forwarder=raising)
    resp = handler(signed_event(payload, delivery_id="d-raise"))
    check("downstream exception retried then succeeds",
          resp["statusCode"] == 200 and attempts["n"] == 2)

    attempts = {"n": 0}

    def rejecting(payload_, headers):
        attempts["n"] += 1
        return 422

    handler, _ = make(module, forwarder=rejecting)
    resp = handler(signed_event(payload, delivery_id="d-422"))
    check("downstream 4xx not retried, returns 502",
          resp["statusCode"] == 502 and attempts["n"] == 1)

    return finish()


def finish():
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
