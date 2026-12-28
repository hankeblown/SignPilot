<div align="center">

# 🧭 SignPilot · 积分领航

**AI 时代的多平台签到与积分自动驾驶。**
复制粘贴一下 → 自动领积分、领完自动退出 → 想挂云端的话，电脑关机也能领。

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

### 1. 🪄 扩展新平台：粘贴网址就行，全程不用按 F12
普通用户不需要看懂 Cookie、YAML 或开发者工具。在「添加新平台」页粘贴一个网站地址，点蓝色按钮后：
1. 软件自动弹出一个**登录小窗口**（独立浏览器环境，不碰你平时的浏览器）。你在里面扫码或登录一次（以后会记住登录状态）。
2. 软件通过浏览器官方调试接口自动取出完整登录信息（**连 HttpOnly Cookie 都能拿到**，不受新版浏览器 Cookie 文件锁和 v20 加密限制）。
3. 自动分析网页和 JS 脚本里的签到接口、自动排除假页面干扰、自动试领一次验证 → 自动关掉小窗口 → 一键添加平台。
4. 实在复杂的站点，下面折叠的「方式二」还支持经典的 **cURL 复制粘贴** 精准兜底（密钥自动入保险箱）。

![URL 自动检测添加平台](docs/assets/url_detect_done.png)

### 1.5 🤖 自动扫描本机装了哪些能领积分的 AI 工具
点「领积分」页的「**扫描本机 AI 工具**」，自动识别电脑里已安装的 AI 客户端、IDE 和常见编程扩展（WorkBuddy、Trae、Qoder、CodeBuddy、Cursor、Claude Code、Cline、Kiro 等）：
- 已内置支持的平台：自动只读检查**今天能不能领**（已领过 / 可领取 / 未登录），不触发领取也不写历史账本。
- 未内置但可能有活动的：一键跳转官网地址走上面的「URL 自动检测」流程。

![本机 AI 工具扫描](docs/assets/agent_scan.png)

### 2. 🔐 安全不是口号，是架构
- **DPAPI 加密落盘**：`data/vault.bin` 使用 Windows 当前用户 DPAPI 加密（非 Windows 使用口令派生流加密 + HMAC 完整性校验），文件拷到别的电脑也无法解密。
- **API 永不回显明文**：前端只拿得到 `{"demo.cookie": true}` 这种状态，永远拿不到值。
- **全链路脱敏**：运行日志、错误详情、接口返回里的密钥自动替换为 `***`。
- **防 CSRF 与 DNS Rebinding**：本地服务启动时生成随机 256-bit 会话令牌，校验 `Host`、`Origin` 与 `X-SignPilot-Token`，拒绝一切跨域预检。
- **CI 密钥泄露门禁**：`scripts/lint_recipes.py` 自动扫描仓库内 YAML 是否混入明文 Cookie / JWT / API Key。

### 3. ☁️ 云端无人值守：电脑关机也能签到
- **不用手敲路径、不用人脑换算 Secret 名**：在软件「通知和定时」页点一下「**一键准备云端材料包**」，桌面直接生成 `SignPilot云端配置包.zip`（内含所有平台的 YAML 和图文步骤）+ 一张**可点击复制的密码代号清单**。
- 默认每天 **北京时间 08:10** 自动执行（可在 `.github/workflows/daily.yml` 修改 cron）。
- 内置 `SECRETS_JSON` 自动注入：你在 Secrets 里加 `MYSITE_COOKIE`，流水线自动映射给 `{{vault.mysite.cookie}}`，**不用手写 env 映射表**。
- 签到失败自动创建/追加 **GitHub Issue** 告警（已做去重，不会刷屏）；支持 Bark、Server酱、企业微信、飞书、自定义 Webhook 推送。
- 云端工作流内置 `lint_recipes.py` CI，任何人往你仓库提 PR 塞明文密钥都会被拦截。

![通知、定时与一键云端材料包](docs/assets/cloud.png)

### 3.5 ⏰ 完善的通知与后台定时（不开窗口、关机自启也能跑）
- **通知策略随你定**：每次都汇报 / **只在有失败时提醒我（平时不打扰）** / 只有真领到新积分才提醒 / 完全静默；电脑弹窗与手机推送分开控制。
- **多时间点定时**：支持 `08:30, 10:05, 20:00` 多个时间；错过时间后下次运行自动补领最近的一次（不会一次性连跑好几遍）。
- **后台静默常驻 + 系统托盘**：开启定时后关掉主窗口，软件自动退到右下角托盘继续准时跑，不弹窗打扰；右键托盘图标可「立即领取 / 打开主界面 / 彻底退出」。
- **开机自启 + 双击唤醒**：一键开启注册表开机自启（`--background` 静默启动不弹窗）；需要看界面时双击桌面图标会自动唤醒后台实例弹出主窗口。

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
3. 标着「免设置」的平台（WorkBuddy / Trae CN / Qoder CN）不用填任何东西，直接点右下角 **一键领取**（默认勾选「领完自动退出」）。
4. 哪个平台标着「未填 Cookie」，卡片上直接显示橙色 **去填登录信息** 按钮，点进去照着图解粘贴就行；没填的平台批量跑时会自动跳过，不会报红一片。

### 方式 B：源码运行（零依赖）
```bash
git clone https://github.com/hankeblown/SignPilot.git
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

1. **一键打包**：在软件「通知和定时」页点「**一键准备云端材料包**」，桌面得到 `SignPilot云端配置包.zip`。解压后把里面的 `my_recipes` 文件夹上传到你 **Fork** 的仓库（GitHub 网页 `Add file → Upload files` 即可，不用装 Git）。
2. **照着清单填密码**：软件页面下方已经列出了每个 Secret 叫什么名字（点一下复制名字），去仓库 **Settings → Secrets and variables → Actions** 逐个粘贴值就行（名字直接填 `JUEJIN_COOKIE` 或完整 `SIGNPILOT_SECRET_...` 都能自动识别）。需要手机推送再加一个 `NOTIFY_WEBHOOK`。
3. **启用工作流**：打开仓库 **Actions** 页，启用 **`SignPilot Daily Cloud`**。先点 **Run workflow** 手动试跑一次，之后每天自动运行；失败会自动建 Issue 通知你。

详细教程见 **[docs/GITHUB_ACTIONS.md](docs/GITHUB_ACTIONS.md)**。

---

## 📦 自定义与分享配方

- **本地私用**：放在 `custom_recipes/*.yaml`（不会进 Git），在软件里粘贴 cURL 添加后默认也是写到这里。
- **分享给社区 / 云端用**：点「运行日志 → 导出所有公开代码包」，或用「一键准备云端材料包」生成 zip。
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
