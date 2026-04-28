"""
agent/health.py

Operational health check command for quick readiness diagnostics.

Usage:
  python -m agent.health
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from agent.config import load_config
from agent.retry_queue import RetryQueue
from agent.registration import TOKEN_FILE


def collect_health_status(config: dict) -> dict:
    backup_cfg = config.get("backup", {})
    db_cfg = backup_cfg.get("database", {})
    files_cfg = backup_cfg.get("files", {})
    queue_cfg = config.get("queue", {})

    checks: dict[str, dict] = {}

    checks["config_loaded"] = {"ok": True, "required": True}

    queue_file = str(queue_cfg.get("file", "state/retry_queue.json"))
    q = RetryQueue(file_path=queue_file, max_items=int(queue_cfg.get("max_items", 2000)))
    checks["queue_access"] = {"ok": True, "required": True, "queue_size": q.size(), "queue_file": queue_file}

    checks["token_file"] = {
        "ok": TOKEN_FILE.exists(),
        "required": False,
        "path": str(TOKEN_FILE),
    }

    if backup_cfg.get("enabled", True) and db_cfg.get("enabled", True):
        mysqldump_bin = str(db_cfg.get("mysqldump_bin", "mysqldump"))
        checks["mysqldump_bin"] = {
            "ok": shutil.which(mysqldump_bin) is not None,
            "required": True,
            "binary": mysqldump_bin,
        }

    if backup_cfg.get("enabled", True) and files_cfg.get("enabled", True):
        restic_bin = str(files_cfg.get("restic_bin", "restic"))
        checks["restic_bin"] = {
            "ok": shutil.which(restic_bin) is not None,
            "required": True,
            "binary": restic_bin,
        }

        storage_cfg = backup_cfg.get("storage", {})
        checks["restic_repository_configured"] = {
            "ok": bool(str(storage_cfg.get("repository", "")).strip()),
            "required": True,
        }
        checks["restic_password_configured"] = {
            "ok": bool(str(storage_cfg.get("password", "")).strip()),
            "required": True,
        }

    all_ok = all(bool(v.get("ok")) for v in checks.values() if bool(v.get("required", True)))
    return {
        "ok": all_ok,
        "checks": checks,
    }


def main() -> int:
    try:
        config = load_config()
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"Failed to load config: {exc}"}, ensure_ascii=True))
        return 1

    result = collect_health_status(config)
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
