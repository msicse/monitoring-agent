"""
tests/test_collectors.py

Unit tests for system metric collectors.
psutil calls are mocked — tests run without reading real system state.
"""

import pytest
from unittest.mock import patch, MagicMock

from agent.collectors.system import (
    collect_cpu,
    collect_ram,
    collect_disks,
    _bytes_to_mb,
    _bytes_to_gb,
)
from agent.collectors.metrics import collect_metrics


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _disk_partition(mountpoint, device, fstype="ext4"):
    p = MagicMock()
    p.mountpoint = mountpoint
    p.device = device
    p.fstype = fstype
    return p


def _disk_usage(total, used, free, percent):
    u = MagicMock()
    u.total   = total
    u.used    = used
    u.free    = free
    u.percent = percent
    return u


# ---------------------------------------------------------------------------
# Unit conversion helpers
# ---------------------------------------------------------------------------

class TestConversions:
    def test_bytes_to_mb(self):
        assert _bytes_to_mb(1024 * 1024) == 1
        assert _bytes_to_mb(8 * 1024 * 1024 * 1024) == 8192

    def test_bytes_to_gb(self):
        assert _bytes_to_gb(1024 ** 3) == 1.0
        assert _bytes_to_gb(500 * 1024 ** 3) == 500.0


# ---------------------------------------------------------------------------
# CPU
# ---------------------------------------------------------------------------

class TestCollectCpu:
    def test_returns_required_fields(self):
        with patch("psutil.cpu_percent", return_value=42.5), \
             patch("psutil.cpu_count", side_effect=[4, 2]):
            result = collect_cpu()

        assert result["percent"] == 42.5
        assert result["count_logical"]  == 4
        assert result["count_physical"] == 2

    def test_percent_is_rounded(self):
        with patch("psutil.cpu_percent", return_value=33.3333), \
             patch("psutil.cpu_count", return_value=2):
            result = collect_cpu()
        assert result["percent"] == 33.3

    def test_load_avg_none_on_windows(self):
        import psutil as _psutil
        with patch("psutil.cpu_percent", return_value=10.0), \
             patch("psutil.cpu_count", return_value=2), \
             patch.object(_psutil, "getloadavg", create=True, side_effect=AttributeError):
            # Simulate Windows where getloadavg doesn't exist
            import agent.collectors.system as sys_mod
            original = getattr(_psutil, "getloadavg", None)
            try:
                if hasattr(_psutil, "getloadavg"):
                    delattr(_psutil, "getloadavg")
                result = sys_mod.collect_cpu()
                assert result["load_avg_1m"] is None
            finally:
                if original:
                    _psutil.getloadavg = original


# ---------------------------------------------------------------------------
# RAM
# ---------------------------------------------------------------------------

class TestCollectRam:
    def test_returns_required_fields(self):
        vm = MagicMock()
        vm.total     = 8 * 1024 ** 3   # 8 GB
        vm.used      = 4 * 1024 ** 3   # 4 GB
        vm.available = 4 * 1024 ** 3
        vm.percent   = 50.0

        with patch("psutil.virtual_memory", return_value=vm):
            result = collect_ram()

        assert result["total_mb"]     == 8192
        assert result["used_mb"]      == 4096
        assert result["available_mb"] == 4096
        assert result["percent"]      == 50.0


# ---------------------------------------------------------------------------
# Disks
# ---------------------------------------------------------------------------

class TestCollectDisks:
    def test_returns_real_partitions(self):
        partitions = [_disk_partition("/", "/dev/sda1")]
        usage      = _disk_usage(
            total=100 * 1024 ** 3,
            used=45 * 1024 ** 3,
            free=55 * 1024 ** 3,
            percent=45.0,
        )
        with patch("psutil.disk_partitions", return_value=partitions), \
             patch("psutil.disk_usage", return_value=usage):
            result = collect_disks()

        assert len(result) == 1
        assert result[0]["mountpoint"] == "/"
        assert result[0]["total_gb"]   == 100.0
        assert result[0]["percent"]    == 45.0

    def test_skips_virtual_filesystems(self):
        partitions = [
            _disk_partition("/proc",   "proc",   "proc"),
            _disk_partition("/sys",    "sysfs",  "sysfs"),
            _disk_partition("/",       "/dev/sda1", "ext4"),
        ]
        usage = _disk_usage(50 * 1024 ** 3, 10 * 1024 ** 3, 40 * 1024 ** 3, 20.0)
        with patch("psutil.disk_partitions", return_value=partitions), \
             patch("psutil.disk_usage", return_value=usage):
            result = collect_disks()
        # Only the ext4 root partition should appear
        assert len(result) == 1
        assert result[0]["fstype"] == "ext4"

    def test_skips_permission_error(self):
        partitions = [_disk_partition("/secure", "/dev/sdb1")]
        with patch("psutil.disk_partitions", return_value=partitions), \
             patch("psutil.disk_usage", side_effect=PermissionError):
            result = collect_disks()
        assert result == []

    def test_deduplicates_bind_mounts(self):
        """Same device mounted at two paths should appear only once."""
        partitions = [
            _disk_partition("/",      "/dev/sda1"),
            _disk_partition("/data",  "/dev/sda1"),  # same device, bind mount
        ]
        usage = _disk_usage(100 * 1024 ** 3, 50 * 1024 ** 3, 50 * 1024 ** 3, 50.0)
        with patch("psutil.disk_partitions", return_value=partitions), \
             patch("psutil.disk_usage", return_value=usage):
            result = collect_disks()
        assert len(result) == 1


# ---------------------------------------------------------------------------
# Metrics orchestrator
# ---------------------------------------------------------------------------

class TestCollectMetrics:
    def test_returns_all_sections(self):
        with patch("agent.collectors.metrics.collect_cpu",   return_value={"percent": 10.0}), \
             patch("agent.collectors.metrics.collect_ram",   return_value={"percent": 40.0}), \
             patch("agent.collectors.metrics.collect_disks", return_value=[]):
            result = collect_metrics("test-host")

        assert result["hostname"]       == "test-host"
        assert result["cpu"]["percent"] == 10.0
        assert result["ram"]["percent"] == 40.0
        assert result["disks"]          == []
        assert "timestamp" in result
        assert "schema_version" in result

    def test_cpu_failure_does_not_abort(self):
        """A CPU collection failure should not prevent RAM/Disk from being reported."""
        with patch("agent.collectors.metrics.collect_cpu",   side_effect=RuntimeError("oops")), \
             patch("agent.collectors.metrics.collect_ram",   return_value={"percent": 55.0}), \
             patch("agent.collectors.metrics.collect_disks", return_value=[]):
            result = collect_metrics("test-host")

        assert result["cpu"] is None
        assert result["ram"]["percent"] == 55.0
