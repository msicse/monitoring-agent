"""
agent/collectors/metrics.py

Orchestrates all system collectors into a single, versioned API payload.

Responsibilities:
  - Call each collector (CPU, RAM, Disk)
  - Catch and log individual collector failures without aborting the others
    (a disk read error should not prevent CPU/RAM data from being sent)
  - Return a typed payload dict ready to POST to /agents/metrics
"""

import datetime

from agent.collectors.system import collect_cpu, collect_ram, collect_disks
from agent.collectors.mysql import collect_mysql
from agent.logger import get_logger

log = get_logger(__name__)

# Payload schema version — increment when the shape changes so the
# Laravel backend can handle multiple agent versions simultaneously.
PAYLOAD_VERSION = "1"


def collect_metrics(hostname: str, config: dict = None) -> dict:
    """
    Collect all system metrics and return a structured payload.

    Individual collector failures are caught and replaced with None so
    partial data is still reported. The backend should handle null fields.
    """
    payload: dict = {
        "schema_version": PAYLOAD_VERSION,
        "hostname":       hostname,
        "timestamp":      _utc_now(),
        "cpu":            None,
        "ram":            None,
        "disks":          None,
        "mysql":          None,
    }

    # CPU
    try:
        payload["cpu"] = collect_cpu()
    except Exception:
        log.exception("Failed to collect CPU metrics")

    # RAM
    try:
        payload["ram"] = collect_ram()
    except Exception:
        log.exception("Failed to collect RAM metrics")

    # Disks
    try:
        payload["disks"] = collect_disks()
    except Exception:
        log.exception("Failed to collect disk metrics")

    # MySQL (collect_mysql handles its own errors internally and never raises)
    if config is not None:
        payload["mysql"] = collect_mysql(config)

    return payload


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
