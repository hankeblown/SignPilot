# 快速开始

> 用 SignPilot 集中查看 AI 工具的每日待办、余额和领取记录。Trae CN 和 Qoder CN 的内置适配器提供活动状态，每次领取都要人工确认。

## 1. 运行环境

- Python 3.9 及以上
- 无需安装第三方依赖
- 可选：`PyYAML`、`cryptography`

## 2. 一键体验

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m signpilot demo --open
```

`demo` 会启动模拟平台，依次演示接口变更、修复、领取、核验和去重，最后打开隔离看板。积分站返回余额，阅读站仅返回奖励。两项完成后，模拟账本应有 25 分。每次演示都保留独立目录，同名目录已存在时会自动加后缀。

> Windows 用户也可以直接从 [GitHub Releases](https://github.com/hankeblown/SignPilot/releases/latest) 下载 `SignPilot.exe`，无需安装 Python；下载后请用 `Get-FileHash` / `certutil` 与 `SHA256SUMS.txt` 核对。

如果只想跑完脚本不开控制台：

```bash
python -m signpilot demo --no-serve
```

### 看懂每日待办

以下操作适用于 Windows v2.7.0。参见[界面说明](UI_DESIGN.md)。

1. 在 Windows 桌面版首页点「平台登录」。选择 WorkBuddy、Trae CN 或 Qoder CN，在官方客户端完成登录后，回到这里点「我已登录，刷新状态」。已登录的账号可以直接查询或领取。
2. 在「全部」里点「一键领取」。程序先查询，再领取可领积分，自动跳过已领平台。只想看状态可以点「刷新状态」。行内「领取」只处理该平台。若只想领取已确认可领的平台，切到「可领取」再点「一键领取」。
3. 首次及中高风险领取会打开「SignPilot · 领取验证码」。核对平台和权限后，在 SignPilot 的确认框里输入 6 位数字。关闭提示后仍可输入原码。若没看到窗口，点击输入框旁的「重新获取验证码」，旧码会立即失效。这个操作只换码，不会执行领取。若关闭了输入框，可在倒计时结束前点「继续授权」。
4. 在「领取记录」点日期查明细，或按平台和结果筛选。已核验到账、估算和平台余额分开显示。余额为 `0` 表示平台返回了零，「未获取」表示没有可用的余额字段。
5. 点击平台行展开详情。关闭「参与领取」后，该平台也会退出托盘和定时任务的待办列表。授权、日志、MCP 配置和命令在「开发工具」中。
6. 点击首页「定时领取」设置一个或多个时间点。定时按电脑时间执行，配方的 `refresh_at` 按平台时区显示。只有已授权的低风险项目能在无人确认时执行。

### WorkBuddy 每日积分（新版 Windows EXE）

1. 在首页点「刷新状态」，或在 WorkBuddy 这一行点「查询」。日常查询、「一键领取」和登录后的刷新都不会启动客户端、切换窗口或翻动卡片。要领取积分，需要客户端已经打开并登录，且能看到每日奖励卡片。
2. 客户端关闭时会跳过。需要打开时可点「打开客户端」。如已在运行但卡片不可见，请展开 WorkBuddy 详情点「查看加油站」。只有这一步会主动唤醒已运行的窗口并切换到卡片，查看本身不会领取。
3. 如果显示「已领取」，今天就不用再操作了。若显示「可领取」，可点行内「领取」，也可从首页直接用「一键领取」。核对平台和操作后，在 SignPilot 输入桌面验证码。
4. 查询卡住时，SignPilot 会在剩余时间内尝试重新读取一次。普通刷新默认限时 6 秒，「查看加油站」默认限时 9 秒。如果设置了更短的超时，则以设置为准。若仍提示「查询超时」或「读取失败」，从系统托盘打开 WorkBuddy，展开侧栏，再点「查看加油站」。
5. 程序只会提交一次明确匹配的每日奖励，不点邀约。活动卡片标注的积分与实际到账分开显示。只找到加油站入口、看到邀约或卡片消失时，均不会据此认定领取成功。
6. 若提示「结果未知」，请在客户端核对领取结果。程序不会在当天自动重发领取请求。

旧版外部脚本始终禁用。新版只使用已打包的 Windows 桌面组件。源码直接运行、独立 Web 服务、CLI、MCP 和云端均不启用该组件。

### 已领、暂不可领与需要登录

- 「需登录」只在有平台需要登录时出现。点「去登录」打开官方客户端。「未启用」表示这个平台不参与领取，点击「启用」即可恢复。登录不会代替你启用平台。
- 账户余额最多显示 5 分钟。已领取的查询结果可以保留到平台下一次刷新，未配置刷新时间时保留到平台当地午夜。已有到账回执仍按自然日核算。
- 桌面版可在「设置」单独开启刷新提醒，保持系统托盘运行即可。提醒只使用配置的参考时间，不代表平台一定有可领取的奖励。
- 如果领取成功但积分数量待核对，请先看官方客户端记录。请勿重复领取。WorkBuddy 当天确认已领后，普通查询会沿用原确认时间，不再访问客户端。

### 查看运行统计

在「领取记录」展开「运行统计」，选择 7 天或 14 天。统计使用本机真实数据，不需要另开定时任务。连续天数从今天往前数，缺一天就会中断。「三个平台都有记录」要求当日三个平台各有有效尝试。查询成功只说明读到了活动状态。用户已领过、没有活动或客户端没有打开时跳过，演示和缓存不会增加样本。未确认的领取计入分母，单独列出，因此成功率与失败率合计可能低于 100%。P95 指按耗时从短到长排列后，覆盖前 95% 样本的耗时。只收集到一笔时，这个数就是该笔耗时。

在命令行执行 `SignPilot.exe stability --days 7` 或 `SignPilot.exe stability --days 14 --json` 可读取同一份数据。查询样本只保存日期、平台、结果类别和耗时，下次记录时清理超出 14 天的样本。领取统计来自已有本地账本，不会回填历史查询。

### 安装更新

- 首次升级到 v2.7.0 请从 [Releases](https://github.com/hankeblown/SignPilot/releases/latest) 下载，先[核对签名](WINDOWS_UPDATE.md)。从系统托盘退出旧版后替换 EXE，保留原来的数据目录。
- 签名版在「设置 → 通用」提供「检查更新」。发现新版本后，点「下载并验证」，核对通过后可点「安装并重启」。
- 退出时自动更新默认关闭。开启后，程序每天最多自动检查一次，下载并验证后等空闲退出时安装。领取中或等待验证码时不会因更新自动重启。

### 桌面应用模式

```bash
python -m signpilot                 # 托盘 + 独立 Edge 窗口 + 后台定时
python -m signpilot --background    # 后台模式（开机自启用，不弹窗）
```

双击 `SignPilot.exe` 等价于桌面模式：自动隐藏控制台、打开无地址栏的 Edge 独立窗口、右下角托盘常驻；关闭窗口不会退出，继续按定时任务运行；再次双击会唤醒已有实例。控制台内可：

- 「添加平台」：粘贴网址自动检测 / 弹出登录小窗口 / 粘贴 cURL 导入
- 「填入密钥」会在平台缺少 Cookie 或 Token 时出现。展开平台可更新已保存的密钥。
- 「设置」：多时间点定时、通知渠道、开机自启、云端配置包与导出

### 刷新提醒与免打扰

可按电脑本地时间设置免打扰时段。

1. 在桌面「设置 → 通知」打开「平台刷新时提醒我」。提醒默认关闭，不需要同时开启自动领取。
2. 如需夜间静音，勾选「设置免打扰时段」。例如设置 22:00 到次日 08:00，22:00 起跳过刷新提醒，08:00 恢复。开始和结束不能相同。
3. 保存设置并保持托盘运行。免打扰使用电脑本地时间，平台刷新使用配方时区。跳过的提醒不会补发。关闭刷新提醒会保留上次的时段，单独取消免打扰并保存可清空时段。

免打扰只影响刷新提醒，定时任务、人工授权和任务结果通知仍按原设置工作。系统接受通知后，SignPilot 不会重复弹窗。看不到横幅时，可检查 [Windows 的通知总开关、应用横幅和请勿打扰](https://support.microsoft.com/zh-cn/windows/experience/notifications-and-do-not-disturb-in-windows)。SignPilot 不会修改这些系统选项。

开发者可在 Windows 仓库根目录手动运行 `python scripts/check_windows_reminders.py`。它临时创建一个测试托盘和模拟配置，验证关闭、免打扰、拒收、恢复和去重，最多会出现一条测试通知。脚本只向自己的测试窗口发送任务栏重建消息，退出时清理测试目录。收到系统回调仍需单独核对屏幕上是否出现横幅。

### Windows 可执行文件（可选）

请在 Windows x64 构建机上安装 .NET Framework 4.8 SDK，确保能够找到 `TlbImp.exe`。日常运行单文件 EXE 无需安装开发工具。

```bash
python -m pip install pyinstaller
python scripts/build_exe.py        # 产物：dist/SignPilot.exe
```

双击 `SignPilot.exe` 打开独立控制台窗口。再次启动会唤醒已有窗口。也支持 `SignPilot.exe demo --open`、`SignPilot.exe mcp`、`SignPilot.exe serve --port 8765` 等子命令。

## 3. 数据目录

默认 `~/.signpilot/`：

```text
~/.signpilot/
├── capabilities/     # 你的能力 manifest（YAML）
├── vault.bin         # 加密保险箱
├── history.db        # 回执账本（SQLite）
├── settings.json     # 非敏感设置
└── vault.key         # 仅非 Windows 且未设置 SIGNPILOT_VAULT_KEY 时生成
```

通过 `--home <dir>` 或 `SIGNPILOT_HOME` 自定义。

## 4. 接入 AI 助手（MCP）

在 Claude Desktop / Trae / Cursor 等客户端的 MCP 配置中添加：

```json
{
  "mcpServers": {
    "signpilot": {
      "command": "python",
      "args": ["-m", "signpilot", "mcp"],
      "env": { "SIGNPILOT_HOME": "C:/Users/you/.signpilot" }
    }
  }
}
```

或者先安装：

```bash
pip install -e .
```

然后使用 `"command": "signpilot", "args": ["mcp"]`。

## 5. 从 cURL 添加一个真实站点

1. 在浏览器中登录目标站点，打开 F12 → Network，右键某条请求 → Copy as cURL。
2. 保存为 `curl.txt`，执行：

```bash
signpilot import-curl curl.txt --id my_site --name "我的站点"
```

3. 检查生成的 manifest 与 lint 提示：

```bash
signpilot capability lint ~/.signpilot/capabilities/my_site.yaml
```

4. 先 dry-run 看授权范围：

```bash
signpilot run --ids my_site --dry-run
```

5. 补充业务断言（推荐）后运行（首次/中高风险会弹出 6 位确认码，在交互终端直接输入）：

```bash
signpilot run --ids my_site
```

> `--yes` 仅映射 `channel=cli-auto`，只复用已有低风险授权，不等同于人工确认；中高风险每次领取都需要本次确认码。

自动导入默认只按 HTTP 200/201 判定成功，并标记 `needs_review: true`。建议在 `assert.success` 中加入业务码断言，例如：

```yaml
assert:
  success: { http_in: [200], field: code, equals: 0, strict: true }
```

## 6. 自愈

当接口升级导致 404/405：

```bash
signpilot run --ids my_site          # 看到 SCHEMA_CHANGED 提示
signpilot heal my_site               # 生成候选修复并展示 diff
signpilot heal my_site --apply       # 确认应用
signpilot run --ids my_site          # 在当前终端按提示确认并验证
```

在控制台切换到「高级」，展开对应平台，点击「自愈」，核对差异后再决定是否应用。

## 7. 测试

```bash
python -m unittest discover -s tests -v
python scripts/check_examples.py
```

## 8. 常见问题

**Q：密钥会被打印或上传吗？**
不会。Vault 只返回布尔状态；日志与错误详情经过 `redact()`；MCP 工具不返回明文。

**Q：为什么首次领取会要求确认？**
每个能力首次运行都会在桌面弹窗展示授权范围（域名、密钥、副作用、URL）与 6 位一次性确认码；`risk: medium` / `high` 的能力每次领取都需要本次确认码。人类把确认码输入交互终端（或告知 MCP 助手）后才会执行；可随时在控制台或 API 撤销低风险授权。

**Q：为什么我的能力结果是 `UNVERIFIED`？**
没有声明 `assert.success`。请补充业务断言，系统拒绝在无断言时判定成功。

**Q：为什么真实到账是 0，但显示“估算”？**
能力未配置 `verify` 二次核验，或金额字段标记为 `kind: estimated`。只有核验通过的真实金额才计入真实到账。

**Q：非 Windows 平台保险箱安全吗？**
默认使用本机 0600 密钥文件 + HMAC-SHA256 加密流与完整性校验；建议设置 `SIGNPILOT_VAULT_KEY` 环境变量，或后续接入系统钥匙串。

**Q：能不能在云端运行？**
当前版本以本地为主；`runner="cloud"` 已强制拒绝代码类能力。云端 Runner 与端到端加密同步在路线图中。
