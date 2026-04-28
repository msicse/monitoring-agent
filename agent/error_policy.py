"""
agent/error_policy.py

Classify outbound delivery errors into retryable and non-retryable groups.
"""

from dataclasses import dataclass

from agent.api_client import AgentApiError, AgentAuthError, AgentNetworkError, AgentServerError


@dataclass
class ErrorClassification:
    category: str
    retryable: bool


def classify_delivery_error(exc: Exception) -> ErrorClassification:
    """
    Convert transport exceptions into a retry policy decision.

    Categories:
      - auth: bad/expired token, requires re-registration (do not retry queue)
      - transient: network/server transient, safe to retry with backoff
      - client: malformed request/contract issues, do not retry
      - unknown: unclassified error, do not retry by default
    """
    if isinstance(exc, AgentAuthError):
        return ErrorClassification(category="auth", retryable=False)

    if isinstance(exc, (AgentNetworkError, AgentServerError)):
        return ErrorClassification(category="transient", retryable=True)

    if isinstance(exc, AgentApiError):
        return ErrorClassification(category="client", retryable=False)

    return ErrorClassification(category="unknown", retryable=False)
