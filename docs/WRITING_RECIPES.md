# 配方编写指南（YAML）

把 `.yaml` 文件放到 `custom_recipes/`（本地私用，不进 Git）或 `my_recipes/`（可提交到 Git 供云端运行），重启或保存后自动加载。

## 完整字段参考

```yaml
id: my_site                  # 必填，唯一 ID（字母/数字/下划线/中划线）
name: 我的站点               # 显示名称
version: "1.0"
description: 一句话描述
category: 积分               # 积分 = 计入收益统计；工具 = 只记成功不记积分收益
icon: M                      # 卡片左上角字母图标
color: "#4f7cff"             # 图标背景色
enabled: true                # 默认是否参与一键领取
points_value: 10             # 预计积分（用于幂等返回无积分字段时兜底显示）

# 1. 声明敏感项（值存在加密保险箱，不写进本文件）
vault_schema:
  - key: my_site.cookie      # 本地引用 {{vault.my_site.cookie}}
    label: 登录 Cookie       # 设置界面里显示的输入框名称
    secret: true
    required: true           # 必填缺失时界面提示“缺密钥”

# 2. 非敏感可调参数（界面“设置”里可改）
config_schema:
  - key: area_id
    label: 签到地区 ID
    type: text               # text 或 number
    default: "1"

# 3. HTTP 请求定义
kind: http                   # 默认 http；填 command 则执行本地命令
request:
  method: POST               # GET / POST / PUT ...
  url: https://api.example.com/sign?area={{config.area_id}}
  headers:
    Cookie: "{{vault.my_site.cookie}}"   # 引号包起来避免特殊字符歧义
    X-Device: SignPilot
  json:                      # dict/list 会自动序列化为 JSON 并设 Content-Type: application/json
    date: "{{date}}"         # 内置变量：{{date}} YYYY-MM-DD，{{ts}} 秒级时间戳
  # 或者用 body: 'raw=string'（原始字符串）
  # timeout: 30              # 请求超时秒数（默认取全局设置 60）

# 4. 判定规则（按以下顺序匹配）
# 4.1 幂等“今日已领”：命中则记 ALREADY，不算失败
already_text:
  - 已签到
  - 已经签
already_json:                # 或用 JSON 规则判定（优先于 expect_json）
  field: code
  equals: 40001

# 4.2 成功条件：支持 field/equals、field/in、field/contains、field/truthy、http_in
expect_json:
  field: code
  equals: 0
  # http_in: [200]          # 也可单独按 HTTP 状态码判定，如 status_ok: [204]

message_field: msg           # 提取提示语的点号路径（可选）
amount_field: data.amount    # 提取积分数值的点号路径（可选，支持数组下标 a.list.0.val）

# 5. 纯查询状态接口（可选，「仅查询状态」按钮调用；不配置则返回“不支持纯查询”）
status_request:
  method: GET
  url: https://api.example.com/sign/status
  headers:
    Cookie: "{{vault.my_site.cookie}}"
claimed_json:                # 命中说明今日已领 → ALREADY
  field: data.signed
  equals: true
claimed_text: []             # 命中关键词说明今日已领 → ALREADY
ready_text: ["待签到"]       # 命中说明待领取 → READY

# 6. 领取成功后的二次核验（可选）
# 若核验失败会把结果反转为 FAILED，防止接口假成功
verify:
  request:
    method: GET
    url: https://api.example.com/sign/status
    headers:
      Cookie: "{{vault.my_site.cookie}}"
  expect_json:
    field: data.signed
    equals: true
```

### 断言规则小技巧
- `expect_json: { http_in: [200, 204] }`：只看 HTTP 状态码。
- `expect_json: { field: data.status, in: ["OK", "SUCCESS"] }`：枚举匹配。
- 字符串中包含检查：`expect_json: { field: message, contains: "成功" }`。

## 本地命令扩展（无需写 HTTP）

```yaml
id: run_local_script
name: 执行签到脚本
category: 工具
kind: command
command: python C:/scripts/my_checkin.py
timeout: 120
```
Windows 下自动隐藏命令行黑框；退出码 `0` 记为成功（DONE / CLAIMED），非 0 记为失败并截取输出到详情。

## Python 插件扩展（适合复杂登录流）

在 `custom_recipes/` 新建 `my_plugin.py`，定义 `Plugin` 类：

```python
from signpilot.models import TaskResult, CLAIMED, ALREADY

class Plugin:
    plugin_id = "my_py_plugin"
    name = "我的复杂签到"
    description = "需要多步加密的平台"
    category = "积分"
    icon = "P"
    version = "1.0"
    config_schema = [{"key": "region", "label": "地区", "default": "cn"}]
    vault_schema = [{"key": "py.secret", "label": "账号密码", "secret": True, "required": True}]
    doc = "插件说明"

    def run(self, ctx) -> TaskResult:
        # ctx.get("region") 读 config_schema 值；ctx.vault.get("py.secret") 读保险箱
        return TaskResult(CLAIMED, "签到成功", amount=20, verified=True)

    def status(self, ctx):
        return TaskResult(ALREADY, "今日已签", verified=True)
```
