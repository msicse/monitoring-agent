"""
agent/config.py

Config loader with layered precedence:
  1. config/agent.yaml  (defaults)
  2. .env file          (local overrides, not committed)
  3. Environment vars   (highest priority — for Docker/systemd injection)

ENV variable naming convention:
  AGENT_<SECTION>_<KEY>  →  config[section][key]
  AGENT_TOKEN            →  config[agent][token]   (special flat key)
  AGENT_SERVER_URL       →  config[server][url]
"""

import os
import socket
import yaml
from pathlib import Path
from dotenv import load_dotenv


# Project root is one level up from this file
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = PROJECT_ROOT / "config" / "agent.yaml"
ENV_FILE = PROJECT_ROOT / ".env"

# Flat ENV keys that map directly to nested config paths
_ENV_MAP = {
    "AGENT_TOKEN":          ("agent",  "token"),
    "AGENT_HOSTNAME":       ("agent",  "hostname"),
    "AGENT_SERVER_URL":     ("server", "url"),
    "AGENT_SERVER_API_PREFIX": ("server", "api_prefix"),
    "AGENT_LOGGING_LEVEL":  ("logging","level"),
    "AGENT_MYSQL_PASSWORD": ("mysql",  "password"),
    "AGENT_BACKUP_REPOSITORY": ("backup", "storage.repository"),
    "AGENT_BACKUP_PASSWORD":   ("backup", "storage.password"),
}


def _load_yaml(path: Path) -> dict:
    """Load YAML config file; raise clearly if missing or malformed."""
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    with path.open("r") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Config file is empty or not a valid YAML mapping: {path}")
    return data


def _apply_env_overrides(config: dict) -> dict:
    """Apply environment variable overrides to the config dict (in-place)."""
    for env_key, (section, key) in _ENV_MAP.items():
        value = os.environ.get(env_key)
        if value is not None:
            # Support nested dot paths like "storage.password"
            target = config.setdefault(section, {})
            if "." not in key:
                target[key] = value
                continue
            parts = key.split(".")
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = value
    return config


def _resolve_hostname(config: dict) -> dict:
    """Fill in system hostname if not explicitly set."""
    if not config.get("agent", {}).get("hostname"):
        config.setdefault("agent", {})["hostname"] = socket.gethostname()
    return config


def load_config() -> dict:
    """
    Load and return the merged agent configuration.

    Returns a plain dict; downstream code should access values directly,
    e.g.  config["server"]["url"]
    """
    # Load .env file into environment (does not overwrite existing env vars)
    load_dotenv(dotenv_path=ENV_FILE, override=False)

    config = _load_yaml(CONFIG_FILE)
    config = _apply_env_overrides(config)
    config = _resolve_hostname(config)

    return config
