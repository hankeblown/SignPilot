# 参与贡献（Contributing）

感谢你愿意让 SignPilot 变得更好！

## 提交新平台配方（最简单、最受欢迎的贡献）

1. Fork 仓库并新建分支：`git checkout -b feat/add-my-platform`。
2. 通过桌面端「cURL 导入工坊」生成 YAML（或参考 [docs/WRITING_RECIPES.md](docs/WRITING_RECIPES.md) 手写）。
3. **确认 YAML 里没有任何真实 Cookie、Token 或 Authorization 值**，只使用 `{{vault.xxx}}`。
4. 将文件放到 `my_recipes/<platform>.yaml`，确保 `id` 不与已有配方冲突。
5. 本地运行检查：
   ```bash
   python -m unittest discover -s tests -v
   python scripts/lint_recipes.py
   ```
6. 提交 PR，并在描述里说明平台名称、接口返回示例以及刷新时间（例如每日 0 点还是 10 点刷新）。

## 提交代码改动

- 核心包 `signpilot/` 保持**纯标准库运行时依赖**，新增 pip 依赖前请先在 Issue 讨论。
- 新增引擎行为请补充 `tests/` 下的离线单元测试（使用本地 mock HTTP server，测试不能依赖外部网络）。
- PR 通过 CI（Windows + Ubuntu、密钥泄露 lint）后再请求合并。

## 安全边界

不要在测试、示例、截图或 Git 提交历史中留下任何真实凭证。如果误提交过真实 Cookie，请立即去对应平台退出登录/吊销会话，并重写 Git 历史（仅删除文件不够）。
