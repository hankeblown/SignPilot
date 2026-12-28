<div align="center">

# 🧭 SignPilot

**Multi-platform check-in & points autopilot for the AI era.**
Paste a cURL command → get a secret-free shareable YAML recipe → run it locally on your desktop or unattended in GitHub Actions.

[简体中文](README.md) · [Recipe Guide](docs/WRITING_RECIPES.md) · [Cloud Guide](docs/GITHUB_ACTIONS.md)

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/runtime_dependencies-0_(stdlib_only)-brightgreen)
![License](https://img.shields.io/badge/License-MIT-yellow)

</div>

![SignPilot Dashboard](docs/assets/hero.png)

## Why SignPilot?

Most check-in tools either hardcode cookies into plain-text config files or require a heavy Docker/QingLong stack. SignPilot separates **secrets** from **recipes**:

- **Local AI agent scanner**: Scans installed AI clients and coding extensions (WorkBuddy, Trae, Qoder, CodeBuddy, Cursor, Claude Code, Cline, Kiro, etc.) and checks whether built-in platforms are claimable today (read-only).
- **Paste-URL auto setup via a login popup**: Paste a site URL — SignPilot opens an isolated Edge login window, you sign in once, it grabs cookies (including HttpOnly, immune to Chrome v20 app-bound encryption and file locks) via official CDP, discovers sign-in APIs from JS bundles (ignoring SPA fallback HTML), verifies once, closes the popup, and adds the recipe. cURL paste remains as a fallback.
- **Advanced notifications & background scheduling**: Notify modes (always / on failure / on new points / off), multiple daily times, catch-up on missed runs, tray-resident silent background mode (`--background`), registry autostart, and double-click to wake the main window from background.
- **Copy-paste onboarding (fallback)**: Open "添加新平台" (Add platform) — 3 illustrated steps on screen. Paste and click once; Cookie is extracted into the DPAPI vault. YAML source and AI options stay collapsed for developers who want them. Cookie/Authorization/Token values are extracted into an encrypted **DPAPI vault** and replaced with `{{vault.key}}` placeholders.
- **Zero runtime dependencies**: Pure Python 3.10+ standard library. Desktop UI runs in an isolated Edge `--app` window (no extension sync, no personal browser popups).
- **Three ways to run**:
  - **Desktop**: Click once, verify results, auto-exit with a cancellable countdown. Ships with built-in local adapters for WorkBuddy, Trae CN, and Qoder CN (reads local login state automatically).
  - **CLI**: `python cli.py --once` for crontab or Windows Task Scheduler.
  - **Cloud (GitHub Actions)**: Runs daily in the cloud **even when your PC is off**. Stores secrets in GitHub Secrets, auto-injects all secrets via `SECRETS_JSON`, and opens (deduplicated) GitHub Issues on failure.
- **Security by design**: Session-token-protected localhost API with `Host`/`Origin` CSRF & DNS-rebinding checks, automatic secret redaction in logs, and a CI linter (`scripts/lint_recipes.py`) that blocks plaintext credentials from ever being committed.
- **Progress & accountability**: GitHub-style 14-week heatmap, streak counter, time-saved ledger, and **de-duplicated points stats** (per day & platform `MAX(amount)`, so idempotent re-runs never inflate your earnings).

## Quick Start

### Run from source
```bash
git clone https://github.com/<your-username>/SignPilot.git
cd SignPilot
python app.py                 # Desktop GUI (Windows)
python cli.py --list          # List available recipes
python cli.py --status        # Query status only (never claims, never writes history)
python cli.py --once --notify # Claim everything enabled and send push notification
```

### Build standalone Windows executable
```bash
python -m pip install pyinstaller
python scripts/build_exe.py   # produces dist/SignPilot.exe
```

## Cloud Setup (GitHub Actions) — 3 steps

1. In the desktop app open **通知和定时** and click **一键准备云端材料包**. It creates `SignPilot云端配置包.zip` on your Desktop (containing a ready-to-upload `my_recipes/` folder and step-by-step instructions) plus a clickable Secret-name checklist. Fork the repo on GitHub and upload `my_recipes/` via the web UI.
2. Open **Settings → Secrets and variables → Actions** and add the secrets from the checklist (`juejin.cookie` → **`JUEJIN_COOKIE`**). Optionally add `NOTIFY_WEBHOOK` for push alerts.
3. Go to the **Actions** tab and enable **`SignPilot Daily Cloud`** (defaults to 08:10 Beijing time daily; trigger manually with **Run workflow** to test).

## Recipe Example

```yaml
id: my_forum
name: My Forum
category: 积分
points_value: 10
vault_schema:
  - key: my_forum.cookie
    label: Session Cookie
    required: true
request:
  method: POST
  url: https://example.com/api/sign
  headers:
    Cookie: "{{vault.my_forum.cookie}}"
already_text: ["already checked", "已签到"]
expect_json: { field: code, equals: 0 }
message_field: msg
amount_field: data.amount
```

Full documentation: [docs/WRITING_RECIPES.md](docs/WRITING_RECIPES.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Tests

```bash
python -m unittest discover -s tests -v   # Fully offline (local mock HTTP server)
python scripts/lint_recipes.py           # Scan recipes for leaked secrets
```

## Disclaimer & License

Provided for personal productivity and educational purposes. Respect each platform's Terms of Service. Never commit plaintext cookies or tokens to public repositories.

MIT License — see [LICENSE](LICENSE).
