"""
agent/alerts.py

Alert generation and cooldown-based deduplication.

Alert sources covered in Phase 6:
  - Disk threshold exceeded
  - Backup failed
  - Agent offline (best-effort on graceful shutdown)
"""

from __future__ import annotations

import datetime
import time


class AlertManager:
    """Builds and deduplicates alerts using a simple in-memory cooldown map."""

    def __init__(self, config: dict) -> None:
        self._cfg = config.get("alerts", {})
        self._monitor_cfg = config.get("monitoring", {})
        self._hostname = config.get("agent", {}).get("hostname", "unknown")
        self._enabled = bool(self._cfg.get("enabled", True))
        self._cooldown = int(self._cfg.get("cooldown_seconds", 900))
        self._last_sent: dict[str, float] = {}

    def build_disk_alerts(self, metrics_payload: dict) -> list[dict]:
        """Generate disk usage threshold alerts from a metrics payload."""
        if not self._enabled:
            return []

        threshold = float(self._monitor_cfg.get("disk_alert_threshold", 85))
        alerts: list[dict] = []

        for disk in metrics_payload.get("disks") or []:
            percent = float(disk.get("percent", 0))
            mount = disk.get("mountpoint", "unknown")
            if percent < threshold:
                continue

            dedupe_key = f"disk_threshold:{mount}"
            alert = self._base_alert(
                alert_type="disk_threshold",
                severity=str(self._cfg.get("disk_severity", "warning")),
                dedupe_key=dedupe_key,
                message=f"Disk usage {percent}% exceeds threshold {threshold}% on {mount}",
                metadata={
                    "mountpoint": mount,
                    "usage_percent": percent,
                    "threshold_percent": threshold,
                    "device": disk.get("device"),
                },
            )
            if self._should_send(alert["dedupe_key"]):
                alerts.append(alert)

        return alerts

    def build_backup_failure_alerts(self, backup_report: dict) -> list[dict]:
        """Generate alerts for backup failures."""
        if not self._enabled:
            return []

        if backup_report.get("status") != "failed":
            return []

        dedupe_key = "backup_failure"
        alert = self._base_alert(
            alert_type="backup_failure",
            severity=str(self._cfg.get("backup_failure_severity", "critical")),
            dedupe_key=dedupe_key,
            message="One or more backup jobs failed",
            metadata={
                "backup_status": backup_report.get("status"),
                "duration_seconds": backup_report.get("duration_seconds"),
                "jobs": backup_report.get("jobs", []),
                "error": backup_report.get("error"),
            },
        )
        return [alert] if self._should_send(alert["dedupe_key"]) else []

    def build_offline_alert(self, reason: str) -> list[dict]:
        """Generate an offline alert, used during graceful shutdown."""
        if not self._enabled:
            return []

        dedupe_key = "agent_offline"
        alert = self._base_alert(
            alert_type="agent_offline",
            severity=str(self._cfg.get("offline_severity", "critical")),
            dedupe_key=dedupe_key,
            message=f"Agent going offline: {reason}",
            metadata={"reason": reason},
        )
        return [alert] if self._should_send(alert["dedupe_key"]) else []

    def _base_alert(
        self,
        alert_type: str,
        severity: str,
        dedupe_key: str,
        message: str,
        metadata: dict,
    ) -> dict:
        return {
            "type": alert_type,
            "severity": severity,
            "hostname": self._hostname,
            "message": message,
            "dedupe_key": dedupe_key,
            "timestamp": _utc_now(),
            "metadata": metadata,
        }

    def _should_send(self, key: str) -> bool:
        """Return True if alert key is outside cooldown window, then update state."""
        now = time.monotonic()
        last = self._last_sent.get(key)
        if last is not None and (now - last) < self._cooldown:
            return False
        self._last_sent[key] = now
        return True


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
