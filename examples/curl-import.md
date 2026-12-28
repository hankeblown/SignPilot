# 从 cURL 导入一个能力

1. 在浏览器登录目标站点，按 `F12` → Network，找到签到/领取请求，右键 **Copy as cURL**。
2. 把内容保存为 `curl.txt`（或直接通过管道传入）。
3. 运行导入：

```bash
signpilot import-curl curl.txt --id my_site --name "我的站点"
```

导入器会：

- 解析方法、URL、请求头与 JSON/表单请求体；
- 把 `Cookie` / `Authorization` / `X-Token` 等敏感头与请求体中的敏感字段抽进加密保险箱；
- 在 manifest 中用 `{{vault.<id>.<key>}}` 占位，并把 key 声明到 `permissions.secrets`；
- 生成 `permissions.network.hosts` / `methods` 白名单；
- 标记 `needs_review: true`，并提示“只按 HTTP 200/201 判定成功”的弱断言风险。

导入后请务必复核：

```bash
signpilot capability lint ~/.signpilot/capabilities/my_site.yaml
```

建议手动补充业务断言与二次核验：

```yaml
assert:
  success: { http_in: [200], field: code, equals: 0, strict: true }
  already: { field: code, equals: 40001, strict: true }

verify:
  request:
    method: GET
    url: https://api.example.com/api/status
    headers:
      Cookie: "{{vault.my_site.cookie}}"
  expect: { field: data.signed, equals: true, strict: true }
```

然后先 dry-run 看授权范围，再正式执行：

```bash
signpilot run --ids my_site --dry-run
signpilot run --ids my_site --yes
```

> 安全提醒：不要把真实 Cookie/Token 写进 YAML、截图或 Issue；保险箱之外出现的明文密钥都视为已泄露。
