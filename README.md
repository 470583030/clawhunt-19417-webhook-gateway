# Serverless Webhook 网关函数开发题

一道完整的「Serverless 函数 · 功能开发」中等难度题：实现一个接收第三方
回调的 Webhook 网关函数，覆盖验签、重放防护、幂等去重、路由、转发重试
与审计日志。纯 Python 3.10+ 标准库，本地可独立启动、稳定复现，无需网络
与真实凭证。

## 交付物结构

| 路径 | 内容 |
| --- | --- |
| `README.md` | 本任务说明与验收标准 |
| `workspace/handler.py` | 初始 workspace：接口、依赖注入约定与 TODO 骨架 |
| `solution/handler.py` | 参考解 |
| `verifier/verify.py` | 独立 verifier（自算签名，只走公开接口） |
| `examples/simulate.py` | 本地模拟：签名样本 + 合法/重复投递演示 |
| `SOURCE_AND_LICENSE.md` | 来源与授权说明 |

## 背景

第三方平台（支付、订单、物流等）通过 Webhook 把事件推给我们的
Serverless 函数。网络会重复投递，攻击者会伪造回调，下游服务会偶发
5xx。网关函数必须在这些情况下都给出正确、可审计的行为。

## 接口约定

候选实现 `workspace/handler.py` 须提供：

```python
create_handler(secret, store, forwarder, clock=time.time,
               sleeper=lambda seconds: None, audit=None, routes=None,
               tolerance_seconds=300, max_attempts=3,
               backoff_seconds=(0.5, 1.0, 2.0)) -> handler(event) -> response
```

- `secret`：HMAC 共享密钥（字符串）。
- `store`：幂等存储，dict 语义（`in` / `__setitem__`），生产环境可换
  Redis / KV，接口不变。
- `forwarder(payload, headers) -> int`：把事件转发给下游，返回 HTTP
  状态码；也可能抛异常。
- `clock()`：当前 Unix 秒；`sleeper(seconds)`：重试间隔（测试中注入
  记录器，避免真实等待）。
- `audit`：列表，每次投递处理追加一条 dict，至少含 `delivery_id` 与
  `outcome`。
- `routes`：要转发的事件类型集合；`None` 表示全部转发。
- `event`：`{"headers": {...}, "body": <原始请求体字符串>}`。
- `response`：`{"statusCode": int, "headers": {...}, "body": <JSON 字符串>}`。

## 签名方案

请求头（大小写不敏感）：

- `X-Delivery-Id`：投递唯一 ID（幂等键）。
- `X-Timestamp`：Unix 秒。
- `X-Signature: sha256=<hex>`，其中
  `hex = HMAC-SHA256(secret, "<X-Timestamp>.<原始请求体>")`。

请求体为 JSON 对象，须含字符串字段 `type`（事件类型），其余字段原样
转发。

## 功能要求

1. **请求校验**：缺任一必需头 → `400`；时间戳非整数 → `400`；
   JSON 损坏或缺 `type` → `400`。校验失败绝不转发。
2. **重放防护**：时间戳与 `clock()` 相差超过 `tolerance_seconds`
   （含未来时间）→ `401`。
3. **验签**：对原始请求体（不是重新序列化的 JSON）验签，必须用
   常量时间比较；签名不符 → `401`，绝不转发。
4. **幂等去重**：`X-Delivery-Id` 已在 `store` 中 → `200`
   `{"ok": true, "duplicate": true}`，不重复转发。
5. **路由**：`routes` 已设置且事件类型不在其中 → 标记已处理，
   返回 `200 {"ok": true, "ignored": true}`，不转发；其重投按重复
   处理。
6. **转发与重试**：转发时附带 `X-Delivery-Id`、`X-Event-Type` 头。
   下游 2xx → 标记已处理，`200 {"ok": true, "duplicate": false, ...}`。
   下游 5xx 或抛异常 → 按 `backoff_seconds` 退避重试，最多
   `max_attempts` 次；耗尽 → `502`，且**不**标记已处理，发送方重投
   后仍可成功。下游 4xx → 不重试，直接 `502`，同样不标记已处理。
7. **审计**：每次投递（成功、重复、忽略、拒绝、转发失败）都向
   `audit` 追加一条记录，含 `delivery_id` 与 `outcome`。

## 验收标准

1. 任务说明、初始 workspace、参考解、verifier 齐全（本仓库结构）。
2. 环境能独立启动并稳定复现：`python3 examples/simulate.py` 与
   `python3 verifier/verify.py` 均只用标准库、离线运行。
3. verifier 独立设计：自算 HMAC 签名，只通过公开接口驱动候选实现，
   覆盖功能与回归——合法投递、重复投递、大小写头、篡改请求体、错误
   密钥、过期/未来时间戳、缺头、坏 JSON、缺 `type`、未路由类型、
   下游 5xx 重试与退避、异常重试、4xx 不重试、失败后重投可成功、
   审计记录。
4. 不完整实现不通过：初始 workspace 的桩实现跑 verifier 必须失败；
   任何满足上述接口与行为的不同正确实现均可通过（verifier 不检查
   内部结构）。
5. 附来源与授权说明（`SOURCE_AND_LICENSE.md`）。

## 运行

```bash
# 参考解验收（应全部 PASS，退出码 0）
python3 verifier/verify.py

# 验收任意候选实现
python3 verifier/verify.py workspace/handler.py   # 桩实现：应 FAIL

# 本地模拟演示
python3 examples/simulate.py
```
