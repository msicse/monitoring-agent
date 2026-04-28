from unittest.mock import patch

from agent import registration


def test_decode_plain_legacy_token():
    token = registration._decode_token("plain-token")
    assert token == "plain-token"


def test_decode_non_json_structured_fallback():
    token = registration._decode_token("{not-json")
    assert token == "{not-json"


def test_encode_non_windows_returns_plain():
    with patch("agent.registration.platform.system", return_value="Linux"):
        encoded = registration._encode_token("abc")
    assert encoded == "abc"
