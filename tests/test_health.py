from pathlib import Path
from unittest.mock import patch

from agent.health import collect_health_status


def _cfg(tmp_path: Path) -> dict:
    return {
        "queue": {
            "file": str(tmp_path / "retry_queue.json"),
            "max_items": 100,
        },
        "backup": {
            "enabled": True,
            "database": {"enabled": True, "mysqldump_bin": "mysqldump"},
            "files": {"enabled": True, "restic_bin": "restic"},
            "storage": {"repository": "repo", "password": "pass"},
        },
    }


def test_collect_health_status_all_ok(tmp_path: Path):
    cfg = _cfg(tmp_path)
    with patch("agent.health.shutil.which", return_value="/bin/fake"):
        result = collect_health_status(cfg)

    assert result["ok"] is True
    assert result["checks"]["queue_access"]["ok"] is True


def test_collect_health_status_fails_when_binaries_missing(tmp_path: Path):
    cfg = _cfg(tmp_path)
    with patch("agent.health.shutil.which", return_value=None):
        result = collect_health_status(cfg)

    assert result["ok"] is False
    assert result["checks"]["mysqldump_bin"]["ok"] is False
    assert result["checks"]["restic_bin"]["ok"] is False
