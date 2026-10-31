from __future__ import annotations

import json
import logging
from pathlib import Path

from video_text_app.config import AppSettings, SettingsStore, apply_environment
from video_text_app.logging_config import configure_logging, sanitize_text
from video_text_app.utils import format_clock, sanitize_filename, truncate


def test_settings_store_roundtrip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "config")
    settings = AppSettings(
        data_root=str(tmp_path / "data"),
        theme="dark",
        whisper_model="tiny",
        retention_days=14,
    )
    store.save(settings)
    loaded = store.load()
    assert loaded.theme == "dark"
    assert loaded.whisper_model == "tiny"
    assert loaded.retention_days == 14


def test_environment_overrides() -> None:
    settings = AppSettings()
    updated = apply_environment(
        settings,
        {
            "VIDEO_TEXT_THEME": "dark",
            "VIDEO_TEXT_WHISPER_MODEL": "base",
            "VIDEO_TEXT_MAX_CONCURRENT_TASKS": "4",
            "VIDEO_TEXT_RETENTION_DAYS": "30",
        },
    )
    assert updated.theme == "dark"
    assert updated.whisper_model == "base"
    assert updated.max_concurrent_tasks == 4
    assert updated.retention_days == 30


def test_sanitize_text_redacts_secrets() -> None:
    text = (
        "GET https://example.com/video?token=abc&x=1 "
        "Authorization: Bearer abc.def Cookie: session=secret "
        "api_key=sk-123"
    )
    sanitized = sanitize_text(text)
    assert "token=abc" not in sanitized
    assert "abc.def" not in sanitized
    assert "session=secret" not in sanitized
    assert "sk-123" not in sanitized
    assert "<redacted>" in sanitized


def test_logging_writes_redacted_json(tmp_path: Path) -> None:
    configure_logging(tmp_path, "INFO", console=False)
    logging.getLogger("test").warning(
        "download https://example.com/v?access_token=supersecret failed"
    )
    for handler in logging.getLogger().handlers:
        handler.flush()
    lines = (tmp_path / "app.log").read_text(encoding="utf-8").splitlines()
    assert lines
    payload = json.loads(lines[-1])
    assert "supersecret" not in payload["message"]
    assert payload["level"] == "WARNING"


def test_formatting_helpers() -> None:
    assert format_clock(65) == "00:01:05"
    assert format_clock(0, milliseconds=True) == "00:00:00.000"
    assert sanitize_filename('a<>:"|?*b') == "a_______b"
    assert truncate("abcdef", 5).endswith("…")
