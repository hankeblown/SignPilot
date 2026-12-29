# 能力 Manifest 规范（`signpilot.capability/v1`）

一个能力是一个 YAML 文件，放在 `~/.signpilot/capabilities/<id>.yaml`。加载时静态校验；运行期由策略引擎与密钥 ACL 强制执行。

## 顶层字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `schema` | 否 | 以 `signpilot.capability/v1` 开头 |
| `id` | 是 | 2–64 位小写字母/数字/下划线/中划线，全局唯一 |
| `name` | 是 | 展示名称 |
| `description` | 否 | 一句话说明 |
| `category` | 否 | `积分`（默认）或 `工具` |
| `trust` | 否 | `builtin` / `verified` / `community` / `local`（默认 `community`） |
| `version` | 否 | 语义化版本，自愈应用时自动 +1 |
| `runtime` | 否 | `http`（默认）/ `command` / `python` |
| `risk` | 否 | `low`（默认）/ `medium` / `high`，中高风险每次领取都需确认 |
| `enabled` | 否 | 默认 `true`，`false` 不参与批量领取 |
| `utc_offset` | 否 | 固定 UTC 偏移，如 `"+08:00"`。未指定时使用全局偏移，默认 UTC+8 |
| `refresh_at` | 否 | 平台每日刷新时间，如 `"10:00"`，按平台偏移解释。省略时看板不推测刷新时间 |
| `points_value` | 否 | 预计积分，仅作为估算值 |
| `permissions` | 是 | 权限声明，见下 |
| `request` | http 必填 | 领取请求 |
| `assert` | 强烈建议 | 判定规则，见下 |
| `verify` | 否 | 领取后的二次核验 |
| `status_request` | 否 | 只读状态查询 |
| `amount` | 否 | 积分字段与口径 |
| `message_field` | 否 | 提示语点号路径（默认尝试 `msg`/`message`/`error_msg`/`error`） |
| `consent` | 否 | `{requires_confirmation: true}` |
| `command` | command 必填 | 命令数组字符串（`shlex.split` 解析，不经 shell） |
| `needs_review` | 否 | 自动导入生成时标记，lint 会提示复核 |

## permissions

```yaml
permissions:
  network:
    hosts: [api.example.com]     # 精确域名白名单（小写），所有步骤 URL 必须命中
    methods: [GET, POST]         # 方法白名单，默认 [GET]
    allow_local: false           # 是否允许本地/回环/私网地址（仅演示或自托管）
  secrets: [svc.cookie]          # 允许读取的 Vault key；模板中所有 {{vault.x}} 必须在此声明
  side_effects: [claim]          # claim | redeem | renew | read | write
```

## request / verify / status_request

```yaml
request:
  method: POST
  url: https://api.example.com/sign
  headers:
    Cookie: "{{vault.svc.cookie}}"
    User-Agent: "SignPilot/2.0"
  json: { channel: web }          # 或 body: 'raw=string'

verify:
  request:
    method: GET
    url: https://api.example.com/status
    headers: { Cookie: "{{vault.svc.cookie}}" }
  expect: { field: data.signed, equals: true, strict: true }

status_request:
  method: GET
  url: https://api.example.com/status
  headers: { Cookie: "{{vault.svc.cookie}}" }
  claimed: { field: data.signed, equals: true, strict: true }
  ready: { field: data.signed, equals: false, strict: true }
  quota:
    remaining: data.remaining
    limit: data.limit
    unit: 积分
```

### 在额度看板显示余额

`status_request` 应指向平台的只读接口。只有匹配 `claimed` 或 `ready` 才能判断领取状态。仅返回 HTTP 200 且没有匹配业务规则时，状态为 `UNVERIFIED`。查询不会执行本地命令，也不会写入领取账本。

可选的 `quota` 从同一条状态响应中读取余额。配置时必须提供 `remaining` 的字段路径。`limit` 为可选上限路径，`unit` 为 1 至 16 字符的单位，默认「额度」。余额与上限必须是非负 JSON 数字，最大为 9007199254740991。零会保留，缺失值、字符串和布尔值视为未知。领取响应里的 `amount` 只描述本次奖励，不能用来反推余额。

余额仅在当前进程中显示，最多保留 5 分钟，遇到跨日、平台刷新或领取会失效。只读查询不会写入领取回执。看板将平台 ID、配方指纹、查询时间、状态和错误类别写入本机数据库的 `status_cache` 表。该表不保存余额、登录信息或平台返回的正文。

已确认的已领、暂不可领等状态会阻止批量领取，直至下一次明确查询改变结果或到达 `refresh_at`。未设置刷新时间时，按平台时区的午夜换日。跨午夜但未到平台刷新时间时，昨天已领的项目显示为等待刷新。登录失效和策略拒绝需要先排查，再手动查询。账本仍按平台自然日去重，今日有效回执优先于状态查询。

桌面定时任务使用电脑本地时间。平台刷新提醒使用配方时区，默认关闭，不会主动请求任何接口。没有填写 `refresh_at` 的配方不会产生提醒。

v2.6.6的桌面设置支持 `refresh_quiet_hours`。空字符串表示不设免打扰，其他值为严格的 `HH:MM-HH:MM`，起止时间必须不同。按电脑本地时间判断，包含起点、不含终点。若刷新时点落在时段内，即使 5 分钟检查窗口尚未结束也不补发。免打扰期间同样不会重试。提醒只覆盖仍可参与批量领取的平台，同时符合条件的平台合并显示。

模板变量：

| 变量 | 含义 |
|---|---|
| `{{vault.key}}` | 从保险箱读取；必须已在 `permissions.secrets` 声明，否则拒绝 |
| `{{config.key}}` | 从 manifest 的 `config` 字典读取 |
| `{{date}}` | 本地日期 `YYYY-MM-DD` |
| `{{ts}}` | Unix 秒级时间戳 |

未知变量会直接报错（策略拒绝），不会静默替换为空字符串。

## assert（严格断言 DSL）

```yaml
assert:
  success: { http_in: [200], field: code, equals: 0, strict: true }
  already: { field: code, equals: 40001, strict: true }
  auth_expired: { http_in: [401, 403] }
  already_text: ["已签到", "已经签"]     # 兼容文本接口，对响应全文做包含匹配
```

规则支持：

| 键 | 说明 |
|---|---|
| `http_in` | HTTP 状态码属于列表 |
| `field` | 点号路径取值，支持数组下标：`data.list.0.amount` |
| `equals` | 严格相等（默认 `strict: true`）：bool 不与 int 互通，`0` 不与 `"0"` 互通 |
| `in` | 取值属于列表 |
| `contains` | 字符串/JSON 序列化结果包含子串（不区分大小写） |
| `truthy` | 布尔真值等于期望 |
| `exists` | 字段存在且非 null |
| `all` / `any` | 组合规则 |
| `not` | 取反 |
| `strict` | 设为 `false` 才允许字符串化宽松比较 |

**重要规则**：没有 `assert.success` 的能力永远不会被判为 `CLAIMED`，最多 `UNVERIFIED`。

## amount

```yaml
amount:
  field: data.credits
  kind: real        # real（默认）| estimated
```

- 数值必须为 `int`/`float`/纯数字字符串；`bool` 忽略。
- `kind: estimated` 或未配置 `verify` 的金额只进入“估算”，不计入“真实到账”。
- 未提取到金额且配置了 `points_value` 时，按估算值展示。

## 运行语义

| 场景 | 结果状态 | error_code |
|---|---|---|
| 401/403 或命中 `auth_expired` | FAILED | `AUTH_EXPIRED` |
| 命中 `already` 或 `already_text` | ALREADY | — |
| 3xx（不跟随重定向） | FAILED | `REDIRECT_BLOCKED` |
| 429 | FAILED | `RATE_LIMITED` |
| 404/405 | FAILED | `SCHEMA_CHANGED`（可自愈） |
| 5xx | FAILED | `SERVER_ERROR` |
| 无 `assert.success` | UNVERIFIED | `NO_ASSERTION` |
| `assert.success` 不满足 | FAILED | `ASSERTION_FAILED` |
| 断言满足但 `verify` 不通过 | FAILED | `VERIFY_FAILED` |
| 断言满足且 `verify` 通过（或未配置 verify） | CLAIMED | — |

## 安全 lint 规则

`signpilot capability lint <file>` 会检查：

- 明文 Cookie / Authorization / Token / JWT / `sk-` API Key；
- 引用了未声明的 `{{vault.x}}`；
- 只有 `http_in` 的弱断言、缺少 `assert.success`、自动导入的 `needs_review`；
- 代码类能力、高风险能力、`allow_local`、缺少 `verify` / `status_request` 的提示。

## 示例

见 [examples/capabilities/example_http.yaml](../examples/capabilities/example_http.yaml) 与 [examples/capabilities/example_command.yaml](../examples/capabilities/example_command.yaml)。
