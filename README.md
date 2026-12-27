<div align="center">

# 🧭 SignPilot · 积分领航

**AI 时代的多平台签到与积分自动驾驶。**
粘贴一条 cURL → 5 秒生成零明文密钥的安全配方 → 本地一键领，或云端 24 小时替你领。

[English](README.en.md) · [快速上手](#-快速上手) · [云端托管（电脑关机也能领）](#-云端无人值守github-actions) · [编写配方](docs/WRITING_RECIPES.md)

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/运行时依赖-0_纯标准库-brightgreen)
![Platform](https://img.shields.io/badge/Desktop-Windows-0078D6?logo=windows)
![License](https://img.shields.io/badge/License-MIT-yellow)
![PRs Welcome](https://img.shields.io/badge/PRs-welcome-ff69b4.svg)

</div>

![SignPilot 桌面仪表盘](docs/assets/hero.png)

---

## 💡 为什么重做签到这件事？

过去的签到工具陷入两个极端：要么在本地写一堆硬编码脚本、Cookie 直接摊在配置文件里，电脑一关机就断签；要么得搭青龙面板、Docker、Redis，维护成本比手动签到还高。

**SignPilot 换了一个思路：把「密钥」和「配方」彻底分离。**

| 对比项 | 传统签到脚本 / 青龙 | **SignPilot** |
| :--- | :--- | :--- |
| 添加一个新平台 | 找现成代码或手写脚本 | **浏览器 F12 复制 cURL → 粘贴即生成配方** |
| Cookie / Token 存哪 | 明文写在 `.env` / 配置 / 代码里 | **Windows DPAPI 加密保险箱**（或 GitHub Secrets 环境变量） |
| 分享配方给别人 | 心惊胆战怕泄露 Cookie | **YAML 只含 `{{vault.xxx}}` 占位符**，CI 自动扫描明文泄露 |
| 电脑关机了怎么办 | 断签 | **GitHub Actions 云端定时执行** + 失败自动建 Issue 提醒 |
| 积分收益统计 | 重复运行越加越多、虚高 | **按 `(日期, 平台)` 去重取最大值**，还有 Streak 和热力图 |
| 运行依赖 | 一堆 pip 包 | **0 第三方运行依赖**，Python 标准库全搞定 |

---

## ✨ 核心亮点

### 1. 🪄 cURL 导入工坊：5 秒接入任何网站
1. 网页登录目标平台 → 按 `F12` → `Network`（网络）→ 点一下「签到」→ 右键那条请求选 **Copy as cURL**。
2. 粘贴进 SignPilot 的「cURL 导入工坊」。
3. 它自动识别 `Cookie`、`Authorization`、`Token`、请求体里的密钥字段，**加密存进保险箱**，生成干净的 YAML。

![cURL 导入工坊](docs/assets/studio.png)

### 2. 🔐 安全不是口号，是架构
- **DPAPI 加密落盘**：`data/vault.bin` 使用 Windows 当前用户 DPAPI 加密（非 Windows 使用口令派生流加密 + HMAC 完整性校验），文件拷到别的电脑也无法解密。
- **API 永不回显明文**：前端只拿得到 `{"demo.cookie": true}` 这种状态，永远拿不到值。
- **全链路脱敏**：运行日志、错误详情、接口返回里的密钥自动替换为 `***`。
- **防 CSRF 与 DNS Rebinding**：本地服务启动时生成随机 256-bit 会话令牌，校验 `Host`、`Origin` 与 `X-SignPilot-Token`，拒绝一切跨域预检。
- **CI 密钥泄露门禁**：`scripts/lint_recipes.py` 自动扫描仓库内 YAML 是否混入明文 Cookie / JWT / API Key。

### 3. ☁️ 云端无人值守：电脑关机也能签到
- Fork 仓库 → 把不含密钥的 YAML 放进 `my_recipes/` → 在仓库 Secrets 里填 Cookie → 完成。
- 默认每天 **北京时间 08:10** 自动执行（可在 `.github/workflows/daily.yml` 修改 cron）。
- 内置 `SECRETS_JSON` 自动注入：你在 Secrets 里加 `MYSITE_COOKIE`，流水线自动映射给 `{{vault.mysite.cookie}}`，**不用手写 env 映射表**。
- 签到失败自动创建/追加 **GitHub Issue** 告警（已做去重，不会刷屏）；支持 Bark、Server酱、企业微信、飞书、自定义 Webhook 推送。
- 云端工作流内置 `lint_recipes.py` CI，任何人往你仓库提 PR 塞明文密钥都会被拦截。

![推送与云端](docs/assets/cloud.png)

### 4. 📊 看得见的成就感：热力图、连续打卡与节省时间账本
- 14 周 GitHub 风格打卡热力图、连续签到天数（Streak）、累计节省时间。
- **去重收益算法**：同平台当天跑 10 次（含“今日已签”幂等返回），只计一次当日最高收益，不刷假数据。
- 深色 / 浅色主题一键切换，原生桌面质感，支持「领完自动退出」（带可取消倒计时）。

![深色主题](docs/assets/dashboard_dark.png)

### 5. 🧩 三种扩展方式 + 开箱即用三家 AI 客户端
- **本机免配置适配器**：WorkBuddy（兼容 5.6.2+ 内存密钥）、Trae CN、Qoder CN 自动读本机登录态直接领。
- **YAML 声明式配方**：HTTP 请求、成功断言、幂等关键词、积分字段提取、二次状态核验，无需写代码。
- **Python 插件 / 本地命令**：`custom_recipes/*.py` 实现 `Plugin` 类即可写复杂逻辑；YAML 里写 `kind: command` 可直接调本地脚本。
- **遥控云端**：内置 `github_workflow_dispatch` 模板，本地一键唤醒远程 GitHub Actions 任务。

---

## 🚀 快速上手

### 方式 A：直接使用打包好的桌面应用（Windows）
1. 在 Releases（或自己运行 `python scripts/build_exe.py`）获取 `SignPilot.exe`。
2. 双击运行 → 自动打开独立桌面窗口（**隔离 Edge profile，绝不弹出你的个人浏览器或同步你的扩展**）。
3. WorkBuddy / Trae CN / Qoder CN 默认已就绪，点 **⚡ 一键领取** 即可；底部默认勾选「领完退出」。

### 方式 B：源码运行（零依赖）
```bash
git clone https://github.com/<你的用户名>/SignPilot.git
cd SignPilot
python app.py          # 打开桌面窗口
```
无图形界面 / Linux 服务器 / 定时任务直接用 CLI：
```bash
python cli.py --status            # 只查询状态（不领取、不写历史库）
python cli.py --once              # 立即领取全部已启用平台
python cli.py --once --only my_recipe_id --notify
python cli.py --list              # 查看所有配方 ID
```

> 兼容 Python 3.10+。无需安装任何 pip 依赖；若系统装有 `PyYAML` 会自动优先使用，否则使用内置 YAML 解析器。

---

## ☁️ 云端无人值守（GitHub Actions）

三步让你的仓库在云端替你打卡：

1. **Fork 本仓库**，把你生成的安全 YAML 放进 **`my_recipes/`** 目录（此目录会被 Git 追踪；而本地私密目录 `custom_recipes/` 与 `data/` 已被 `.gitignore` 排除）。
   - 启用内置示例：把 `recipes/` 里喜欢的配方复制到 `my_recipes/`，并设 `enabled: true` 改好 URL。
2. 进入 GitHub 仓库 **Settings → Secrets and variables → Actions → New repository secret**：
   - 添加 Cookie/Token 密钥，命名规则为 Vault key 大写、点号换下划线。例如配方里引用 `{{vault.juejin.cookie}}`，Secret 名就填 **`JUEJIN_COOKIE`**。
   - 需要推送就再加一条名为 **`NOTIFY_WEBHOOK`** 的 Secret（支持企业微信/飞书/自定义 Webhook）。
3. 打开仓库 **Actions** 标签页，启用 **`SignPilot Daily Cloud`** 工作流。可以先点 **Run workflow** 手动跑一次验证，之后每天自动运行；失败会自动建 Issue 通知你。

详细教程见 **[docs/GITHUB_ACTIONS.md](docs/GITHUB_ACTIONS.md)**。

---

## 📦 自定义与分享配方

- **本地私用**：放在 `custom_recipes/*.yaml`（不会进 Git），在界面里直接编辑。
- **分享给社区 / 云端用**：点「实时日志 → 导出公开配方包」，或直接分享生成的 YAML。
- 提交 PR 到 `my_recipes/` 前请确保 CI 里的密钥泄露检查通过。

YAML 最小示例：
```yaml
id: my_forum
name: 我的论坛
category: 积分
points_value: 10
vault_schema:
  - key: my_forum.cookie
    label: 登录 Cookie
    required: true
request:
  method: POST
  url: https://example.com/api/sign
  headers:
    Cookie: "{{vault.my_forum.cookie}}"
already_text: ["已签到", "已经签", "already"]
expect_json: { field: code, equals: 0 }
message_field: msg
amount_field: data.amount
```

更多写法（幂等 JSON 断言、领取后二次核验、本地命令等）见 **[docs/WRITING_RECIPES.md](docs/WRITING_RECIPES.md)**。

---

## 🧱 项目结构

```text
SignPilot/
├── app.py                  # 桌面入口：隔离 Edge --app 容器、单实例互斥、定时器、自动回收
├── cli.py                  # 命令行入口：云端 Actions / Linux crontab / 任务计划
├── signpilot/              # 核心包（纯标准库）
│   ├── engine.py           # YAML 执行引擎：HTTP/command、模板插值、断言与二次核验
│   ├── builtin_local.py    # WorkBuddy / Trae CN / Qoder CN 本机适配器
│   ├── vault.py            # DPAPI 加密保险箱、环境变量注入、全局脱敏
│   ├── curl_import.py      # cURL 解析、密钥抽离、明文泄露扫描器
│   ├── registry.py         # YAML / Python 配方注册中心
│   ├── runner.py           # 并发调度、领取/查询双模式、状态复核
│   ├── storage.py          # SQLite 去重账本、Streak、热力图、节省时间
│   ├── server.py           # 带令牌与 Origin/Host 校验的本地 API + SSE
│   ├── notify.py           # Toast / Bark / Server酱 / 企微 / 飞书 / Webhook
│   └── web/                # 桌面 UI（原生 HTML/CSS/JS，无前端构建链）
├── recipes/                # 内置模板配方（默认关闭示例）
├── my_recipes/             # 可提交到 GitHub 的公开云端配方目录
├── custom_recipes/         # 本地私密自定义目录（gitignored）
├── scripts/                # build_exe.py 打包脚本、lint_recipes.py 安全门禁
├── tests/                  # 全离线单元测试（本地 mock HTTP，14+ 用例）
└── .github/workflows/      # ci.yml（多平台测试+密钥扫描）、daily.yml（云端打卡）
```

本地跑测试：
```bash
python -m unittest discover -s tests -v
python scripts/lint_recipes.py
```

## 🤝 贡献与安全

- 欢迎通过 Issue 许愿新平台，或直接提交带测试的 YAML 配方 PR（见 [CONTRIBUTING.md](CONTRIBUTING.md)）。
- 如果你发现安全漏洞，请不要公开 Issue，按 [SECURITY.md](SECURITY.md) 私下报告。

## ⚠️ 免责声明

本项目仅供学习交流与个人效率提升使用。请遵守各平台的服务条款与使用规范，不要用于批量刷号、恶意并发或商业牟利。使用 GitHub Actions 云端执行时，请自行妥善保管仓库 Secrets，切勿将含密钥的仓库设为 Public（Fork 默认公开时请只把密钥放在 Secrets 中，切勿写进 YAML）。因账号风控、接口变更或密钥过期导致的任何后果由使用者自行承担。

## 📄 License

[MIT License](LICENSE)
