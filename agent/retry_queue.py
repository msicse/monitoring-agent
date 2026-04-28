"""
agent/retry_queue.py

Small persistent retry queue for outbound payloads that failed due to
transient conditions.

Storage format: JSON file (state/retry_queue.json)
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path


class RetryQueue:
    """Persistent queue with exponential backoff metadata per item."""

    def __init__(self, file_path: str, max_items: int = 2000) -> None:
        self._path = Path(file_path)
        self._max_items = max_items
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def enqueue(self, kind: str, payload: dict) -> str:
        items = self._load()
        if len(items) >= self._max_items:
            # Drop the oldest item to keep bounded disk growth
            items = items[1:]

        item_id = str(uuid.uuid4())
        now = time.time()
        items.append({
            "id": item_id,
            "kind": kind,
            "payload": payload,
            "attempts": 0,
            "created_at": now,
            "next_attempt_at": now,
            "last_error": "",
        })
        self._save(items)
        return item_id

    def due_items(self, limit: int = 50) -> list[dict]:
        now = time.time()
        items = self._load()
        due = [item for item in items if float(item.get("next_attempt_at", 0)) <= now]
        return due[:limit]

    def mark_success(self, item_id: str) -> None:
        items = self._load()
        filtered = [item for item in items if item.get("id") != item_id]
        self._save(filtered)

    def mark_retry(self, item_id: str, error: str, base_backoff: int = 5, max_backoff: int = 300) -> None:
        items = self._load()
        now = time.time()
        for item in items:
            if item.get("id") != item_id:
                continue
            attempts = int(item.get("attempts", 0)) + 1
            item["attempts"] = attempts
            item["last_error"] = error[:300]
            wait = min(max_backoff, base_backoff * (2 ** min(attempts, 8)))
            item["next_attempt_at"] = now + wait
            break
        self._save(items)

    def mark_drop(self, item_id: str) -> None:
        self.mark_success(item_id)

    def size(self) -> int:
        return len(self._load())

    def _load(self) -> list[dict]:
        if not self._path.exists():
            return []
        try:
            raw = self._path.read_text(encoding="utf-8")
            if not raw.strip():
                return []
            data = json.loads(raw)
            return data if isinstance(data, list) else []
        except Exception:
            # Corrupt queue file should not crash the agent; start fresh
            return []

    def _save(self, items: list[dict]) -> None:
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=True), encoding="utf-8")
        os.replace(tmp, self._path)
