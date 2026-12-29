<p align="center">
  <img src="docs/assets/hero.svg" alt="SignPilot — 本地优先的 AI 工具每日额度管理助手" width="100%" />
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="#"><img alt="Zero runtime dependencies" src="https://img.shields.io/badge/runtime%20deps-0-10b981"></a>
  <a href="#mcp-server"><img alt="MCP Native" src="https://img.shields.io/badge/MCP-native-0f172a"></a>
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/License-MIT-yellow"></a>
  <a href="#测试与质量"><img alt="Tests" src="https://img.shields.io/badge/offline%20tests-318-10b981"></a>
  <a href="https://github.com/hankeblown/SignPilot/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/hankeblown/SignPilot"></a>
</p>

<p align="center">
  <b>集中查看 AI 工具的每日奖励、剩余额度和领取记录。核对待办后，再决定领取哪些奖励。</b><br/>
  本地优先 · 密钥只存本机 · 6 位确认码人工授权 · 有限自愈 · 哈希链账本 · MCP 可选接入
</p>

<p align="center">
  <a href="https://github.com/hankeblown/SignPilot/releases/latest"><b>下载 Windows 版（SignPilot.exe）</b></a> ·
  <a href="#3-分钟体验">3 分钟体验</a> ·
  <a href="#支持平台与验证状态">支持平台</a> ·
  <a href="#接入-ai-助手mcp">接入 MCP</a> ·
  <a href="#技术架构与文档">技术架构</a> ·
  <a href="README.en.md">English</a>
</p>

> **SignPilot v2.6.6**提供「今日概览」「领取记录」「开发工具」三个页面。日常操作可以在界面完成，新用户可先试用隔离演示。真实领取前请核对平台和权限。添加自定义配方需要理解它会访问哪些网站、使用哪些密钥。
>
> **Windows v2.6.6** 支持平台登录、一键领取和 WorkBuddy 静默查询。SignPilot 仍是**面向开发者的实验性工具，不面向普通用户**。[下载与校验值](https://github.com/hankeblown/SignPilot/releases/tag/v2.6.6) · [更新记录](CHANGELOG.md)

---

## 它解决什么问题

如果你同时使用 Trae、Qoder 等 AI 编程工具，每天可能都有免费积分、Credits 或每日奖励可以领。它们通常分散在各个客户端里：手动签到费时间，忘了就过期；把 Cookie 交给第三方服务器又有账号风险。

SignPilot 在你的电脑上做三件事：

1. **查状态。** 在「今日概览」查看今日进度、上次领取和平台刷新时间。只有接口明确提供余额时才显示数值，查不到时显示「未获取」。
2. **处理待办。** 可以逐个平台领取，也可以批量处理。首次授权和每次中高风险领取都需要桌面验证码。新版 Windows 桌面端若未显示弹窗，可点「重新获取验证码」。旧码立即失效，重新获取不会执行领取。定时执行同样遵守授权规则。
3. **核对到账。** 看板分开显示已核验奖励和账户余额。在「领取记录」点选日期、搜索平台或筛选失败记录，展开后可查看说明与单独列示的估算值。

**它不做什么**：不卖 Cookie、不共享账号、不做多账号刷分、不绕过验证码；也不承诺覆盖所有 AI 工具——当前内置平台与验证状态见下表，其他平台需要你通过 cURL、网址检测或登录小窗口自行添加。

---

## 真实使用效果

<p align="center"><img src="docs/assets/dashboard.png" alt="SignPilot 今日概览，一键领取、刷新状态和三个模拟平台" width="96%" /></p>
<p align="center"><sub><a href="docs/assets/dashboard-dark.png">深色主题</a> · <a href="docs/assets/dashboard-mobile.png">窄屏界面</a> · <a href="docs/assets/dashboard-advanced.png">领取记录</a> · <a href="docs/assets/daily-board.png">模拟到账</a></sub></p>

> [新版界面说明](docs/UI_DESIGN.md)和截图对应Windows v2.6.6。示例使用独立测试目录，未连接真实账户。运行 `SignPilot.exe demo --open` 可查看两笔模拟奖励，合计 25 分。只有积分站提供余额。模拟数据**不计入真实账本**。

---

## 支持平台与验证状态

| 平台 | 能做什么 | 授权与风险 | 验证状态（截至 2026-12-29） |
|---|---|---|---|
| **Trae CN** | 读取本机登录态，每日签到积分，支持状态查询与二次核验 | 中风险：每次领取都需桌面弹窗 6 位确认码 | 支持活动状态查询，线上领取仍需验证 |
| **Qoder CN** | 本机活动状态和领取。适配器参考每天 10:00（UTC+8），以平台实际活动为准 | 中风险，每次确认 | 模拟响应覆盖活动匹配和金额核验，线上领取仍需验证 |
| **WorkBuddy** | 新构建的 Windows 桌面 EXE 可识别已打开的「Buddy 加油站」每日卡片 | 高风险，每次领取都要人工确认 | 客户端 5.13.2 已实测查询。领取流程通过模拟窗口测试，尚未用新版 EXE 验证真实领取 |
| **任意 HTTP 平台** | cURL 导入、网址自动检测、登录小窗口；可接入云端托管 | 按你声明的权限与风险执行 | 自行添加，取决于目标站点当前接口 |
| **Demo 积分站 / 阅读站** | 模拟余额、缺失余额、接口变更和重复领取 | 仅在本机模拟，独立数据目录 | 离线测试覆盖 |

> 内置适配器依赖本机客户端与其接口，平台改版可能使适配失效。**截至 2026-12-28，Trae CN / Qoder CN 尚未使用真实账户复测线上领取**。这两个适配器查询活动状态，不提供账户总余额。

---

## 3 分钟体验

### Windows 直接下载

[下载最新版 SignPilot.exe](https://github.com/hankeblown/SignPilot/releases/latest/download/SignPilot.exe) · [下载 SHA256SUMS.txt](https://github.com/hankeblown/SignPilot/releases/latest/download/SHA256SUMS.txt) · [查看发布说明](https://github.com/hankeblown/SignPilot/releases/latest)

适用于 Windows 10/11 x64。单文件运行，无需安装 Python。

- 下载后建议用 `Get-FileHash .\SignPilot.exe -Algorithm SHA256` 或 `certutil -hashfile .\SignPilot.exe SHA256`，与 Release 附件 `SHA256SUMS.txt` 比对。
- exe 当前**未做代码签名**（配置 Azure Trusted Signing 后 Release 会自动签名），SmartScreen/Defender 可能提示风险；**无自动更新机制**，请手动从 Releases 下载新版本并重新校验。

### 三步跑通

**方式 A · Windows v2.6.6**

1. 双击 `SignPilot.exe`：打开本地控制台（独立 Edge 窗口，托盘常驻；关窗不退出）。
2. 点击页脚的「试用演示」，体验旧接口失败、有限自愈、领取、二次核验、去重和账本校验。演示使用独立目录。
3. 从「平台登录」打开官方客户端。登录后回到 SignPilot，点击「我已登录，刷新状态」。核对参与领取的平台，点「一键领取」。需要确认时，请核对操作范围并输入桌面弹窗里的 6 位验证码。

**方式 B：从源码运行（Python 3.9+，零第三方依赖）**

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m signpilot demo --open
```

`demo` 会在本机启动一个模拟积分平台，并完整演示：**旧接口失败 → 自愈编译 → 领取成功 → 二次核验 → 幂等去重 → 价值报告 → 打开控制台**。不需要任何真实账号或 Cookie。

> 命令行与网页演示分别使用 `<home>/demo` 和 `<home>/demo-sandbox`。目录已存在时会保留原内容，新建带随机后缀的目录。用 `signpilot --home "<本次演示目录>" report` 查看独立账本。每次演示都会保留一份记录。

### 日常操作范围

- **「扫描本机」**识别本机客户端。点击「查询已安装平台」才会联系对应平台。打开控制台、切换页面和筛选列表都不会触发平台查询。
- **「平台登录」**在 Windows 桌面版打开已安装的官方客户端。登录后点「我已登录，刷新状态」仅查询选中的平台。未启用的平台仍显示在「全部」中，可单独启用。
- **「一键领取」**始终在首页。它先查当前列表里状态未知的平台，再领取可领积分。已领取、需登录和结果未知的平台会跳过。不支持查询的配方仍可直接尝试。领取失败后请单独重试。
- **「刷新状态」**只查询当前列表，不领取积分，不切换窗口。平台余额在内存中最多显示 5 分钟。已领状态按刷新周期保留，查询不写入领取账本。
- **WorkBuddy 默认静默查询**。「刷新状态」和「一键领取」不会打开客户端、切换窗口或翻动活动卡片。只有能读到已显示的每日奖励，且你用桌面验证码确认后，才会提交领取。客户端未运行、已收起或卡片不可见时跳过。
- **「查看加油站」**在 WorkBuddy 的平台详情里。主动点击后，程序会尝试唤醒已运行的客户端并切到加油站。这一步只查询，不领取。
- **展开平台**查看额度、查询时间和「参与领取」开关。配方修复、YAML 和删除入口在详情的「高级操作」中。
- **「领取记录」**按回执时间排序。点击图表可按日期查找。平台、结果和日期筛选可以一起用。授权、审计、运行日志和 MCP 配置在「开发工具」中。
- **「定时领取」**按电脑本地时间运行。托盘和定时任务使用原有的待办规则，只有已经授权的低风险任务可以无人确认执行。
- **「刷新提醒」**按平台声明的刷新时间通知，默认关闭，不触发自动查询或领取。可在通知设置中[设置免打扰时段](docs/QUICKSTART.md#刷新提醒与免打扰)。
- **「检查更新」**点击后才查询 GitHub。发现新版本时，可从发布页手动下载，升级前先退出托盘中的旧版。

---

## 接入 AI 助手（MCP）

如果你使用 Claude Desktop / Trae / Cursor 等支持 MCP 的助手，可以让它在得到你口头告知的 6 位确认码后帮你领取并汇报：

```json
{
  "mcpServers": {
    "signpilot": {
      "command": "python",
      "args": ["-m", "signpilot", "mcp"],
      "env": {
        "SIGNPILOT_HOME": "C:/Users/you/.signpilot"
      }
    }
  }
}
```

> “看看我今天有哪些 AI 工具积分没领，帮我领一下。”
>
> 助手调用 `list_services` → `claim` → 桌面弹出 6 位确认码 → 你告诉助手确认码 → 助手带 `approval_code` 重试 → `report` 汇报真实到账。AI 自己传 `confirm=true`、`--yes` 或 `channel=cloud/cli-auto` 都不会生效；没有任何 HTTP 端点可以签发令牌。

独立 `signpilot mcp` 进程会在首次 `claim` 时自动挂载原生确认码弹窗（`prompt_shown=true`）；无 GUI / 无头环境下 `prompt_shown=false`，`next_step` 会如实提示当前进程无法弹窗，此时请在本机交互终端运行 `signpilot run` 或使用桌面应用完成确认。完整工具列表与安全约束见下方 [MCP Server](#mcp-server)。

---

## 技术架构与文档

SignPilot 的界面聚焦在 AI 工具每日奖励，但底层是一套可复用的可信执行引擎：能力 Manifest 声明权限、策略引擎做域名/方法/密钥 ACL 与 SSRF 校验、Vault 隔离密钥、6 位确认码把最终授权留在人类、二次核验与哈希链账本保证“真实到账”可验证。后续扩展额度查询、刷新提醒、订阅成本统计时，继续复用同一套引擎。

![架构图](docs/assets/architecture.svg)

| 文档 | 内容 |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 分层、领域模型、安全架构与扩展点 |
| [docs/CAPABILITY_SPEC.md](docs/CAPABILITY_SPEC.md) | 能力 Manifest 规范与断言 DSL |
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | 从安装到第一个真实平台 |
| [docs/UI_DESIGN.md](docs/UI_DESIGN.md) | 双模式控制台设计与验收标准 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 下一阶段：AI 工具额度查询、刷新提醒、成本统计 |
| [SECURITY.md](SECURITY.md) | 安全模型、漏洞报告与边界 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 开发、测试与配方贡献 |
| [CHANGELOG.md](CHANGELOG.md) | 版本更新记录 |

---

## 详细参考

### 核心能力

| 特性 | 说明 |
|---|---|
| **桌面应用体验** | 双击 `SignPilot.exe`：无黑窗、独立 Edge 窗口（无地址栏）、系统托盘常驻、关窗不退出、单实例唤醒；后台定时与开机自启 |
| **扫描本机 AI 工具** | 一键识别已安装的 AI 客户端与编程扩展（WorkBuddy / Trae / Qoder / CodeBuddy / Cursor / Windsurf / Kiro / VS Code / Claude Code / Cline 等）；经用户点击后查询内置平台状态并可单独领取，其余可跳转网址检测 |
| **内置本机适配器** | Trae CN 和 Qoder CN 使用本机登录态。新版桌面 EXE 在 WorkBuddy 中核对每日卡片及领取回执。三个平台每次领取都需确认码 |
| **定时与云端托管** | 多时间点定时 + 错过补跑；GitHub Actions 每日北京时间 08:10 自动领取（仅允许 `risk: low` 且已有有效 consent 的能力，中高风险一律拒绝）；`SECRETS_JSON` 自动注入 Secret；失败自动创建/追加去重 Issue 告警 |
| **云端账本回传与同步** | Actions 输出 `cloud-ledger/latest.json` 快照 + artifact；桌面端 `import-ledger` 或后台定时拉取，幂等合并进本地账本与哈希链；未通过 `cloud.ledger_key` HMAC 验签的账本按未验签降级（真实到账清零） |
| **试用演示 / 安全演示** | 控制台一键跑完 失败→自愈→领取→幂等→哈希链；演示写入隔离目录 `<home>/demo-sandbox` 并明确标识“模拟数据，不计入真实账本”，不污染真实账本/平台列表/自愈统计；高级设置一键验证 6 类恶意配方全部被拦截（不发真实请求） |
| **AI 配方助手** | 接入任意 OpenAI 兼容接口，根据 cURL 或一句话描述生成合规 manifest；强制 `runtime: http`、域名与密钥自动归一化、拒绝明文敏感头；未配置 AI 时自动降级本地 cURL 规则 |
| **价值换算与到期提醒** | 「领取记录」可查看估算与换算，平台行显示 `expires_at` 到期提醒。右上角问号打开「使用指南」。 |
| **健康度与自愈统计** | 每平台成功率（无记录显示 `—`，不再伪造 100%）、自愈候选/应用次数与**应用率**（applied / candidates，不代表修复成功率） |
| **领完自动退出** | 桌面模式全部成功且无待确认项时倒计时自动退出；失败或有待授权项时保持运行 |
| **脱敏诊断包** | `signpilot doctor --bundle` 生成 zip：系统信息、能力、账本校验、最近记录与审计，不含任何密钥明文 |
| **网址自动检测 / 登录小窗口** | 粘贴网址 → 读取该站 Cookie 或弹出独立登录小窗口扫码 → 分析页面/JS → 发现签到接口 → 生成带权限声明的候选 manifest；不碰个人浏览器 |
| **cURL 导入 / 云端配置包** | cURL 敏感值自动入保险箱；一键生成 GitHub Actions 云端配置包 zip 与 Secret 名称清单 |
| **策略级能力沙箱** | 每个能力必须声明 `permissions.network.hosts`、`methods`、`secrets`、`side_effects`；越界即拒绝并写审计（策略级隔离，非操作系统沙箱） |
| **Vault 保险箱** | Windows 使用 DPAPI；其他平台使用 0600 本机密钥文件 + HMAC-SHA256 加密流 + 完整性校验；支持环境变量注入 |
| **全链路脱敏** | 日志、错误详情、接口返回统一脱敏，覆盖保险箱文件值、环境变量密钥与 Bearer/JWT/API Key 模式 |
| **严格断言 DSL** | `all/any/not`、`http_in`、`field + equals/in/contains/truthy/exists`；类型严格比较，拒绝 `True == 1`、`0 == "0"` |
| **二次核验** | 领取后可选 `verify` 请求；未通过则记 `VERIFY_FAILED`；未配置 `verify` 的金额只进“估算”，不进“真实” |
| **有限自愈（同源候选路径探测，不改写断言）** | 识别 `SCHEMA_CHANGED`（404/405）→ 探测同源候选状态接口 → 生成候选 manifest → dry-run → 人工确认后落盘；不自动改写断言规则 |
| **证据账本** | SQLite 回执 + 哈希链 + HMAC 签名；幂等键去重；`signpilot ledger --verify` 可校验完整性 |
| **授权与审计** | 首次运行 / 中高风险能力必须由**人类通道**确认：桌面弹窗（MessageBoxW）展示能力范围与 6 位一次性确认码，由人类把码输入给 AI 或终端（`approval_code`）；确认码 60 秒过期、错 5 次作废、一次性、绑定能力与权限指纹；API / MCP / CLI 的 `confirm` 布尔值与 `--yes` 不再具有授权效果；**没有任何 HTTP 签发端点**；自愈改动 URL / hosts 后旧授权自动失效；授权可随时撤销；策略拒绝、授权、自愈、密钥变更全部留审计；独立 MCP 进程与 CLI `run` 会自动注册原生确认码弹窗，无 GUI 时返回 `prompt_shown=false` 并在 `next_step` 如实说明需在本机终端/桌面完成确认 |
| **通知** | Bark / Server 酱 / 企微 / 飞书 / 自定义 Webhook；托盘气泡 + 右下角提醒弹窗 |
| **本地控制台** | 随机令牌引导换取 HttpOnly SameSite=Strict Cookie 会话（页面源码不含令牌） + Host/Origin 校验 + CSP + 无 CORS；看板、热力图、价值报告、日志、添加平台、填入密钥、设置、自愈弹窗 |
| **MCP Server** | 6 个工具：`list_services` / `check_status` / `claim` / `vault_status` / `explain_failure` / `report`；stdio 协议，零依赖实现 |

---

### 架构

![架构图](docs/assets/architecture.svg)

- **接口层**：桌面应用 · MCP Server · CLI · 本地 HTTP API · Web 控制台
- **应用层**：Run / Capability / Compile / Ledger / Import 服务
- **领域层**：Manifest · 严格断言 · 策略引擎 · 状态与错误分类
- **基础设施层**：Vault · SQLite · HTTP 客户端 · 通知 · 演示平台
- **横切面**：策略、审计、脱敏、限流、可观测

一次领取的完整链路：

```
用户 / 桌面 / AI 助手 / CLI
      │  claim(service_ids, approval_code?)
      ▼
  桌面控制台 / MCP / API 网关 ── 桌面弹窗 6 位确认码（由人类读出并输入，AI 不能自行确认）
      │
      ▼
  RunService.plan ── 策略校验（hosts / methods / runtime / secrets ACL）
      │
      ▼
  Vault.get_for(cap, key) ── 仅允许 manifest 声明的 key，密钥在执行瞬间注入
      │
      ▼
  HttpClient ── 禁重定向、DNS 解析后 SSRF 校验 + 对端 IP 复核、charset 识别、429/5xx 退避重试
      │
      ▼
  严格断言 → 二次核验 → Ledger 回执（哈希链 + 幂等去重）→ 通知策略
```

更多设计细节见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

### 快速开始

#### 环境要求

- Python 3.9+（不需要安装任何第三方包）
- 可选：`PyYAML`（更复杂 YAML 语法）、`cryptography`

#### 运行

```bash
# 方式 A：直接以模块运行（无需安装）
python -m signpilot                    # 桌面应用模式：托盘 + 独立 Edge 窗口 + 后台定时
python -m signpilot demo --open        # 一键演示并打开控制台
python -m signpilot serve --open       # 只启动控制台
python -m signpilot mcp                # 以 MCP Server 运行（stdio）

# 方式 B：安装为命令行工具
pip install -e .
signpilot                              # 桌面应用模式
signpilot demo --open
```

数据默认保存在 `~/.signpilot/`，可用 `--home <dir>` 或环境变量 `SIGNPILOT_HOME` 指定。

#### 桌面应用（开发者桌面壳）

> 提示：本工具面向开发者，以下桌面壳便于本机使用，但 exe 未签名、无自动更新，请从 Releases 下载并校验哈希。

双击 `SignPilot.exe` 即进入桌面模式：

- 自动隐藏控制台黑窗，用系统 Edge 以 `--app` 模式打开**无地址栏独立窗口**（独立 profile，不碰个人浏览器）
- 右下角**系统托盘**常驻：右键菜单「立即领一次积分 / 打开主界面 / 彻底退出」，左键双击打开主界面
- **关闭窗口不会退出**：自动缩到托盘继续按定时任务运行；再次双击 exe 会通过单实例锁/唤醒信号文件打开已有实例窗口
- 「设置」里可开启**开机自启**（`--background` 静默后台启动，只驻留托盘与定时器）

```bash
SignPilot.exe                    # 桌面模式（等价于 signpilot desktop）
SignPilot.exe --background       # 后台模式：不弹窗，只驻留托盘与定时器
SignPilot.exe --autorun          # 启动后立即领取一次
SignPilot.exe desktop --no-window --autorun
```

#### 云端托管（GitHub Actions，电脑关机也能领）

1. 打开控制台「设置 → 生成云端配置包（zip）」，解压后把 `my_recipes/` 文件夹上传到 Fork 仓库根目录（其中 `consents.json` 仅包含 `risk: low` 能力的权限指纹 consent；中高风险能力云端一律拒绝）。
2. 在仓库 `Settings → Secrets and variables → Actions` 按清单逐个添加 Secret（如 `DEMO_STATION_TOKEN`、`NOTIFY_WEBHOOK`）。
3. 打开仓库 `Actions` 页启用 **SignPilot Daily Cloud**，可先点 `Run workflow` 手动试跑；之后每天北京时间 08:10 自动执行，失败会自动创建或追加去重 Issue 提醒。
4. **云端账本回传**：工作流会把本次结果提交到独立分支 `cloud-ledger` 的 `cloud-ledger/latest.json`（不再每天往 `master` 提交）并上传 artifact。桌面端执行 `signpilot import-ledger <文件或分支 Raw URL>`，或在「设置 → 云端与导出 → 拉取并合并」填入地址，即可把云端领取合并进本地账本、哈希链、热力图与价值报告（幂等，不会重复计收益）。
   - **安全**：未通过 HMAC 验签的账本会按“未验签”降级导入（`verified=False`、真实到账清零，仅保留估算并标记 `[未验签]`）；在 Vault 配置 `cloud.ledger_key` 后，云端导出会附带 `signature`，桌面端验签通过才计入真实到账。

> 本地 CLI 也支持云端同款方式：`python -m signpilot --home .signpilot-cloud run --cloud --json --ledger-out .signpilot-cloud/ledger-export.json`；设置环境变量 `SECRETS_JSON` 即可自动注入 `SIGNPILOT_SECRET_*`，`my_recipes/` 与 `--recipe-dir` 会被自动加载。云端模式仅允许 `risk: low` 且已有有效 consent 的能力，中高风险或未授权能力返回 `needs_confirmation`（退出码 3）。

#### 发布与部署

- **GitHub Releases**：推送 `v*` 标签（或手动触发 `Release` 工作流）会自动在 Windows 上跑测试、构建 `SignPilot.exe`、生成 `SHA256SUMS.txt` 并发布 Release；若配置了 `AZURE_TENANT_ID` / `AZURE_CLIENT_ID` / `AZURE_CLIENT_SECRET` / `AZURE_SIGNING_ENDPOINT` / `AZURE_SIGNING_ACCOUNT` / `AZURE_SIGNING_PROFILE` 则使用 Azure Trusted Signing 对 exe 签名，未配置时自动跳过并打印提示（产物保持未签名）；若仓库配置了 `PYPI_API_TOKEN`，还会自动发布 PyPI。本地可执行 `python scripts/build_exe.py` 构建。

  **下载后校验（未签名时务必核对哈希）**：
  ```powershell
  # Windows PowerShell
  Get-FileHash .\SignPilot.exe -Algorithm SHA256
  # 或 Windows CMD
  certutil -hashfile .\SignPilot.exe SHA256
  ```
  将输出与 Releases 附件 `SHA256SUMS.txt` 中的值逐字比对。本版本**不包含自动更新机制**，请手动从 Releases 下载新版本并重新校验。
- **Docker（自托管 / 定时 / 云端替代）**：
  ```bash
  docker build -t signpilot .
  docker run --rm -e SECRETS_JSON="$SECRETS_JSON" -v "$PWD/my_recipes:/recipes:ro" signpilot --recipe-dir /recipes run --cloud --json
  ```
- **PR 配方检查**：涉及 `my_recipes/`、`examples/` 或校验逻辑的 PR 会自动运行示例校验与变更配方 lint。
- **诊断**：遇到问题运行 `signpilot doctor --bundle`，把生成的脱敏 zip 附在 Issue 里即可。

#### 常用 CLI

| 命令 | 作用 |
|---|---|
| `signpilot` / `signpilot desktop` | 桌面应用模式（托盘 + 独立 Edge 窗口 + 后台定时） |
| `signpilot --background` | 后台模式（开机自启 / 只驻留托盘与定时器） |
| `signpilot demo --open` | 一键演示 + 打开控制台 |
| `signpilot serve --open` | 启动本地控制台（含定时调度） |
| `signpilot mcp` | 启动 MCP Server（stdio） |
| `signpilot capability list` | 列出能力、信任级别、风险与缺少的密钥 |
| `signpilot capability validate <file>` / `lint <file>` | 校验 / 安全 lint 一个 manifest |
| `signpilot vault set <key>` | 把密钥存入保险箱（也支持管道输入） |
| `signpilot vault status` | 只显示是否已配置，绝不显示明文 |
| `signpilot run --dry-run` | 只生成计划与授权范围，不产生副作用 |
| `signpilot run --ids my_site` | 在当前交互终端按提示输入确认码。授权请求只在发起它的进程内有效 |
| `signpilot run --yes` | 严格映射 `channel=cli-auto`：只复用已有低风险授权，不等同于人工确认 |
| `signpilot run --cloud` | 云端模式：仅允许 `risk: low` 且已有有效 consent 的能力 |
| `signpilot status` | 只读查询今日状态（不写账本） |
| `signpilot ledger --verify` | 校验回执哈希链 |
| `signpilot report --days 30` | 价值报告（真实 / 估算 / 成功率 / Streak） |
| `signpilot heal <id>` / `heal <id> --apply` | 自愈：生成候选修复 / 确认应用 |
| `signpilot import-curl <file>` | 从 cURL 导入能力，敏感值自动入保险箱 |
| `signpilot export --cloud` | 生成 GitHub Actions 云端配置包（zip）与 Secret 清单 |
| `signpilot run --cloud --ledger-out <file>` | 云端模式领取并把本次结果导出为云端账本 JSON |
| `signpilot import-ledger <file-or-url>` | 导入云端账本，幂等合并进本地账本与哈希链 |
| `signpilot doctor` | 自检：能力、保险箱、账本与设置 |
| `signpilot doctor --bundle` | 生成脱敏诊断包 zip（可附 `--out <path>`） |

所有 `run` / `status` / `report` / `ledger` 命令都支持 `--json`，方便脚本与 Agent 消费。

#### Windows 可执行文件（可选）

构建新版 Windows x64 程序需要 .NET Framework 4.8 SDK 的 `TlbImp.exe` 和系统自带的 C# 编译器。构建脚本把客户端适配组件嵌入单个 EXE，使用者无需安装 SDK。

```bash
python -m pip install pyinstaller
python scripts/build_exe.py        # 生成 dist/SignPilot.exe
```

- 双击 `SignPilot.exe` 打开独立控制台窗口。再次启动会唤醒已有窗口。
- `SignPilot.exe demo --open`：一键演示
- `SignPilot.exe mcp`：作为 MCP Server（stdio）运行
- `SignPilot.exe serve --port 8765` / `report --json` 等 CLI 子命令同样可用

> 也可以把 `dist/SignPilot.exe` 手动上传到 GitHub Releases 供他人下载。

---

### MCP Server

| 工具 | 输入 | 说明 |
|---|---|---|
| `list_services` | — | 返回平台、授权状态与 `daily`，包括是否完成、可否查询、剩余额度、下次刷新及能否批量处理 |
| `check_status` | `service_ids?` | 只读查询，配方提供余额时见 `results[].extra.quota`。传入空数组会选择零个平台 |
| `claim` | `service_ids?`, `dry_run?`, `approval_code?` | 首次/中高风险返回 `needs_confirmation`、`approval_id`、`expires_in`、`prompt_shown` 与 `next_step`；独立 MCP 进程自动弹出原生确认码窗口，须由人类把 6 位确认码告诉你并带 `approval_code` 重试（不接受 `confirm` 布尔值）；无 GUI 时 `prompt_shown=false` 且 `next_step` 如实提示无法弹窗 |
| `vault_status` | — | 只返回 `{key: bool}`，绝不返回值 |
| `explain_failure` | `run_id` | 错误分类、原因、下一步建议、是否可自愈 |
| `report` | `days?` | 真实到账、估算、成功率、连续天数、账本校验状态 |

已授权的低风险平台可以在首轮执行。其他待确认的平台需在同一 MCP 进程内带 `approval_code` 重试，只会处理请求中尚待授权的部分。确认码 60 秒过期，输错 5 次作废，绑定能力与权限指纹。`prompt_shown=false` 时请改用支持原生弹窗的本机环境。MCP 不返回确认码或明文密钥。

---

### 能力 Manifest

一个能力就是一个带权限声明的 YAML（完整规范见 [docs/CAPABILITY_SPEC.md](docs/CAPABILITY_SPEC.md)）：

```yaml
schema: signpilot.capability/v1
id: demo_station
name: Demo 积分站
description: 本地演示平台（无需真实账号）
category: 积分
trust: builtin            # builtin | verified | community | local
version: 1.0.0
runtime: http             # http | command | python（代码类仅 local + 显式开启）
risk: low                 # low | medium | high（medium/high 每次执行都需本次确认码）
# utc_offset: "+08:00"     # 可选：显式 UTC 偏移，默认取 settings.timezone_offset（+08:00）
enabled: true
points_value: 20

permissions:
  network:
    hosts: [127.0.0.1]    # 精确域名白名单
    methods: [GET, POST]
    allow_local: true     # 仅本地演示/自托管需要
  secrets: [demo_station.token]   # 允许读取的 vault key
  side_effects: [claim]

request:
  method: POST
  url: http://127.0.0.1:PORT/api/v2/claim
  headers:
    Authorization: "Bearer {{vault.demo_station.token}}"
  json: {}

assert:
  success: { http_in: [200], field: code, equals: 0, strict: true }
  already: { http_in: [200], field: code, equals: 1001, strict: true }
  auth_expired: { http_in: [401, 403] }

verify:
  request: { method: GET, url: http://127.0.0.1:PORT/api/v2/status, headers: { Authorization: "Bearer {{vault.demo_station.token}}" } }
  expect: { field: checked_in, equals: true, strict: true }

status_request:
  method: GET
  url: http://127.0.0.1:PORT/api/v2/status
  headers: { Authorization: "Bearer {{vault.demo_station.token}}" }
  claimed: { field: checked_in, equals: true, strict: true }
  ready: { field: checked_in, equals: false, strict: true }

amount:
  field: data.credits
  kind: real              # real | estimated
```

要点：
- **没有 `assert.success` 就永远不会判定为 `CLAIMED`**（最多 `UNVERIFIED`）。
- `{{vault.x}}` 必须同时在 `permissions.secrets` 中声明，否则加载/校验失败，运行期也会被 ACL 拒绝。
- 所有 HTTP 步骤的 URL 主机与方法必须命中白名单，否则拒绝。
- `verify` 未通过 → `VERIFY_FAILED`；未配置 `verify` → 金额只记“估算”。

从现有抓包快速开始：

```bash
# 把浏览器 F12 复制出来的 cURL 粘贴到文件或标准输入
signpilot import-curl my_curl.txt --id my_site --name "我的站点"
signpilot capability lint ~/.signpilot/capabilities/my_site.yaml
signpilot run --ids my_site --dry-run
```

---

### 有限自愈：同源候选路径探测（不改写断言）

当能力返回 404/405，运行器会给出 `SCHEMA_CHANGED` 与自愈提示。自愈编译器会：

1. 从当前请求 URL 推导同源候选状态接口（内置少量常见候选，如 `/api/v2/status`、`/api/status`）；
2. 使用同一份密钥与请求头探测，识别返回结构；
3. 生成候选 manifest（更新 `request` / `verify` / `status_request`、递增版本号、记录 `healed_from`）；
4. 用候选配置做一次 dry-run 状态查询；
5. **不自动生效**——必须用户执行 `signpilot heal <id> --apply`、在控制台弹窗确认，或调用 `POST /api/heal {apply: true}`。

> **已知限制**：这里的“自愈”是**有限自愈（同源候选路径探测，不改写断言）**，不是通用接口逆向，也不是自动修复承诺；不会自动改写 `assert` 成功断言，也只 dry-run 状态接口，不试跑领取动作。它覆盖的是版本路径升级这类常见场景，其余情况请用 cURL 导入或 AI 配方助手重新生成。

```bash
signpilot heal demo_station            # 只生成候选并展示 diff
signpilot heal demo_station --apply    # 人工确认后应用
```

---

### 安全模型

**四个承诺**

1. **密钥不出保险箱**：能力只能通过 `vault.get_for(cap, key)` 读取自己声明的 key；工具、日志、错误详情与 Web 接口都不返回明文。
2. **只做声明过的事**：域名/方法白名单、runtime 限制、SSRF 防护（DNS 解析后校验全部 IP + 连接后对端复核）、禁跨域重定向；越界请求被拒绝并写入审计。
3. **每次动作可审计、可撤回**：回执哈希链、授权中心、撤销授权、急停（不运行即可）。
4. **本地优先**：数据只存在本机 `~/.signpilot/`；无遥测、无云依赖；可选 Webhook 通知。

**主要威胁与对策**

| 威胁 | 对策 |
|---|---|
| 恶意能力把密钥外发到第三方域名 | 域名白名单 + 密钥 ACL + 静态校验“引用未声明 key” + lint 扫描明文密钥 |
| 恶意/误配的 `command`/`python` 能力 | 必须 `trust: local` + 本地 Runner + `settings.allow_local_code=true`；云端执行器永远拒绝；子进程清空环境 |
| SSRF / 访问内网或云元数据 | 策略层拦截 IP 字面量与混淆写法；HTTP 客户端在 `urlopen` 前用 `socket.getaddrinfo` 解析全部 IP，任一命中本地/内网即拒绝（解析失败 fail-closed），连接后再用 `getpeername()` 复核防 DNS rebinding；只有显式 `allow_local: true` 且命中 hosts 白名单才放行 |
| 重定向劫持 Cookie | HTTP 客户端禁用重定向；3xx 直接记 `REDIRECT_BLOCKED` |
| 提示词注入 / AI 生成的配方 | 自愈候选与导入能力都必须经静态校验、dry-run 与人工确认，绝不静默启用 |
| 保险箱文件被拷走 / 篡改 | Windows DPAPI 绑定当前用户；其他平台 HMAC 完整性校验；篡改即报错 |
| 账本被悄悄改数 | 回执哈希链 + HMAC 签名，`ledger --verify` 一键校验 |
| 本地 Web 被 CSRF / DNS Rebinding | 随机引导令牌仅用于换取 HttpOnly SameSite=Strict Cookie（页面源码不含令牌） + Host/Origin 校验 + 拒绝 OPTIONS + CSP + 无 CORS |

**明确的边界与已知限制**

- 本项目只用于自动化**你本人账号**的合法操作；不提供多账号刷分、验证码绕过、批量并发等能力。请遵守目标平台的服务条款。
- 各平台实测范围见顶部表格。WorkBuddy 只在新版 Windows EXE 的桌面模式可用，请先打开官方客户端并登录。详见[使用说明](docs/QUICKSTART.md)。
- “能力沙箱”是**策略级能力沙箱（非 OS 级隔离）**：只有白名单 / ACL / 断言 / 审计，不是操作系统级沙箱或进程隔离；开启 `command` / `python` 本地能力意味着信任本机代码。
- 人工确认码仅以 SHA-256 保存在进程内存，明文只经桌面原生弹窗展示；确认后/重启即失效；不写入 HTML、日志、审计、URL、通知、SQLite 任何列或 `session.json`。API / MCP 的 `confirm` 布尔值、CLI `--yes` 不再具有授权效果；`cloud` 通道只允许 `risk: low` 且已有有效 consent 的能力。
- **同用户权限的恶意进程**仍可通过截屏 / OCR 读取桌面弹窗中的 6 位确认码，或直接篡改同用户下的本地文件；确认码机制防的是远程/无 GUI 的 AI 与程序化签发，不是同用户本机进程隔离。
- 独立 MCP / CLI 的确认码弹窗依赖本机图形环境（Windows `MessageBoxW`）；无 GUI 时 `prompt_shown=false`，需改在本机交互终端运行 `signpilot run` 或桌面应用完成确认。待确认请求只保存在进程内存（TTL 60 秒），重启 MCP 服务进程或超时后需重新发起；同一长驻 MCP 进程内带 `approval_code` 重试可完成授权。
- 每次演示单独保存，在目标目录已存在时另建带后缀的目录。正式账本、平台列表和自愈统计均不参与演示。
- Windows 可执行文件**未签名**（Release 工作流支持可选的 Azure Trusted Signing，未配置时自动跳过）；**无自动更新机制**，请手动从 Releases 下载并核对 `SHA256SUMS.txt`。
- 云端账本默认未验签降级（`verified=False`、`amount_real=0`），只有配置 `cloud.ledger_key` 且 HMAC 验签通过才计入真实到账。
- WorkBuddy 为 `high`，Trae CN 和 Qoder CN 为 `medium`。即使已有 consent，每次领取也必须输入本次确认码。
- WorkBuddy 旧脚本入口保持禁用。新版通过 Windows UI Automation 操作经过安装路径及签名校验的客户端，不读取账号文件、不运行外部脚本。Trae CN 和 Qoder CN 会读取本机登录态，禁止跟随重定向并对错误信息脱敏。客户端或平台改版可能影响识别。
- 网址自动检测最多保留 10 个候选，其中写操作路径只作为 POST 候选、不发送 GET 探测；写操作路径的默认成功断言仅按 HTTP 200，请在保存后补充业务码断言与二次核验。Chrome/Edge v20 加密 Cookie 无法从浏览器数据库读取，请使用「登录小窗口」。
- SSRF 防护覆盖 IP 字面量与常见混淆写法（十进制/十六进制/八进制/简写 IPv4、IPv6、localhost 后缀）；HTTP 客户端默认 `allow_local=False`，在 `urlopen` 前解析 DNS 并校验全部 IP（解析失败 fail-closed），连接后用 `getpeername()` 复核对端 IP 防 DNS rebinding。
- 账本 HMAC 密钥存于同一用户的 Vault：它能检测数据库行被静默篡改，但无法防御已经能以该用户身份解密 Vault 的攻击者。
- Windows 可执行文件默认**未做代码签名**（配置 Azure Trusted Signing Secrets 后 Release 会自动签名），SmartScreen/Defender 可能提示风险；请从 GitHub Releases 下载并用 `Get-FileHash` / `certutil` 核对 `SHA256SUMS.txt`。

漏洞报告方式见 [SECURITY.md](SECURITY.md)。

---

### 项目结构

```text
signpilot-v2/
├── signpilot/
│   ├── core/                 # 领域层（零基础设施依赖）
│   │   ├── manifest.py       # Manifest 校验 / 权限属性 / lint
│   │   ├── assertion.py      # 严格断言 DSL
│   │   ├── policy.py         # 域名、方法、SSRF、密钥 ACL、runtime
│   │   └── models.py         # 状态、错误分类、Result
│   ├── app/                  # 应用层（用例编排）
│   │   ├── run_service.py    # 授权、并发执行、断言分类、二次核验
│   │   ├── ledger_service.py # 回执哈希链、幂等、价值报告、审计、授权
│   │   ├── approval_service.py# 6 位确认码审批与一次性 token
│   │   ├── compile_service.py# 自愈编译器
│   │   ├── capability_service.py
│   │   ├── export_service.py # 云端配置包 / 能力包导出
│   │   └── import_service.py # cURL 导入
│   ├── builtin/              # 内置本机适配器
│   │   ├── adapters.py       # WorkBuddy / Trae CN / Qoder CN
│   │   └── crypto.py         # AES-GCM / CBC / DPAPI（纯标准库）
│   ├── infra/                # 基础设施层
│   │   ├── vault.py / crypto.py
│   │   ├── http_client.py    # 禁重定向、charset、重试、SSRF 配合
│   │   ├── native_dialog.py  # 原生 6 位确认码弹窗
│   │   ├── storage.py        # SQLite
│   │   ├── notify.py         # 桌面提醒 + Bark/Server酱/企微/飞书/Webhook
│   │   ├── url_detect.py     # 网址自动检测 / 浏览器 Cookie 读取
│   │   ├── login_capture.py  # 登录小窗口（CDP）
│   │   ├── cdp_client.py / edge_win.py / toast_win.py
│   │   └── demo_platform.py  # 本地演示平台
│   ├── interfaces/           # 接口层
│   │   ├── mcp_server.py     # MCP（stdio）
│   │   ├── cli.py
│   │   ├── http_api.py       # 本地 API + 安全校验
│   │   ├── desktop.py        # 桌面壳：托盘 / Edge 窗口 / 单实例
│   │   ├── tray.py           # 纯 ctypes 系统托盘
│   │   ├── scheduler.py      # 多时间点定时 + 错过补跑
│   │   ├── autostart.py      # 开机自启（HKCU Run）
│   │   ├── demo.py           # 一键演示（隔离目录）
│   │   └── web/              # 控制台（原生 HTML/CSS/JS）
│   ├── runtime.py            # 依赖装配
│   ├── settings.py
│   └── yamlutil.py           # 零依赖 YAML 子集解析/序列化
├── tests/                    # Python 和 JavaScript 回归测试
├── examples/capabilities/    # 能力示例
├── my_recipes/               # 云端共享配方目录（上传到 GitHub 后由 Actions 执行）
├── cloud-ledger/             # 云端账本快照（Actions 自动提交，桌面端可导入合并）
├── docs/                     # 架构、规范、快速开始、路线图、界面方案、截图与 SVG/GIF 资产
├── scripts/                  # build_exe.py / exe_entry.py / check_examples.py / make_demo_gif.py
├── Dockerfile                # 容器化运行 CLI / 定时 / 云端任务
├── .github/workflows/        # ci.yml（多平台测试）+ daily.yml（云端领取）+ release.yml（自动发布）+ recipes.yml（PR 配方检查）
├── pyproject.toml
├── LICENSE
└── README.md
```

---

### 测试与质量

```bash
python -m unittest discover -s tests -v     # Python 离线回归
node --test tests/dashboard.test.cjs       # 页面逻辑测试，使用 Node.js 18+
python scripts/check_examples.py            # 校验示例能力与安全 lint
```

覆盖范围：

- **领域**：YAML 往返/块标量/注释；严格断言（`True` vs `1`、`0` vs `"0"`、`all/any/not`）；manifest 校验与明文密钥 lint；策略白名单、SSRF、DNS 解析后校验与对端复核、runtime、确认策略；cURL 导入与密钥抽取；`command` list argv；显式 `utc_offset` 时区。
- **审批与对抗测试**：人类口述 6 位确认码（一次性/范围/过期/5 次错误作废/权限指纹失效）；无 GUI 子进程对抗测试（`confirm=True`、`cli-auto`、`cloud`、暴力猜码 1000 次、磁盘 grep、HTTP 端点枚举、Windows `WM_COMMAND` 注入）；Cookie 会话不泄露令牌；不可逆操作二次确认；AI 脱敏头白名单。
- **基础设施**：Vault 往返/环境变量覆盖/密钥 ACL/篡改检测；HTTP 客户端 GBK charset、429/5xx 重试、禁重定向、超时、DNS SSRF/rebinding；账本哈希链、篡改检测、幂等去重、时区归一化、真实/估算口径、授权与审计；通知策略与渠道推断。
- **运行器**：首次确认、dry-run 无副作用、缺少密钥跳过、401 分类、断言失败、无断言不记成功、核验失败、未核验只记估算、代码能力 opt-in 与云端拒绝、内置本机适配器执行与核验、授权撤销、异常时释放运行锁、错误详情脱敏。
- **自愈**：失败 → 候选探测 → dry-run → 人工确认应用 → 再次领取成功 → 幂等；不可达与代码能力拒绝。
- **桌面与平台接入**：调度器多时间点/补跑/防重复；开机自启命令与安全探测；网址自动检测（JS bundle 发现接口、生成 manifest、保存 Cookie 入保险箱）；云端配置包 zip 与导出；新 API 端点（URL 检测、cURL 导入、自启、导出、窗口打开）。
- **扫描与云端**：本机 AI 工具/扩展扫描（虚拟目录与扩展名）；`/api/agents/scan` 与只读 `/api/agents/check`；云端配置包 → `my_recipes/` 往返 + 环境变量密钥；`SECRETS_JSON` 注入；`daily.yml` 工作流校验。
- **AI 助手与回传**：AI 配方生成（模拟 OpenAI 接口、明文敏感头拒绝、runtime 强制 http、cURL 密钥映射、预览/应用一次性 token）；领完自动退出判定；云端账本导入幂等与哈希链校验；`--ledger-out` 导出；`/api/ledger/import`。
- **演示、安全与加固**：试用演示全链路与安全演示 6 类拦截；演示数据隔离（真实账本/平台列表/自愈统计不受模拟数据污染，隔离目录内演示账本完整）；价值换算/回本率/到期天数；云端账本自动拉取幂等；`doctor --bundle` 脱敏校验；加密 KAT（PBKDF2 + HMAC-SHA256 keystream + Encrypt-then-MAC）与篡改/错误口令向量；curl / manifest 模糊测试；录制回放契约测试（ReplayServer）。
- **接口**：MCP 握手 / 工具列表 / 工具调用 / stdio 子进程；独立 MCP `serve` 自动挂载原生确认码弹窗并完成确认码流程、无 GUI 时 `prompt_shown=false` 且不谎称已弹窗；本地 API 的令牌/Cookie 会话、Host、Origin 校验，领取确认码流、自愈接口、授权撤销、不可逆操作二次确认、设置更新；CLI Demo、`--json`、`--approval-code`、`--cloud`、交互终端确认码输入。
- **兼容性**：Windows 使用 DPAPI、其他平台使用 HMAC 回退；CI 在 Ubuntu 与 Windows、Python 3.10 / 3.12 上运行。

---

### Roadmap（当前重点）

**产品定位**：本地优先的 AI 工具每日额度管理助手；可信执行引擎作为底座，不急于拆成通用 Agent 框架。

- [x] 可信执行引擎（Manifest 权限、Vault、6 位确认码、严格断言、二次核验、哈希链账本）
- [x] 内置每日奖励支持 Trae CN、Qoder CN 和 Windows 桌面 EXE 的 WorkBuddy 加油站
- [x] 桌面壳、定时、开机自启、通知、云端托管、MCP Server
- [x] 演示数据隔离、脱敏诊断包、293 项 Python 测试和 25 项页面逻辑测试
- [x] **统一额度看板**支持今日进度、状态筛选、回执、刷新时间和 HTTP 配方明确映射的余额。
- [ ] 用真实账户持续验证线上领取，在平台提供可靠余额接口后接入。
- [x] 按刷新周期保留已领状态，提供本地刷新提醒、分类处理建议与手动版本检查。
- [ ] **订阅与成本**：订阅到期提醒、月度成本统计、额度消耗趋势与性价比分析
- [ ] **工具推荐**：根据剩余额度/可用性推荐可用工具（本地规则优先）
- [ ] 扩展更多 AI 工具适配器（需真实账号调研 + 回放契约测试）
- [ ] exe 代码签名（Release 已预留 Azure Trusted Signing 条件步骤）与自动更新
- [ ] 云端账本自动同步增强（端到端加密、冲突合并）
- [ ] 通用 Agent 执行框架 / 能力市场：等出现第二、第三个真实业务场景后再评估独立拆分

详见 [docs/ROADMAP.md](docs/ROADMAP.md)。
