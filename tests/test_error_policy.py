from agent.api_client import AgentApiError, AgentAuthError, AgentNetworkError, AgentServerError
from agent.error_policy import classify_delivery_error


def test_auth_is_non_retryable():
    c = classify_delivery_error(AgentAuthError("x"))
    assert c.category == "auth"
    assert c.retryable is False


def test_network_is_retryable():
    c = classify_delivery_error(AgentNetworkError("x"))
    assert c.category == "transient"
    assert c.retryable is True


def test_server_is_retryable():
    c = classify_delivery_error(AgentServerError("x"))
    assert c.category == "transient"
    assert c.retryable is True


def test_client_api_error_non_retryable():
    c = classify_delivery_error(AgentApiError("x"))
    assert c.category == "client"
    assert c.retryable is False


def test_unknown_non_retryable():
    c = classify_delivery_error(RuntimeError("x"))
    assert c.category == "unknown"
    assert c.retryable is False
