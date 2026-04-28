"""Tests for alert generation and cooldown deduplication."""

from unittest.mock import patch

from agent.alerts import AlertManager


def _cfg() -> dict:
    return {
        "agent": {"hostname": "vm-01"},
        "monitoring": {"disk_alert_threshold": 85},
        "alerts": {
            "enabled": True,
            "cooldown_seconds": 900,
            "disk_severity": "warning",
            "backup_failure_severity": "critical",
            "offline_severity": "critical",
        },
    }


def test_disk_alert_generated_when_threshold_exceeded():
    mgr = AlertManager(_cfg())
    payload = {
        "disks": [
            {"mountpoint": "/", "percent": 90.1, "device": "/dev/sda1"},
            {"mountpoint": "/data", "percent": 70.0, "device": "/dev/sdb1"},
        ]
    }
    alerts = mgr.build_disk_alerts(payload)
    assert len(alerts) == 1
    assert alerts[0]["type"] == "disk_threshold"
    assert alerts[0]["severity"] == "warning"


def test_disk_alert_deduped_during_cooldown():
    mgr = AlertManager(_cfg())
    payload = {"disks": [{"mountpoint": "/", "percent": 95.0, "device": "/dev/sda1"}]}

    with patch("agent.alerts.time.monotonic", side_effect=[100.0, 150.0]):
        first = mgr.build_disk_alerts(payload)
        second = mgr.build_disk_alerts(payload)

    assert len(first) == 1
    assert len(second) == 0


def test_backup_failure_alert_generated():
    mgr = AlertManager(_cfg())
    report = {
        "status": "failed",
        "duration_seconds": 10.0,
        "jobs": [{"job": "database", "status": "failed"}],
        "error": "One or more backup jobs failed",
    }
    alerts = mgr.build_backup_failure_alerts(report)
    assert len(alerts) == 1
    assert alerts[0]["type"] == "backup_failure"
    assert alerts[0]["severity"] == "critical"


def test_no_backup_alert_when_success():
    mgr = AlertManager(_cfg())
    alerts = mgr.build_backup_failure_alerts({"status": "success"})
    assert alerts == []


def test_offline_alert_generated():
    mgr = AlertManager(_cfg())
    alerts = mgr.build_offline_alert("SIGTERM")
    assert len(alerts) == 1
    assert alerts[0]["type"] == "agent_offline"
    assert "SIGTERM" in alerts[0]["message"]
