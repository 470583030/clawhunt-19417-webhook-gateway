# 验证记录

环境：Python 3.12.3，仅标准库，离线运行。日期：2026-12-28。

## 参考解验收

```
$ python3 verifier/verify.py
Candidate: /home/hatch/workspace/goals/clawhunt-agent/files/clawhunt-19417-webhook-gateway/solution/handler.py
PASS  candidate module loads
PASS  exposes create_handler
PASS  valid delivery returns 200 ok
PASS  valid delivery forwarded exactly once
PASS  forward carries delivery id and event type headers
PASS  audit records the forwarded delivery
PASS  duplicate delivery returns 200 duplicate
PASS  duplicate delivery is not forwarded again
PASS  lower-case headers accepted
PASS  tampered body rejected 401
PASS  tampered body not forwarded
PASS  wrong secret rejected 401
PASS  stale timestamp rejected 401
PASS  future timestamp rejected 401
PASS  missing headers rejected 400
PASS  malformed JSON rejected 400
PASS  payload without type rejected 400
PASS  rejected payloads never forwarded
PASS  unrouted event type acknowledged as ignored
PASS  redelivered ignored event is duplicate
PASS  flaky downstream eventually succeeds
PASS  backoff sleeper called between retries
PASS  downstream outage returns 502
PASS  redelivery after outage succeeds (not marked processed)
PASS  downstream exception retried then succeeds
PASS  downstream 4xx not retried, returns 502

26/26 checks passed
exit=0
```

## 桩实现验收（必须失败，证明 verifier 能区分不完整实现）

```
$ python3 verifier/verify.py workspace/handler.py
Candidate: /home/hatch/workspace/goals/clawhunt-agent/files/clawhunt-19417-webhook-gateway/workspace/handler.py
PASS  candidate module loads
PASS  exposes create_handler
FAIL  valid delivery returns 200 ok  (got {'statusCode': 501, 'headers': {'Content-Type': 'application/json'}, 'body': '{"ok": false, "error": "not_implemented"}'})
FAIL  valid delivery forwarded exactly once
FAIL  forward carries delivery id and event type headers
FAIL  audit records the forwarded delivery  (audit=[])
FAIL  duplicate delivery returns 200 duplicate
FAIL  duplicate delivery is not forwarded again
FAIL  lower-case headers accepted
FAIL  tampered body rejected 401
PASS  tampered body not forwarded
FAIL  wrong secret rejected 401
FAIL  stale timestamp rejected 401
FAIL  future timestamp rejected 401
FAIL  missing headers rejected 400
FAIL  malformed JSON rejected 400
FAIL  payload without type rejected 400
PASS  rejected payloads never forwarded
FAIL  unrouted event type acknowledged as ignored
FAIL  redelivered ignored event is duplicate
FAIL  flaky downstream eventually succeeds
FAIL  backoff sleeper called between retries  (sleeps=[])
FAIL  downstream outage returns 502
FAIL  redelivery after outage succeeds (not marked processed)
FAIL  downstream exception retried then succeeds
FAIL  downstream 4xx not retried, returns 502

4/26 checks passed
exit=1
```

## 本地模拟

```
$ python3 examples/simulate.py
First delivery:
  -> forwarded order.created headers={'X-Delivery-Id': 'demo-1', 'X-Event-Type': 'order.created'}
  {'statusCode': 200, 'headers': {'Content-Type': 'application/json'}, 'body': '{"ok": true, "duplicate": false, "attempts": 1}'}
Redelivery (same delivery id):
  {'statusCode': 200, 'headers': {'Content-Type': 'application/json'}, 'body': '{"ok": true, "duplicate": true}'}
Audit trail:
  {'delivery_id': 'demo-1', 'outcome': 'forwarded', 'event_type': 'order.created', 'attempts': 1}
  {'delivery_id': 'demo-1', 'outcome': 'duplicate', 'event_type': 'order.created'}
```
