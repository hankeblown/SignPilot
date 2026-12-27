# 安全政策（Security Policy）

## 支持版本

| 版本 | 支持状态 |
| :--- | :--- |
| 1.x | ✅ 积极维护 |

## 报告漏洞

如果你发现安全漏洞（例如：本地 API 鉴权绕过、密钥明文泄露、保险箱解密缺陷、Edge 隔离失效导致个人数据暴露等），**请不要在公开 GitHub Issues 中直接披露细节或 PoC**。

请通过 GitHub 仓库的 **Security → Report a vulnerability**（私密安全报告）提交，或联系仓库维护者邮箱。我们通常在 48 小时内响应，并在修复发布前与你协商披露时间。

## 凭证存储说明

- Windows 本地：密钥保存在 `data/vault.bin`，经当前用户 DPAPI 加密。任何能登录你 Windows 会话并运行代码的进程理论上都可以调用 DPAPI 解密——这是操作系统级保护的边界，请勿在不受信任的电脑上运行本应用。
- `data/` 目录已被 `.gitignore` 排除，请勿手动使用 `git add -f data/` 强制提交。
- 云端运行时通过环境变量 `SIGNPILOT_SECRET_*` 注入，用完即随 Runner 销毁。
