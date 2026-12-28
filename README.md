<p align="center">
  <img src="docs/assets/hero.svg" alt="SignPilot 2.0 — 个人代理行动层" width="100%" />
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white"></a>
  <a href="#"><img alt="Zero runtime dependencies" src="https://img.shields.io/badge/runtime%20deps-0-10b981"></a>
  <a href="#-mcp-server"><img alt="MCP Native" src="https://img.shields.io/badge/MCP-native-0f172a"></a>
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/License-MIT-yellow"></a>
  <a href="#-测试与质量"><img alt="Tests" src="https://img.shields.io/badge/tests-155%20passing-10b981"></a>
</p>

<p align="center">
  <b>让 AI 助手安全地替你在真实账户上执行动作，并留下可验证的证据。</b><br/>
  本地优先 · MCP 原生 · 策略级能力沙箱（非 OS 级隔离） · 有限自愈（同源候选路径探测，不改写断言） · 哈希链账本
</p>

> **定位说明**：SignPilot 2.x 是**面向开发者的实验性工具，不面向普通用户**。使用它需要理解 cURL、权限声明、MCP 与命令行；普通用户请等待后续面向普通用户的稳定版本。
>
> 当前版本：v2.5.1 · [GitHub Releases](https://github.com/hankeblown/SignPilot/releases)

---

## 为什么是 SignPilot 2.0

签到只是“手”的第一个动作。SignPilot 2.0 不再是一个“支持多少平台的签到脚本”，而是 **AI 代理时代的个人行动层（Personal Agent Action Layer）**：

| 旧做法（1.0 / 传统签到脚本） | SignPilot 2.0 |
|---|---|
| 桌面窗口是产品本体，人点按钮 | **MCP Server 是第一入口**：Claude / Trae / Cursor 直接调用工具，Web 只是控制台 |
| Cookie 摊在配置里 / 只做加密存储 | **Vault + 最小权限 ACL**：配方只能读自己声明过的 key，密钥永不出边界 |
| 配方可以访问任意域名、执行任意命令 | **策略级能力沙箱**（非操作系统级隔离）：域名/方法白名单、SSRF 防护、禁跨域重定向、危险 runtime 默认禁用 |
| 平台改版 → 全红 → 等人修 | **有限自愈（同源候选路径探测，不改写断言）**：探测同源候选状态接口 → 生成候选 manifest → dry-run → 人工确认后应用 |
| HTTP 200 就算成功、积分虚高 | **严格断言 + 二次核验 + 真实/估算拆分**：无断言不记成功，未核验不进真实收益 |
| 重复运行越加越多 | **幂等键 + 回执哈希链 + HMAC 签名**：同日重复记 `DUPLICATE`，账本可校验 |
| 必须装 GUI 才能用 | **零第三方运行依赖**：MCP / CLI / Web 共用同一套领域引擎，Python 3.9+ 开箱即用；代价是 YAML/AES/托盘等自行实现，可选安装 `cryptography` / `PyYAML` 可减少自研代码路径（YAML 解析始终使用内置解析器以保证跨机器语义一致） |

---

<p align="center"><img src="docs/assets/demo.gif" alt="SignPilot 60 秒演示：双击 → 扫描本机 → 一键领取 → 高级模式账本" width="88%" /></p>
<p align="center"><sub>演示动图：简单模式 → 扫描本机 → 高级模式账本与自愈 → 设置（定时 / 通知 / AI 配方助手 / 云端账本）</sub></p>

## 30 秒看效果

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m signpilot demo --open
```

`demo` 会在本机启动一个模拟积分平台，并完整演示：**旧接口失败 → 自愈编译 → 领取成功 → 二次核验 → 幂等去重 → 价值报告 → 打开控制台**。不需要任何真实账号或 Cookie。

> 演示数据完全写入隔离目录 `<home>/demo`（每次运行重建），**不计入真实账本**，也不会污染真实收益报告、平台列表或自愈统计；需要单独查看演示账本时运行 `signpilot --home ~/.signpilot/demo report`。控制台「试用演示」同样写入 `<home>/demo-sandbox`，并明确标注“模拟数据，不计入真实账本”。

```text
[1/5] 用旧能力领取（Demo 积分站预期失败：接口已变更；阅读站正常成功）
  [FAILED]  Demo 积分站：接口可能已变更（HTTP 404），可运行 signpilot heal demo_station 生成候选修复
  [CLAIMED] Demo 阅读站：阅读奖励 +5 积分 · 真实 +5

[2/5] 自愈编译器探测新接口并 dry-run（应用候选修复）
  request.url: http://127.0.0.1:60684/api/claim  ->  http://127.0.0.1:60684/api/v2/claim
  status_request.url: http://127.0.0.1:60684/api/status  ->  http://127.0.0.1:60684/api/v2/status
  dry-run：HTTP 200；候选修复已应用（需重新运行领取验证）

[3/5] 应用修复后再次领取（预期成功并二次核验）
  [ALREADY] Demo 阅读站：今日已签到
  [CLAIMED] Demo 积分站：签到成功 +20 积分 · 真实 +20

[5/5] 价值报告与账本校验
  今日真实到账：+25 · 估算：0
  累计真实到账：+25 · 成功率：66.7% · 连续：1 天
  账本哈希链：通过（6 条回执）
```

![SignPilot 控制台 · 简单模式（默认）](docs/assets/dashboard.png)

<p align="center"><img src="docs/assets/dashboard-advanced.png" alt="SignPilot 控制台 · 高级模式" width="86%" /></p>
<p align="center"><img src="docs/assets/dashboard-dark.png" alt="SignPilot 控制台 · 高级模式深色主题" width="86%" /></p>

> **双模式极简界面**：默认「简单」模式只保留 3 个核心数字、平台列表与最近记录，默认隐藏技术选项；顶栏一键切到「高级」模式，查看信任/风险、YAML、自愈、完整账本、热力图、价值报告、授权审计、运行日志与开发者入口（MCP / CLI）。完整优化方案与验收标准见 [docs/UI_DESIGN.md](docs/UI_DESIGN.md)。

<table>
  <tr>
    <td width="50%"><img src="docs/assets/add-platform.png" alt="添加平台：网址自动检测 / 登录小窗口 / cURL 导入" /></td>
    <td width="50%"><img src="docs/assets/settings.png" alt="设置：定时 / 通知 / 开机自启 / 云端配置包" /></td>
  </tr>
  <tr>
    <td align="center">添加平台：网址自动检测、登录小窗口、cURL 导入</td>
    <td align="center">设置：后台定时、通知渠道、开机自启、云端配置包</td>
  </tr>
</table>

<p align="center"><img src="docs/assets/agents.png" alt="扫描本机 AI 工具" width="72%" /></p>
<p align="center"><sub>扫描本机：自动识别已安装的 AI 客户端/扩展，内置平台只读查询今日状态并可一键领取，未内置的可一键跳转网址检测</sub></p>

---

## 核心特性

| 特性 | 说明 |
|---|---|
| **桌面应用体验** | 双击 `SignPilot.exe`：无黑窗、独立 Edge 窗口（无地址栏）、系统托盘常驻、关窗不退出、单实例唤醒；后台定时与开机自启 |
| **MCP Server** | 6 个工具：`list_services` / `check_status` / `claim` / `vault_status` / `explain_failure` / `report`；stdio 协议，零依赖实现 |
| **内置本机适配器** | WorkBuddy（高风险，已禁用）/ Trae CN、Qoder CN（中风险，每次领取都需确认码）读取本机登录态、不填 Cookie、自动二次核验 |
| **扫描本机 AI 工具** | 一键识别已安装的 AI 客户端与编程扩展（WorkBuddy / Trae / Qoder / CodeBuddy / Cursor / Windsurf / Kiro / VS Code / Claude Code / Cline 等）；内置平台只读查询今日状态并可领取，其余可跳转网址检测 |
| **云端 GitHub Actions** | 每日北京时间 08:10 自动领取；仅允许 `risk: low` 且桌面端导出时已带有效 consent 的能力（`my_recipes/consents.json`），中高风险一律拒绝；`SECRETS_JSON` 自动注入 Secret、支持 `my_recipes/` 与 `--recipe-dir`；失败自动创建/追加去重 Issue 告警 |
| **云端账本回传** | Actions 输出 `cloud-ledger/latest.json` 快照 + artifact；桌面端 `import-ledger` / 设置里一键导入，幂等合并进本地账本与哈希链，热力图与价值报告可统计云端领取 |
| **AI 配方助手** | 接入任意 OpenAI 兼容接口，根据 cURL 或一句话描述生成合规 manifest；强制 `runtime: http`、域名与密钥自动归一化、拒绝明文敏感头；未配置 AI 时自动降级本地 cURL 规则 |
| **领完自动退出** | 桌面模式全部成功且无待确认项时倒计时自动退出；失败或有待授权项时保持运行 |
| **试用演示 / 安全演示** | 控制台一键跑完 失败→自愈→领取→幂等→哈希链；演示写入隔离目录 `<home>/demo-sandbox` 并明确标识“模拟数据，不计入真实账本”，不污染真实账本/平台列表/自愈统计；高级设置一键验证 6 类恶意配方全部被拦截（不发真实请求） |
| **首次引导与价值换算** | 3 步引导（扫描本机 → 添加平台/填密钥 → 一键领取并开定时）；积分换算人民币、订阅回本率；`expires_at` 到期提醒 |
| **云端账本自动同步** | 桌面壳后台定时拉取 GitHub Raw（`cloud-ledger` 分支）的 `cloud-ledger/latest.json` 并幂等合并；未通过 `cloud.ledger_key` HMAC 验签的账本按未验签降级（真实到账清零）；也可在设置里手动「拉取并合并」 |
| **健康度与自愈统计** | 每平台成功率（无记录显示 `—`，不再伪造 100%）、自愈候选/应用次数与**应用率**（applied / candidates，不代表修复成功率），在高级模式平台卡片与价值报告展示 |
| **脱敏诊断包** | `signpilot doctor --bundle` 生成 zip：系统信息、能力、账本校验、最近记录与审计，不含任何密钥明文 |
| **网址自动检测** | 粘贴网址 → 读取该站 Cookie 或弹出独立登录小窗口扫码 → 分析页面/JS → 发现签到接口 → 生成带权限声明的候选 manifest |
| **登录小窗口** | 独立 Edge profile + 官方 DevTools 协议读取 Cookie（含 HttpOnly），不碰个人浏览器，检测完成自动关闭 |
| **策略级能力沙箱** | 每个能力必须声明 `permissions.network.hosts`、`methods`、`secrets`、`side_effects`；越界即拒绝并写审计（策略级隔离，非操作系统沙箱） |
| **Vault 保险箱** | Windows 使用 DPAPI；其他平台使用 0600 本机密钥文件 + HMAC-SHA256 加密流 + 完整性校验；支持环境变量注入 |
| **全链路脱敏** | 日志、错误详情、接口返回统一脱敏，覆盖保险箱文件值、环境变量密钥与 Bearer/JWT/API Key 模式 |
| **严格断言 DSL** | `all/any/not`、`http_in`、`field + equals/in/contains/truthy/exists`；类型严格比较，拒绝 `True == 1`、`0 == "0"` |
| **二次核验** | 领取后可选 `verify` 请求；未通过则记 `VERIFY_FAILED`；未配置 `verify` 的金额只进“估算”，不进“真实” |
| **自愈编译器（有限范围）** | 识别 `SCHEMA_CHANGED`（404/405）→ 探测同源候选状态接口 → 生成候选 manifest → dry-run → 人工确认后落盘；不自动改写断言规则 |
| **证据账本** | SQLite 回执 + 哈希链 + HMAC 签名；幂等键去重；`signpilot ledger --verify` 可校验完整性 |
| **授权与审计** | 首次运行 / 中高风险能力必须由**人类通道**确认：桌面弹窗（MessageBoxW）展示能力范围与 6 位一次性确认码，由人类把码输入给 AI 或终端（`approval_code`）；确认码 60 秒过期、错 5 次作废、一次性、绑定能力与权限指纹；API / MCP / CLI 的 `confirm` 布尔值与 `--yes` 不再具有授权效果；**没有任何 HTTP 签发端点**；自愈改动 URL / hosts 后旧授权自动失效；授权可随时撤销；策略拒绝、授权、自愈、密钥变更全部留审计；独立 MCP 进程与 CLI `run` 会自动注册原生确认码弹窗，无 GUI 时返回 `prompt_shown=false` 并在 `next_step` 如实说明需在本机终端/桌面完成确认 |
| **定时与通知** | 多时间点定时 + 错过补跑；Bark / Server 酱 / 企微 / 飞书 / 自定义 Webhook；托盘气泡 + 右下角提醒弹窗 |
| **本地控制台** | 随机令牌引导换取 HttpOnly SameSite=Strict Cookie 会话（页面源码不含令牌） + Host/Origin 校验 + CSP + 无 CORS；看板、热力图、价值报告、日志、添加平台、填入密钥、设置、自愈弹窗 |
| **cURL 导入 / 云端配置包** | cURL 敏感值自动入保险箱；一键生成 GitHub Actions 云端配置包 zip 与 Secret 名称清单 |
| **演示平台** | 内置本地模拟站点，支持 v1 → v2 升级场景，用于 Demo 与端到端测试 |

---

## 架构

![架构图](docs/assets/architecture.svg)

- **接口层**：MCP Server · CLI · 本地 HTTP API · Web 控制台
- **应用层**：Run / Capability / Compile / Ledger / Import 服务
- **领域层**：Manifest · 严格断言 · 策略引擎 · 状态与错误分类
- **基础设施层**：Vault · SQLite · HTTP 客户端 · 通知 · 演示平台
- **横切面**：策略、审计、脱敏、限流、可观测

一次领取的完整链路：

```
AI 助手 / CLI / Web
      │  claim(service_ids, approval_code?)
      ▼
  MCP / API 网关 ── 桌面弹窗 6 位确认码（由人类读出并输入，AI 不能自行确认）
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

## 快速开始

### 环境要求

- Python 3.9+（不需要安装任何第三方包）
- 可选：`PyYAML`（更复杂 YAML 语法）、`cryptography`

### 运行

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

### 桌面应用（开发者桌面壳）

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

### 云端托管（GitHub Actions，电脑关机也能领）

1. 打开控制台「设置 → 生成云端配置包（zip）」，解压后把 `my_recipes/` 文件夹上传到 Fork 仓库根目录（其中 `consents.json` 仅包含 `risk: low` 能力的权限指纹 consent；中高风险能力云端一律拒绝）。
2. 在仓库 `Settings → Secrets and variables → Actions` 按清单逐个添加 Secret（如 `DEMO_STATION_TOKEN`、`NOTIFY_WEBHOOK`）。
3. 打开仓库 `Actions` 页启用 **SignPilot Daily Cloud**，可先点 `Run workflow` 手动试跑；之后每天北京时间 08:10 自动执行，失败会自动创建或追加去重 Issue 提醒。
4. **云端账本回传**：工作流会把本次结果提交到独立分支 `cloud-ledger` 的 `cloud-ledger/latest.json`（不再每天往 `master` 提交）并上传 artifact。桌面端执行 `signpilot import-ledger <文件或分支 Raw URL>`，或在「设置 → 云端与导出 → 拉取并合并」填入地址，即可把云端领取合并进本地账本、哈希链、热力图与价值报告（幂等，不会重复计收益）。
   - **安全**：未通过 HMAC 验签的账本会按“未验签”降级导入（`verified=False`、真实到账清零，仅保留估算并标记 `[未验签]`）；在 Vault 配置 `cloud.ledger_key` 后，云端导出会附带 `signature`，桌面端验签通过才计入真实到账。

> 本地 CLI 也支持云端同款方式：`python -m signpilot --home .signpilot-cloud run --cloud --json --ledger-out .signpilot-cloud/ledger-export.json`；设置环境变量 `SECRETS_JSON` 即可自动注入 `SIGNPILOT_SECRET_*`，`my_recipes/` 与 `--recipe-dir` 会被自动加载。云端模式仅允许 `risk: low` 且已有有效 consent 的能力，中高风险或未授权能力返回 `needs_confirmation`（退出码 3）。

### 发布与部署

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

### 接入 AI 助手（MCP）

Claude Desktop / Trae / Cursor / 其他 MCP 客户端配置示例：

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

安装为命令行后也可以写 `"command": "signpilot", "args": ["mcp"]`。

接入后可以直接对助手说：

> “看看我今天有什么积分没领，帮我领一下。”
>
> 助手会先调用 `list_services` → `claim`（返回 `needs_confirmation`、`approval_id`、`expires_in`、`prompt_shown` 与授权范围）→ 桌面弹窗显示 6 位确认码 → 你把确认码告诉助手 → 助手带 `approval_code` 再调用 → 最后用 `report` 汇报真实到账。AI 自己传 `confirm=true`、`--yes` 或 `channel=cloud/cli-auto` 都不会生效；没有任何 HTTP 端点可以签发令牌。
>
> 独立 `signpilot mcp` 进程会在首次 `claim` 时自动挂载原生确认码弹窗（`prompt_shown=true`）；无 GUI / 无头环境下 `prompt_shown=false`，`next_step` 会如实提示当前进程无法弹窗，此时请在本机交互终端运行 `signpilot run` 或使用桌面应用完成确认。待确认请求仅保存在进程内存（TTL 60 秒），MCP 客户端重启服务进程后需重新发起。CLI `signpilot run` 在交互终端下同样会弹窗并在同一进程提示输入 6 位确认码；非交互环境返回退出码 3 与 `needs_confirmation`。

### 常用 CLI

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
| `signpilot run --approval-code <6位码>` | 带人类输入的 6 位确认码执行领取 |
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

### Windows 可执行文件（可选）

```bash
python -m pip install pyinstaller
python scripts/build_exe.py        # 产物：dist/SignPilot.exe（约 7.6 MB）
```

- 双击 `SignPilot.exe`：启动本地控制台并自动打开浏览器
- `SignPilot.exe demo --open`：一键演示
- `SignPilot.exe mcp`：作为 MCP Server（stdio）运行
- `SignPilot.exe serve --port 8765` / `report --json` 等 CLI 子命令同样可用

> 也可以把 `dist/SignPilot.exe` 手动上传到 GitHub Releases 供他人下载。

---

## MCP Server

| 工具 | 输入 | 说明 |
|---|---|---|
| `list_services` | — | 服务列表、信任/风险、缺少密钥、授权状态、最近回执 |
| `check_status` | `service_ids?` | 只读查询状态，不领取、不写账本 |
| `claim` | `service_ids?`, `dry_run?`, `approval_code?` | 首次/中高风险返回 `needs_confirmation`、`approval_id`、`expires_in`、`prompt_shown` 与 `next_step`；独立 MCP 进程自动弹出原生确认码窗口，须由人类把 6 位确认码告诉你并带 `approval_code` 重试（不接受 `confirm` 布尔值）；无 GUI 时 `prompt_shown=false` 且 `next_step` 如实提示无法弹窗 |
| `vault_status` | — | 只返回 `{key: bool}`，绝不返回值 |
| `explain_failure` | `run_id` | 错误分类、原因、下一步建议、是否可自愈 |
| `report` | `days?` | 真实到账、估算、成功率、连续天数、账本校验状态 |

安全约束：`claim` 在未获得人类输入的 6 位确认码前不会发出任何请求（确认码 60 秒过期、错 5 次作废、一次性、绑定能力与权限指纹；明文码只经桌面弹窗展示，不落盘/不进日志/不进审计）；`prompt_shown` 仅在原生弹窗实际展示后为 true，无 GUI / 无头环境不会谎称已弹窗，需在本机终端交互运行 `signpilot run` 或桌面控制台完成确认；MCP 工具永远不返回明文密钥；所有动作写入账本与审计。

---

## 能力 Manifest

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

## 有限自愈：同源候选路径探测（不改写断言）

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

## 安全模型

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
- “能力沙箱”是**策略级能力沙箱（非 OS 级隔离）**：只有白名单 / ACL / 断言 / 审计，不是操作系统级沙箱或进程隔离；开启 `command` / `python` 本地能力意味着信任本机代码。
- 人工确认码仅以 SHA-256 保存在进程内存，明文只经桌面原生弹窗展示；确认后/重启即失效；不写入 HTML、日志、审计、URL、通知、SQLite 任何列或 `session.json`。API / MCP 的 `confirm` 布尔值、CLI `--yes` 不再具有授权效果；`cloud` 通道只允许 `risk: low` 且已有有效 consent 的能力。
- **同用户权限的恶意进程**仍可通过截屏 / OCR 读取桌面弹窗中的 6 位确认码，或直接篡改同用户下的本地文件；确认码机制防的是远程/无 GUI 的 AI 与程序化签发，不是同用户本机进程隔离。
- 独立 MCP / CLI 的确认码弹窗依赖本机图形环境（Windows `MessageBoxW`）；无 GUI 时 `prompt_shown=false`，需改在本机交互终端运行 `signpilot run` 或桌面应用完成确认。待确认请求只保存在进程内存（TTL 60 秒），重启 MCP 服务进程或超时后需重新发起；同一长驻 MCP 进程内带 `approval_code` 重试可完成授权。
- 演示环境与正式环境完全隔离：`signpilot demo` 写入 `<home>/demo`，控制台「试用演示」写入 `<home>/demo-sandbox`（每次重建），真实账本、平台列表、自愈统计与审计均不受影响；界面明确标注“模拟数据，不计入真实账本”。
- Windows 可执行文件**未签名**（Release 工作流支持可选的 Azure Trusted Signing，未配置时自动跳过）；**无自动更新机制**，请手动从 Releases 下载并核对 `SHA256SUMS.txt`。
- 云端账本默认未验签降级（`verified=False`、`amount_real=0`），只有配置 `cloud.ledger_key` 且 HMAC 验签通过才计入真实到账。
- 内置适配器风险等级硬编码：WorkBuddy `high`（已禁用），Trae CN / Qoder CN `medium`（每次领取都需本次确认码，即使已有 consent）。
- 内置适配器中，WorkBuddy 因旧实现会动态执行 `~/.workbuddy` 下的外部脚本，已在 2.4.0 **禁用**；Trae CN / Qoder CN 读取本机客户端登录态、禁止跟随重定向并对错误信息脱敏，但仍属于依赖客户端私有协议的适配器，平台改版可能失效。
- 网址自动检测最多保留 10 个候选，其中写操作路径只作为 POST 候选、不发送 GET 探测；写操作路径的默认成功断言仅按 HTTP 200，请在保存后补充业务码断言与二次核验。Chrome/Edge v20 加密 Cookie 无法从浏览器数据库读取，请使用「登录小窗口」。
- SSRF 防护覆盖 IP 字面量与常见混淆写法（十进制/十六进制/八进制/简写 IPv4、IPv6、localhost 后缀）；HTTP 客户端默认 `allow_local=False`，在 `urlopen` 前解析 DNS 并校验全部 IP（解析失败 fail-closed），连接后用 `getpeername()` 复核对端 IP 防 DNS rebinding。
- 账本 HMAC 密钥存于同一用户的 Vault：它能检测数据库行被静默篡改，但无法防御已经能以该用户身份解密 Vault 的攻击者。
- Windows 可执行文件默认**未做代码签名**（配置 Azure Trusted Signing Secrets 后 Release 会自动签名），SmartScreen/Defender 可能提示风险；请从 GitHub Releases 下载并用 `Get-FileHash` / `certutil` 核对 `SHA256SUMS.txt`。

漏洞报告方式见 [SECURITY.md](SECURITY.md)。

---

## 项目结构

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
│   │   ├── demo.py           # 一键演示
│   │   └── web/              # 控制台（原生 HTML/CSS/JS）
│   ├── runtime.py            # 依赖装配
│   ├── settings.py
│   └── yamlutil.py           # 零依赖 YAML 子集解析/序列化
├── tests/                    # 155 个离线测试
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

## 测试与质量

```bash
python -m unittest discover -s tests -v     # 155 个测试，全离线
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

## 2.1 相对 1.0 的变化

- 从“桌面应用”升级为 **MCP 原生运行时**：MCP / CLI / Web 共用同一套领域引擎；同时把 1.0 的桌面体验补成薄壳（托盘 + 独立 Edge 窗口 + 后台定时 + 开机自启）。
- 引入 **能力 Manifest 与策略引擎**：域名/方法/密钥/runtime 全部显式声明并强制校验。
- 引入 **严格断言 + 二次核验 + 真实/估算拆分**，修掉“HTTP 200 即成功、估算进真实收益”的乐观判定。
- 引入 **回执哈希链 + HMAC 签名 + 幂等键**，账本可校验、可去重。
- 引入 **自愈编译器**：接口升级后给出候选修复，dry-run 通过后仍需人工确认。
- 找回并升级 1.0 的平台能力：WorkBuddy / Trae CN / Qoder CN 内置本机适配器、网址自动检测、独立登录小窗口（CDP）、多时间点定时与补跑、开机自启、Bark / Server 酱 / 企微 / 飞书 / Webhook 通知、云端配置包导出。
- 修复 1.0 的安全与可靠性问题：公共目录不再加载 `.py`、云端/本地脱敏覆盖环境变量、运行器异常不再锁死、重定向不跟随、SSRF 防护、CLI 不重复通知、非 Windows 不再使用硬编码口令、网址检测不再自动 POST 试领。

---

## Roadmap

- [x] MCP Server（6 工具）+ 授权确认
- [x] 能力 Manifest、策略引擎、Vault ACL、严格断言、二次核验
- [x] 回执哈希链、幂等、价值报告、审计
- [x] 自愈编译器 MVP（HTTP 能力）
- [x] 本地 Web 控制台与一键 Demo
- [x] cURL 导入与安全 lint
- [x] 桌面壳：托盘、独立 Edge 窗口、单实例、后台定时、开机自启
- [x] 内置本机适配器（WorkBuddy / Trae CN / Qoder CN）
- [x] 网址自动检测与登录小窗口（CDP）
- [x] 通知渠道（Bark / Server 酱 / 企微 / 飞书 / Webhook）
- [x] 云端配置包导出（GitHub Actions zip）
- [x] 扫描本机 AI 工具（客户端 + 编程扩展）
- [x] AI 配方助手（OpenAI 兼容接口，安全归一化）
- [x] 领完自动退出（桌面模式倒计时）
- [x] 云端账本回传（daily.yml 快照 + import-ledger 幂等合并）
- [x] 60 秒演示动图 + 控制台「试用演示」+ 安全演示 + 首次 3 步引导
- [x] 价值换算 / 回本率 / 到期提醒 / 健康度与自愈统计
- [x] 云端账本自动同步（桌面后台定时拉取）
- [x] Release 自动构建（exe + SHA256SUMS + GitHub Release）与 Dockerfile
- [x] 脱敏诊断包 `doctor --bundle`、加密 KAT、模糊测试、契约回放
- [ ] 真实平台适配器扩展（需真实账号调研；已提供回放契约测试框架与健康度指标）
- [ ] exe 代码签名（Release 已预留 Azure Trusted Signing 条件步骤；需配置证书）与 Ed25519 签名配方市场
- [ ] 自动更新机制（2.5.1 仅显示版本号与 Releases 链接，不自动下载/替换）
- [ ] 云端 Runner + 端到端加密同步（信封加密、冲突合并）
- [ ] 浏览器登录小窗口捕获接入自愈编译器
- [ ] 能力签名（Ed25519）与信任分级市场
- [ ] 到期 / 兑换提醒与更多能力包（续期、权益、账单）
- [ ] 团队工作区与额度看板

详见 [docs/ROADMAP.md](docs/ROADMAP.md)。

---

## 贡献

欢迎提交 Issue、能力示例、测试与文档改进。开始之前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。提交能力时请确保：

- 不包含任何真实 Cookie / Token / 账号信息；
- 声明完整的 `permissions` 与 `assert`；
- 通过 `signpilot capability validate`、`signpilot capability lint` 与全部测试。

## 许可证

[MIT](LICENSE)

## 免责声明

本项目仅供学习交流与个人效率提升使用。请仅用于你本人拥有或已获授权的账号，遵守目标平台的服务条款与所在地法律法规；请勿用于批量刷号、绕过风控或商业牟利。因账号风控、接口变更或密钥管理不当造成的任何后果由使用者自行承担。
