# Changelog

## [2.3.1] - 2026-12-28

### CI / 跨平台修复
- **内置 YAML 解析器修复**：支持流式集合中的未加引号标量（如 `[GET, POST]`、`{ http_in: [200], field: code, equals: 0, strict: true }`）。此前无 PyYAML 环境（CI / 精简 Python）会把这些值解析成字符串，导致示例校验与手工 YAML 配方失败。
- **Linux/macOS 导入修复**：新增 `core/wincompat.py`，在非 Windows 平台提供 `ctypes.wintypes` / `WINFUNCTYPE` 兼容替身，修复 Ubuntu 下导入 `crypto` / `tray` / `desktop` 时的 ImportError。
- **CI 矩阵**：Ubuntu 最新镜像不再提供 Python 3.9，矩阵调整为 3.10 / 3.12；Release 工作流测试步骤补充 `PYTHONUTF8=1`，避免 Windows runner 控制台编码问题。
- 新增 YAML 内置解析器回归测试（含示例文件与 dump→parse 往返）与 wincompat 导入测试；测试增至 103 个（在 Python 3.9 与无 PyYAML 的 Python 3.12 下均通过）。

## [2.3.0] - 2026-12-28

### 让差异化可被 60 秒看见（P0）
- **演示动图**：`docs/assets/demo.gif`（由 `scripts/make_demo_gif.py` 从真实界面截图生成）置顶 README。
- **控制台「试用演示」**：一键在运行中的实例里跑完 失败 → 自愈 → 领取 → 幂等 → 哈希链校验（`POST /api/demo/run`），无需碰命令行。
- **安全演示**：高级设置里一键验证策略引擎拦截 6 类恶意场景（越权密钥、未声明域名外发、明文 Cookie、明文 Bearer、command 能力、SSRF），不发送任何真实请求（`POST /api/security/demo`）。
- **Release 自动化**：`.github/workflows/release.yml`（推送 `v*` 标签自动跑测试、构建 exe、生成 `SHA256SUMS.txt`、发布 GitHub Release；配置 `PYPI_API_TOKEN` 后自动发布 PyPI）。

### 留存闭环（P1）
- **首次引导 3 步**：扫描本机 → 添加平台/填入登录信息 → 一键领取并开定时（首次打开显示，可关闭并记忆）。
- **价值换算与回本率**：设置「每 ¥1 对应积分」「每月订阅成本」；简单模式显示近 30 天捕获 ≈ ¥X，高级模式价值报告显示回本率。
- **到期提醒**：能力 manifest 支持可选 `expires_at` / `redeem_note`，14 天内到期在平台卡片显示「N 天后到期」。
- **云端账本自动同步**：设置云端账本地址（GitHub Raw URL 或本地路径），桌面壳后台定时拉取并幂等合并；设置里可手动「拉取并合并」（`POST /api/ledger/pull`）。
- **健康度与自愈统计**：报告新增每平台成功率、自愈候选/应用次数与成功率，高级模式平台卡片与价值报告展示。
- **录制回放契约测试**：`tests/test_p0p1p2.py` 的 ReplayServer 模式，用录制响应验证 manifest 断言与核验链路。

### 工程与生态（P2）
- **跨平台增强**：登录小窗口与桌面独立窗口在 Edge 不可用时自动回退 Chrome；托盘/通知在非 Windows 平台安全跳过。
- **`signpilot doctor --bundle`**：生成脱敏诊断包 zip（系统信息、能力、账本校验、最近记录与审计，不含密钥明文）。
- **Dockerfile / .dockerignore**：容器内运行 CLI / 定时 / 云端任务。
- **PR 配方检查**：`.github/workflows/recipes.yml` 对变更的 YAML 配方自动 lint。
- **测试与加固**：加密 KAT（PBKDF2 + HMAC-SHA256 keystream / Encrypt-then-MAC）与篡改/错误口令向量；curl / manifest 模糊测试；诊断包脱敏校验；总计 101 个离线测试。
- 说明：exe 代码签名需要你的代码签名证书（工作流已预留发布入口，未内置证书）；真实平台适配器需基于真实账号与接口调研，本轮提供契约回放框架与健康度指标。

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
