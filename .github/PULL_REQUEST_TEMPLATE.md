## 这个 PR 做了什么

<!-- 一句话说明动机与行为变化 -->

## 变更类型

- [ ] Bug fix
- [ ] New feature
- [ ] Security / policy
- [ ] Capability manifest / example
- [ ] Docs

## 验证

- [ ] `python -m unittest discover -s tests -v` 通过
- [ ] `python scripts/check_examples.py` 通过
- [ ] `python -m signpilot --home .pr-home demo --no-serve` 通过
- [ ] 新增/修改的行为有对应测试

## 安全自查

- [ ] 没有提交真实 Cookie / Token / 账号信息
- [ ] 涉及密钥的错误信息已脱敏
- [ ] 涉及权限/策略/账本口径的改动已说明威胁与边界
- [ ] 公共能力不包含 `command` / `python` runtime
