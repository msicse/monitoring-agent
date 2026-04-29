"""
agent/api_client.py

Reusable HTTP client for communicating with the Laravel backend.

Design decisions:
  - Manual retry loop (not urllib3 Retry) — gives us per-attempt logging
    and allows retrying on HTTP 5xx, not just network errors.
  - Exponential backoff with jitter to avoid thundering-herd when many
    agents recover simultaneously after a backend outage.
  - All errors are classified into AgentApiError subclasses so callers
    can react differently to auth failures vs network outages.
  - A single requests.Session is reused across calls (TCP keep-alive).
"""

import time
import random
import platform
import requests

from agent.logger import get_logger

log = get_logger(__name__)

AGENT_VERSION = "1.0.0"

# HTTP status codes that are worth retrying (server-side transient errors)
_RETRYABLE_STATUS = {500, 502, 503, 504}


# ---------------------------------------------------------------------------
# Custom exceptions — callers import these for targeted error handling
# ---------------------------------------------------------------------------

class AgentApiError(Exception):
    """Base class for all API client errors."""


class AgentAuthError(AgentApiError):
    """401/403 — token invalid or expired. Do not retry; re-register."""


class AgentNetworkError(AgentApiError):
    """Connection failure, DNS error, or timeout."""


class AgentServerError(AgentApiError):
    """5xx response after all retries exhausted."""


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------

class AgentApiClient:
    """
    Thread-safe HTTP client for the monitoring agent.

    Usage:
        client = AgentApiClient(config)
        client.set_token("bearer-token-here")
        client.heartbeat()
    """

    def __init__(self, config: dict) -> None:
        server_cfg = config.get("server", {})
        self._base_url = (
            server_cfg.get("url", "").rstrip("/")
            + server_cfg.get("api_prefix", "/api/v1")
        )
        self._timeout = int(server_cfg.get("timeout", 10))
        self._max_retries = int(server_cfg.get("max_retries", 3))
        self._retry_backoff = float(server_cfg.get("retry_backoff", 2))

        self._hostname = config.get("agent", {}).get("hostname", "unknown")
        self._token: str = config.get("agent", {}).get("token", "")

        self._session = requests.Session()
        self._session.headers.update({
            "Content-Type": "application/json",
            "Accept":       "application/json",
            "User-Agent":   f"MonitoringAgent/{AGENT_VERSION} Python/{platform.python_version()}",
        })

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def set_token(self, token: str) -> None:
        """Update the bearer token (called after registration)."""
        self._token = token

    def has_token(self) -> bool:
        return bool(self._token)

    # ------------------------------------------------------------------
    # Public API methods
    # ------------------------------------------------------------------

    def register(self, payload: dict) -> dict:
        """
        POST /agents/register
        No auth required. Returns {"token": "...", "agent_id": "..."}.
        Not retried on auth errors (there is no token yet).
        """
        return self._request("POST", "/agents/register", json=payload, auth=False)

    def heartbeat(self) -> dict:
        """
        POST /agents/heartbeat
        Requires Bearer token. Returns {"status": "ok"}.
        """
        import datetime
        body = {
            "hostname":  self._hostname,
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "status":    "online",
        }
        return self._request("POST", "/agents/heartbeat", json=body, auth=True)

    def send_metrics(self, payload: dict, delivery_headers: dict | None = None) -> dict:
        """
        POST /metrics
        Requires Bearer token. Returns {"status": "ok"}.
        """
        return self._request("POST", "/metrics", json=payload, auth=True, headers_extra=delivery_headers)

    def send_backup_report(self, payload: dict, delivery_headers: dict | None = None) -> dict:
        """
        POST /backup-report
        Requires Bearer token. Returns {"status": "ok"}.
        """
        return self._request("POST", "/backup-report", json=payload, auth=True, headers_extra=delivery_headers)

    def send_log(self, payload: dict) -> dict:
        """
        POST /logs
        Requires Bearer token. Returns {"status": "ok"}.
        """
        return self._request("POST", "/logs", json=payload, auth=True)

    def send_alert(self, payload: dict, delivery_headers: dict | None = None) -> dict:
        """
        POST /agents/alerts
        Requires Bearer token. Returns {"status": "ok"}.
        """
        return self._request("POST", "/agents/alerts", json=payload, auth=True, headers_extra=delivery_headers)

    # ------------------------------------------------------------------
    # Core request machinery
    # ------------------------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        json: dict = None,
        auth: bool = True,
        headers_extra: dict | None = None,
    ) -> dict:
        """
        Execute an HTTP request with retry + exponential backoff.

        Retry policy:
          - Network errors     → always retry (up to max_retries)
          - HTTP 5xx           → retry
          - HTTP 401/403       → raise AgentAuthError immediately (no retry)
          - HTTP 4xx (other)   → raise AgentApiError immediately (no retry)
        """
        url = f"{self._base_url}{path}"
        headers = {}
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if headers_extra:
            headers.update(headers_extra)

        last_error: Exception = Exception("Unknown error")

        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._session.request(
                    method,
                    url,
                    json=json,
                    headers=headers,
                    timeout=self._timeout,
                )

                # Auth failures — stop immediately
                if response.status_code in (401, 403):
                    raise AgentAuthError(
                        f"Authentication failed ({response.status_code}) on {method} {path}"
                    )

                # Client errors (4xx) — bad request, stop retrying
                if 400 <= response.status_code < 500:
                    raise AgentApiError(
                        f"Client error {response.status_code} on {method} {path}: "
                        f"{response.text[:200]}"
                    )

                # Server errors (5xx) — retryable
                if response.status_code in _RETRYABLE_STATUS:
                    last_error = AgentServerError(
                        f"Server error {response.status_code} on {method} {path}"
                    )
                    log.warning(
                        "Retryable server error",
                        extra={
                            "attempt":     attempt,
                            "max_retries": self._max_retries,
                            "status_code": response.status_code,
                            "path":        path,
                        },
                    )
                    self._backoff(attempt)
                    continue

                # Success
                return response.json() if response.content else {}

            except (AgentAuthError, AgentApiError):
                raise  # Never swallow these — propagate immediately

            except requests.exceptions.Timeout:
                last_error = AgentNetworkError(f"Request timed out: {method} {path}")
                log.warning(
                    "Request timed out",
                    extra={"attempt": attempt, "max_retries": self._max_retries, "path": path},
                )

            except requests.exceptions.ConnectionError as exc:
                last_error = AgentNetworkError(f"Connection error: {exc}")
                log.warning(
                    "Connection error",
                    extra={"attempt": attempt, "max_retries": self._max_retries, "path": path},
                )

            except requests.exceptions.RequestException as exc:
                last_error = AgentNetworkError(f"Request error: {exc}")
                log.warning(
                    "Unexpected request error",
                    extra={"attempt": attempt, "path": path, "error": str(exc)},
                )

            self._backoff(attempt)

        log.error(
            "All retry attempts exhausted",
            extra={"path": path, "attempts": self._max_retries},
        )
        raise last_error

    def _backoff(self, attempt: int) -> None:
        """
        Exponential backoff with full jitter.
        Formula: sleep = random(0, min(cap, base * 2^attempt))
        Jitter prevents all agents retrying at the same instant.
        """
        cap = 60.0  # maximum wait in seconds
        base = self._retry_backoff
        sleep = random.uniform(0, min(cap, base * (2 ** attempt)))
        log.debug("Backing off before retry", extra={"sleep_seconds": round(sleep, 2)})
        time.sleep(sleep)
