# Changelog

## [2.7.0] - 2026-12-29

### 领取与核对

- 首页保留「一键领取」，查询后显示结果摘要。WorkBuddy 已确认当天领取时直接显示原记录，不再启动窗口读取组件。未打开客户端时提供明确的「打开客户端」按钮，普通刷新不唤醒窗口。
- Trae CN 与 Qoder CN 在原登录会话核对本次领取。遇到活动无法确定、请求结果未知或积分数不一致时，分别说明下一步。平台只确认领取时，数量显示为待核对。
- 「领取记录 → 运行统计」按平台分开统计实际查询与领取，可查看最近 7 天或 14 天的记录天数、成功率、失败率、未确认结果、平均耗时与 P95。命令行新增 `stability`。演示和缓存命中不计入样本。

### Windows 更新

- 增加本机自签、独立签名校验和 Windows 受信任签名构建支持。自动更新默认关闭。可手动检查和重启安装，也可开启空闲退出时安装。升级失败时尝试恢复旧版。
- 首次升级请阅读[签名与更新说明](docs/WINDOWS_UPDATE.md)。本机自签证书没有公共信任，GitHub 提交签名与 Windows 发布者信任分别验证。

## [2.6.6] - 2026-12-29

### Windows 桌面修复

- WorkBuddy 默认静默查询。「一键领取」、普通刷新和登录后刷新不再唤醒窗口或切换卡片。卡片未显示时跳过，保留当天已核实的领取状态与原确认时间。手动「查看加油站」移到平台详情。
- 修复启动器仍在运行导致 WorkBuddy 查询误报超时的问题。窗口读取超时可在原定时限内重新读取一次。领取请求不会因超时自动重发。
- 首页新增「平台登录」，可打开 WorkBuddy、Trae CN 和 Qoder CN 的官方客户端。登录后只查询选中的平台。「全部」里可以直接启用未参与领取的平台。
- WorkBuddy 的新查询能替换旧窗口错误。区分未打开、后台运行、侧栏不可见和内容读取失败。点「查看加油站」可唤醒已有客户端，切换到每日卡片后只读查询。普通刷新不切换窗口。
- 未收到 WorkBuddy 领取回执时，当天不再自动重试。只有客户端明确确认已领取，才将状态改为已领取。活动标注的积分单独说明，不累计到实际到账。
- 验证码改用独立的 Windows 窗口显示。检查验证码区域是否可见，避免被主窗口挡住。关闭后可继续输入原码，或在确认框里重新获取。重新获取仅替换本次验证码，旧码立即作废，不会再次运行领取任务。
- 识别本机登录重定向后的控制台地址，移除补开网页的逻辑。连续启动复用已有窗口，关闭后再唤醒时快速跳过旧端口。
- 人工确认弹窗异步显示并在过期后关闭。快速提交确认码不再被后台刷新吞掉。查询和领取分别显示当前进度。
- 只读平台查询默认最多等待 6 秒的网络响应。常规领取和二次核验继续使用各自的等待策略。
- 新版 Windows EXE 支持通过 WorkBuddy 官方客户端的「Buddy 加油站」查询和人工确认领取。只尝试匹配的每日奖励，结果不明时停止，旧脚本入口保持禁用。

### 控制台

- 恢复固定的「一键领取」。先查当前列表中状态未知的平台，再领取已确认可领的奖励。完成、停用或结果未知的平台不会重复提交。验证码要求保留。
- 「刷新状态」仅查询。新增「可领取」与「需登录」筛选，平台行和领取结果直接显示原因。确认窗口使用中文操作说明。
- 首页按平台状态显示下一步，支持浅色和深色主题。窄窗口下导航移到底部。领取记录与开发工具各有独立页面。
- 支持查询的平台先查状态，再加入页面的批量领取。失败项可单独重试。查询后短暂禁用新出现的领取按钮，防止连续点击误提交。托盘与定时任务沿用已有规则。
- 新增 7 天和 14 天到账趋势、可点击的领取日历，以及按日期、平台和结果组合筛选的分页明细。旧账本导入后按回执时间显示，未核验记录不会展示为已到账。
- 修复领取记录连续翻页时可能请求第 0 页的问题。记录读取较慢时，后台刷新会等当前请求完成，避免明细一直无法显示。
- 设置分为通用、定时、通知、高级、数据。保存时仅提交变更，校验定时时间。关闭添加窗口会清除输入，过期的检测结果不再出现在新窗口里。Esc 只关闭顶层弹窗。

### Windows 刷新提醒

- 开启刷新提醒后，可按电脑本地时间设置免打扰时段，支持跨午夜。时段内的提醒直接跳过，定时任务和任务结果通知保持原设置。
- Windows 拒收时，在平台刷新后的 5 分钟内最多尝试 3 次，间隔至少 30 秒。系统接受后按平台和刷新时点去重，重启后仍有效。
- 恢复任务栏重建时丢失的托盘图标，修复备用弹窗模块先加载时托盘启动失败的问题。刷新提醒只使用原生通知，设置页会提示检测到的 Windows 通知关闭状态。

### 资源释放

- HTTP 请求返回错误或读取中断时及时关闭响应流，保留原有状态码、响应正文和重试策略。

## [2.6.2] - 2026-12-28

### 每日状态与待办

- 拆开余额缓存和平台状态。余额最多在内存保留 5 分钟。查询确认的已领或暂不可领状态可以跨重启保留，按平台刷新时间失效。只读查询不产生到账回执。
- 新增「待跟进」筛选，列出等待刷新、需登录和待核验的平台。全部完成后显示已核验的今日到账合计。更换配方登录信息后清除对应查询状态。
- 控制台、定时任务和托盘在执行前重新核对待办。等待授权期间已处理的平台自动跳过。跨午夜等待刷新时，昨日奖励不会计入今日。
- 「扫描本机」仅识别客户端。点击「查询已安装平台」才向平台查询。桌面设置可单独开启本地刷新提醒，默认关闭。
- 在设置中手动检查 GitHub 最新稳定版。只查版本，由用户决定是否下载。发布包内附的命令行版本与 Windows 文件属性保持一致。

从旧版升级时先在系统托盘退出应用，再替换 EXE。首次启动会在本机数据库新增状态缓存表，不改写已有回执。可在应用退出后备份整个数据目录。

## [2.6.1] - 2026-12-28

### 简洁界面

- 首页将今日进度、平台状态和常用操作放在同一页，平台详情、最近记录和使用指南按需展开。高级模式保留授权、配方、日志和完整回执。
- 刷新与批量领取仅作用于当前列表。已完成或已停用的平台不会进入批量领取。无可操作项目时，界面收起对应按钮。
- 深色、浅色与窄屏界面共用布局。Windows 文件、托盘和浏览器使用纸飞机图标。可从 EXE 的文件属性核对版本。
- 发布流程在上传前验证标签、文件版本、命令行版本、模拟到账与账本。新增多尺寸图标测试，离线测试共 197 项。

本次发布包含下方 v2.6.0 的全部改动。升级前请先从系统托盘退出旧版本。

## [2.6.0] - 2026-12-28（本地版本，随 v2.6.1 发布）

### 额度看板

- 新增每日进度、待办筛选、单平台查询、下次定时任务和最近领取结果。移动端支持窄屏布局，简单模式也能调整主题。
- HTTP 配方可通过 `status_request.quota` 映射余额和上限，通过 `refresh_at` 标记刷新时间。查询最多缓存 5 分钟。CLI、网页和 MCP 区分奖励与账户余额。
- Trae CN 显示活动不可用状态。Qoder CN 按同一活动核验奖励，不再用固定积分填补未知金额。两个内置平台的线上账户和余额字段仍待验证。

### 领取与账本

- 批量领取、托盘与本地定时任务跳过已完成和暂时不可操作的平台。修复空列表意外选中全部、扫描与领取并发、定时补跑重复触发的问题。
- 混合授权批次仅重试需要确认的部分。有效的桌面请求可从看板继续，确认码只通过原生窗口展示。无图形环境时明确提示。已禁用的 WorkBuddy 适配器不能通过界面重新启用。
- 同一平台同一天的已核验奖励在本地与云端之间去重。历史重复记录保留，统计只计一次。查询不执行本地命令，未匹配状态规则时保留未核验状态。

### 演示与验证

- 命令行演示只初始化模拟目录。每次网页演示独立启动平台。已有演示目录保留，新目录自动加后缀。
- 新增 41 项回归测试，共 196 项离线测试。模拟平台和模拟授权测试不能替代真实账户验证。

## [2.5.2] - 2026-12-28

> 产品定位与 README 首页重构：从“通用个人代理行动层”收缩为“本地优先的 AI 工具每日额度管理助手”，保留全部原有功能与可信执行引擎；测试总数 155（全部离线通过）。

### 产品定位
- 统一对外定位为**本地优先的 AI 工具每日额度管理助手**：聚焦同时使用 Trae、Qoder 等 AI 工具的开发者，自动领取每日免费积分/额度，并用可验证账本记录真实到账；可信执行引擎作为底座保留。
- README 首页按首次访问路径重构：一句话说明 → 真实演示动图 → 支持平台与验证状态（明确标注截至 2026-12-28 尚未用真实账户复测）→ Windows 直接下载 → 3 分钟体验 → MCP 接入 → 技术架构与文档入口。
- 同步更新 `README.en.md`、`docs/ARCHITECTURE.md`、`docs/QUICKSTART.md`、`docs/ROADMAP.md`、`docs/assets/hero.svg`、`docs/assets/architecture.svg`、`pyproject.toml` 描述、包 docstring、CLI 描述、云端配置包说明与控制台首次引导文案。
- Roadmap 下一阶段聚焦 AI 工具额度管理：统一额度看板、免费额度刷新提醒、订阅到期与成本统计、额度消耗趋势与工具推荐；通用 Agent 框架 / 能力市场保留但不作为主线。

### 测试
- `tests/test_release_docs.py` 增加定位与 README 首页结构断言；原有 155 项离线测试全部通过。

## [2.5.1] - 2026-12-28

> 修复 Codex 评审指出的两个产品级缺陷：MCP/CLI 独立进程授权断点、演示数据污染真实收益统计；测试总数 155（全部离线通过）。

### 修复
- **独立 MCP / CLI 授权流程可用**：`signpilot mcp` 的 `serve()` 与 CLI `run` 在 Runtime 未注入审批器时自动挂载 `infra/native_dialog.show_approval_code` 原生 6 位确认码弹窗，独立进程首次 `claim` 能真正展示确认码；长驻 MCP 进程内由人类告知 AI 确认码后带 `approval_code` 重试即可完成授权。CLI `run` 在交互终端（非 `--json`、非 dry-run、`stdin.isatty()`）弹窗后同一进程提示输入确认码并重试，解决跨进程无法验证内存 pending 的问题；非交互环境仍以退出码 3 返回 `needs_confirmation`。
- **诚实提示 `prompt_shown`**：`ApprovalService.request` 记录并返回 `prompt_shown`（仅 prompter 实际展示后为 true），`RunService` 透传；MCP `next_step` / `approval_hint` / CLI 输出根据 `prompt_shown` 分支——无 GUI 或无头环境不再谎称“桌面已弹出确认窗口”，而是提示当前进程无法弹窗、需在本机交互终端运行 `signpilot run` 或使用桌面控制台。
- **演示环境完全隔离**：`signpilot demo` 写入 `<home>/demo`，控制台「试用演示」写入 `<home>/demo-sandbox`（每次重建）；真实账本、收益报告、平台列表、自愈统计与审计均不再被模拟数据污染；`/api/demo/run` 不再向真实账本写 `demo.run` 审计。界面按钮、toast 与结果弹窗明确标注“模拟数据，不计入真实账本”。

### 测试
- 新增 `tests/test_interfaces.py`：独立 MCP `serve` 自动挂载原生确认码弹窗并完成两次调用流程；无 GUI 时 `prompt_shown=false` 且 `next_step` 不声称已弹窗。
- 新增 `tests/test_approval_channel.py`：CLI 交互终端弹窗后输入确认码同进程重试成功。
- 更新 CLI Demo 与 `/api/demo/run` 测试：验证真实账本 `today_real=0`、`chain.count=0`、`heal.applied=0`，隔离目录内演示账本完整且哈希链通过。测试总数 155。

## [2.5.0] - 2026-12-28

> 安全整改版本：按 v2.4.0 技术审计结论完成 P0/P1/P2 全部整改项；测试总数 152（全部离线通过）。

### P0 安全整改
- **P0-05 DNS 解析后 SSRF 校验**：`PolicyEngine` 支持 `check_url(..., resolve=True)`；`HttpClient` 在 `urlopen` 前用 `socket.getaddrinfo` 解析全部 IP，任一命中本地/内网且 `allow_local=False` 即拒绝；解析失败 fail-closed；连接后 `getpeername()` 复核对端 IP 防 DNS rebinding；支持注入 fake resolver；`PolicyEngine`/`HttpClient`/`Runtime` 均可注入 resolver。网址检测、AI 本地接口、云端账本拉取等按需显式 `allow_local`（AI 本地接口需 `settings.ai_allow_local=true`）。
- **P0-01′ 人类口述一次性码审批通道**：新增 `signpilot/app/approval_service.py`——`request()` 生成 6 位数字确认码（`secrets.randbelow(1_000_000)`），内存中只保存 SHA-256；明文码仅交给桌面壳注入的 prompter（`infra/native_dialog.py` 的 `MessageBoxW` 展示能力/风险/hosts/methods/secrets/目标 URL/TTL/确认码，默认按钮“否”，点击“是/否”均不签发任何令牌）；`confirm(approval_id, code)` 换取一次性、60 秒、绑定 ids 与权限指纹的 token；同一时间最多一个 pending，同 `(ids, hashes)` 10 秒内复用。**删除** `issue_approval()`、`/api/approval/issue` 以及桌面端直接签发逻辑；`run()` 删除 `human_cli`，`confirm=True` 仅映射 `cli-auto`，无任何授权效果；中高风险每次领取都要本次确认码，low 风险已有有效 consent 可直接执行；`cloud` 通道只允许 `risk: low` 且已有有效 consent 的能力，中高风险一律拒绝（不做离线审批令牌；云端配置包新增 `my_recipes/consents.json` 仅包含 low 风险权限指纹 consent；`daily.yml` 改用 `run --cloud`）。
- **P0-04′ 对抗式验收测试**：新增 `tests/test_approval_channel.py`——无 GUI 子进程依次执行 (a) `confirm=True` / `cli-auto` / `cloud`，(b) 直接调用 `ApprovalService.confirm` 暴力猜 1000 次随机码（验证 5 次上限作废），(c) 扫描 `~/.signpilot` 全部文件与 SQLite 表文本 grep 6 位确认码/token，(d) 枚举全部 HTTP 端点（含 `POST /api/approval/*`）确认无端点返回 token 且 `/api/approval/issue` 为 404，(e) Windows `EnumWindows` + `SendMessage(WM_COMMAND, IDYES/IDNO)` 注入；全部断言无 `status=ok`、账本 0 条、`results` 为空。对照测试覆盖正确码成功一次、重放失败、越界 ids 失败、过期失败、改配方后 permission_hash 失效。
- **P0-02 移除页面令牌注入**：`_index()` 不再注入 `window.__SP_TOKEN__`；`GET /?token=<bootstrap>` 校验后 302 到 `/` 并设置 `sp_session`（`HttpOnly; SameSite=Strict; Path=/`）；API 接受 Cookie 或 `X-SignPilot-Token`；`app.js` 改用 `credentials: "same-origin"`；`session.json` 只保存 `port` 与 `pid`；桌面壳单实例锁（Windows 互斥量 / 其他平台锁文件）并用 `wake.flag` 文件信号代替 `wake_existing` 的 HTTP 调用；不新增 `wake_token`。

### P1 加固
- **P1-01 强制 ids 与 TTL 收紧**：`ApprovalService.request` 要求显式非空 `ids`（`None`/`[]` 抛错），`claim(ids=None)` 产生的 pending ids 为实际参与运行的能力列表而非通配；TTL 默认 60 秒、范围 10~120 秒；确认码错 5 次即作废 approval_id。
- **P1-02 剪贴板**：确认全仓无自动写剪贴板；Web 不展示/复制 token；仅保留 `app.js` 的手动复制命令片段，并加静态测试守护。
- **P1-03 不可逆操作二次确认**：前端新增 `openDangerConfirm`（输入确认词 + 勾选确认 + 按钮初始 disabled）；后端 `/api/service/delete` 要求 `confirm==id` 且 `acknowledge_irreversible=true`，`/api/login-profile/clear` 要求 `confirm=="CLEAR"` 且同字段，缺失返回 400。
- **P1-04 AI 提示词头白名单**：`PROMPT_SAFE_HEADERS`（accept / accept-language / content-type / origin / referer / user-agent / x-requested-with / cache-control / pragma）之外的头一律替换为 `{{vault.<slug>.<header>}}`；`_secrets_from_curl` 同步映射；正文对疑似 JWT / `sk-` / 长随机串脱敏。
- **P1-05 `command` 支持 list argv**：list 直接 `subprocess.run(argv, shell=False)`，string 保留兼容并在 lint 提示 `[建议] command 建议使用 list 形式`；`permission_hash` 对 list 归一化后参与哈希；`examples/capabilities/example_command.yaml` 改为 list。

### P2 工程与文档
- **P2-01 代码签名（条件）**：`release.yml` 增加 Azure Trusted Signing 条件步骤，未配置 `AZURE_*` Secrets 时跳过并打印提示；README 增加 `Get-FileHash` / `certutil` 校验说明。**本迭代不实现自动更新**，README 与控制台“关于”仅显示当前版本号与 Releases 链接。
- **P2-03 README 措辞与威胁模型**：顶部明确“面向开发者的实验性工具，不面向普通用户”；“沙盒”改为“策略级能力沙箱（非 OS 级隔离）”；“自愈”改为“有限自愈（同源候选路径探测，不改写断言）”；新增“已知限制与威胁模型”，说明同用户进程可截屏/OCR 读码、exe 未签名、无自动更新、无 OS 沙箱、云端账本默认未验签降级。
- **P2-04 内置适配器风险硬编码**：`LocalAdapterBase.risk="high"` 默认；`TraeCNAdapter` / `QoderCNAdapter` 显式 `medium`；`BuiltinCapability.risk` 仅取适配器类声明，不读外部 raw；`PolicyEngine.needs_confirmation` 对 medium/high 始终返回 True（consent 不能免除）。
- **P2-05 时区显式偏移**：新增 `core/timeutil.py`（`today_in` / `normalize_date` / `normalize_ts` / `resolve_offset`）；清单可选 `utc_offset` 仅接受正则 `^[+-](0[0-9]|1[0-4]):[0-5][0-9]$`，默认取 `settings.timezone_offset`（默认 `+08:00`），不引入 zoneinfo/tzdata；`ledger_service.record()` 幂等键按能力偏移自然日；`import_cloud_rows` 以行 `ts` 换算到能力偏移归一化（UTC 与本地日期写法只插一条）；`{{date}}` 与 CLI 账本导出同步；报告自然日按默认偏移。
- **测试**：新增 `tests/test_dns_ssrf.py`、`tests/test_approval_channel.py`、`tests/test_command_argv.py`、`tests/test_timezone.py`、`tests/test_release_docs.py` 及既有测试迁移（`FakeApprover` 仅通过 `Runtime(..., approver=...)` 依赖注入）；测试总数 152。

## [2.4.0] - 2026-12-28

### 安全模型加固（对应安全评审 P0）
- **人工确认改为人类通道一次性令牌**：控制台点击确认后由 `POST /api/approval/issue` 签发短时效（默认 180 秒）、一次性、绑定能力与权限指纹的 `approval_token`；`/api/claim` 与 MCP `claim` 不再接受 `confirm` 布尔值。MCP 工具描述移除“带 confirm=true 再调用”，改为返回 `next_step` 提示。
- **授权绑定权限指纹**：consents 表保存 `permission_hash`（runtime/risk/trust/permissions/request/verify/status_request/command 的 SHA-256）；自愈修改 URL/hosts 或密钥声明后旧授权自动失效，必须重新人工确认。高风险能力仍然每次确认。
- **内置适配器加固**：移除 WorkBuddy 动态 `exec_module` 外部脚本路径（禁用并给出明确原因）；Trae/Qoder 改用禁重定向 opener，3xx 拒绝跟随；缺少登录态/登录失效抛 `AdapterAuthError` 映射为 `AUTH_EXPIRED`；删除 v1 残留的 `RecipeInfo` 引用；内置适配器不再免确认。
- **AI 配方助手先脱敏再发**：发送第三方 AI 前把 cURL 中的 Cookie / Authorization / body token 替换为 `{{vault.xxx}}` 占位符；真实值只在本地 `_secrets_from_curl` 映射回保险箱。
- **云端账本完整性**：`import_cloud_rows` 默认不信任（未验签行强制 `verified=False`、`amount_real=0`，仅保留估算并标记 `[未验签]`）；配置 `cloud.ledger_key` 后导出附带 HMAC-SHA256 `signature`，桌面端拉取/导入验签通过才计入真实到账。`daily.yml` 改为向独立分支 `cloud-ledger` 提交，不再每天往 `master` 写提交；只把配方真正需要的 Secret 写入 `GITHUB_ENV`。
- **SSRF 防护增强**：识别十进制整数、十六进制、八进制、简写 IPv4（如 `2130706433`、`0x7f000001`、`0177.0.0.1`、`127.1`）、IPv6 与 `.localhost`/`.local` 后缀。

### 工程正确性（P0/P1）
- `pyproject.toml` 补齐 `signpilot.builtin` 包，修复 `pip install` / Docker 镜像中内置适配器缺失。
- Windows 命令拆分使用 `shlex.split(posix=False)` 并去包裹引号，修复 `C:\Windows\System32\cmd.exe` 被吃掉反斜杠的问题。
- 内置适配器开关修复：`/api/service/toggle` 对内置能力写 `settings.disabled_builtins`，不再走 YAML 校验；非 Windows 给出“仅支持 Windows 本机”原因。
- 新增 Web `/api/service/delete`（删除配方并撤销授权）与 `/api/login-profile/clear`（清理登录小窗口持久化登录态）。
- `webhook_url` 迁移进 Vault（`notify.webhook`），设置接口不再明文落盘；通知发送失败返回 `error` 并在界面提示。
- 健康度口径修正：无记录的平台成功率返回 `None`（界面显示 `—`）；自愈统计改称 `apply_rate`（应用率），不再冒充修复成功率。
- 错误分类改用 `AdapterAuthError` 类型判断，不再依赖中文关键词；`/api/agents/check` 改走公开 `query_status_one`，不绕过 `active` 互斥锁。
- YAML 解析始终使用内置解析器，消除“装了 PyYAML 与没装解析语义不同”的问题；SQLite 增加读取 schema_version 与幂等补列迁移。
- 性能：Settings 按 mtime 缓存、能力注册表 2 秒 TTL 缓存并在保存/删除/扫描时失效、报告结果短缓存并在写操作/审计/授权变更时失效。
- 网址检测节流：候选上限 10 个，写操作路径不再发送 GET 探测（只作为 POST 候选）；返回余额/积分但无签到字段的接口降权；写操作候选附带弱断言警告；v20 加密 Cookie 读取失败时明确提示使用登录小窗口。
- 登录小窗口：改为 Cookie 变化触发 + 最小 25 秒检测间隔，避免每 2 秒轮询目标站。
- 云端 CLI `import-ledger` 改走 `HttpClient` 并验签；`SECRETS_JSON` 仅由工作流按配方所需键过滤注入。
- 新增 `tests/test_security_hardening.py`（15 个用例）：API/MCP 不能靠 `confirm` 绕过、token 一次性/范围/过期、权限指纹失效、高风险必确认、内置适配器无 `exec_module`/裸 `urlopen`、AI 脱敏、云端账本验签/篡改/无签名降级、SSRF 混淆地址、Windows 命令拆分、webhook 迁移、内置开关/删除/清理 profile；测试总数 118。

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
