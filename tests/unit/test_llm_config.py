from __future__ import annotations

import pytest
from pydantic import ValidationError

from video_text_app.config import (
    AppSettings,
    LlmProfile,
    apply_environment,
    llm_key_store,
    llm_runtime,
    resolve_llm_api_key,
)
from video_text_app.domain.models import ExtractionOptions
from video_text_app.infrastructure.llm.client import PROVIDERS, preset_for, redact_secrets


def test_llm_environment_overrides() -> None:
    settings = apply_environment(
        AppSettings(),
        {
            "VIDEO_TEXT_ANALYSIS_ENGINE": "llm",
            "VIDEO_TEXT_LLM_PROVIDER": "dashscope",
            "VIDEO_TEXT_LLM_BASE_URL": "https://example.test/v1",
            "VIDEO_TEXT_LLM_MODEL": "qwen-plus",
            "VIDEO_TEXT_LLM_TIMEOUT": "45",
            "VIDEO_TEXT_LLM_TEMPERATURE": "0.4",
            "VIDEO_TEXT_LLM_MAX_INPUT_CHARS": "12000",
        },
    )

    assert settings.analysis_engine == "llm"
    assert settings.llm_provider == "dashscope"
    assert settings.llm_base_url == "https://example.test/v1"
    assert settings.llm_model == "qwen-plus"
    assert settings.llm_timeout_seconds == 45
    assert settings.llm_temperature == 0.4
    assert settings.llm_max_input_chars == 12000


def test_invalid_engine_is_ignored() -> None:
    settings = apply_environment(AppSettings(), {"VIDEO_TEXT_ANALYSIS_ENGINE": "magic"})
    assert settings.analysis_engine == "local"


def test_defaults_are_local_and_offline() -> None:
    settings = AppSettings()
    assert settings.analysis_engine == "local"
    assert settings.llm_base_url.startswith("https://")


def test_analysis_engine_option() -> None:
    assert ExtractionOptions().analysis_engine == "auto"
    assert ExtractionOptions(analysis_engine="llm").analysis_engine == "llm"
    with pytest.raises(ValidationError):
        ExtractionOptions(analysis_engine="cloud")


def test_provider_presets_are_consistent() -> None:
    keys = {preset.key for preset in PROVIDERS}
    assert {"deepseek", "openai", "dashscope", "ollama", "custom"} <= keys
    assert preset_for("deepseek") is not None
    assert preset_for("missing") is None
    for preset in PROVIDERS:
        if preset.key != "custom":
            assert preset.base_url.startswith("http")
            assert preset.default_model


def test_secret_redaction() -> None:
    assert (
        redact_secrets("Incorrect API key provided: sk-abc123456789.")
        == "Incorrect API key provided: sk-***."
    )
    assert redact_secrets("plain message") == "plain message"


def _profile(profile_id: str, model: str) -> LlmProfile:
    return LlmProfile(
        profile_id=profile_id,
        label=profile_id.upper(),
        provider="openai",
        base_url="https://api.example.test/v1",
        model=model,
        timeout_seconds=45,
        temperature=0.5,
    )


def test_llm_runtime_uses_active_profile() -> None:
    settings = AppSettings(
        analysis_engine="llm",
        llm_profiles=[_profile("a", "model-a"), _profile("b", "model-b")],
        llm_active_profile="b",
    )
    runtime = llm_runtime(settings, env={})
    assert runtime.profile_id == "b"
    assert runtime.model == "model-b"
    assert runtime.timeout_seconds == 45
    assert runtime.temperature == 0.5


def test_llm_runtime_falls_back_to_legacy_fields() -> None:
    settings = AppSettings(llm_base_url="https://legacy.test/v1", llm_model="legacy-model")
    runtime = llm_runtime(settings, env={})
    assert runtime.profile_id == ""
    assert runtime.base_url == "https://legacy.test/v1"
    assert runtime.model == "legacy-model"


def test_environment_endpoint_overrides_profiles() -> None:
    settings = AppSettings(
        llm_profiles=[_profile("a", "model-a")],
        llm_active_profile="a",
    )
    runtime = llm_runtime(settings, env={"VIDEO_TEXT_LLM_MODEL": "env-model"})
    assert runtime.profile_id == ""
    assert runtime.model == "env-model"


def test_unknown_active_profile_falls_back_to_first() -> None:
    settings = AppSettings(
        llm_profiles=[_profile("a", "model-a")],
        llm_active_profile="missing",
    )
    assert llm_runtime(settings, env={}).profile_id == "a"


def test_profile_ids_are_required() -> None:
    with pytest.raises(ValidationError):
        LlmProfile(profile_id="", base_url="https://x/v1", model="m")


def test_profile_key_precedence(tmp_path) -> None:
    llm_key_store(tmp_path).save("sk-a", "a")
    llm_key_store(tmp_path).save("sk-b", "b")
    assert resolve_llm_api_key(tmp_path, env={}, profile_id="a") == "sk-a"
    assert resolve_llm_api_key(tmp_path, env={}, profile_id="b") == "sk-b"
