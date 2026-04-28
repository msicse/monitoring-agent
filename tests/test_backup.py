"""Unit tests for backup orchestration."""

from pathlib import Path
from unittest.mock import MagicMock, patch
import subprocess

from agent.backup import run_backup, _run_command, _run_database_backup, _run_files_backup


def _base_config(tmp_path: Path) -> dict:
    return {
        "mysql": {
            "enabled": True,
            "host": "127.0.0.1",
            "port": 3306,
            "user": "monitoring",
            "password": "secret",
        },
        "backup": {
            "enabled": True,
            "interval_seconds": 3600,
            "database": {
                "enabled": True,
                "mysqldump_bin": "mysqldump",
                "all_databases": True,
            },
            "files": {
                "enabled": True,
                "restic_bin": "restic",
                "paths": ["/var/www"],
            },
            "storage": {
                "local_staging_dir": str(tmp_path / "backups"),
                "repository": "s3:bucket/path",
                "password": "restic-secret",
            },
        },
    }


def test_run_backup_disabled(tmp_path: Path):
    cfg = _base_config(tmp_path)
    cfg["backup"]["enabled"] = False
    report = run_backup(cfg)
    assert report["status"] == "disabled"
    assert report["jobs"] == []


def test_run_backup_success(tmp_path: Path):
    cfg = _base_config(tmp_path)
    with patch("agent.backup._run_database_backup", return_value={"job": "database", "status": "success"}), \
         patch("agent.backup._run_files_backup", return_value={"job": "files", "status": "success"}):
        report = run_backup(cfg)
    assert report["status"] == "success"
    assert len(report["jobs"]) == 2


def test_run_backup_failed_when_one_job_fails(tmp_path: Path):
    cfg = _base_config(tmp_path)
    with patch("agent.backup._run_database_backup", return_value={"job": "database", "status": "failed"}), \
         patch("agent.backup._run_files_backup", return_value={"job": "files", "status": "success"}):
        report = run_backup(cfg)
    assert report["status"] == "failed"


def test_run_backup_skipped_when_no_jobs(tmp_path: Path):
    cfg = _base_config(tmp_path)
    with patch("agent.backup._run_database_backup", return_value=None), \
         patch("agent.backup._run_files_backup", return_value=None):
        report = run_backup(cfg)
    assert report["status"] == "skipped"


def test_run_command_success_without_stdout_file():
    completed = subprocess.CompletedProcess(args=["echo"], returncode=0, stdout="ok", stderr="")
    with patch("agent.backup.subprocess.run", return_value=completed):
        result = _run_command(["echo", "ok"], env={})
    assert result["status"] == "success"
    assert result["return_code"] == 0


def test_run_command_file_not_found():
    with patch("agent.backup.subprocess.run", side_effect=FileNotFoundError):
        result = _run_command(["missing-binary"], env={})
    assert result["status"] == "failed"
    assert "Binary not found" in result["error"]


def test_run_database_backup_skips_when_mysql_disabled(tmp_path: Path):
    cfg = _base_config(tmp_path)
    cfg["mysql"]["enabled"] = False
    result = _run_database_backup(cfg)
    assert result["status"] == "skipped"


def test_run_files_backup_fails_without_repo_password(tmp_path: Path):
    cfg = _base_config(tmp_path)
    cfg["backup"]["storage"]["repository"] = ""
    result = _run_files_backup(cfg)
    assert result["status"] == "failed"
    assert "Missing restic repository/password" in result["error"]
