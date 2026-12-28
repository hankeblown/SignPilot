# 快速开始

> SignPilot 是本地优先的 AI 工具每日额度管理助手：自动领取 Trae CN、Qoder CN 等工具的每日免费积分，并用可验证账本记录真实到账。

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

`demo` 会在本机启动一个模拟平台，并依次演示：旧接口失败 → 自愈编译 → 领取成功 → 二次核验 → 幂等去重 → 价值报告，最后打开本地控制台。

> Windows 用户也可以直接从 [GitHub Releases](https://github.com/hankeblown/SignPilot/releases/latest) 下载 `SignPilot.exe`，无需安装 Python；下载后请用 `Get-FileHash` / `certutil` 与 `SHA256SUMS.txt` 核对。

如果只想跑完脚本不开控制台：

```bash
python -m signpilot demo --no-serve
```

### 桌面应用模式

```bash
python -m signpilot                 # 托盘 + 独立 Edge 窗口 + 后台定时
python -m signpilot --background    # 后台模式（开机自启用，不弹窗）
```

双击 `SignPilot.exe` 等价于桌面模式：自动隐藏控制台、打开无地址栏的 Edge 独立窗口、右下角托盘常驻；关闭窗口不会退出，继续按定时任务运行；再次双击会唤醒已有实例。控制台内可：

- 「添加平台」：粘贴网址自动检测 / 弹出登录小窗口 / 粘贴 cURL 导入
- 「填入密钥」：缺少 Cookie/Token 的平台卡片直接弹出输入框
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
signpilot run --ids my_site --yes    # 重新验证
```

控制台里也可以点击服务卡片上的「自愈」，在弹窗中查看 diff 后确认应用。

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
