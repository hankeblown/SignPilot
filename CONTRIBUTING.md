# 贡献指南

感谢你愿意改进 SignPilot！在提交 Issue 或 PR 之前，请花两分钟阅读以下约定。

## 开发环境

- Python 3.9+
- 无需安装第三方依赖即可运行与测试
- 可选：`pip install -e ".[dev,yaml]"`（ruff / PyYAML）

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m unittest discover -s tests -v
python scripts/check_examples.py
python -m signpilot --home .dev-home demo --no-serve
```

## 代码结构约定

```text
core/        领域层：不 import infra / interfaces / 网络 / 文件系统
app/         应用层：编排用例；通过构造注入依赖
infra/       基础设施：Vault、SQLite、HTTP、通知、演示平台
interfaces/  接口层：MCP、CLI、HTTP API、Web、Demo
```

- 依赖方向只能是 `interfaces → app → core`；`infra` 只被 `app` 与 `runtime.py` 使用。
- 领域逻辑不要写进 HTTP handler；`interfaces/http_api.py` 只负责鉴权、路由与转发。
- 所有用户可见的错误信息必须经过 `redact()`（涉及密钥时）。
- 新增安全相关行为必须同时补充测试。

## 提交能力（Capability）

能力是声明式 YAML，不是脚本。提交前请确保：

1. 不包含任何真实 Cookie / Token / 账号信息；敏感值一律使用 `{{vault.<key>}}` 并在 `permissions.secrets` 中声明。
2. `permissions.network.hosts` 只列必要域名；`methods` 只列必要方法。
3. 配置 `assert.success`（优先业务码 + HTTP 码双条件，`strict: true`）与 `already`。
4. 尽量配置 `verify` 二次核验与 `status_request` 只读查询。
5. 运行并通过：

```bash
signpilot capability validate my_capability.yaml
signpilot capability lint my_capability.yaml
```

6. 不要提交 `command` / `python` 类型的公共能力；代码类能力仅限本地、`trust: local` 且需用户显式开启。

## 提交 PR

- 一个 PR 聚焦一件事；说明动机、行为变化与验证方式。
- 涉及安全模型、策略引擎、账本口径的改动请在描述中明确威胁与边界。
- 确保 CI（Ubuntu / Windows × Python 3.9 / 3.12）全部通过。
- 不要在日志、测试夹具或文档中写入真实密钥。

## 报告问题

- 普通 Bug / 功能建议：使用 Issue 模板。
- 安全漏洞：不要公开 Issue，请按 [SECURITY.md](SECURITY.md) 私下报告。

## 行为准则

参与本项目即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
