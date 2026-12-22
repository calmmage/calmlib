"""Environment key lookup helpers.

Keychain lookup attempts append value-free diagnostics to
`~/Library/Logs/calmmage/env-discovery.log` by default. Override the path with
`CALMMAGE_ENV_DISCOVERY_DIAG_LOG`, or set it to `off`/`0`/`false` to disable.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import os
import stat
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values, load_dotenv
from loguru import logger

ENV_DISCOVERY_DIAG_LOG_ENV = "CALMMAGE_ENV_DISCOVERY_DIAG_LOG"
DEFAULT_ENV_DISCOVERY_DIAG_LOG = Path.home() / "Library" / "Logs" / "calmmage" / "env-discovery.log"
_DISABLE_DIAG_LOG_VALUES = {"0", "false", "no", "off", "none"}
_SENSITIVE_ARG_MARKERS = ("api-key", "apikey", "authorization", "bearer", "key", "password", "passwd", "secret", "token")
_diag_notice_emitted = False

_KEYCHAIN_SERVICE = "calmmage"
_KEYCHAIN_MASTER_ACCOUNT = "calmmage"
_KEYCHAIN_LEGACY_MASTER_ACCOUNT = "CALMMAGE_ENV_PASSWORD"
_RENAMES_TOML = Path.home() / "calm/framework/tools/vault/keys/renames.toml"

_derived_keys: dict[bytes, bytes] = {}
_store_cache: dict[Path, tuple[tuple[int, int], dict[str, str]]] = {}


def _keychain_get_master() -> str | None:
    import keyring

    return keyring.get_password(_KEYCHAIN_SERVICE, _KEYCHAIN_MASTER_ACCOUNT) or keyring.get_password(
        _KEYCHAIN_SERVICE, _KEYCHAIN_LEGACY_MASTER_ACCOUNT
    )


def _keychain_get(key: str) -> str | None:
    if key in (_KEYCHAIN_LEGACY_MASTER_ACCOUNT, _KEYCHAIN_MASTER_ACCOUNT):
        return _keychain_get_master()
    import keyring

    return keyring.get_password(_KEYCHAIN_SERVICE, key)


def _env_discovery_diag_log_path() -> Path | None:
    configured = os.getenv(ENV_DISCOVERY_DIAG_LOG_ENV)
    if configured is None:
        return DEFAULT_ENV_DISCOVERY_DIAG_LOG
    configured = configured.strip()
    if configured.lower() in _DISABLE_DIAG_LOG_VALUES:
        return None
    return Path(configured).expanduser() if configured else DEFAULT_ENV_DISCOVERY_DIAG_LOG


def _redacted_argv() -> list[str]:
    redacted: list[str] = []
    redact_next = False
    for arg in sys.argv:
        if redact_next:
            redacted.append("[REDACTED]")
            redact_next = False
            continue
        lower = arg.lower()
        marker_hit = any(marker in lower for marker in _SENSITIVE_ARG_MARKERS)
        if marker_hit and "=" in arg:
            name, _value = arg.split("=", 1)
            redacted.append(f"{name}=[REDACTED]")
        elif marker_hit and lower.startswith("-"):
            redacted.append(arg)
            redact_next = True
        else:
            redacted.append(arg)
    return redacted


def _emit_env_discovery_diag_notice_once(log_path: Path) -> None:
    global _diag_notice_emitted
    if _diag_notice_emitted:
        return
    _diag_notice_emitted = True
    try:
        sys.stderr.write(f"calmlib env_discovery: keychain access breadcrumbs are logged at {log_path}. Set {ENV_DISCOVERY_DIAG_LOG_ENV}=off to disable.\n")
        sys.stderr.flush()
    except Exception:
        return


def _write_env_discovery_diag(event: str, key: str, **extra: object) -> None:
    log_path = _env_discovery_diag_log_path()
    if log_path is None:
        return
    try:
        _emit_env_discovery_diag_notice_once(log_path)
        entry = {
            "ts": datetime.now(UTC).isoformat(), "event": event, "service": _KEYCHAIN_SERVICE,
            "key": key, "pid": os.getpid(), "ppid": os.getppid(), "cwd": os.getcwd(),
            "argv": _redacted_argv(), **extra,
        }
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except Exception:
        return


def _bootstrap_path() -> Path:
    return Path.home() / ".config/calm/keys/bootstrap.json"


def _calm_store_path() -> Path:
    return Path.home() / "calm/private/keys/secrets/.env.enc"


def _owned_mode(path: Path, mode: int, *, directory: bool = False) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    kind = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    return kind and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == mode


def _read_bootstrap_password() -> str | None:
    """Read owner-only ~/.config/calm/keys/bootstrap.json without touching Keychain."""
    path = _bootstrap_path()
    if (not path.exists() and not path.is_symlink()) or path.is_symlink():
        return None
    if any(parent.is_symlink() for parent in path.parents):
        return None
    if not _owned_mode(path.parent, 0o700, directory=True) or not _owned_mode(path, 0o600):
        return None
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if info.st_size > 16384 or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
                return None
            data = json.load(stream)
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("version") != 1:
        return None
    password = data.get("store_password")
    return password if isinstance(password, str) and password else None


def _encrypted_store_paths() -> list[Path]:
    seen: dict[Path, None] = {}
    for candidate in (_calm_store_path(), Path.home() / ".env.enc"):
        if candidate.exists():
            seen[candidate.resolve()] = None
    return list(seen)


def _keychain_enabled() -> bool:
    """Skip macOS Keychain when Calm's local encrypted store is active unless opted in."""
    if os.getenv("CALM_KEYS_NO_KEYCHAIN_ITEMS") or os.getenv("CALM_KEYS_INJECTED") == "1":
        return False
    if os.getenv("CALM_KEYS_USE_KEYCHAIN_ITEMS") == "1":
        return True
    return _read_bootstrap_password() is None and not _calm_store_path().exists()


def _generate_key_from_password(password: str) -> bytes | None:
    """Derive a Fernet key from password using PBKDF2, memoized per process."""
    digest = hashlib.sha256(password.encode()).digest()
    if digest in _derived_keys:
        return _derived_keys[digest]
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    except ImportError:
        return None
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b"calmmage_salt_123456", iterations=100_000)
    key = base64.urlsafe_b64encode(kdf.derive(password.encode()))
    _derived_keys[digest] = key
    return key


def _keychain_lookup(key: str, reason: str, getter) -> str | None:
    try:
        _write_env_discovery_diag("keychain_lookup_start", key, reason=reason)
        value = getter()
        _write_env_discovery_diag(
            "keychain_lookup_result", key, reason=reason, result="found" if value is not None else "missing"
        )
        return value
    except Exception as exc:
        _write_env_discovery_diag("keychain_lookup_error", key, reason=reason, error_type=type(exc).__name__)
        return None


def _resolve_master_password() -> str | None:
    password = os.getenv("CALMMAGE_ENV_PASSWORD") or _read_bootstrap_password()
    if password or not _keychain_enabled():
        return password
    return _keychain_lookup("CALMMAGE_ENV_PASSWORD", "encrypted_file_master_password", _keychain_get_master)


def _read_encrypted_store(path: Path, master_password: str) -> dict[str, str] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    stamp = (info.st_mtime_ns, info.st_size)
    cached = _store_cache.get(path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        from cryptography.fernet import Fernet

        encryption_key = _generate_key_from_password(master_password)
        if not encryption_key:
            return None
        decrypted = Fernet(encryption_key).decrypt(path.read_bytes())
        secrets = json.loads(decrypted.decode())
        if not isinstance(secrets, dict):
            return None
    except Exception:
        logger.debug(f"Failed to decrypt {path.name}")
        traceback.print_exc()
        return None
    _store_cache[path] = (stamp, secrets)
    return secrets


def _load_from_encrypted_file(key: str) -> str | None:
    """Load a key from the Calm or home encrypted store using local bootstrap or env."""
    stores = _encrypted_store_paths()
    if not stores:
        return None
    master_password = _resolve_master_password()
    if not master_password:
        return None
    for store_path in stores:
        secrets = _read_encrypted_store(store_path, master_password)
        if secrets is not None and key in secrets:
            return secrets[key]
    return None


@functools.lru_cache(maxsize=1)
def _renames() -> tuple[tuple[str, str], ...]:
    """(old, new) pairs for keys in the live store; names only."""
    try:
        import tomllib

        data = tomllib.loads(_RENAMES_TOML.read_text(encoding="utf-8"))
    except Exception:
        return ()
    return tuple(
        (old, new)
        for section in ("renames", "retired")
        for old, new in (data.get(section) or {}).items()
        if isinstance(new, str) and "::" not in new
    )


def _renamed_partners(key: str) -> list[str]:
    """Other names of `key` while a rename is in progress, moved before retired."""
    pairs = _renames()
    return [new for old, new in pairs if old == key] + [old for old, new in pairs if new == key]


def find_env_key(key: str, default: str | None = None) -> str | None:
    """Find an environment variable key, with fallback to encrypted store and .env files."""
    result = _find_env_key_exact(key, None)
    if result is None and not key.startswith("CALMMAGE_"):
        result = _find_env_key_exact(f"CALMMAGE_{key}", None)
    for other in [] if result is not None else _renamed_partners(key):
        result = _find_env_key_exact(other, None)
        if result is not None:
            break
    return default if result is None else result


def _find_env_key_exact(key: str, default: str | None = None) -> str | None:
    """Order: env -> encrypted store -> ./.env -> ~/.env -> Keychain (standalone only)."""
    value = os.getenv(key)
    if value is not None:
        return value

    encrypted_value = _load_from_encrypted_file(key)
    if encrypted_value is not None:
        return encrypted_value

    for dotenv_path in (Path(".env"), Path.home() / ".env"):
        if dotenv_path.exists():
            env_values = dotenv_values(dotenv_path)
            if key in env_values:
                return env_values[key]

    if _keychain_enabled():
        keychain_value = _keychain_lookup(key, "direct_key_lookup", lambda: _keychain_get(key))
        if keychain_value is not None:
            return keychain_value
        logger.debug(f"Didn't find {key} in keychain")

    return default


def load_global_env() -> None:
    """Load environment variables from ~/.env."""
    load_dotenv(Path.home() / ".env")


def find_calmmage_env_key(key: str, default: str | None = None) -> str:
    """Find a calmmage-specific environment key with setup hint if missing."""
    value = find_env_key(key, default)
    if value is None:
        raise ValueError(
            f"Calmmage environment key '{key}' not found.\n"
            "Run: uv run typer tools/env_setup_script/cli.py run setup"
        )
    return value


def set_calmmage_env_key(key: str, value: str) -> bool:
    """Set a calmmage environment key using the configured storage mode."""
    try:
        from tools.automations.env_setup_script.core import EnvManager, SecretStorageMode

        return EnvManager(storage_mode=SecretStorageMode.ENCRYPTED_FILE).set_env_var(key, value)
    except Exception as exc:
        logger.error(f"Failed to set calmmage env key '{key}': {exc}")
        return False


def get_calmmage_venv_path() -> str | None:
    """Get the path to the calmmage venv."""
    if venv := os.getenv("CALMMAGE_VENV_PATH"):
        return venv
    dev_env_location = Path.home() / ".dev-env-location"
    if dev_env_location.exists():
        for line in dev_env_location.read_text().splitlines():
            if line.startswith("export CALMMAGE_VENV_PATH="):
                return line.split("=", 1)[1].strip()
    return None
