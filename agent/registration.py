"""
agent/registration.py

Handles agent registration with the Laravel backend.

Flow:
  1. Check if a token already exists (state file or config ENV)
  2. If token found → skip registration, use existing token
  3. If no token → POST /agents/register → receive token + agent_id
  4. Persist token to state/token.txt (chmod 600 on Linux)
  5. Return the token to the caller

The state file survives agent restarts so we don't re-register on every boot.
On Linux, the file is created with mode 0600 (owner read/write only).
"""

import base64
import ctypes
import ctypes.wintypes
import json
import os
import platform
import stat
from pathlib import Path

from agent.api_client import AgentApiClient, AGENT_VERSION
from agent.logger import get_logger

log = get_logger(__name__)

# Where to persist the token between restarts
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATE_DIR  = _PROJECT_ROOT / "state"
TOKEN_FILE = STATE_DIR / "token.txt"


# ---------------------------------------------------------------------------
# Token persistence
# ---------------------------------------------------------------------------

def _load_token_from_file() -> str:
    """Read token from state file. Returns empty string if not found."""
    if TOKEN_FILE.exists():
        raw = TOKEN_FILE.read_text(encoding="utf-8").strip()
        token = _decode_token(raw)
        if token:
            log.debug("Loaded existing token from state file")
            return token
    return ""


def _save_token(token: str) -> None:
    """
    Persist token to state/token.txt with restrictive permissions.
    On Linux/macOS: chmod 600 (owner-only read/write).
    On Windows: token is DPAPI-encrypted for the current user.
    """
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    encoded = _encode_token(token)
    tmp_file = TOKEN_FILE.with_suffix(".tmp")
    tmp_file.write_text(encoded, encoding="utf-8")
    os.replace(tmp_file, TOKEN_FILE)

    if platform.system() != "Windows":
        # Remove group/world read permissions
        TOKEN_FILE.chmod(stat.S_IRUSR | stat.S_IWUSR)

    log.debug("Token saved to state file", extra={"path": str(TOKEN_FILE)})


def _encode_token(token: str) -> str:
    if platform.system() != "Windows":
        return token

    encrypted = _dpapi_encrypt(token)
    if not encrypted:
        return token

    payload = {"v": 1, "encoding": "dpapi", "token": encrypted}
    return json.dumps(payload, ensure_ascii=True)


def _decode_token(raw: str) -> str:
    """Decode token from legacy/plain or structured encoded value."""
    if not raw:
        return ""

    # Legacy plaintext token support
    if not raw.startswith("{"):
        return raw

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw

    if payload.get("encoding") != "dpapi":
        return str(payload.get("token", ""))

    cipher = str(payload.get("token", ""))
    decrypted = _dpapi_decrypt(cipher)
    return decrypted or ""


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _blob_from_bytes(data: bytes) -> _DATA_BLOB:
    arr = (ctypes.c_byte * len(data)).from_buffer_copy(data)
    return _DATA_BLOB(len(data), ctypes.cast(arr, ctypes.POINTER(ctypes.c_byte)))


def _dpapi_encrypt(value: str) -> str:
    if platform.system() != "Windows":
        return ""

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_bytes = value.encode("utf-8")
    in_blob = _blob_from_bytes(in_bytes)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        return ""

    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return base64.b64encode(encrypted).decode("ascii")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_decrypt(value_b64: str) -> str:
    if platform.system() != "Windows":
        return ""

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    try:
        encrypted = base64.b64decode(value_b64.encode("ascii"))
    except Exception:
        return ""

    in_blob = _blob_from_bytes(encrypted)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        return ""

    try:
        decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return decrypted.decode("utf-8")
    except Exception:
        return ""
    finally:
        kernel32.LocalFree(out_blob.pbData)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

def _build_registration_payload(config: dict) -> dict:
    """Build the JSON body for POST /agents/register."""
    import socket
    hostname = config.get("agent", {}).get("hostname") or socket.gethostname()

    # Collect the primary IP address (non-loopback best-effort)
    try:
        ip_address = socket.gethostbyname(hostname)
    except OSError:
        ip_address = "127.0.0.1"

    return {
        "hostname":      hostname,
        "ip_address":    ip_address,
        "os":            f"{platform.system()} {platform.release()}",
        "agent_version": AGENT_VERSION,
    }


def ensure_registered(client: AgentApiClient, config: dict) -> str:
    """
    Ensure the agent is registered and has a valid token.

    Returns the bearer token string.
    Raises AgentApiError / AgentNetworkError on failure.
    """
    # Priority 1: token already in config (injected via ENV on this run)
    existing = config.get("agent", {}).get("token", "").strip()
    if existing:
        log.info("Using token from environment/config")
        client.set_token(existing)
        return existing

    # Priority 2: token persisted from a previous run
    existing = _load_token_from_file()
    if existing:
        log.info("Using persisted token from state file")
        client.set_token(existing)
        return existing

    # Priority 3: register with the backend
    log.info("No existing token found — registering with backend")
    payload = _build_registration_payload(config)
    log.debug("Sending registration payload", extra={"payload": payload})

    response = client.register(payload)

    token = response.get("token", "").strip()
    if not token:
        raise ValueError(
            f"Backend returned a registration response with no token: {response}"
        )

    agent_id = response.get("agent_id", "unknown")
    log.info(
        "Registration successful",
        extra={"agent_id": agent_id},
    )

    _save_token(token)
    client.set_token(token)
    return token
