"""
agent/main.py

Entry point for the monitoring agent.

Responsibilities:
  - Bootstrap config and logging
  - Run the main heartbeat loop
  - Handle graceful shutdown on SIGTERM / SIGINT (systemd sends SIGTERM on stop)
"""

import signal
import sys
import time

from agent.config import load_config
from agent.logger import setup_logging, get_logger, enable_backend_log_shipping
from agent.api_client import AgentApiClient, AgentApiError, AgentAuthError, AgentNetworkError
from agent.registration import ensure_registered
from agent.collectors.metrics import collect_metrics
from agent.backup import run_backup
from agent.alerts import AlertManager
from agent.retry_queue import RetryQueue
from agent.error_policy import classify_delivery_error
from agent.delivery_contract import build_delivery_headers

# Module-level logger — named after the module for easy log filtering
log = get_logger(__name__)


class AgentRunner:
    """
    Encapsulates the agent's runtime state and main loop.

    Keeping state in a class (instead of module globals) makes it easier
    to unit-test and later extend with background threads.
    """

    def __init__(self, config: dict) -> None:
        self.config = config
        self.running = False
        self._heartbeat_interval: int = int(
            config.get("agent", {}).get("heartbeat_interval", 30)
        )
        self._metrics_interval: int = int(
            config.get("agent", {}).get("metrics_interval", 60)
        )
        self._backup_interval: int = int(
            config.get("backup", {}).get("interval_seconds", 21600)
        )
        self._client = AgentApiClient(config)
        self._alerts = AlertManager(config)
        queue_cfg = config.get("queue", {})
        self._retry_queue = RetryQueue(
            file_path=str(queue_cfg.get("file", "state/retry_queue.json")),
            max_items=int(queue_cfg.get("max_items", 2000)),
        )
        self._queue_flush_batch = int(queue_cfg.get("flush_batch_size", 25))
        self._queue_base_backoff = int(queue_cfg.get("base_backoff_seconds", 5))
        self._queue_max_backoff = int(queue_cfg.get("max_backoff_seconds", 300))
        self._last_metrics_time: float = 0  # force collection on first loop
        self._last_backup_time: float = 0
        self._shutdown_reason: str = "unknown"

    # ------------------------------------------------------------------
    # Signal handling
    # ------------------------------------------------------------------

    def _handle_shutdown(self, signum: int, frame) -> None:
        """Gracefully stop the loop on SIGTERM or SIGINT."""
        sig_name = signal.Signals(signum).name
        log.info("Shutdown signal received", extra={"signal": sig_name})
        self._shutdown_reason = sig_name
        self.running = False

    def _register_signals(self) -> None:
        signal.signal(signal.SIGTERM, self._handle_shutdown)
        signal.signal(signal.SIGINT,  self._handle_shutdown)

    # ------------------------------------------------------------------
    # Heartbeat
    # ------------------------------------------------------------------

    def _heartbeat(self) -> None:
        """Send a heartbeat to the backend API."""
        try:
            self._client.heartbeat()
            log.info("Heartbeat sent", extra={"status": "ok"})
        except AgentAuthError:
            # Token rejected — wipe state and exit so systemd restarts us
            # On restart, ensure_registered() will re-register.
            log.error("Heartbeat rejected: token invalid. Clearing state and restarting.")
            from agent.registration import TOKEN_FILE
            if TOKEN_FILE.exists():
                TOKEN_FILE.unlink()
            self.running = False
        except AgentNetworkError as exc:
            # Network is down — log and continue; retry next cycle
            log.warning("Heartbeat failed (network)", extra={"error": str(exc)})
        except AgentApiError as exc:
            log.error("Heartbeat failed (API error)", extra={"error": str(exc)})

    # ------------------------------------------------------------------
    # Metrics
    # ------------------------------------------------------------------

    def _send_metrics(self) -> None:
        """Collect system metrics and send to backend."""
        hostname = self.config.get("agent", {}).get("hostname", "unknown")
        try:
            payload = collect_metrics(hostname, config=self.config)
            self._deliver_or_queue("metrics", payload)
            self._emit_alerts(self._alerts.build_disk_alerts(payload))
            log.info(
                "Metrics sent",
                extra={
                    "cpu_percent":  payload.get("cpu", {}).get("percent") if payload.get("cpu") else None,
                    "ram_percent":  payload.get("ram", {}).get("percent") if payload.get("ram") else None,
                    "disk_count":   len(payload.get("disks") or []),
                },
            )
        except AgentAuthError:
            log.error("Metrics rejected: token invalid.")
            self.running = False
        except AgentNetworkError as exc:
            log.warning("Metrics send failed (network)", extra={"error": str(exc)})
        except AgentApiError as exc:
            log.error("Metrics send failed (API error)", extra={"error": str(exc)})

    def _run_backup(self) -> None:
        """Run configured backup jobs and send backup report to backend."""
        report = run_backup(self.config)
        self._deliver_or_queue("backup_report", report)
        self._emit_alerts(self._alerts.build_backup_failure_alerts(report))
        log.info("Backup report processed", extra={"backup_status": report.get("status")})

    def _emit_alerts(self, alerts: list[dict]) -> None:
        """Send generated alerts to backend with per-alert error isolation."""
        for alert in alerts:
            self._deliver_or_queue("alert", alert)
            log.warning(
                "Alert processed",
                extra={
                    "alert_type": alert.get("type"),
                    "severity": alert.get("severity"),
                    "dedupe_key": alert.get("dedupe_key"),
                },
            )

    def _deliver_or_queue(self, kind: str, payload: dict) -> None:
        """Try immediate delivery; queue payload when error is transient."""
        try:
            self._send_by_kind(kind, payload)
        except Exception as exc:
            decision = classify_delivery_error(exc)
            if decision.category == "auth":
                log.error("Delivery rejected by auth", extra={"kind": kind})
                self.running = False
                return

            if decision.retryable:
                item_id = self._retry_queue.enqueue(kind, payload)
                log.warning(
                    "Queued payload for retry",
                    extra={"kind": kind, "queue_item_id": item_id, "reason": str(exc)},
                )
                return

            log.error("Dropped non-retryable payload", extra={"kind": kind, "reason": str(exc)})

    def _send_by_kind(
        self,
        kind: str,
        payload: dict,
        delivery_id: str | None = None,
        replay_attempt: int = 0,
    ) -> None:
        delivery_headers = build_delivery_headers(delivery_id=delivery_id, replay_attempt=replay_attempt)
        if kind == "metrics":
            self._client.send_metrics(payload, delivery_headers=delivery_headers)
            return
        if kind == "backup_report":
            self._client.send_backup_report(payload, delivery_headers=delivery_headers)
            return
        if kind == "alert":
            self._client.send_alert(payload, delivery_headers=delivery_headers)
            return
        raise ValueError(f"Unsupported queue payload kind: {kind}")

    def _flush_retry_queue(self) -> None:
        """Attempt to resend due queue items every loop iteration."""
        for item in self._retry_queue.due_items(limit=self._queue_flush_batch):
            item_id = item.get("id", "")
            kind = item.get("kind", "")
            payload = item.get("payload", {})
            try:
                self._send_by_kind(
                    kind,
                    payload,
                    delivery_id=item_id,
                    replay_attempt=int(item.get("attempts", 0)),
                )
                self._retry_queue.mark_success(item_id)
                log.info("Retry queue delivery succeeded", extra={"queue_item_id": item_id, "kind": kind})
            except Exception as exc:
                decision = classify_delivery_error(exc)
                if decision.category == "auth":
                    self._retry_queue.mark_drop(item_id)
                    self.running = False
                    log.error("Retry queue auth error; dropping item and stopping", extra={"queue_item_id": item_id})
                    continue
                if decision.retryable:
                    self._retry_queue.mark_retry(
                        item_id,
                        error=str(exc),
                        base_backoff=self._queue_base_backoff,
                        max_backoff=self._queue_max_backoff,
                    )
                    log.warning("Retry queue send deferred", extra={"queue_item_id": item_id, "reason": str(exc)})
                    continue
                self._retry_queue.mark_drop(item_id)
                log.error("Retry queue dropped non-retryable item", extra={"queue_item_id": item_id, "reason": str(exc)})

    def _emit_offline_alert(self) -> None:
        """Best-effort offline alert emitted during graceful shutdown."""
        alerts = self._alerts.build_offline_alert(self._shutdown_reason)
        self._emit_alerts(alerts)

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def run(self) -> None:
        """Start the agent and block until a shutdown signal is received."""
        self._register_signals()
        self.running = True

        hostname = self.config.get("agent", {}).get("hostname", "unknown")
        log.info(
            "Agent starting",
            extra={
                "hostname":           hostname,
                "heartbeat_interval": self._heartbeat_interval,
                "backup_interval":    self._backup_interval,
            },
        )

        # --- Registration (blocking; will retry on network errors) ---
        try:
            ensure_registered(self._client, self.config)
        except Exception:
            log.exception("Fatal: could not register agent with backend. Exiting.")
            sys.exit(1)

        if enable_backend_log_shipping(self._client, self.config):
            log.info("Backend log shipping enabled")

        while self.running:
            try:
                self._heartbeat()
            except Exception:
                log.exception("Unhandled error in heartbeat cycle")

            # Collect and send metrics on its own (longer) interval
            if time.monotonic() - self._last_metrics_time >= self._metrics_interval:
                try:
                    self._send_metrics()
                except Exception:
                    log.exception("Unhandled error in metrics cycle")
                self._last_metrics_time = time.monotonic()

            if time.monotonic() - self._last_backup_time >= self._backup_interval:
                try:
                    self._run_backup()
                except Exception:
                    log.exception("Unhandled error in backup cycle")
                self._last_backup_time = time.monotonic()

            try:
                self._flush_retry_queue()
            except Exception:
                log.exception("Unhandled error while flushing retry queue")

            # Sleep in small increments so SIGTERM is handled quickly
            self._interruptible_sleep(self._heartbeat_interval)

        self._emit_offline_alert()
        log.info("Agent stopped cleanly")

    def _interruptible_sleep(self, seconds: int) -> None:
        """Sleep for `seconds` but wake up immediately if self.running is set False."""
        deadline = time.monotonic() + seconds
        while self.running and time.monotonic() < deadline:
            time.sleep(0.5)


def main() -> None:
    """Bootstrap and run the agent. Called by the systemd service / CLI."""
    try:
        config = load_config()
    except Exception as exc:
        # Logging isn't set up yet — write to stderr directly
        print(f"FATAL: Failed to load config: {exc}", file=sys.stderr)
        sys.exit(1)

    setup_logging(config)

    runner = AgentRunner(config)
    runner.run()


if __name__ == "__main__":
    main()
