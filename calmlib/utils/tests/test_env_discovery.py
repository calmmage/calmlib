"""Unit tests for Keychain-free Calm local store resolution in env_discovery."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

from cryptography.fernet import Fernet


def _load_env_discovery():
    path = Path(__file__).resolve().parents[1] / "env_discovery.py"
    spec = importlib.util.spec_from_file_location("calmlib_test_env_discovery", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_bootstrap(home: Path, password: str, *, mode: int = 0o600) -> Path:
    cfg_dir = home / ".config" / "calm" / "keys"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_dir.chmod(0o700)
    bundle = cfg_dir / "bootstrap.json"
    bundle.write_text(
        json.dumps({"version": 1, "node_id": "00000000-0000-4000-8000-000000000001", "store_password": password}),
        encoding="utf-8",
    )
    bundle.chmod(mode)
    return bundle


def _write_encrypted_store(env_mod, path: Path, password: str, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    key = env_mod._generate_key_from_password(password)
    assert key is not None
    path.write_bytes(Fernet(key).encrypt(json.dumps(data).encode()))


def _install_fake_keyring(monkeypatch, fn):
    fake = types.ModuleType("keyring")
    fake.get_password = fn
    monkeypatch.setitem(sys.modules, "keyring", fake)


def test_bootstrap_and_calm_store_resolve_without_keychain(monkeypatch, tmp_path):
    env_mod = _load_env_discovery()
    home = tmp_path.resolve()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CALMMAGE_ENV_PASSWORD", raising=False)
    monkeypatch.delenv("CALM_KEYS_NO_KEYCHAIN_ITEMS", raising=False)
    monkeypatch.delenv("CALM_KEYS_USE_KEYCHAIN_ITEMS", raising=False)
    monkeypatch.delenv("CALM_KEYS_INJECTED", raising=False)
    monkeypatch.delenv("CALMMAGE_VERBOSE", raising=False)
    monkeypatch.delenv("CALMMAGE_DEMO_TOKEN", raising=False)
    monkeypatch.delenv("DEMO_TOKEN", raising=False)
    monkeypatch.chdir(home)

    password = "fixture-master-password"
    _write_bootstrap(home, password)
    _write_encrypted_store(
        env_mod,
        home / "calm/private/keys/secrets/.env.enc",
        password,
        {"CALMMAGE_DEMO_TOKEN": "fixture-secret-value"},
    )

    def forbid_keychain(service, account):
        raise AssertionError(f"Keychain must not be touched: {service}/{account}")

    _install_fake_keyring(monkeypatch, forbid_keychain)

    assert env_mod.find_env_key("CALMMAGE_DEMO_TOKEN") == "fixture-secret-value"
    assert env_mod.find_env_key("DEMO_TOKEN") == "fixture-secret-value"
    assert env_mod.find_env_key("CALMMAGE_VERBOSE") is None
    assert len(env_mod._store_cache) == 1


def test_insecure_bootstrap_permissions_are_refused(monkeypatch, tmp_path):
    env_mod = _load_env_discovery()
    home = tmp_path.resolve()
    monkeypatch.setenv("HOME", str(home))
    _write_bootstrap(home, "fixture-master-password", mode=0o644)
    assert env_mod._read_bootstrap_password() is None


def test_standalone_machine_without_calm_store_can_use_keychain(monkeypatch, tmp_path):
    env_mod = _load_env_discovery()
    home = tmp_path.resolve()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("CALMMAGE_ENV_DISCOVERY_DIAG_LOG", "off")
    monkeypatch.delenv("CALM_KEYS_NO_KEYCHAIN_ITEMS", raising=False)
    monkeypatch.delenv("CALM_KEYS_USE_KEYCHAIN_ITEMS", raising=False)
    monkeypatch.delenv("CALM_KEYS_INJECTED", raising=False)
    monkeypatch.delenv("EXTERNAL_ONLY_KEY", raising=False)
    monkeypatch.chdir(home)

    seen: list[tuple[str, str]] = []

    def fake_get(service, account):
        seen.append((service, account))
        return "from-keychain" if account == "EXTERNAL_ONLY_KEY" else None

    _install_fake_keyring(monkeypatch, fake_get)

    assert env_mod.find_env_key("EXTERNAL_ONLY_KEY") == "from-keychain"
    assert seen == [("calmmage", "EXTERNAL_ONLY_KEY")]
