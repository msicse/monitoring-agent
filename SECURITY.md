# Security Policy

## Supported Versions

| Version | Supported          |
|---------|--------------------|
| `main`  | ✅ Active support  |
| Older tags | ❌ Not supported |

Security fixes are applied to the `main` branch only. We strongly recommend always running the latest version.

---

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub Issues.**

Instead, disclose responsibly by emailing:

> **security@your-org.example.com**

Include as much of the following as possible:

- A description of the vulnerability and its potential impact.
- The component(s) affected (e.g., `agent/registration.py`, API transport layer).
- Steps to reproduce or a proof-of-concept (PoC).
- Any suggested mitigations you have identified.

### What to Expect

| Step | Timeline |
|------|----------|
| Acknowledgement | Within **48 hours** |
| Initial assessment | Within **5 business days** |
| Fix or mitigation plan | Within **30 days** for critical/high severity |
| Public disclosure | Coordinated with reporter, typically after a fix is available |

We follow [Coordinated Vulnerability Disclosure (CVD)](https://cheatsheetseries.owasp.org/cheatsheets/Vulnerability_Disclosure_Cheat_Sheet.html). If you wish to be credited in the release notes, let us know in your report.

---

## Security Design

### Authentication Token Storage

- The agent registers with the server and receives a **bearer token**.
- Tokens are persisted to disk using **atomic writes** (write-then-rename) to prevent partial-write corruption.
- On **Windows**, tokens are encrypted at rest using the **Windows Data Protection API (DPAPI)** via `CryptProtectData` / `CryptUnprotectData`, binding the secret to the current user account.
- On other platforms, restrict file permissions to `0600` (owner read/write only).
- Tokens are **never logged** — the log sanitizer strips `Authorization` header values.

### Transport Security

- All communication with the Laravel backend uses **HTTPS** (TLS 1.2+).
- Certificate verification is enabled by default (`verify: true` in config).
- Setting `verify: false` is supported for development only and will emit a `WARNING` log entry on every request.

### Credential Handling

- Database passwords, API tokens, and backup repository passwords are loaded from **environment variables** or a `.env` file — never hard-coded in source.
- The `.env` file and `config/agent.local.yaml` are listed in `.gitignore` and must never be committed.
- Subprocess calls (e.g., `mysqldump`) pass credentials via environment variables or temporary credential files rather than command-line arguments, avoiding exposure in process listings.

### MySQL Least-Privilege User

The agent only needs read access to performance schema and process list. Create a dedicated user:

```sql
CREATE USER 'monitor'@'localhost' IDENTIFIED BY 'strong-random-password';
GRANT PROCESS ON *.* TO 'monitor'@'localhost';
GRANT SELECT ON performance_schema.* TO 'monitor'@'localhost';
FLUSH PRIVILEGES;
```

Do **not** grant `SUPER`, `FILE`, `SHUTDOWN`, or any write privileges to the monitoring user.

### systemd Hardening

The provided `agent.service` unit applies the following restrictions:

| Directive | Effect |
|-----------|--------|
| `NoNewPrivileges=yes` | Prevents privilege escalation via `setuid` binaries |
| `PrivateTmp=yes` | Isolates `/tmp` from other services |
| `ProtectSystem=strict` | Mounts system directories read-only |
| `ProtectHome=yes` | Prevents access to `/home`, `/root`, `/run/user` |
| `ReadWritePaths=` | Explicitly whitelists only the directories the agent must write to |
| `CapabilityBoundingSet=` | Drops all Linux capabilities |
| `SystemCallFilter=@system-service` | Restricts allowed syscalls to a safe subset |

The agent should run as a **dedicated low-privilege system account** (e.g., `monitoring-agent`), not as `root` or a user with interactive login rights.

### Retry Queue

- The offline retry queue is stored as a local JSON file on disk.
- The queue file should be placed in a directory owned and readable only by the agent's service account.
- Queued payloads may contain sensitive metric data — apply the same filesystem permission controls as for the token file.

### Dependency Security

- Dependencies are pinned in `requirements.txt` with exact versions to prevent supply-chain surprises.
- Run `pip audit` (or `safety check`) regularly to scan for known CVEs in dependencies:
  ```bash
  pip install pip-audit
  pip-audit
  ```
- Dependency updates should go through the normal PR process and include a re-run of the full test suite.

---

## Known Limitations

- **No mutual TLS (mTLS)**: The agent authenticates to the server via bearer token, not a client certificate. mTLS support is a planned future enhancement.
- **DPAPI is Windows-only**: On Linux/macOS, token encryption at rest relies solely on filesystem permissions. Consider using a secrets manager (e.g., HashiCorp Vault, AWS Secrets Manager) in production Linux deployments.
- **Backup credentials in environment**: `mysqldump` passwords are passed via the `MYSQL_PWD` environment variable. While this avoids process-listing exposure, the variable is visible to other processes running as the same user. Use a dedicated low-privilege OS user for the agent service to mitigate this.

---

## Security Checklist for Deployment

- [ ] Agent runs as a dedicated non-root service account.
- [ ] `config/agent.yaml` and `.env` are not world-readable (`chmod 600`).
- [ ] `server.url` points to an `https://` endpoint with a valid certificate.
- [ ] `server.verify` is `true` (default) in production.
- [ ] MySQL monitoring user has only the minimum required privileges.
- [ ] Restic repository password is stored in a secret manager or environment variable, not in the YAML file.
- [ ] `pip-audit` returns no critical/high CVEs.
- [ ] systemd unit `ProtectSystem=strict` and `NoNewPrivileges=yes` are active (`systemctl show monitoring-agent | grep Protect`).
- [ ] Log files are stored in a directory not readable by other users.
