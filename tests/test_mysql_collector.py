"""
tests/test_mysql_collector.py

Unit tests for the MySQL collector.
PyMySQL is fully mocked — no real database connection required.
"""

import pytest
from unittest.mock import MagicMock, patch, call
import pymysql.err

from agent.collectors.mysql import collect_mysql, _connect, _collect


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mysql_config():
    return {
        "mysql": {
            "enabled":         True,
            "host":            "127.0.0.1",
            "port":            3306,
            "user":            "monitoring",
            "password":        "secret",
            "connect_timeout": 5,
        }
    }


@pytest.fixture
def disabled_config():
    return {"mysql": {"enabled": False}}


def _make_mock_connection(status_rows, var_rows, db_rows):
    """Build a mock PyMySQL connection that returns the given query results."""
    cursor = MagicMock()

    # fetchall() is called 3 times: SHOW STATUS, SHOW VARIABLES, SELECT sizes
    cursor.fetchall.side_effect = [status_rows, var_rows, db_rows]

    # Support 'with conn.cursor() as cur'
    cursor.__enter__ = MagicMock(return_value=cursor)
    cursor.__exit__  = MagicMock(return_value=False)

    conn = MagicMock()
    conn.cursor.return_value = cursor
    return conn


# ---------------------------------------------------------------------------
# Disabled
# ---------------------------------------------------------------------------

class TestDisabled:
    def test_returns_disabled_when_not_enabled(self, disabled_config):
        result = collect_mysql(disabled_config)
        assert result == {"status": "disabled"}


# ---------------------------------------------------------------------------
# Successful collection
# ---------------------------------------------------------------------------

class TestSuccessfulCollection:
    def test_returns_online_status(self, mysql_config):
        conn = _make_mock_connection(
            status_rows=[
                {"Variable_name": "Uptime",            "Value": "3600"},
                {"Variable_name": "Threads_connected", "Value": "5"},
                {"Variable_name": "Slow_queries",      "Value": "2"},
            ],
            var_rows=[
                {"Variable_name": "max_connections", "Value": "151"},
            ],
            db_rows=[
                {"name": "myapp", "size_mb": "128.50"},
            ],
        )
        with patch("agent.collectors.mysql._connect", return_value=conn):
            result = collect_mysql(mysql_config)

        assert result["status"]             == "online"
        assert result["error"]              is None
        assert result["uptime_seconds"]     == 3600
        assert result["connections_active"] == 5
        assert result["connections_max"]    == 151
        assert result["slow_queries"]       == 2
        assert result["databases"]          == [{"name": "myapp", "size_mb": 128.5}]

    def test_empty_databases_list(self, mysql_config):
        conn = _make_mock_connection(
            status_rows=[
                {"Variable_name": "Uptime",            "Value": "100"},
                {"Variable_name": "Threads_connected", "Value": "1"},
                {"Variable_name": "Slow_queries",      "Value": "0"},
            ],
            var_rows=[{"Variable_name": "max_connections", "Value": "100"}],
            db_rows=[],
        )
        with patch("agent.collectors.mysql._connect", return_value=conn):
            result = collect_mysql(mysql_config)

        assert result["databases"] == []

    def test_connection_is_closed_after_collection(self, mysql_config):
        conn = _make_mock_connection(
            status_rows=[
                {"Variable_name": "Uptime",            "Value": "1"},
                {"Variable_name": "Threads_connected", "Value": "1"},
                {"Variable_name": "Slow_queries",      "Value": "0"},
            ],
            var_rows=[{"Variable_name": "max_connections", "Value": "100"}],
            db_rows=[],
        )
        with patch("agent.collectors.mysql._connect", return_value=conn):
            collect_mysql(mysql_config)

        conn.close.assert_called_once()


# ---------------------------------------------------------------------------
# Failure modes
# ---------------------------------------------------------------------------

class TestFailureModes:
    def test_auth_error_returns_auth_error_status(self, mysql_config):
        exc = pymysql.err.OperationalError(1045, "Access denied")
        with patch("agent.collectors.mysql._connect", side_effect=exc):
            result = collect_mysql(mysql_config)

        assert result["status"] == "auth_error"
        assert result["error"] is not None

    def test_connection_refused_returns_offline_status(self, mysql_config):
        exc = pymysql.err.OperationalError(2003, "Can't connect")
        with patch("agent.collectors.mysql._connect", side_effect=exc):
            result = collect_mysql(mysql_config)

        assert result["status"] == "offline"

    def test_unexpected_error_returns_error_status(self, mysql_config):
        with patch("agent.collectors.mysql._connect", side_effect=RuntimeError("boom")):
            result = collect_mysql(mysql_config)

        assert result["status"] == "error"
        assert "boom" in result["error"]

    def test_connection_closed_even_on_query_failure(self, mysql_config):
        """Ensure conn.close() is called even when a query raises."""
        conn = MagicMock()
        cursor = MagicMock()
        cursor.__enter__ = MagicMock(return_value=cursor)
        cursor.__exit__  = MagicMock(return_value=False)
        cursor.execute.side_effect = RuntimeError("query failed")
        conn.cursor.return_value = cursor

        with patch("agent.collectors.mysql._connect", return_value=conn):
            result = collect_mysql(mysql_config)

        conn.close.assert_called_once()
        assert result["status"] == "error"


# ---------------------------------------------------------------------------
# Integration: metrics payload includes mysql key
# ---------------------------------------------------------------------------

class TestMetricsIntegration:
    def test_mysql_included_in_metrics_payload(self):
        from agent.collectors.metrics import collect_metrics

        mysql_result = {"status": "online", "uptime_seconds": 100, "error": None}
        config = {"mysql": {"enabled": True}}

        with patch("agent.collectors.metrics.collect_cpu",   return_value={}), \
             patch("agent.collectors.metrics.collect_ram",   return_value={}), \
             patch("agent.collectors.metrics.collect_disks", return_value=[]), \
             patch("agent.collectors.metrics.collect_mysql", return_value=mysql_result):
            payload = collect_metrics("host", config=config)

        assert payload["mysql"]["status"] == "online"

    def test_mysql_is_none_when_config_not_passed(self):
        from agent.collectors.metrics import collect_metrics

        with patch("agent.collectors.metrics.collect_cpu",   return_value={}), \
             patch("agent.collectors.metrics.collect_ram",   return_value={}), \
             patch("agent.collectors.metrics.collect_disks", return_value=[]):
            payload = collect_metrics("host")  # no config

        assert payload["mysql"] is None
