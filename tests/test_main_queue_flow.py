from pathlib import Path
from unittest.mock import patch

from agent.api_client import AgentApiError, AgentAuthError, AgentNetworkError
from agent.main import AgentRunner


def _config(tmp_path: Path) -> dict:
    return {
        "server": {
            "url": "http://localhost:8000",
            "api_prefix": "/api/v1",
            "timeout": 1,
            "max_retries": 1,
            "retry_backoff": 0,
        },
        "agent": {
            "hostname": "test-host",
            "heartbeat_interval": 30,
            "metrics_interval": 60,
        },
        "alerts": {"enabled": False},
        "backup": {"interval_seconds": 3600},
        "queue": {
            "file": str(tmp_path / "retry_queue.json"),
            "max_items": 100,
            "flush_batch_size": 25,
            "base_backoff_seconds": 1,
            "max_backoff_seconds": 5,
        },
    }


def test_deliver_or_queue_enqueues_transient_error(tmp_path: Path):
    runner = AgentRunner(_config(tmp_path))
    with patch.object(runner, "_send_by_kind", side_effect=AgentNetworkError("down")):
        runner._deliver_or_queue("metrics", {"k": "v"})
    assert runner._retry_queue.size() == 1


def test_deliver_or_queue_stops_on_auth_error(tmp_path: Path):
    runner = AgentRunner(_config(tmp_path))
    runner.running = True
    with patch.object(runner, "_send_by_kind", side_effect=AgentAuthError("invalid")):
        runner._deliver_or_queue("metrics", {"k": "v"})
    assert runner.running is False
    assert runner._retry_queue.size() == 0


def test_flush_retry_queue_success_path(tmp_path: Path):
    runner = AgentRunner(_config(tmp_path))
    runner._retry_queue.enqueue("metrics", {"cpu": {}})

    with patch.object(runner, "_send_by_kind", return_value=None):
        runner._flush_retry_queue()

    assert runner._retry_queue.size() == 0


def test_flush_retry_queue_transient_retries(tmp_path: Path):
    runner = AgentRunner(_config(tmp_path))
    runner._retry_queue.enqueue("metrics", {"cpu": {}})

    with patch.object(runner, "_send_by_kind", side_effect=AgentNetworkError("down")):
        runner._flush_retry_queue()

    assert runner._retry_queue.size() == 1
    assert runner._retry_queue.due_items(limit=10) == []


def test_flush_retry_queue_drops_non_retryable(tmp_path: Path):
    runner = AgentRunner(_config(tmp_path))
    runner._retry_queue.enqueue("metrics", {"cpu": {}})

    with patch.object(runner, "_send_by_kind", side_effect=AgentApiError("bad request")):
        runner._flush_retry_queue()

    assert runner._retry_queue.size() == 0


def test_flush_retry_queue_drops_auth_and_stops(tmp_path: Path):
    runner = AgentRunner(_config(tmp_path))
    runner.running = True
    runner._retry_queue.enqueue("metrics", {"cpu": {}})

    with patch.object(runner, "_send_by_kind", side_effect=AgentAuthError("invalid")):
        runner._flush_retry_queue()

    assert runner.running is False
    assert runner._retry_queue.size() == 0
