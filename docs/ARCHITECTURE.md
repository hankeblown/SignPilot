# 架构设计

> SignPilot 是本地优先的 AI 工具每日额度管理助手；底层是可复用的可信执行引擎：把凭证锁进保险箱，按声明执行能力，并为每次动作留下可验证的证据。

![架构图](assets/architecture.svg)

## 1. 设计原则

1. **Local-first, cloud-optional**：本地单机可完整运行；云端只是可替换执行器。
2. **One engine, many clients**：桌面应用、MCP、CLI 与 Web 共用同一套领域服务；MCP 是对外集成契约之一，不是唯一入口。
3. **Capability-based least privilege**：能力必须声明权限，运行时按声明放行，越界即拒绝并写审计。
4. **Secret never leaves the vault boundary**：密钥只在执行瞬间注入 HTTP 头，不进入领域对象、日志、错误详情与 AI 上下文。
5. **Deterministic first, agentic fallback**：确定性配方优先；失败时才由自愈编译器生成候选修复。
6. **Evidence over claims**：没有断言与核验的结果不算成功；真实到账与估算严格分离。
7. **Runner-agnostic & idempotent**：本地/云端/浏览器只是执行器；幂等键在账本层统一。
8. **Explicit contracts & versioning**：manifest、API、数据库都带 schema 版本。
9. **Boring stdlib core**：核心零第三方依赖；`PyYAML` 等仅作可选增强。
10. **Fail closed on security, fail soft on UX**：安全校验失败必须拒绝；失败要给出可执行的下一步。

## 2. 分层与依赖方向

```text
interfaces/   MCP Server · CLI · 本地 HTTP API · Web 控制台 · Demo
    │  只依赖 app
    ▼
app/          RunService · LedgerService · CompileService · CapabilityService · ImportService
    │  依赖 core + infra 接口
    ▼
core/         Manifest · Assertion · Policy · Models（零基础设施依赖）
    ▲
    │
infra/        Vault · Storage(SQLite) · HttpClient · Notifier · DemoPlatform
```

横切能力（脱敏、审计、限流）通过服务注入与统一出口实现，而不是散落在路由里：

- `infra/vault.py::redact()`：保险箱文件值 + 环境变量密钥 + Bearer/JWT/sk- 模式。
- `app/ledger_service.py::audit()`：策略拒绝、授权、撤销、自愈、密钥更新、配置更新。
- `infra/http_client.py`：统一超时、重试、charset、禁重定向。

## 3. 核心领域模型

### 3.1 能力 Manifest（`signpilot.capability/v1`）

完整规范见 [CAPABILITY_SPEC.md](CAPABILITY_SPEC.md)。关键约束：

- `permissions.network.hosts` 是精确域名白名单；`methods` 默认只允许 `GET`。
- `permissions.secrets` 是密钥 ACL；模板中所有 `{{vault.x}}` 必须在此声明。
- `runtime` 为 `http` / `command` / `python`；后两者必须 `trust: local` 且仅在本地 Runner 显式开启后可用。
- `assert` 决定成功判定；`verify` 决定二次核验；`status_request` 决定只读状态查询。
- `amount.kind` 区分 `real` / `estimated`。

### 3.2 状态与错误分类

```text
运行结果状态：
  CLAIMED      新领取成功（是否核验由 verified 标记）
  ALREADY      今日已领取（幂等命中）
  READY        状态查询：今日待领取
  DONE         非积分任务完成（如本地命令）
  UNVERIFIED   请求成功但能力未声明成功断言（绝不记 CLAIMED）
  FAILED       失败
  SKIPPED      缺少密钥 / 不支持 / 已取消
  DUPLICATE    同日重复运行，未重复计入收益（账本状态）
  UNAVAILABLE  无资格 / 活动未开放

错误分类（error_code）：
  AUTH_EXPIRED · RATE_LIMITED · NETWORK · SCHEMA_CHANGED · ASSERTION_FAILED
  VERIFY_FAILED · POLICY_DENIED · NO_ASSERTION · REDIRECT_BLOCKED · SERVER_ERROR · UNSUPPORTED
```

### 3.3 回执与账本口径

- 每条回执：`id / ts / service / status / verified / amount_real / amount_estimated / error_code / prev_hash / receipt_hash / signature / idempotency_key`。
- `receipt_hash = sha256(prev_hash | id | ts | service_id | status | amount_real | amount_estimated | verified)`。
- `signature = HMAC-SHA256(local_signing_key, receipt_hash)`；签名密钥保存在 Vault 的 `ledger.signing_key`。
- 幂等键：`sha256(service_id | claim | local_date)`，仅对 `CLAIMED/ALREADY` 且 `verified=true` 生成；命中已有记录时新回执记 `DUPLICATE`，金额清零。
- **收益口径**：
  - 真实到账 = `status=CLAIMED and verified=1` 的 `amount_real`；
  - 估算 = `status=CLAIMED` 的 `amount_estimated`（未核验、或 `amount.kind=estimated`、或能力 `points_value`）；
  - `ALREADY` 不计新增收益，只用于状态与 Streak；
  - Streak 以“当天存在已核验的 CLAIMED/ALREADY 回执”为准，今天未运行不算断签。

## 4. 关键流程

### 4.1 领取（MCP / CLI / Web 共用）

1. 入口收到 `claim(ids?, dry_run?, confirm?)`。
2. 选能力：指定 ids 或全部启用项。
3. 策略校验：runtime 是否允许、是否在 Runner 白名单。
4. 密钥检查：`permissions.secrets` 中存在未配置项 → `SKIPPED`，不发请求。
5. 授权确认：首次运行或 `risk: medium/high` → 返回 `needs_confirmation` 与授权范围（域名、密钥、副作用、URL），`ApprovalService` 生成 6 位一次性确认码（内存只存 SHA-256），经桌面原生弹窗展示给人类，不执行。
6. 人类把确认码输入交互终端（CLI 同进程重试）或告知 MCP 助手（带 `approval_code` 重试），换取一次性、60 秒、绑定能力与权限指纹的 token 后执行：并发（默认 4）、每能力独立线程；`cloud` 通道仅允许 `risk: low` 且已有有效 consent 的能力。
7. 请求构造：模板渲染（`{{vault.x}}` 走 ACL、未知变量报错）→ 策略校验 URL/方法 → HttpClient。
8. 分类：`auth_expired` / 401/403 → AUTH_EXPIRED；`already` 规则或 `already_text` → ALREADY；3xx → REDIRECT_BLOCKED；429 → RATE_LIMITED；404/405 → SCHEMA_CHANGED；5xx → SERVER_ERROR；无 `assert.success` → UNVERIFIED；断言不满足 → ASSERTION_FAILED。
9. 断言命中后若配置 `verify`：执行核验请求（重试 1 次），不通过 → VERIFY_FAILED。
10. 金额提取：`amount.field` → `amount_real`（或 `estimated`）；未核验金额只进估算。
11. 账本记录（幂等 + 哈希链）→ 日志脱敏 → 通知策略（默认仅失败提醒）。

### 4.2 自愈编译

```text
失败且 error_code=SCHEMA_CHANGED
        │
        ▼
推导候选状态接口（/api/v2/status、/api/status 等）
        │ 用同一密钥/请求头 GET 探测
        ▼
识别状态 JSON（checked_in / signed / code=0 等）
        │
        ▼
生成候选 manifest：request.url → 同源 /claim
                  verify/status_request.url → 新状态接口
                  version + 1，记录 healed_from / healed_at
        │
        ▼
validate_manifest + 静态校验 → dry-run 状态查询
        │
        ▼
返回 diff 与候选（不落盘）
        │
   人工确认（--apply / 控制台弹窗 / API apply=true）
        ▼
写入用户能力目录 + 审计 heal.apply
```

自愈永远不会绕过人工确认；候选仍需重新领取验证。

### 4.3 导入（cURL）

`parse_curl` → 识别方法/URL/头/体 → 敏感头（Cookie/Authorization/Token 等）与 JSON 敏感字段抽入 Vault → 生成 `trust: local`、`needs_review: true` 的 manifest → lint 提示弱断言（默认只检查 HTTP 200/201）与缺少 verify → 用户复核后再启用。

## 5. 安全架构

| 资产 | 对手 | 控制 |
|---|---|---|
| Cookie / Token | 恶意能力 | 域名白名单 + 密钥 ACL + 未声明 key 拒绝加载 + lint 明文扫描 |
| Cookie / Token | 重定向劫持 | HttpClient 禁用重定向，3xx 直接失败 |
| 内网 / 云元数据 | SSRF | 默认拒绝本地/私网地址；`allow_local` 需显式声明并命中 hosts |
| 本机环境 | 恶意 command/python | `trust: local` + 本地 Runner + `allow_local_code` 显式开启；云端拒绝；子进程清空环境变量 |
| AI 生成的候选 | 提示词注入 | 候选必须经校验、dry-run 与人工确认；不静默启用 |
| 保险箱文件 | 拷走 / 篡改 | Windows DPAPI；其他平台 HMAC 完整性校验 |
| 账本 | 悄悄改数 | 哈希链 + HMAC 签名；`ledger --verify` |
| 本地 Web | CSRF / DNS Rebinding | 随机引导令牌换取 HttpOnly SameSite=Strict Cookie（页面源码不含令牌） + Host/Origin 校验 + 拒绝 OPTIONS + CSP + 无 CORS |
| 日志 / 错误 | 密钥泄露 | `redact()` 覆盖保险箱文件值、环境变量密钥、Bearer/JWT/API Key 模式 |

### 密钥存储

- **Windows**：`CryptProtectData`（附带固定熵），绑定当前用户与机器；文件拷走无法解密。
- **非 Windows**：优先环境变量 `SIGNPILOT_VAULT_KEY` 派生（PBKDF2-HMAC-SHA256）；否则在数据目录生成本机 `vault.key`（权限 0600）并打印提示。加密为 HMAC-SHA256 计数器流 + Encrypt-then-MAC。
- **环境变量注入**：`SIGNPILOT_SECRET_<KEY>`（key 非字母数字转 `_` 并大写）优先级高于本地文件，便于 CI / 云端最小化注入；脱敏同时覆盖环境变量值。

## 6. 数据模型（SQLite）

```sql
runs(seq, id, ts, date, service_id, service_name, action, status, message,
     verified, amount_real, amount_estimated, error_code, detail, duration_ms,
     runner, idempotency_key, prev_hash, receipt_hash, signature)
audits(seq, ts, actor, action, target, result, detail)
consents(capability_id PRIMARY KEY, granted_at, scopes)
meta(key PRIMARY KEY, value)          -- schema_version / receipt_head
```

- `runs` 唯一部分索引：`idempotency_key IS NOT NULL` 时唯一。
- `meta.receipt_head` 指向最新回执哈希，构成链头。

## 7. 接口与扩展点

- **新增能力**：写一个 manifest YAML；复杂场景可扩展 `app/compile_service.py` 的候选推导策略。
- **新增执行器**：实现 `runner="local|cloud|browser"` 的调度策略；当前 Runner 已对 `runner != local` 强制拒绝代码类能力。
- **新增通知渠道**：`infra/notify.py` 当前支持控制台与通用 Webhook；可按 URL 推断或扩展渠道。
- **云端同步（规划）**：控制面盲存加密信封；Runner 领取任务后仅解密该任务声明的最小密钥集合；回执签名回传合并。

## 8. 与 1.0 的对应关系

| 1.0 模块 | 2.0 位置 | 处理 |
|---|---|---|
| `engine.py` | `core/assertion.py` + `app/run_service.py` | 严格断言、去乐观判定、二次核验 |
| `runner.py` | `app/run_service.py` | 异常安全、授权确认、错误分类、幂等 |
| `storage.py` | `infra/storage.py` + `app/ledger_service.py` | 回执哈希链、真实/估算拆分 |
| `vault.py` / `crypto.py` | `infra/vault.py` + `infra/crypto.py` | 密钥 ACL、env 脱敏、DPAPI/HMAC 回退 |
| `registry.py` | `app/capability_service.py` | 停止加载公共 `.py`，manifest 校验 |
| `server.py` | `interfaces/http_api.py` | 只做路由与安全校验，业务迁入服务层 |
| `url_detector.py` / CDP | 规划接入 `app/compile_service.py` | 作为自愈编译器的浏览器探测后端 |
| `curl_import.py` | `app/import_service.py` | 保守断言 + lint 警告 |
| `app.py`（桌面） | 由 MCP / CLI / Web 取代 | 不再需要强制 GUI |
