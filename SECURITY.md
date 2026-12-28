# 安全策略

## 报告漏洞

如果你发现安全问题，请不要公开提交 Issue。请通过 GitHub Security Advisories（仓库 Security → Report a vulnerability）私下报告，并尽量包含：

- 影响版本与运行平台
- 复现步骤或最小 PoC
- 影响范围（密钥泄露、越权请求、账本篡改、本地 API 绕过等）
- 你建议的修复方向（可选）

我们会尽快确认并在修复后致谢（如你愿意）。

## 安全设计摘要

| 承诺 | 实现 |
|---|---|
| 密钥不出保险箱 | `Vault.get_for(cap, key)` 只允许读取 manifest `permissions.secrets` 声明的 key；API / MCP / 日志不返回明文 |
| 只做声明过的事 | `PolicyEngine` 校验域名白名单、方法白名单、SSRF、runtime；HttpClient 禁用重定向 |
| 密钥存储 | Windows DPAPI；其他平台 HMAC-SHA256 加密流 + 完整性校验；支持 `SIGNPILOT_SECRET_*` 环境变量注入 |
| 全链路脱敏 | `redact()` 覆盖保险箱文件值、环境变量密钥、Bearer / JWT / `sk-` 模式 |
| 动作可验证 | 回执哈希链 + HMAC 签名；`signpilot ledger --verify` 可校验 |
| 本地 Web 防护 | 随机 256-bit 令牌 + Host/Origin 校验 + 拒绝 OPTIONS + CSP + 无 CORS |
| 供应链 | 公共能力不再加载 `.py`；代码类能力必须 `trust: local` + 本地 Runner + 显式 opt-in；云端拒绝 |

## 已知边界（非漏洞）

- **本机同用户恶意软件**：DPAPI 与非 Windows 密钥文件都绑定当前用户；同一用户下的恶意进程可以调用 DPAPI 解密。这是本地保险箱模型的固有边界。
- **明文密钥输入路径**：`signpilot vault set` / 本地 Web 的 `/api/vault/set` 会把值经本机回环传输；请勿在不可信的多用户机器上使用。
- **浏览器自动化**：当前版本不读取或解密个人浏览器 Cookie 数据库。
- **第三方平台风险**：自动化操作可能触发平台风控或违反服务条款，请仅用于你本人账号并遵守平台规则。
- **AI 生成内容**：自愈候选与导入能力必须经静态校验、dry-run 与人工确认；不要盲目信任未复核的 manifest。

## 安全相关配置

- `settings.allow_local_code` 默认 `false`；开启后本地 `command`/`python` 能力才会运行（云端永远拒绝）。
- `risk: high` 的能力每次执行都需要用户确认。
- `permissions.network.allow_local` 默认 `false`；仅本地演示或自托管服务才应设为 `true`。
- 非 Windows 建议设置 `SIGNPILOT_VAULT_KEY`，避免仅依赖本机密钥文件。
