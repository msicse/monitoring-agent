"""
tests/test_config.py

Unit tests for the config loader.
Run with:  pytest tests/
"""

import os
import pytest
from unittest.mock import patch
from agent.config import load_config, _apply_env_overrides, _resolve_hostname


class TestApplyEnvOverrides:
    def test_token_override(self):
        config = {"agent": {"token": ""}, "server": {}, "logging": {}}
        with patch.dict(os.environ, {"AGENT_TOKEN": "secret-123"}):
            result = _apply_env_overrides(config)
        assert result["agent"]["token"] == "secret-123"

    def test_server_url_override(self):
        config = {"agent": {}, "server": {"url": "http://localhost"}, "logging": {}}
        with patch.dict(os.environ, {"AGENT_SERVER_URL": "https://prod.example.com"}):
            result = _apply_env_overrides(config)
        assert result["server"]["url"] == "https://prod.example.com"

    def test_server_api_prefix_override(self):
        config = {"agent": {}, "server": {"api_prefix": "/api/v1"}, "logging": {}}
        with patch.dict(os.environ, {"AGENT_SERVER_API_PREFIX": "/api"}):
            result = _apply_env_overrides(config)
        assert result["server"]["api_prefix"] == "/api"

    def test_no_override_when_env_absent(self):
        config = {"agent": {"token": "original"}, "server": {}, "logging": {}}
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
        with patch.dict(os.environ, env, clear=True):
            result = _apply_env_overrides(config)
        assert result["agent"]["token"] == "original"

    def test_nested_backup_repository_override(self):
        config = {"backup": {"storage": {"repository": ""}}}
        with patch.dict(os.environ, {"AGENT_BACKUP_REPOSITORY": "s3:bucket/path"}):
            result = _apply_env_overrides(config)
        assert result["backup"]["storage"]["repository"] == "s3:bucket/path"

    def test_nested_backup_password_override(self):
        config = {"backup": {"storage": {"password": ""}}}
        with patch.dict(os.environ, {"AGENT_BACKUP_PASSWORD": "secret"}):
            result = _apply_env_overrides(config)
        assert result["backup"]["storage"]["password"] == "secret"


class TestResolveHostname:
    def test_uses_system_hostname_when_blank(self):
        config = {"agent": {"hostname": ""}}
        result = _resolve_hostname(config)
        assert result["agent"]["hostname"] != ""

    def test_preserves_explicit_hostname(self):
        config = {"agent": {"hostname": "my-vm-01"}}
        result = _resolve_hostname(config)
        assert result["agent"]["hostname"] == "my-vm-01"


class TestLoadConfig:
    def test_loads_without_error(self):
        config = load_config()
        assert "server" in config
        assert "agent" in config
        assert "logging" in config

    def test_hostname_is_populated(self):
        config = load_config()
        assert config["agent"]["hostname"] != ""

    def test_heartbeat_interval_is_int(self):
        config = load_config()
        assert isinstance(config["agent"]["heartbeat_interval"], int)
