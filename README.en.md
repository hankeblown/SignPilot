<p align="center">
  <img src="docs/assets/hero.svg" alt="SignPilot 2.0" width="100%" />
</p>

<p align="center">
  <b>A local-first personal agent action layer: let AI assistants act on your real accounts safely, with verifiable evidence.</b><br/>
  MCP-native · Capability sandbox · Self-healing recipes · Hash-chained ledger · Zero runtime dependencies
</p>

---

## Why SignPilot 2.0

Check-ins are just the first action of a much larger primitive. SignPilot 2.0 is **not** another multi-platform check-in script; it is an action layer for the agent era:

- **MCP first**: Claude / Trae / Cursor call SignPilot tools directly. The web console is just one client.
- **Least privilege**: every capability declares allowed hosts, methods, secrets and side effects; the policy engine enforces them.
- **Vault boundary**: recipes can only read secrets declared in their manifest; plaintext never leaves the vault.
- **Self-healing**: when an endpoint changes (404/405), the compiler probes same-origin candidates, builds a candidate manifest, dry-runs it, and waits for explicit user confirmation.
- **Verifiable evidence**: strict assertions + verification; real vs. estimated amounts are separated; receipts form an HMAC-signed hash chain with idempotency dedup.

## Quick start

```bash
git clone https://github.com/hankeblown/SignPilot.git
cd SignPilot
python -m signpilot demo --open
```

The built-in demo starts a local mock platform and walks through: failure → self-heal → claim → verify → idempotency → value report → dashboard. No real accounts or cookies required.

## MCP setup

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

Tools: `list_services`, `check_status`, `claim` (requires confirmation on first/high-risk run), `vault_status`, `explain_failure`, `report`.

## CLI essentials

```bash
signpilot demo --open            # scripted demo + dashboard
signpilot serve --open           # local dashboard
signpilot mcp                    # MCP stdio server
signpilot capability list        # list capabilities and missing secrets
signpilot run --dry-run          # show authorization scope only
signpilot run --yes              # confirm and claim
signpilot heal <id> [--apply]    # generate / apply a self-healed candidate
signpilot import-curl curl.txt   # import a cURL command, secrets go to the vault
signpilot report --json          # value report
```

## Security model

- Vault: Windows DPAPI; other platforms HMAC-SHA256 stream + MAC with a 0600 local key file (or `SIGNPILOT_VAULT_KEY`). Env injection via `SIGNPILOT_SECRET_<KEY>`.
- Policy: exact host allowlist, method allowlist, SSRF protection (local/private addresses denied by default), no cross-host redirects, `command`/`python` capabilities disabled by default and always denied on cloud runners.
- Local web API: random 256-bit token, Host/Origin validation, CSP, no CORS.
- Ledger: hash chain + HMAC signatures, idempotency keys, real vs. estimated separation.

## Docs

- [Architecture](docs/ARCHITECTURE.md)
- [Capability spec](docs/CAPABILITY_SPEC.md)
- [Quick start](docs/QUICKSTART.md)
- [Roadmap](docs/ROADMAP.md)
- [Contributing](CONTRIBUTING.md)
- [Security](SECURITY.md)

## License

MIT
