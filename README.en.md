<p align="center">
  <img src="docs/assets/hero.svg" alt="SignPilot — local-first daily rewards manager for AI tools" width="100%" />
</p>

<p align="center">
  <b>Track daily AI rewards, check reported balances and decide which pending rewards to claim.</b><br/>
  Local-first · Secrets stay on your machine · 6-digit human approval · Bounded self-healing · Hash-chained ledger · Optional MCP
</p>

<p align="center">
  <a href="https://github.com/hankeblown/SignPilot/releases/latest"><b>Download for Windows (SignPilot.exe)</b></a> ·
  <a href="#3-minute-quick-start">3-minute quick start</a> ·
  <a href="#supported-platforms--verification-status">Supported platforms</a> ·
  <a href="#mcp-setup">MCP</a> ·
  <a href="#architecture--docs">Architecture</a> ·
  <a href="README.md">简体中文</a>
</p>

> **SignPilot v2.7.0** tracks checks and claims separately over seven or fourteen days. Start with the isolated demo. Review each permission before claiming from a live account.
>
> **Windows v2.7.0** keeps one-click claims and silent WorkBuddy checks. It adds opt-in signed updates. SignPilot remains an experimental tool for developers. [Windows download and checksums](https://github.com/hankeblown/SignPilot/releases/tag/v2.7.0) · [Changelog](CHANGELOG.md)

---

## What problem it solves

The dashboard answers three questions.

1. **What is left to do?** Check daily progress, previous receipts and configured refresh times. In the Windows app, [平台登录](docs/assets/login-clients.png) opens the official WorkBuddy, Trae CN or Qoder CN client. Sign in there and return to refresh that platform. Disabled platforms stay visible under **全部** and can be enabled separately. A status check never adds a reward receipt. Balances stay in memory for up to five minutes.
2. **Which actions will run?** The **一键领取** button checks pending platforms in the current view and claims eligible rewards. Recipes that lack a status check can run directly. **刷新状态** only reads status. Both actions leave WorkBuddy in place and skip it if the daily card is unavailable. To show the client and select its daily card, expand WorkBuddy and click **查看加油站**. Retry failed claims individually. First-time and medium or high-risk claims require a one-time code from the native desktop dialog. If the dialog is missing, select **重新获取验证码**. This replaces the code without submitting a claim.
3. **What did I receive?** The dashboard keeps verified rewards separate from account balances. A missing balance stays unknown. Click a chart date to review its receipts. Reward history supports text, date and outcome filters across the full ledger. Developer tools contain MCP configuration, permissions, audit and logs.

**What it does not do**: no cookie selling, account sharing, multi-account farming, or CAPTCHA bypass; it does not promise support for every AI tool — see the table below for built-in platforms and their verification status. Other platforms can be added via cURL import, URL detection, or the login capture window.

---

## Real usage

<p align="center"><img src="docs/assets/dashboard.png" alt="SignPilot dashboard with one-click claiming and three simulated platforms" width="96%" /></p>

[Dark theme](docs/assets/dashboard-dark.png) · [Narrow layout](docs/assets/dashboard-mobile.png) · [Reward history](docs/assets/dashboard-advanced.png) · [Simulated rewards](docs/assets/daily-board.png)

> This screenshot shows a clean local profile with no connected accounts. Run `SignPilot.exe demo --open` to see two simulated rewards worth 25 points in total. Only one platform reports a balance. Demo data stays in a separate ledger.

---

## Supported platforms & verification status

| Platform | What it does | Risk / approval | Verification status (as of 2026-12-29) |
|---|---|---|---|
| **Trae CN** | Reads local login state, claims daily check-in credits, supports status query and verification | Medium: 6-digit code on every claim | Campaign status supported. Live claims still need verification |
| **Qoder CN** | Activity status and daily claim. The adapter uses 10:00 (UTC+8) as a reference | Medium risk, code required on every claim | Offline tests cover campaign matching and reported amounts |
| **WorkBuddy** | New Windows desktop builds recognize the daily reward card in the official client | High risk, code required on every claim | Status checked with 5.13.2. Claims tested with an offline UI fixture. A live claim through this build remains unverified |
| **Any HTTP platform** | cURL import, URL auto-detection, login capture window; cloud hosting supported | Runs under permissions you declare | User-added; depends on the target site's current API |
| **Demo platforms** | Simulated rewards and balances, API changes and retries | Local simulation in a separate directory | Covered by offline tests |

> Live status checks were observed for Trae CN and Qoder CN. These adapters report campaign status. They cannot independently confirm changes in the account balance. A confirmed claim with no reliable amount is marked pending and excluded from the points total. WorkBuddy reuses a confirmed reward for the day without contacting the client.

---

## 3-minute quick start

### Windows download

[Download the latest SignPilot.exe](https://github.com/hankeblown/SignPilot/releases/latest/download/SignPilot.exe) · [Download SHA256SUMS.txt](https://github.com/hankeblown/SignPilot/releases/latest/download/SHA256SUMS.txt) · [Release notes](https://github.com/hankeblown/SignPilot/releases/latest)

Runs as a single file on Windows 10/11 x64. No Python installation is required.

- Verify the download with `Get-FileHash .\SignPilot.exe -Algorithm SHA256` or `certutil -hashfile .\SignPilot.exe SHA256` against `SHA256SUMS.txt` in the Release assets.
- This release uses a dedicated self-signed Windows code signing certificate. Windows may warn about an unknown publisher. The [verification guide](docs/WINDOWS_UPDATE.md) includes the certificate fingerprint and an offline verification script. The script checks the checksum, the certificate and the separate signature in `SignPilot.exe.p7s`. No changes to system trust are needed.
- Automatic updates are off by default. To enable them, select **退出时自动更新** in Settings. The app checks at most once every 24 hours and installs verified packages on idle exit. Manual checks, downloads and restarts are also available.

### Three steps

**Option A: Windows exe**

1. Double-click `SignPilot.exe`: opens the local console (standalone Edge window, tray-resident; closing the window keeps it running).
2. Click **Try demo (mock data)**: walks through failure → bounded self-healing → claim → second verification → idempotency → hash-chain check in an isolated directory (does not touch the real ledger).
3. Choose **Platform sign-in** (平台登录) to open the official client. After signing in, return to SignPilot and select **Refresh after sign-in** (我已登录，刷新状态). Review the enabled platforms and click **Claim all** (一键领取). Check the scope before entering the six-digit code when prompted.

Desktop refresh reminders are off by default. They use the platform's refresh time and never query or claim rewards. Set optional quiet hours using your computer's local time. Reminders skipped during quiet hours are never replayed.

**Option B: run from source (Python 3.9+, zero runtime dependencies)**

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m signpilot demo --open
```

The CLI demo uses `<home>/demo`. The web demo uses `<home>/demo-sandbox`. Each run keeps its own ledger. If the directory already exists, SignPilot creates another one with a unique suffix. Use `signpilot --home "<demo directory>" report` to review a specific run.

---

## MCP setup

If you use an MCP-capable assistant (Claude Desktop, Trae, Cursor, etc.), it can claim and report after you tell it the 6-digit code shown in the desktop dialog:

```json
{
  "mcpServers": {
    "signpilot": {
      "command": "python",
      "args": ["-m", "signpilot", "mcp"],
      "env": { "SIGNPILOT_HOME": "C:/Users/you/.signpilot" }
    }
  }
}
```

Flow: `list_services` → `claim` (returns `needs_confirmation`, `approval_id`, `expires_in`, `prompt_shown`) → native dialog shows the 6-digit code → you tell the assistant the code → `claim` with `approval_code` → `report`. Passing `confirm=true`, `--yes`, or `channel=cloud/cli-auto` does not grant approval; no HTTP endpoint can issue a token. In headless environments `prompt_shown=false` and `next_step` says the dialog could not be shown — complete approval in an interactive local terminal or the desktop app.

---

## Architecture & docs

The UI focuses on daily AI tool rewards, but underneath is a reusable trusted execution engine: capability manifests declare permissions, a policy engine enforces host/method/secret ACL and SSRF checks, Vault isolates secrets, the 6-digit code keeps final approval human, and verification plus a hash-chained ledger make "real received" verifiable.

| Doc | Contents |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Layers, domain model, security architecture, extension points |
| [Capability spec](docs/CAPABILITY_SPEC.md) | Manifest schema and assertion DSL |
| [Quick start](docs/QUICKSTART.md) | From install to your first real platform |
| [UI design](docs/UI_DESIGN.md) | Dual-mode console design |
| [Roadmap](docs/ROADMAP.md) | Next focus: quota dashboard, refresh reminders, cost analytics |
| [Security](SECURITY.md) | Threat model, reporting, boundaries |
| [Contributing](CONTRIBUTING.md) | Development, tests, recipe contributions |
| [Changelog](CHANGELOG.md) | Release history |

> The full Chinese README contains detailed CLI, manifest, self-healing, security model, and known-limitation sections: [README.md](README.md).

---

## Security notes & known limitations

- **Policy-level capability sandbox (not OS-level isolation)**: host/method allowlists, secret ACL, assertions, and audit only; enabling `command`/`python` local capabilities means trusting local code.
- **Approval boundary**: the 6-digit code is stored only as SHA-256 in memory and shown only through a native desktop dialog; it is never written to HTML, logs, audit, URLs, notifications, SQLite, or `session.json`. A malicious process running as the same user can still screenshot/OCR the dialog or tamper with local files; the code protects against remote/headless AI and programmatic token issuance, not same-user isolation.
- **Cloud ledger**: unsigned cloud ledger rows are downgraded by default (`verified=False`, `amount_real=0`); only HMAC-verified rows count as real.
- **Windows updates** require a higher version, a matching SHA-256 checksum and publisher verification. Personal builds require a detached signature from the exact installed certificate. A certificate change requires a manual upgrade.
- Full threat model and all known limitations: [README.md](README.md) and [SECURITY.md](SECURITY.md).

## License

MIT
