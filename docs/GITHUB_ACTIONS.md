# GitHub Actions 云端托管教程（电脑关机也能领）

## 为什么云端方案安全？

很多人担心：“把 Cookie 放 GitHub 安全吗？”

关键在于：**仓库里放的是不含密钥的 YAML 配方，Cookie 放在 GitHub Encrypted Secrets 里。**
- GitHub Secrets 在写入后**无法被任何人再次查看明文**，只能被 Actions 工作流在运行时以环境变量注入。
- 工作流日志会自动屏蔽（mask）Secrets 的值；SignPilot 自身还会再做一层全局正则与密钥值脱敏。
- Fork 默认是公开仓库，但 **Secrets 不会随 Fork 复制**，别人 Fork 你的仓库拿不到你的任何 Cookie。

> 唯一禁忌：永远不要把真实 Cookie 直接写进 YAML 文件提交到仓库。CI 里的 `lint_recipes.py` 会帮你拦截常见失误，但你自己也要把关。

---

## 最省事的方式（推荐普通用户使用）

打开桌面软件 → **通知和定时** → 点右下角蓝色按钮 **「一键准备云端材料包」**：
- 桌面会出现 `SignPilot云端配置包.zip`，解压后把里面的 `my_recipes` 文件夹直接拖到 GitHub 仓库网页（Add file → Upload files）上传即可，不用本地装 Git。
- 软件同一页面会列出**所有需要创建的 Secret 名字**（点一下复制名字），去 GitHub 仓库 `Settings → Secrets and variables → Actions` 逐个粘贴你的 Cookie 值即可。流水线会自动按名字对号入座。
- 不想配通知的话忽略 `NOTIFY_WEBHOOK` 那一行即可。

下面是手动/程序员方式的说明。

---

## 第一步：准备配方（手动方式）

1. 在本地 SignPilot「cURL 导入工坊」粘贴 cURL 生成配方。你会得到一段干净的 YAML 和若干 `secret_keys`（例如 `juejin.cookie`）。
2. 将 YAML 文件放进仓库的 **`my_recipes/`** 目录，例如 `my_recipes/juejin.yaml`。
   - 检查文件里 `enabled: true`（或不在禁用的列表中）。
   - 也可以直接从 `recipes/` 复制内置模板到 `my_recipes/` 修改。

## 第二步：配置 GitHub Secrets

打开你的 GitHub 仓库 → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**。

命名规则（最简单记法）：
- 把 YAML 里的 `vault.xxx` 的 `xxx` 部分**全部转大写、点号换成下划线**。
- 例：`vault_schema` 中 key 是 `juejin.cookie` → 在 GitHub Secret 的 Name 填 **`JUEJIN_COOKIE`**（也可填完整的 `SIGNPILOT_SECRET_JUEJIN_COOKIE`）。
- Secret 就是密钥本身（如 `sessionid=xxxx; uid=123`）。

为什么这样填就能生效？因为 `daily.yml` 里配置了：

```yaml
env:
  SECRETS_JSON: ${{ toJSON(secrets) }}
```

`cli.py` 启动时会读取 `SECRETS_JSON`，把每个 Secret 自动转成 `SIGNPILOT_SECRET_<大写名>` 环境变量，而 `Vault.get()` 查密钥时**优先查这些环境变量**，完全不需要手工逐个编写 `env:` 映射。

### 配置推送通知（可选，自动识别渠道）

只需在 GitHub Secrets 中添加一个名为 **`NOTIFY_WEBHOOK`** 的 Secret，粘贴你的推送地址即可，**无需手动选择渠道**——SignPilot 会根据 URL 自动识别并发送对应格式：

| 你的推送类型 | Secret Name | Value 粘贴内容 | 自动识别依据 |
| :--- | :--- | :--- | :--- |
| 企业微信机器人 | `NOTIFY_WEBHOOK` | `https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...` | 包含 `qyapi.weixin.qq.com` |
| 飞书自定义机器人 | `NOTIFY_WEBHOOK` | `https://open.feishu.cn/open-apis/bot/v2/hook/...` | 包含 `open.feishu.cn` |
| Bark（iPhone） | `NOTIFY_WEBHOOK`（或 `BARK_URL`） | `https://api.day.app/你的Key` | 包含 `api.day.app` |
| Server酱 Turbo | `NOTIFY_WEBHOOK` | `https://sctapi.ftqq.com/你的SendKey.send`（或只填 SendKey） | 包含 `sctapi.ftqq.com` |
| 通用自定义 Webhook | `NOTIFY_WEBHOOK` | 任意 `https://...` | 默认通用 JSON POST |

### 自定义工作流参数（修改 cron 时间 / 强制指定推送渠道）

打开 `.github/workflows/daily.yml`：
- **改运行时间**：修改 `cron: "10 0 * * *"`（注意 GitHub cron 使用 **UTC 时间**，北京时间 = UTC + 8，例如北京时间早上 8:10 对应 UTC 0:10）。
- **强制指定推送渠道**：在 `Run SignPilot cloud check-in` 步骤的 `env:` 下加一行 `NOTIFY_TYPE: wecom`（可选 `bark` / `serverchan` / `feishu` / `wecom` / `custom`），会自动覆盖 URL 推断结果。

> 小提示：GitHub Actions 对公开仓库免费，私有仓库每月也有 2000 分钟免费额度（每天一次签到通常不到 30 秒，一年也用不完 200 分钟）。

## 第三步：启用与测试

1. 推送代码到 GitHub 后，进入仓库顶部的 **Actions** 页面。
2. 左侧选择 **SignPilot Daily Cloud**，若提示 workflows 被禁用，点击 **Enable workflow**。
3. 点击右侧 **Run workflow → Run workflow** 立即手动触发一次测试。
4. 点进运行记录查看 **Run SignPilot cloud check-in** 日志，确认各平台输出 `OK` / `CLAIMED` / `ALREADY`。
5. 如果有任务失败（例如 Cookie 过期），流水线退出码非 0，后续步骤会自动在 Issues 中创建/追加一条带 `signpilot-alert` 标签的告警 Issue，你在手机上装 GitHub App 就能第一时间收到推送。

## 常见问题

- **为什么我改了 YAML 云端没变化？** 云端每次运行都会 `actions/checkout` 拉取仓库最新代码，确认你 `git push` 到了默认分支（main）。
- **GitHub 定时任务不准时？** GitHub 在高峰期可能将 cron 延迟 5～30 分钟，这是平台本身机制，介意的话可手动 Run workflow 或本地桌面运行。
- **私有仓库禁用 Actions？** 部分私有仓库默认只允许部分 Actions，本工作流只用官方 `actions/checkout`、`actions/setup-python`、`actions/github-script`，在仓库 Actions 权限里允许官方 Action 即可。
