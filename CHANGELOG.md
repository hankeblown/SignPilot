# Changelog

## [2.0.0] - 2026-12-28

### 重新定位
- 从「多平台签到桌面应用」升级为「本地优先的个人代理行动层」：MCP Server 成为第一入口，CLI 与 Web 控制台共用同一套领域引擎。

### 新增
- **MCP Server（stdio）**：`list_services` / `check_status` / `claim` / `vault_status` / `explain_failure` / `report`，带授权确认流。
- **能力 Manifest v1**：域名/方法/密钥/副作用/runtime 权限声明，静态校验与安全 lint。
- **策略引擎**：域名与方法白名单、SSRF 防护（默认拒绝本地/私网）、runtime 约束、高风险能力每次确认。
- **Vault 密钥 ACL**：`vault.get_for(cap, key)` 只允许读取 manifest 声明的 key；环境变量注入同样参与脱敏。
- **严格断言 DSL**：`all/any/not`、`http_in`、`field + equals/in/contains/truthy/exists`；类型严格比较。
- **二次核验与收益口径**：真实到账与估算严格拆分；未核验金额只进估算；无断言不记成功。
- **证据账本**：回执哈希链 + HMAC 签名；幂等键去重（同日重复记 `DUPLICATE`）；`ledger --verify`。
- **自愈编译器 MVP**：失败分类 `SCHEMA_CHANGED` → 候选探测 → dry-run → 人工确认应用。
- **本地 Web 控制台**：看板、热力图、价值报告、授权与审计、实时日志、自愈弹窗、深色主题。
- **一键 Demo 与演示平台**：无需真实账号演示失败 → 自愈 → 领取 → 幂等 → 账本。
- **cURL 导入**：敏感值自动入保险箱，生成带 `needs_review` 与弱断言警告的 manifest。
- **59 个离线测试** + GitHub Actions 多平台 CI。

### 安全修复（相对 1.0）
- 公共能力目录不再加载 `.py`；`command`/`python` 能力仅本地 + `trust: local` + 显式 opt-in，云端拒绝。
- 云端/本地脱敏覆盖环境变量密钥；修复环境变量注入时 `redact()` 失效的问题。
- HTTP 客户端禁用重定向，避免跨域 302 泄露 Cookie/Authorization。
- 运行器异常时保证释放运行锁；支持取消标记；错误分类化。
- 本地 Web API 增加令牌、Host/Origin 校验、CSP 与无 CORS。
- 非 Windows 保险箱不再使用硬编码默认口令，改为 0600 本机密钥文件并提示。
- 修复 CLI 每次运行重复发送通知的问题。

### 已知限制
- 自愈编译器目前覆盖 HTTP 能力与同源候选接口。
- 云端 Runner、端到端加密同步、能力签名市场在路线图中。
- 浏览器登录小窗口（CDP）尚未接入自愈编译器。
