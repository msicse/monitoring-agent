"""
tests/test_api_client.py

Unit tests for AgentApiClient.
All HTTP calls are mocked — no real network required.
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock

from agent.api_client import (
    AgentApiClient,
    AgentApiError,
    AgentAuthError,
    AgentNetworkError,
    AgentServerError,
)
import requests


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def config():
    return {
        "server": {
            "url":          "http://localhost:8000",
            "api_prefix":   "/api",
            "timeout":      5,
            "max_retries":  2,
            "retry_backoff": 0,  # zero backoff so tests run fast
        },
        "agent": {
            "hostname": "test-host",
            "token":    "",
        },
    }


@pytest.fixture
def client(config):
    return AgentApiClient(config)


def _mock_response(status_code: int, json_body: dict = None, content: bool = True):
    """Create a mock requests.Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.content = b'{}' if content else b''
    resp.text = str(json_body or {})
    resp.json.return_value = json_body or {}
    return resp


# ---------------------------------------------------------------------------
# Token management
# ---------------------------------------------------------------------------

class TestTokenManagement:
    def test_set_token(self, client):
        client.set_token("abc123")
        assert client.has_token() is True

    def test_no_token_by_default(self, client):
        assert client.has_token() is False


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

class TestRegister:
    def test_register_success(self, client):
        mock_resp = _mock_response(200, {"token": "tok-abc", "agent_id": "uuid-1"})
        with patch.object(client._session, "request", return_value=mock_resp):
            result = client.register({"hostname": "test-host"})
        assert result["token"] == "tok-abc"

    def test_register_server_error_then_success(self, client):
        """First attempt returns 500, second succeeds."""
        fail = _mock_response(500)
        ok   = _mock_response(200, {"token": "tok-xyz", "agent_id": "uuid-2"})
        with patch.object(client._session, "request", side_effect=[fail, ok]):
            with patch("agent.api_client.time.sleep"):  # skip actual sleep
                result = client.register({"hostname": "test-host"})
        assert result["token"] == "tok-xyz"

    def test_register_exhausts_retries(self, client):
        fail = _mock_response(503)
        with patch.object(client._session, "request", return_value=fail):
            with patch("agent.api_client.time.sleep"):
                with pytest.raises(AgentServerError):
                    client.register({"hostname": "test-host"})


# ---------------------------------------------------------------------------
# Heartbeat
# ---------------------------------------------------------------------------

class TestHeartbeat:
    def test_heartbeat_success(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            result = client.heartbeat()
        assert result["status"] == "ok"
        # Ensure Authorization header was sent
        _, kwargs = mock_req.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer valid-token"

    def test_heartbeat_auth_failure_raises(self, client):
        client.set_token("expired-token")
        mock_resp = _mock_response(401)
        with patch.object(client._session, "request", return_value=mock_resp):
            with pytest.raises(AgentAuthError):
                client.heartbeat()

    def test_heartbeat_forbidden_raises(self, client):
        client.set_token("wrong-token")
        mock_resp = _mock_response(403)
        with patch.object(client._session, "request", return_value=mock_resp):
            with pytest.raises(AgentAuthError):
                client.heartbeat()


class TestBackupReport:
    def test_backup_report_success(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            result = client.send_backup_report({"status": "success"})
        assert result["status"] == "ok"
        _, kwargs = mock_req.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer valid-token"

    def test_backup_report_with_delivery_headers(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        delivery_headers = {"X-Delivery-Id": "abc", "X-Replay-Attempt": "2"}
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            client.send_backup_report({"status": "success"}, delivery_headers=delivery_headers)
        _, kwargs = mock_req.call_args
        assert kwargs["headers"]["X-Delivery-Id"] == "abc"
        assert kwargs["headers"]["X-Replay-Attempt"] == "2"

    def test_backup_report_uses_expected_path(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            client.send_backup_report({"status": "success"})
        args, _ = mock_req.call_args
        assert args[1] == "http://localhost:8000/api/backup-report"


class TestLogs:
    def test_send_log_success(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        payload = {
            "level": "WARNING",
            "logger": "agent.collectors.mysql",
            "message": "MySQL auth failure",
            "funcName": "collect_mysql",
            "filename": "mysql.py",
            "lineno": 62,
            "error_code": 1045,
            "timestamp": "2025-04-28T10:30:00+00:00",
        }
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            result = client.send_log(payload)
        assert result["status"] == "ok"
        args, kwargs = mock_req.call_args
        assert args[1] == "http://localhost:8000/api/logs"
        assert kwargs["json"]["error_code"] == 1045


class TestAlerts:
    def test_send_alert_success(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            result = client.send_alert({"type": "disk_threshold", "severity": "warning"})
        assert result["status"] == "ok"
        _, kwargs = mock_req.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer valid-token"

    def test_send_metrics_with_delivery_headers(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        delivery_headers = {"X-Delivery-Id": "queue-id-1", "X-Replay-Attempt": "1"}
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            client.send_metrics({"cpu": {}}, delivery_headers=delivery_headers)
        _, kwargs = mock_req.call_args
        assert kwargs["headers"]["X-Delivery-Id"] == "queue-id-1"
        assert kwargs["headers"]["X-Replay-Attempt"] == "1"

    def test_send_metrics_uses_expected_path(self, client):
        client.set_token("valid-token")
        mock_resp = _mock_response(200, {"status": "ok"})
        with patch.object(client._session, "request", return_value=mock_resp) as mock_req:
            client.send_metrics({"cpu": {}})
        args, _ = mock_req.call_args
        assert args[1] == "http://localhost:8000/api/metrics"


# ---------------------------------------------------------------------------
# Network errors
# ---------------------------------------------------------------------------

class TestNetworkErrors:
    def test_connection_error_retries_then_raises(self, client):
        with patch.object(
            client._session, "request",
            side_effect=requests.exceptions.ConnectionError("refused")
        ):
            with patch("agent.api_client.time.sleep"):
                with pytest.raises(AgentNetworkError):
                    client.heartbeat()

    def test_timeout_raises_network_error(self, client):
        with patch.object(
            client._session, "request",
            side_effect=requests.exceptions.Timeout()
        ):
            with patch("agent.api_client.time.sleep"):
                with pytest.raises(AgentNetworkError):
                    client.heartbeat()

    def test_client_4xx_raises_immediately_no_retry(self, client):
        """400 Bad Request should not be retried."""
        bad = _mock_response(400)
        with patch.object(client._session, "request", return_value=bad) as mock_req:
            with pytest.raises(AgentApiError):
                client.register({"hostname": "test-host"})
        # Should only have been called once (no retry)
        assert mock_req.call_count == 1
