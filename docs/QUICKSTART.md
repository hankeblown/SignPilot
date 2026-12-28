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

1. 首次使用可点「扫描本机」查看已安装的工具，登录客户端后再点「查询已安装平台」。也可以在首页点「刷新状态」查询当前列表。行内「查询」只查一个平台。
2. 「今日已核验到账」是本次奖励。「剩余额度」来自平台明确返回的余额，显示 `0` 表示余额为零，「未获取」表示没有可用的余额字段。
3. 使用行内「领取」处理单个平台。「领取待办」只处理当前列表中符合条件的平台。已完成、已停用、未核验和需要解决登录问题的平台会跳过。没有可批量领取的项目时按钮自动收起。
4. 核对桌面弹窗中的授权范围后输入 6 位码。暂时关闭输入框，可在本次授权过期前从看板继续。命令行用户应在同一交互进程输入，MCP 客户端需在同一个服务进程中重试。
5. 在「设置」里修改主题和定时计划。定时按电脑本地时间执行，配方的 `refresh_at` 按平台时区显示。只有已授权的低风险项目能在无人确认时执行。
6. 点击平台右侧箭头可查看余额、上次领取和「参与领取」开关。点击「最近记录」展开简洁列表。高级模式还会展示授权、配方和重复回执。

### 已领、暂不可领与需要登录

- 「待跟进」只在有相应平台时出现。需要登录时，在客户端重新登录或更新密钥，再点「重新查询」。暂不可领时请等待活动开放。
- 账户余额最多显示 5 分钟。已领取的查询结果可以保留到平台下一次刷新，未配置刷新时间时保留到平台当地午夜。已有到账回执仍按自然日核算。
- 桌面版可在「设置」单独开启刷新提醒，保持系统托盘运行即可。提醒只使用配置的参考时间，不代表平台一定有可领取的奖励。
- 点击「设置」里的「检查更新」才会查询 GitHub。有新版本时，请先退出系统托盘中的旧版，备份数据目录，再用发布页上的 EXE 替换旧文件。

### 桌面应用模式

```bash
python -m signpilot                 # 托盘 + 独立 Edge 窗口 + 后台定时
python -m signpilot --background    # 后台模式（开机自启用，不弹窗）
```

双击 `SignPilot.exe` 等价于桌面模式：自动隐藏控制台、打开无地址栏的 Edge 独立窗口、右下角托盘常驻；关闭窗口不会退出，继续按定时任务运行；再次双击会唤醒已有实例。控制台内可：

- 「添加平台」：粘贴网址自动检测 / 弹出登录小窗口 / 粘贴 cURL 导入
- 「填入密钥」会在平台缺少 Cookie 或 Token 时出现。展开平台可更新已保存的密钥。
- 「设置」：多时间点定时、通知渠道、开机自启、云端配置包与导出

### Windows 可执行文件（可选）

```bash
python -m pip install pyinstaller
python scripts/build_exe.py        # 产物：dist/SignPilot.exe
```

双击 `SignPilot.exe` 会启动本地控制台并打开浏览器；也支持 `SignPilot.exe demo --open`、`SignPilot.exe mcp`、`SignPilot.exe serve --port 8765` 等全部子命令。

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
