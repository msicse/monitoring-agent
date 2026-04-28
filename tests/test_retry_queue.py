from pathlib import Path

from agent.retry_queue import RetryQueue


def test_enqueue_and_size(tmp_path: Path):
    q = RetryQueue(str(tmp_path / "retry.json"), max_items=10)
    q.enqueue("metrics", {"a": 1})
    assert q.size() == 1


def test_due_items_returns_enqueued_item(tmp_path: Path):
    q = RetryQueue(str(tmp_path / "retry.json"), max_items=10)
    item_id = q.enqueue("metrics", {"a": 1})
    due = q.due_items(limit=10)
    assert len(due) == 1
    assert due[0]["id"] == item_id


def test_mark_success_removes_item(tmp_path: Path):
    q = RetryQueue(str(tmp_path / "retry.json"), max_items=10)
    item_id = q.enqueue("metrics", {"a": 1})
    q.mark_success(item_id)
    assert q.size() == 0


def test_mark_retry_sets_future_attempt(tmp_path: Path):
    q = RetryQueue(str(tmp_path / "retry.json"), max_items=10)
    item_id = q.enqueue("metrics", {"a": 1})
    q.mark_retry(item_id, error="network", base_backoff=1, max_backoff=5)
    due = q.due_items(limit=10)
    assert due == []


def test_max_items_drops_oldest(tmp_path: Path):
    q = RetryQueue(str(tmp_path / "retry.json"), max_items=2)
    first = q.enqueue("metrics", {"n": 1})
    q.enqueue("metrics", {"n": 2})
    q.enqueue("metrics", {"n": 3})
    ids = [item["id"] for item in q.due_items(limit=10)]
    assert first not in ids
    assert len(ids) == 2
