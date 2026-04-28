# Monitoring Agent (Production-Ready Python Agent)

A production-focused server monitoring and backup agent designed for multi-tenant SaaS environments.

This agent is built to run on Linux/VM hosts, send telemetry to a backend API, execute automated backups, emit actionable alerts, and survive transient failures through durable retry delivery.

## Highlights

- Structured monitoring: CPU, RAM, Disk, MySQL status
- Automated backups: MySQL dump + Restic file backup
- Alerting pipeline: disk threshold, backup failures, offline events
- Resilient delivery: retry queue + error classification + replay metadata
- Service-ready runtime: graceful shutdown, restart-friendly loop
- Secure token handling with platform-aware storage controls

## Architecture

The agent follows a modular, production-oriented architecture:

- `agent/main.py`: runtime loop, scheduling, delivery orchestration
- `agent/api_client.py`: authenticated API transport with retry/backoff
- `agent/collectors/`: metrics and MySQL collectors
- `agent/backup.py`: backup job execution and report shaping
- `agent/alerts.py`: alert generation with cooldown/dedup
- `agent/retry_queue.py`: persistent outbound retry queue
- `agent/error_policy.py`: retryability/error classification
- `agent/registration.py`: registration + token lifecycle
- `agent/health.py`: operational health command for quick diagnostics

## Current Capabilities

### Monitoring

- CPU utilization and core metadata
- RAM usage statistics
- Disk usage per mountpoint with filtering/dedup logic
- MySQL server status, active/max connections, slow queries, DB sizes

### Backups

- Database backup using `mysqldump`
- File backup using `restic`
- Structured backup reports with status and per-job details

### Alerts

- Disk usage threshold alerting
- Backup failure alerting
- Agent offline alert (best-effort on graceful shutdown)
- Cooldown-based deduplication to prevent alert spam

### Delivery Reliability

- Immediate send attempt for metrics/backups/alerts
- Transient failures are persisted to queue and retried
- Replay-safe metadata headers:
  - `X-Delivery-Id`
  - `X-Replay-Attempt`

## Project Structure

```text
monitoring-agent/
  agent/
    collectors/
    alerts.py
    api_client.py
    backup.py
    config.py
    delivery_contract.py
    error_policy.py
    health.py
    logger.py
    main.py
    registration.py
    retry_queue.py
  config/
    agent.yaml
  tests/
  requirements.txt
  agent.service
  .env.example
```

## Prerequisites

- Python 3.10+
- `pip`
- `venv`
- Optional runtime dependencies for full features:
  - `mysqldump` (for DB backups)
  - `restic` (for file backups)

## Quick Start

### 1. Create and activate virtual environment

Windows (PowerShell):

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

Linux/macOS:

```bash
python3 -m venv venv
source venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
```

Set backend URL, token (if pre-provisioned), and backup secrets as needed.

### 4. Run tests

```bash
pytest tests/ -v
```

### 5. Start agent

```bash
python -m agent.main
```

## Health Check Command

Run a quick operational check:

```bash
python -m agent.health
```

Returns JSON with:

- overall `ok`
- required checks (queue access, binary availability, backup config readiness)
- informational checks (token file presence)

## Configuration

Primary config file: `config/agent.yaml`

Key sections:

- `server`: API base URL, timeout, retry settings
- `agent`: hostname, heartbeat and metrics intervals
- `monitoring`: disk threshold/min partition size
- `mysql`: MySQL collector settings
- `backup`: backup schedules, binaries, paths, storage
- `alerts`: alert severity and cooldown
- `queue`: persistent retry queue tuning
- `logging`: format, level, and rotation strategy

Environment overrides are supported for sensitive values (for example token and backup secrets).

## Security Notes

- Do not commit `.env` or runtime secrets.
- Token persistence uses restrictive controls:
  - Linux/macOS: owner-only permissions
  - Windows: DPAPI encryption where available
- Use a least-privilege MySQL user for monitoring/backup operations.
- Run as a non-root service account in production.

## Linux Service Deployment (systemd)

This repo includes `agent.service` as a baseline unit file.

Typical deployment flow:

1. Copy project to `/opt/monitoring-agent`
2. Create service user (for example `monitoring-agent`)
3. Configure environment file with secrets
4. Install and enable service:

```bash
sudo cp agent.service /etc/systemd/system/monitoring-agent.service
sudo systemctl daemon-reload
sudo systemctl enable --now monitoring-agent
```

## Quality and Testing

- Unit tests cover transport, collectors, queue behavior, alert logic, backup orchestration, registration security, and health checks.
- Run the full suite before release:

```bash
pytest tests/ -v
```

## Backend Note

This repository contains the Python agent only.
The Laravel backend API is intended as a separate project and should implement:

- tenant-aware auth and agent registry
- idempotent ingest endpoints (using delivery headers)
- storage/query APIs for metrics, backup reports, and alerts

## Roadmap (Suggested)

- Separate Laravel API project scaffold
- Idempotency middleware/service and replay-safe ingest handlers
- Multi-tenant RBAC and audit trail
- Dashboarding and alert notification channels (email/Slack/webhook)
- Prometheus/OpenTelemetry integration

## License

Add your organization or project license here (for example MIT, Apache-2.0, or proprietary internal license).
