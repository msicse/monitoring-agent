"""
agent/collectors/system.py

Low-level system metric collectors using psutil.

Each function returns a plain dict — no HTTP, no logging side effects.
This makes them independently unit-testable by patching psutil.

Conversion rules (applied here, not in the payload layer):
  - Memory: bytes → MB  (integer, avoids float noise)
  - Disk:   bytes → GB  (2 decimal places)
  - CPU %:  rounded to 1 decimal place
"""

import platform
import psutil


def collect_cpu() -> dict:
    """
    Collect CPU utilisation.

    cpu_percent(interval=1) blocks for 1 second to measure a real interval.
    This is more accurate than interval=None (which uses time since last call)
    and acceptable because the metrics loop runs every 60s by default.
    """
    count_logical  = psutil.cpu_count(logical=True)  or 0
    count_physical = psutil.cpu_count(logical=False) or 0
    percent        = psutil.cpu_percent(interval=1)

    result = {
        "percent":        round(percent, 1),
        "count_logical":  count_logical,
        "count_physical": count_physical,
    }

    # load_avg is POSIX-only (Linux/macOS); not available on Windows
    if hasattr(psutil, "getloadavg"):
        load = psutil.getloadavg()
        result["load_avg_1m"]  = round(load[0], 2)
        result["load_avg_5m"]  = round(load[1], 2)
        result["load_avg_15m"] = round(load[2], 2)
    else:
        result["load_avg_1m"]  = None
        result["load_avg_5m"]  = None
        result["load_avg_15m"] = None

    return result


def collect_ram() -> dict:
    """Collect virtual memory statistics."""
    vm = psutil.virtual_memory()
    return {
        "total_mb":     _bytes_to_mb(vm.total),
        "used_mb":      _bytes_to_mb(vm.used),
        "available_mb": _bytes_to_mb(vm.available),
        "percent":      round(vm.percent, 1),
    }


def collect_disks(min_size_mb: int = 100) -> list[dict]:
    """
    Collect per-partition disk usage.

    Skips:
      - Pseudo/virtual filesystems (proc, sysfs, devtmpfs, squashfs, etc.)
      - Partitions smaller than min_size_mb (avoids loopback/snap noise)
      - Partitions that raise PermissionError or OSError (e.g. unmounted CD)

    Returns a list of dicts, one per mounted partition.
    """
    # Filesystem types to ignore — virtual/pseudo filesystems
    _SKIP_FSTYPES = {
        "proc", "sysfs", "devtmpfs", "devpts", "tmpfs",
        "securityfs", "cgroup", "cgroup2", "pstore",
        "bpf", "debugfs", "tracefs", "hugetlbfs", "mqueue",
        "fusectl", "configfs", "squashfs", "overlay",
    }

    results = []
    seen_devices = set()  # avoid duplicate entries for bind-mounts

    for part in psutil.disk_partitions(all=False):
        if part.fstype.lower() in _SKIP_FSTYPES:
            continue
        if part.device in seen_devices:
            continue

        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue

        total_mb = _bytes_to_mb(usage.total)
        if total_mb < min_size_mb:
            continue

        seen_devices.add(part.device)
        results.append({
            "mountpoint": part.mountpoint,
            "device":     part.device,
            "fstype":     part.fstype,
            "total_gb":   _bytes_to_gb(usage.total),
            "used_gb":    _bytes_to_gb(usage.used),
            "free_gb":    _bytes_to_gb(usage.free),
            "percent":    round(usage.percent, 1),
        })

    return results


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _bytes_to_mb(b: int) -> int:
    return b // (1024 * 1024)


def _bytes_to_gb(b: int) -> float:
    return round(b / (1024 ** 3), 2)
