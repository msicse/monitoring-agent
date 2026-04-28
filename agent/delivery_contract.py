"""
agent/delivery_contract.py

Contract helpers for outbound replay semantics.

The backend can use these headers for idempotency and replay visibility:
  X-Delivery-Id      - stable UUID for queued item identity
  X-Replay-Attempt   - retry attempt number (0 for first send)
"""


def build_delivery_headers(delivery_id: str | None = None, replay_attempt: int = 0) -> dict:
    headers: dict[str, str] = {}
    if delivery_id:
        headers["X-Delivery-Id"] = str(delivery_id)
    headers["X-Replay-Attempt"] = str(int(replay_attempt))
    return headers
