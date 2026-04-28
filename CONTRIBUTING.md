# Contributing to Monitoring Agent

Thank you for considering a contribution! This document explains how to set up your development environment, the coding standards we follow, and the process for submitting changes.

---

## Table of Contents

- [Development Setup](#development-setup)
- [Project Structure](#project-structure)
- [Coding Standards](#coding-standards)
- [Commit Conventions](#commit-conventions)
- [Testing Requirements](#testing-requirements)
- [Pull Request Process](#pull-request-process)
- [Reporting Bugs](#reporting-bugs)

---

## Development Setup

### Prerequisites

- Python 3.11 or later
- `git`
- (Optional) MySQL 8+ for integration testing
- (Optional) [restic](https://restic.net/) for backup integration testing

### Fork and Clone

```bash
git clone https://github.com/your-org/monitoring-agent.git
cd monitoring-agent
```

### Create a Virtual Environment

```bash
python -m venv venv
# Windows
venv\Scripts\activate
# Linux / macOS
source venv/bin/activate
```

### Install Dependencies

```bash
pip install -r requirements.txt
pip install -r requirements-dev.txt   # linting + test extras
```

> If `requirements-dev.txt` does not exist yet, install manually:
> ```bash
> pip install pytest pytest-mock flake8 black isort mypy
> ```

### Configure the Agent

Copy the example config and edit as needed:

```bash
cp config/agent.yaml config/agent.local.yaml
```

Set the minimum required environment variables (see [README.md](README.md#configuration)):

```bash
cp .env.example .env   # then edit .env
```

---

## Project Structure

```
monitoring-agent/
├── agent/
│   ├── collectors/      # CPU, RAM, disk, MySQL data collectors
│   ├── alerts.py        # Alert manager with cooldown deduplication
│   ├── api_client.py    # HTTP client with retry / backoff
│   ├── backup.py        # mysqldump + restic backup runner
│   ├── config.py        # Layered config loader (YAML → .env → ENV)
│   ├── delivery_contract.py  # Idempotent delivery headers
│   ├── error_policy.py  # HTTP error classification
│   ├── health.py        # Ops readiness health check
│   ├── logger.py        # Structured JSON / text logging
│   ├── main.py          # AgentRunner main loop
│   ├── registration.py  # Token lifecycle + DPAPI encryption
│   └── retry_queue.py   # Persistent offline retry queue
├── config/
│   └── agent.yaml       # Default configuration
├── tests/               # pytest test suite
├── agent.service        # systemd unit file
├── README.md
└── SECURITY.md
```

---

## Coding Standards

### Style

- **Formatter**: [Black](https://black.readthedocs.io/) with default settings (line length 88).
- **Import order**: [isort](https://pycqa.github.io/isort/) with `--profile black`.
- **Linter**: [flake8](https://flake8.pycqa.org/) — no errors allowed.
- **Type hints**: New public functions must include type annotations. Use `mypy --strict` for new modules.

Run all style checks before committing:

```bash
black agent/ tests/
isort agent/ tests/
flake8 agent/ tests/
mypy agent/
```

### General Guidelines

- Prefer **explicit over implicit** — avoid magic numbers; define named constants.
- **No bare `except:`** — catch the most specific exception type available.
- **Secrets never in source** — use `config.py` / environment variables.
- Log at the appropriate level: `DEBUG` for internal state, `INFO` for lifecycle events, `WARNING` for recoverable issues, `ERROR` for failures that need attention.
- Every new module must have a corresponding test file in `tests/`.

---

## Commit Conventions

We follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<scope>): <short summary>

[optional body]

[optional footer(s)]
```

### Types

| Type       | When to use                                      |
|------------|--------------------------------------------------|
| `feat`     | New feature or capability                        |
| `fix`      | Bug fix                                          |
| `docs`     | Documentation only                               |
| `test`     | Adding or updating tests                         |
| `refactor` | Code change that neither fixes a bug nor adds a feature |
| `perf`     | Performance improvement                          |
| `chore`    | Build process, dependency updates, tooling       |
| `ci`       | CI/CD pipeline changes                           |

### Examples

```
feat(collectors): add network interface throughput collector
fix(retry_queue): prevent duplicate entries on concurrent enqueue
docs(readme): document DPAPI token encryption on Windows
test(backup): add edge case for mysqldump timeout
```

---

## Testing Requirements

- All changes **must pass the full test suite** before a PR is opened.
- New features **must include tests** — aim for ≥ 90 % coverage on new code.
- Bug fixes **must include a regression test** that reproduces the original failure.

### Running Tests

```bash
# Full suite
pytest tests/ -v

# With coverage report
pytest tests/ --cov=agent --cov-report=term-missing

# Single file
pytest tests/test_collectors.py -v
```

### Test Conventions

- Use `pytest-mock` (`mocker` fixture) for mocking — do not use `unittest.mock` directly where avoidable.
- Test file names mirror the module they cover: `agent/backup.py` → `tests/test_backup.py`.
- Keep unit tests fast (< 100 ms each) by mocking all I/O.
- Integration tests that require external services (MySQL, restic) should be marked with `@pytest.mark.integration` and skipped in CI unless the service is available.

---

## Pull Request Process

1. **Open an issue first** for non-trivial changes — this avoids duplicate effort and ensures alignment.
2. Branch from `main` using a descriptive name:
   ```
   feat/network-collector
   fix/retry-queue-duplicate
   docs/contributing-guide
   ```
3. Keep PRs **focused and small** — one logical change per PR.
4. Fill in the PR template (summary, motivation, test plan, screenshots if applicable).
5. Ensure all CI checks pass (tests, linting, type checking).
6. Request a review from at least one maintainer.
7. **Do not force-push** to a PR branch after a review has started.
8. PRs are merged using **squash and merge** to keep the main history clean.

---

## Reporting Bugs

Open a [GitHub Issue](https://github.com/your-org/monitoring-agent/issues/new) with:

- A clear, descriptive title.
- Steps to reproduce.
- Expected vs. actual behavior.
- Agent version (`agent --version` or commit SHA).
- Relevant log output (redact any credentials or hostnames if necessary).
- OS, Python version, and MySQL version if relevant.

For **security vulnerabilities**, do **not** open a public issue — see [SECURITY.md](SECURITY.md).
