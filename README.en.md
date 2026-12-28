<p align="center">
  <img src="docs/assets/hero.svg" alt="SignPilot — local-first daily rewards manager for AI tools" width="100%" />
</p>

<p align="center">
  <b>Automatically claim daily free credits and rewards from AI tools like Trae CN and Qoder CN — with verifiable receipts, local-only secrets, and human approval.</b><br/>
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

> **Positioning**: SignPilot 2.x is an **experimental tool for developers, not a consumer-ready app**. It focuses on one problem: if you use several AI coding tools, their daily free credits/rewards are scattered across clients, easy to miss, and you may not want to hand cookies to a third-party server. It is not a general check-in script marketplace and does not support multi-account abuse.
>
> Current version: v2.5.2 · [GitHub Releases](https://github.com/hankeblown/SignPilot/releases)

---

## What problem it solves

SignPilot runs on your own machine and does three things:

1. **Claim daily rewards**: reads the local login state of AI clients you already use (no manual cookie copying) and claims daily credits/rewards on your schedule.
2. **Keeps final approval human**: first-time or medium/high-risk claims show a 6-digit one-time code in a native desktop dialog; execution only proceeds after you read and enter/tell the code. AI cannot approve itself.
3. **Makes "real received" verifiable**: strict assertions plus a second verification request; real vs. estimated amounts are separated; receipts form an HMAC-signed hash chain. Secrets, ledger, and logs stay local.

**What it does not do**: no cookie selling, account sharing, multi-account farming, or CAPTCHA bypass; it does not promise support for every AI tool — see the table below for built-in platforms and their verification status. Other platforms can be added via cURL import, URL detection, or the login capture window.

---

## Real usage

<p align="center"><img src="docs/assets/demo.gif" alt="SignPilot 60-second demo: scan local AI tools → one-click claim → advanced ledger" width="88%" /></p>

> The GIF and the console's "Try demo" use a local mock platform. Demo data is written to an isolated directory and **never counts toward the real ledger**.

---

## Supported platforms & verification status

| Platform | What it does | Risk / approval | Verification status (as of 2026-12-28) |
|---|---|---|---|
| **Trae CN** | Reads local login state, claims daily check-in credits, supports status query and verification | Medium: 6-digit code on every claim | Code and offline tests pass; not yet re-verified with a real account |
| **Qoder CN** | Reads local login state, claims daily Credits (refreshes at 10:00; trial/paid/member accounts only) | Medium: 6-digit code on every claim | Code and offline tests pass; not yet re-verified with a real account |
| **WorkBuddy** | Former daily check-in adapter | High: disabled (old implementation executed external scripts) | Disabled; use a web recipe or login capture window |
| **Any HTTP platform** | cURL import, URL auto-detection, login capture window; cloud hosting supported | Runs under permissions you declare | User-added; depends on the target site's current API |
| **Demo platform** | Local mock platform for the 60-second demo and tests | Local mock only; isolated directory | Covered by 155 offline tests |

> Built-in adapters read local client login state and depend on private client APIs, so platform changes may break them. **As of 2026-12-28, Trae CN / Qoder CN have not been re-verified against real accounts.** Please report real-world results via Issues so this table stays accurate. All 155 offline tests pass in v2.5.2.

---

## 3-minute quick start

### Windows download

[Download the latest SignPilot.exe](https://github.com/hankeblown/SignPilot/releases/latest) — Windows 10/11, single file (~8 MB), no Python required.

- Verify the download with `Get-FileHash .\SignPilot.exe -Algorithm SHA256` or `certutil -hashfile .\SignPilot.exe SHA256` against `SHA256SUMS.txt` in the Release assets.
- The exe is currently **unsigned** unless Azure Trusted Signing is configured; SmartScreen/Defender may warn. There is **no auto-update**; download new versions manually from Releases.

### Three steps

**Option A: Windows exe**

1. Double-click `SignPilot.exe`: opens the local console (standalone Edge window, tray-resident; closing the window keeps it running).
2. Click **Try demo (mock data)**: walks through failure → bounded self-healing → claim → second verification → idempotency → hash-chain check in an isolated directory (does not touch the real ledger).
3. Make sure Trae CN / Qoder CN is logged in locally, click **Scan this machine** → select the platform → **Claim all**. Enter the 6-digit code from the native dialog when prompted (medium-risk platforms require a fresh code on every claim).

**Option B: run from source (Python 3.9+, zero runtime dependencies)**

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m signpilot demo --open
```

`demo` starts a local mock platform and demonstrates failure → self-heal → claim → verification → idempotency → value report → console. Demo data lives in `<home>/demo` and never counts toward the real ledger.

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
- **Windows exe**: unsigned by default (optional Azure Trusted Signing in the Release workflow), no auto-update; verify `SHA256SUMS.txt`.
- Full threat model and all known limitations: [README.md](README.md) and [SECURITY.md](SECURITY.md).

## License

MIT
