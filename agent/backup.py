"""
agent/backup.py

Backup runner for:
  - MySQL logical backups via mysqldump
  - File backups via restic

This module is intentionally independent from HTTP transport. It returns a
structured report dict that callers can send to the backend.
"""

from __future__ import annotations

import datetime
import os
import shlex
import subprocess
import time
from pathlib import Path

from agent.logger import get_logger

log = get_logger(__name__)


def run_backup(config: dict) -> dict:
    """Run configured backup jobs and return a structured report."""
    backup_cfg = config.get("backup", {})
    if not backup_cfg.get("enabled", True):
        return {
            "status": "disabled",
            "timestamp": _utc_now(),
            "duration_seconds": 0.0,
            "jobs": [],
            "error": None,
        }

    started = time.monotonic()
    report = {
        "status": "success",
        "timestamp": _utc_now(),
        "duration_seconds": 0.0,
        "jobs": [],
        "error": None,
    }

    db_job = _run_database_backup(config)
    if db_job is not None:
        report["jobs"].append(db_job)

    files_job = _run_files_backup(config)
    if files_job is not None:
        report["jobs"].append(files_job)

    if not report["jobs"]:
        report["status"] = "skipped"
        report["error"] = "No backup jobs enabled"
    elif any(job.get("status") == "failed" for job in report["jobs"]):
        report["status"] = "failed"
        report["error"] = "One or more backup jobs failed"

    report["duration_seconds"] = round(time.monotonic() - started, 2)
    return report


def _run_database_backup(config: dict) -> dict | None:
    backup_db_cfg = config.get("backup", {}).get("database", {})
    if not backup_db_cfg.get("enabled", True):
        return None

    mysql_cfg = config.get("mysql", {})
    if not mysql_cfg.get("enabled", True):
        return {
            "job": "database",
            "status": "skipped",
            "error": "MySQL monitoring disabled",
        }

    staging_dir = _staging_dir(config)
    staging_dir.mkdir(parents=True, exist_ok=True)
    dump_file = staging_dir / f"mysql-{_ts_file()}.sql"

    mysqldump_bin = backup_db_cfg.get("mysqldump_bin", "mysqldump")
    cmd = [
        mysqldump_bin,
        f"--host={mysql_cfg.get('host', '127.0.0.1')}",
        f"--port={int(mysql_cfg.get('port', 3306))}",
        f"--user={mysql_cfg.get('user', 'monitoring')}",
        "--single-transaction",
        "--quick",
    ]

    if backup_db_cfg.get("all_databases", True):
        cmd.append("--all-databases")

    env = os.environ.copy()
    if mysql_cfg.get("password", ""):
        env["MYSQL_PWD"] = str(mysql_cfg.get("password"))

    result = _run_command(cmd, env=env, stdout_file=dump_file)
    if result["status"] == "success":
        result["artifact"] = str(dump_file)
    return {"job": "database", **result}


def _run_files_backup(config: dict) -> dict | None:
    backup_files_cfg = config.get("backup", {}).get("files", {})
    if not backup_files_cfg.get("enabled", True):
        return None

    paths = backup_files_cfg.get("paths", [])
    if not paths:
        return {
            "job": "files",
            "status": "skipped",
            "error": "No backup paths configured",
        }

    storage_cfg = config.get("backup", {}).get("storage", {})
    repository = storage_cfg.get("repository", "").strip()
    password = storage_cfg.get("password", "").strip()
    if not repository or not password:
        return {
            "job": "files",
            "status": "failed",
            "error": "Missing restic repository/password",
        }

    restic_bin = backup_files_cfg.get("restic_bin", "restic")
    cmd = [restic_bin, "backup", *[str(p) for p in paths]]

    env = os.environ.copy()
    env["RESTIC_REPOSITORY"] = repository
    env["RESTIC_PASSWORD"] = password

    result = _run_command(cmd, env=env)
    return {"job": "files", **result}


def _run_command(
    cmd: list[str],
    env: dict,
    stdout_file: Path | None = None,
    timeout_seconds: int = 3600,
) -> dict:
    """Run command and return normalized result payload."""
    started = time.monotonic()
    try:
        if stdout_file is None:
            proc = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                check=False,
            )
        else:
            with stdout_file.open("w", encoding="utf-8") as fh:
                proc = subprocess.run(
                    cmd,
                    env=env,
                    stdout=fh,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=timeout_seconds,
                    check=False,
                )

        duration = round(time.monotonic() - started, 2)
        if proc.returncode == 0:
            return {
                "status": "success",
                "duration_seconds": duration,
                "return_code": 0,
                "stderr": _trim(proc.stderr),
            }

        log.error(
            "Backup command failed",
            extra={"command": _safe_cmd(cmd), "return_code": proc.returncode},
        )
        return {
            "status": "failed",
            "duration_seconds": duration,
            "return_code": proc.returncode,
            "stderr": _trim(proc.stderr),
            "error": f"Command failed with code {proc.returncode}",
        }

    except FileNotFoundError:
        return {
            "status": "failed",
            "duration_seconds": round(time.monotonic() - started, 2),
            "return_code": -1,
            "error": f"Binary not found: {cmd[0]}",
            "stderr": "",
        }
    except subprocess.TimeoutExpired:
        return {
            "status": "failed",
            "duration_seconds": round(time.monotonic() - started, 2),
            "return_code": -1,
            "error": "Command timed out",
            "stderr": "",
        }


def _staging_dir(config: dict) -> Path:
    path = config.get("backup", {}).get("storage", {}).get("local_staging_dir", "state/backups")
    return Path(path)


def _trim(text: str | None, max_len: int = 1500) -> str:
    if not text:
        return ""
    return text[:max_len]


def _safe_cmd(cmd: list[str]) -> str:
    return " ".join(shlex.quote(str(part)) for part in cmd)


def _ts_file() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
