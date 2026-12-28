# SignPilot 架构设计

## 1. 核心理念：Secrets 与 Recipes 分离

```mermaid
flowchart LR
  A[浏览器 F12 复制 cURL] --> B(cURL 导入工坊)
  B -->|提取 Cookie / Token| V[(加密保险箱<br/>data/vault.bin<br/>Windows DPAPI)]
  B -->|替换为 vault 占位| Y[安全 YAML 配方<br/>my_recipes/*.yaml]

  Y --> R1[桌面 Runner<br/>并发领取 + 二次核验]
  Y --> R2[CLI<br/>crontab / 任务计划]
  Y --> R3[GitHub Actions<br/>云端每日定时]

  V --> R1
  G[GitHub Secrets<br/>SECRETS_JSON 注入] --> R3

  R1 --> S[(SQLite 去重账本)]
  R2 --> S
  R1 --> N[桌面 Toast / Webhook 推送]
  R3 --> I[失败自动建去重 GitHub Issue]
```

## 2. 为什么零第三方运行依赖？

- **供应链安全**：签到工具接触的是你最敏感的登录凭证（Cookie / Token）。依赖越少，供应链投毒面越小。核心包只用 Python 标准库。
- **随处可跑**：`python cli.py --once` 拷到任何装了 Python 3.10+ 的机器（包括 GitHub Actions ubuntu-latest 镜像）无需 `pip install` 即可执行。
- **YAML 双轨解析**：若环境已安装 `PyYAML` 则优先使用 `yaml.safe_load`；未安装时回退到内置 `yamlutil.parse_text`（支持嵌套字典/列表、引号字符串、块标量、行内 JSON 标量）。`scripts/lint_recipes.py` 会在 CI 中校验内置解析结果。

## 3. 桌面容器选型：为什么用隔离的 Edge `--app`？

在没有打包体积负担（不内嵌 100MB+ Chromium）的前提下获得原生桌面窗口体验：
- 使用独立 `--user-data-dir`（`%LOCALAPPDATA%\SignPilot\edge-profile`），与个人浏览器完全隔离。
- 显式关闭扩展、账号同步、会话恢复与后台联网：
  `--disable-extensions --disable-sync --disable-restore-session-state --disable-background-networking --disable-component-update --disable-features=Translate,msEdgeSync,EdgeSessionRestore`
  这避免了临时 profile 同步用户个人扩展、弹出「个人 - Microsoft Edge」窗口抢占焦点的问题。
- 清理进程时按 CommandLine 精确匹配本应用 profile 路径，绝不使用无差别 `taskkill /IM msedge.exe`。
- 命名互斥体保证单实例；重复双击聚焦已有窗口。

## 4. 本地 API 威胁模型

本地 HTTP 服务监听在 `127.0.0.1` 随机端口，面临两类真实风险：**网页 CSRF（恶意网站向 localhost 发请求领取/改配置）** 与 **DNS Rebinding**。

防御措施：
1. 每次启动生成 `secrets.token_urlsafe(32)`（256-bit）会话令牌，仅在服务端渲染首页时注入 `<script>window.__SP_TOKEN__=...</script>`。
2. 所有 `/api/*` 请求必须携带匹配令牌（Header `X-SignPilot-Token` 或 SSE 的 `?token=` 查询参数），使用 `secrets.compare_digest` 恒定时间比较。
3. 强制检查 `Host` 头只能是 `127.0.0.1` 或 `localhost`；若存在 `Origin` 头，主机名也必须是回环地址。
4. 不返回任何 `Access-Control-Allow-Origin`，`OPTIONS` 预检一律返回 `405`；自定义请求头 `X-SignPilot-Token` 在浏览器跨站请求中天然触发预检，从而被浏览器拦截。
5. 响应头设置 `X-Frame-Options: DENY` 与严格 `Content-Security-Policy`。

## 5. 收益与统计口径

历史表 `runs` 追加写入每次领取记录；`query` 模式**不写库**。
收益统计按 `(date, recipe_id)` 分组取 `MAX(amount)` 求和（仅统计 `category='积分'` 且 `status IN ('CLAIMED','ALREADY')`）：
- 幂等重复领取 10 次不会虚增收益；
- 「工具」类扩展任务只计入执行成功率与活跃统计，不污染积分收益。

连续打卡（Streak）规则：今天已有成功记录则从今天往前连数；今天还没执行但昨天有记录，则从昨天往前连数（不断签）。

## 6. 跨平台保险箱策略

- Windows：`CryptProtectData` / `CryptUnprotectData`（附带固定熵 `SignPilotVault.v1`），绑定当前 Windows 用户与机器。落盘文件不含明文。
- 非 Windows：读取环境变量 `SIGNPILOT_VAULT_KEY`（未设置则用本地默认值并打印风险），经 PBKDF2-HMAC-SHA256（60000 次迭代）派生密钥，采用 HMAC-SHA256 计数器流 XOR 加密 + Encrypt-then-MAC 认证。
- 云端/CI：完全绕过本地文件保险箱，`Vault.get()` **优先读取环境变量** `SIGNPILOT_SECRET_<KEY>`（key 非字母数字替换为 `_` 并转大写），因此 GitHub Secrets 注入的环境变量拥有最高优先级。


## 7. 为什么用「登录小窗口 CDP 捕获」而不是直接解密浏览器 Cookie 文件？

Chromium 127+（含新版 Edge / Chrome）引入了两道硬防线：
1. **Cookies SQLite 独占文件锁**：浏览器运行时普通进程复制该数据库会 `Permission denied`。
2. **v20 App-Bound Encryption**：Cookie 解密密钥的第二层由浏览器安装目录内的官方 COM 服务校验调用进程路径，第三方进程无法在不被拦截的情况下直接解密。

SignPilot 的做法是**让浏览器自己交出钥匙**：在独立目录 `login-profile` 下以 `--remote-debugging-port=0` 启动官方 Edge，用户登录后通过官方 DevTools 协议 `Storage.getCookies` 读取目标域名 Cookie（HttpOnly、v20 全部天然可读）。随后：
- 登录完成后通过 `Browser.close` 优雅关闭小窗口；
- 专用 profile 的残留实例统一通过 `DevToolsActivePort` 文件定位并用 CDP `Browser.close` 清理，不读进程命令行、不按窗口标题猜测、绝不使用 `taskkill /IM msedge.exe` 触碰个人浏览器；
- 纯标准库实现了 RFC6455 WebSocket 客户端（`cdp_client.py`），零第三方依赖。
