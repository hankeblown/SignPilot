# Changelog

## [2.2.0] - 2026-12-28

### 补齐最后三项能力（AI 配方助手 / 领完自动退出 / 云端账本回传）
- **AI 配方助手**：高级模式「添加平台 → AI 配方助手」，接入任意 OpenAI 兼容 `/chat/completions` 接口，根据 cURL 或一句话描述生成合规的 v2 manifest；未配置 AI 接口时自动降级为本地 cURL 规则解析。
  - 安全兜底：强制 `runtime: http`（拒绝 command/python）、`permissions.network.hosts` 只保留目标域名、`secrets` 由 `{{vault.xxx}}` 引用推导、拒绝包含明文敏感头的输出、保存前走 manifest 校验与 lint；预览与保存分离（10 分钟一次性 token）。
  - 设置里新增 AI Base URL / 模型 / API Key（存保险箱 `ai.key`）；也可用环境变量 `OPENAI_API_KEY`。
- **领完自动退出**：高级设置新增「领完后自动退出（桌面模式）」，桌面壳在全部任务成功且无待确认项时按 `exit_delay_ms` 倒计时退出；失败或有待确认项时保持运行。
- **云端账本回传**：`daily.yml` 增加 `--ledger-out .signpilot-cloud/ledger-export.json`，上传 artifact 并把快照提交到 `cloud-ledger/latest.json`；桌面端 `signpilot import-ledger <路径或 URL>` 或高级设置「导入云端账本」幂等合并进本地账本、纳入哈希链，热力图与价值报告可统计云端领取。
- 测试增至 90 个（新增 AI 助手、自动退出判定、云端账本导入/导出与 API 用例）。

## [2.1.2] - 2026-12-28

### 找回「扫描本机 AI 工具」与云端能力（不阉割功能）
- **扫描本机 AI 工具**：恢复 v1 的本机扫描器——自动识别 WorkBuddy、Trae CN、Qoder CN、CodeBuddy、Cursor、Windsurf、Kiro、VS Code、Claude Code 以及 Cline / Roo Code / Continue / 通义灵码等扩展；内置支持的平台自动只读查询今日状态并可一键领取，未内置的提供「自动检测」跳转网址检测。
- 控制台「我的平台」新增「扫描本机」按钮与扫描结果弹窗（`?modal=agents` 深链）；简单模式只显示人话状态，高级模式额外展示识别依据。
- **云端 GitHub Actions 回归**：恢复 `.github/workflows/daily.yml`（每日北京时间 08:10 运行、失败自动建/追加去重 Issue）；CLI 支持 `SECRETS_JSON` 自动注入为 `SIGNPILOT_SECRET_*`、`--recipe-dir` 与自动扫描 `my_recipes/`；通知支持 `NOTIFY_MODE` 环境变量。
- 新增 `my_recipes/` 目录；导出云端配置包后可直接上传运行。
- 测试增至 81 个（新增本机扫描、扫描/查询 API、云端配置包往返、SECRETS_JSON 注入、daily.yml 校验）。

## [2.1.1] - 2026-12-28

### 界面重设计（极简主义 · 双模式）
- **默认简单模式**：只保留「今日/累计/连续」3 个核心数字、平台列表（一句人话状态 + 领取/填入密钥）、最近 5 条记录；移除 Hero 大标题、光晕、渐变、6 个统计卡片、技术徽章与账本表格。
- **一键高级模式**：顶栏「简单 / 高级」分段开关（无刷新、localStorage 记忆、支持 `?mode=advanced`）；高级模式展示信任/风险标签、id·runtime·hosts、查状态/自愈/YAML、完整账本、热力图、价值报告、授权审计、运行日志与开发者入口（MCP 配置 / CLI 一键复制）。
- **视觉系统收敛**：3 个颜色家族（中性 / 品牌绿 / 警示红）、3 级字体（18 / 14 / 12px）、统一按钮/输入框/开关/标签；支持浅色与深色主题（主题移入设置）。
- **人话文案**：简单模式把 DUPLICATE / 错误码翻译为「今天已领取过」「平台接口有变化，可切到高级模式修复」等；重复记录在简单视图过滤。
- 新增 `/api/capability/yaml` 只读接口；新增 `docs/UI_DESIGN.md` 完整界面优化方案与前后验收标准。
- 截图更新：`dashboard.png`（简单）、`dashboard-advanced.png`（高级）、`dashboard-dark.png`、`add-platform.png`、`settings.png`。

## [2.1.0] - 2026-12-28

### 桌面应用体验（找回 1.0 的功能）
- **桌面壳**：双击 `SignPilot.exe` 不再弹黑窗——自动隐藏控制台、启动本地服务、用系统 Edge `--app` 打开无地址栏独立窗口，右下角系统托盘常驻（立即领取 / 打开主界面 / 彻底退出）。
- **单实例与唤醒**：重复双击不会开第二个实例，而是唤醒已有实例弹出主窗口；关闭窗口不会退出，继续在托盘后台运行。
- **后台定时**：多时间点定时（如 `08:30, 12:00, 20:00`）、错过时间只补跑最近一次、定时状态持久化。
- **开机自启**：一键写入 HKCU Run（`--background` 静默启动）。
- **桌面通知**：托盘气泡 + 右下角置顶提醒弹窗；支持 Bark / Server 酱 / 企业微信 / 飞书 / 自定义 Webhook 与四种通知策略。

### 平台接入能力回归
- **内置本机适配器**：WorkBuddy、Trae CN、Qoder CN 免设置直接领（只读本机登录态，无需填 Cookie，自动二次核验）。
- **网址自动检测**：粘贴网址 → 读取该站 Cookie（或弹出独立登录小窗口扫码）→ 分析页面/JS → 发现签到接口 → 生成带权限声明的候选 manifest（只做只读探测，不自动 POST 试领）。
- **登录小窗口**：独立 Edge profile + 官方 DevTools 协议读取 Cookie（含 HttpOnly），不碰个人浏览器，检测完成自动关闭。
- **cURL 导入**：控制台「添加平台」一键导入，敏感值自动进保险箱。
- **云端配置包**：一键生成 zip（能力 YAML + 操作步骤 + GitHub Secret 名称清单）与公开能力包 JSON。

### Web 控制台升级
- 「填入密钥」弹窗：缺密钥的平台卡片直接提示，粘贴即加密保存。
- 「添加平台」弹窗：网址检测 / 登录小窗口 / cURL 导入三种方式。
- 「设置」弹窗：定时、通知、开机自启、本地代码能力开关、云端配置包与导出。
- 支持 `?theme=dark` 与 `?modal=add|settings` 深链参数。

### 其它
- 版本号 2.1.0；测试增至 76 个（新增调度器、自启、内置适配器、URL 检测、导出、通知渠道与新 API 用例）。
- `SignPilot.exe` 重新打包（约 7.7 MB），内置桌面壳与新模块。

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
