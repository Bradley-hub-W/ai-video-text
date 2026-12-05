from __future__ import annotations

import os

import pytest

from video_text_app.config import llm_key_store, resolve_llm_api_key
from video_text_app.security.secrets import ApiKeyStore, SecretStoreError


def test_key_roundtrip_and_encryption(tmp_path) -> None:
    store = ApiKeyStore(tmp_path / "key.bin")
    assert store.load() is None
    assert store.encryption == "none"

    store.save("sk-test-1234567890")

    assert store.load() == "sk-test-1234567890"
    assert store.exists
    assert store.encryption in {"dpapi", "file"}
    if os.name == "nt":
        assert store.encryption == "dpapi"
        assert b"sk-test-1234567890" not in (tmp_path / "key.bin").read_bytes()

    store.clear()
    assert store.load() is None
    assert not store.exists


def test_empty_key_clears_store(tmp_path) -> None:
    store = ApiKeyStore(tmp_path / "key.bin")
    store.save("sk-abc")
    store.save("   ")
    assert store.load() is None


def test_newline_key_rejected(tmp_path) -> None:
    store = ApiKeyStore(tmp_path / "key.bin")
    with pytest.raises(SecretStoreError):
        store.save("sk-abc\nsk-def")


def test_invalid_file_raises(tmp_path) -> None:
    path = tmp_path / "key.bin"
    path.write_bytes(b"not-a-key-file")
    with pytest.raises(SecretStoreError):
        ApiKeyStore(path).load()


def test_environment_wins_over_file(tmp_path) -> None:
    llm_key_store(tmp_path).save("from-file")
    assert resolve_llm_api_key(tmp_path, env={}) == "from-file"
    assert resolve_llm_api_key(tmp_path, env={"VIDEO_TEXT_LLM_API_KEY": "from-env"}) == "from-env"
    assert resolve_llm_api_key(tmp_path, env={"OPENAI_API_KEY": "from-openai"}) == "from-openai"
    assert resolve_llm_api_key(tmp_path, env={"VIDEO_TEXT_LLM_API_KEY": "  "}) == "from-file"


def test_multiple_profile_keys(tmp_path) -> None:
    store = ApiKeyStore(tmp_path / "key.bin")
    store.save("sk-one", "profile-a")
    store.save("sk-two", "profile-b")

    assert store.get("profile-a") == "sk-one"
    assert store.get("profile-b") == "sk-two"
    assert store.load() is None  # two keys and no legacy entry: ambiguous on purpose

    store.clear("profile-a")
    assert store.get("profile-a") is None
    assert store.load() == "sk-two"  # a single remaining key is unambiguous

    store.clear()
    assert store.load_all() == {}


def test_profile_key_resolution(tmp_path) -> None:
    store = llm_key_store(tmp_path)
    store.save("sk-a", "profile-a")

    assert resolve_llm_api_key(tmp_path, env={}, profile_id="profile-a") == "sk-a"
    # An unknown profile can still use a legacy single key.
    store.save("sk-legacy")
    assert resolve_llm_api_key(tmp_path, env={}, profile_id="missing") == "sk-legacy"


@pytest.mark.skipif(os.name != "nt", reason="legacy file format is written with DPAPI")
def test_legacy_single_key_file_is_read(tmp_path) -> None:
    from video_text_app.security.secrets import _MODE_DPAPI, MAGIC, _dpapi

    path = tmp_path / "key.bin"
    path.write_bytes(MAGIC + _MODE_DPAPI + _dpapi(b"sk-legacy", protect=True))
    store = ApiKeyStore(path)
    assert store.load() == "sk-legacy"
    assert store.load_all() == {"": "sk-legacy"}
