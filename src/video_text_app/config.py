"""Configuration loading, environment overrides and user settings persistence."""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from video_text_app.paths import RuntimePaths, build_paths, default_config_dir
from video_text_app.security.secrets import ApiKeyStore, SecretStoreError
from video_text_app.utils import atomic_write_json, parse_bool

THEME_CHOICES = ("light", "dark", "system")


class LlmProfile(BaseModel):
    """One saved cloud-model configuration. Secrets live in the key store."""

    model_config = ConfigDict(extra="ignore")

    profile_id: str = Field(min_length=1, max_length=48)
    label: str = Field(default="", max_length=80)
    provider: str = "deepseek"
    base_url: str = ""
    model: str = ""
    timeout_seconds: int = Field(default=90, ge=10, le=600)
    temperature: float = Field(default=0.2, ge=0.0, le=1.5)


@dataclass(frozen=True)
class LLMRuntime:
    profile_id: str
    label: str
    provider: str
    base_url: str
    model: str
    timeout_seconds: int
    temperature: float


class AppSettings(BaseModel):
    """Non-secret, user-editable application settings.

    Secrets (cloud API keys, cookies, tokens) are deliberately absent. Only the
    environment can supply credentials, and they are never persisted here.
    """

    model_config = ConfigDict(extra="ignore")

    data_root: str | None = None
    engine: Literal["faster-whisper"] = "faster-whisper"
    whisper_model: str = "small"
    whisper_device: Literal["auto", "cpu", "cuda"] = "auto"
    whisper_compute_type: str = "int8"
    language_default: str = "auto"
    # Content analysis: deterministic local rules, or an OpenAI-compatible model.
    analysis_engine: Literal["local", "llm"] = "local"
    llm_provider: str = "deepseek"
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    llm_timeout_seconds: int = Field(default=90, ge=10, le=600)
    llm_temperature: float = Field(default=0.2, ge=0.0, le=1.5)
    llm_max_input_chars: int = Field(default=24_000, ge=2_000, le=200_000)
    # Saved configurations; exactly one is active at a time.
    llm_profiles: list[LlmProfile] = Field(default_factory=list)
    llm_active_profile: str = ""
    theme: Literal["light", "dark", "system"] = "system"
    max_concurrent_tasks: int = Field(default=2, ge=1, le=4)
    max_videos_per_task: int = Field(default=10, ge=1, le=50)
    max_video_duration_seconds: int = Field(default=7200, ge=30, le=86_400)
    max_video_bytes: int = Field(default=4 * 1024**3, ge=1)
    max_attachment_bytes: int = Field(default=50 * 1024**2, ge=1)
    max_attachment_chars: int = Field(default=1_000_000, ge=1000)
    attachment_chunk_chars: int = Field(default=1800, ge=300, le=20_000)
    attachment_chunk_overlap: int = Field(default=180, ge=0, le=5000)
    audio_chunk_seconds: int = Field(default=1800, ge=60, le=7200)
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    retention_days: int = Field(default=7, ge=1, le=365)
    cleanup_on_start: bool = True
    network_timeout_seconds: int = Field(default=30, ge=5, le=300)
    download_timeout_seconds: int = Field(default=3600, ge=60, le=86_400)
    ytdlp_socket_timeout: int = Field(default=30, ge=5, le=300)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    analysis_max_findings: int = Field(default=12, ge=1, le=50)
    retention_delete_media: bool = True
    compliance_acknowledged: bool = False

    @property
    def ffmpeg(self) -> str:
        if self.ffmpeg_path:
            return self.ffmpeg_path
        return self._find_tool("ffmpeg")

    @property
    def ffprobe(self) -> str:
        if self.ffprobe_path:
            return self.ffprobe_path
        return self._find_tool("ffprobe")

    @staticmethod
    def _find_tool(name: str) -> str:
        executable = f"{name}.exe" if os.name == "nt" else name
        candidates = [
            Path(sys.executable).resolve().parent / "vendor" / "ffmpeg" / "bin" / executable,
            Path(sys.executable).resolve().parent / "vendor" / "ffmpeg" / executable,
            Path(__file__).resolve().parents[2] / "vendor" / "ffmpeg" / "bin" / executable,
            Path(__file__).resolve().parents[2] / "vendor" / "ffmpeg" / executable,
        ]
        bundle_dir = getattr(sys, "_MEIPASS", None)
        if bundle_dir:
            candidates.insert(0, Path(bundle_dir) / "vendor" / "ffmpeg" / "bin" / executable)
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
        return shutil.which(name) or name

    @property
    def ffmpeg_available(self) -> bool:
        candidate = self.ffmpeg
        if Path(candidate).is_file():
            return True
        return shutil.which(candidate) is not None

    @property
    def ffprobe_available(self) -> bool:
        candidate = self.ffprobe
        if Path(candidate).is_file():
            return True
        return shutil.which(candidate) is not None

    def redacted_environment_status(self) -> dict[str, bool]:
        return {
            "openai_api_key": bool(os.getenv("OPENAI_API_KEY")),
            "video_text_cloud_key": bool(os.getenv("VIDEO_TEXT_CLOUD_API_KEY")),
            "llm_api_key": bool(os.getenv("VIDEO_TEXT_LLM_API_KEY") or os.getenv("OPENAI_API_KEY")),
        }


_ENV_MAP: dict[str, tuple[str, type]] = {
    "VIDEO_TEXT_DATA_DIR": ("data_root", str),
    "VIDEO_TEXT_ENGINE": ("engine", str),
    "VIDEO_TEXT_WHISPER_MODEL": ("whisper_model", str),
    "VIDEO_TEXT_WHISPER_DEVICE": ("whisper_device", str),
    "VIDEO_TEXT_WHISPER_COMPUTE": ("whisper_compute_type", str),
    "VIDEO_TEXT_ANALYSIS_ENGINE": ("analysis_engine", str),
    "VIDEO_TEXT_LLM_PROVIDER": ("llm_provider", str),
    "VIDEO_TEXT_LLM_BASE_URL": ("llm_base_url", str),
    "VIDEO_TEXT_LLM_MODEL": ("llm_model", str),
    "VIDEO_TEXT_LLM_TIMEOUT": ("llm_timeout_seconds", int),
    "VIDEO_TEXT_LLM_TEMPERATURE": ("llm_temperature", float),
    "VIDEO_TEXT_LLM_MAX_INPUT_CHARS": ("llm_max_input_chars", int),
    "VIDEO_TEXT_THEME": ("theme", str),
    "VIDEO_TEXT_MAX_CONCURRENT_TASKS": ("max_concurrent_tasks", int),
    "VIDEO_TEXT_MAX_VIDEOS": ("max_videos_per_task", int),
    "VIDEO_TEXT_MAX_DURATION": ("max_video_duration_seconds", int),
    "VIDEO_TEXT_MAX_VIDEO_BYTES": ("max_video_bytes", int),
    "VIDEO_TEXT_MAX_ATTACHMENT_BYTES": ("max_attachment_bytes", int),
    "VIDEO_TEXT_MAX_ATTACHMENT_CHARS": ("max_attachment_chars", int),
    "VIDEO_TEXT_ATTACHMENT_CHUNK_CHARS": ("attachment_chunk_chars", int),
    "VIDEO_TEXT_ATTACHMENT_CHUNK_OVERLAP": ("attachment_chunk_overlap", int),
    "VIDEO_TEXT_AUDIO_CHUNK_SECONDS": ("audio_chunk_seconds", int),
    "VIDEO_TEXT_FFMPEG": ("ffmpeg_path", str),
    "VIDEO_TEXT_FFPROBE": ("ffprobe_path", str),
    "VIDEO_TEXT_RETENTION_DAYS": ("retention_days", int),
    "VIDEO_TEXT_CLEANUP_ON_START": ("cleanup_on_start", bool),
    "VIDEO_TEXT_NETWORK_TIMEOUT": ("network_timeout_seconds", int),
    "VIDEO_TEXT_DOWNLOAD_TIMEOUT": ("download_timeout_seconds", int),
    "VIDEO_TEXT_YTDLP_SOCKET_TIMEOUT": ("ytdlp_socket_timeout", int),
    "VIDEO_TEXT_LOG_LEVEL": ("log_level", str),
    "VIDEO_TEXT_ANALYSIS_MAX_FINDINGS": ("analysis_max_findings", int),
    "VIDEO_TEXT_RETENTION_DELETE_MEDIA": ("retention_delete_media", bool),
}


def read_dotenv(path: Path) -> dict[str, str]:
    """Parse a small, dependency-free subset of dotenv syntax."""

    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def apply_environment(settings: AppSettings, env: dict[str, str] | None = None) -> AppSettings:
    source = dict(os.environ if env is None else env)
    updates: dict[str, object] = {}
    for env_key, (field, caster) in _ENV_MAP.items():
        raw = source.get(env_key)
        if raw is None or raw == "":
            continue
        try:
            updates[field] = parse_bool(raw) if caster is bool else caster(raw)
        except (TypeError, ValueError):
            continue
    if not updates:
        return settings
    original = settings.model_dump()
    merged = dict(original)
    merged.update(updates)
    # A malformed override must not make the whole settings object unusable:
    # drop only the fields the validator rejected, keeping prior values.
    for _ in range(4):
        try:
            return AppSettings.model_validate(merged)
        except ValidationError as exc:
            rejected = {str(error["loc"][0]) for error in exc.errors() if error.get("loc")}
            if not rejected:
                break
            for name in rejected:
                merged[name] = original.get(name)
    return settings


class SettingsStore:
    def __init__(self, config_dir: Path | None = None) -> None:
        self.config_dir = (config_dir or default_config_dir()).resolve()
        self.path = self.config_dir / "config.json"
        self._lock = threading.RLock()

    def load(self) -> AppSettings:
        with self._lock:
            settings = AppSettings()
            if self.path.is_file():
                try:
                    payload = json.loads(self.path.read_text(encoding="utf-8"))
                    settings = AppSettings.model_validate(payload)
                except (OSError, ValueError, ValidationError):
                    try:
                        backup = self.path.with_suffix(".broken.json")
                        shutil.copy2(self.path, backup)
                    except OSError:
                        pass
            dotenv = read_dotenv(self.config_dir / ".env")
            env = {**dotenv, **os.environ}
            return apply_environment(settings, env)

    def save(self, settings: AppSettings) -> None:
        with self._lock:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            payload = settings.model_dump(mode="json")
            atomic_write_json(self.path, payload)
            try:
                self.path.chmod(0o600)
            except OSError:
                pass

    def reset(self) -> AppSettings:
        settings = AppSettings()
        self.save(settings)
        return settings


def build_runtime(settings: AppSettings, config_dir: Path | None = None) -> RuntimePaths:
    root = settings.data_root or os.getenv("VIDEO_TEXT_DATA_DIR")
    return build_paths(root, config_dir=config_dir)


LLM_KEY_FILENAME = "llm_api_key.bin"


def llm_key_store(config_dir: Path) -> ApiKeyStore:
    """Return the encrypted key store for one config directory."""

    return ApiKeyStore(Path(config_dir) / LLM_KEY_FILENAME)


def resolve_llm_api_key(
    config_dir: Path | None = None,
    env: dict[str, str] | None = None,
    profile_id: str | None = None,
) -> str | None:
    """Environment variables win over the encrypted local file.

    A legacy single-key file is used as a fallback so upgrading keeps working.
    """

    source = os.environ if env is None else env
    for name in ("VIDEO_TEXT_LLM_API_KEY", "OPENAI_API_KEY"):
        value = (source.get(name) or "").strip()
        if value:
            return value
    try:
        keys = llm_key_store(config_dir or default_config_dir()).load_all()
    except SecretStoreError:
        return None
    if profile_id and keys.get(profile_id):
        return keys[profile_id]
    if keys.get(""):
        return keys[""]
    values = list(dict.fromkeys(keys.values()))
    return values[0] if len(values) == 1 else None


def active_llm_profile(settings: AppSettings) -> LlmProfile | None:
    if not settings.llm_profiles:
        return None
    for profile in settings.llm_profiles:
        if profile.profile_id == settings.llm_active_profile:
            return profile
    return settings.llm_profiles[0]


def llm_runtime(settings: AppSettings, env: dict[str, str] | None = None) -> LLMRuntime:
    """Resolve the active profile, falling back to pre-profile settings.

    Environment overrides for endpoint/model win over saved profiles, matching
    the documented precedence used for the API key.
    """

    source = os.environ if env is None else env
    env_base = (source.get("VIDEO_TEXT_LLM_BASE_URL") or "").strip()
    env_model = (source.get("VIDEO_TEXT_LLM_MODEL") or "").strip()
    if env_base or env_model:
        return LLMRuntime(
            profile_id="",
            label=env_model or settings.llm_model,
            provider=settings.llm_provider,
            base_url=env_base or settings.llm_base_url,
            model=env_model or settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            temperature=settings.llm_temperature,
        )
    profile = active_llm_profile(settings)
    if profile is None:
        return LLMRuntime(
            profile_id="",
            label=settings.llm_model,
            provider=settings.llm_provider,
            base_url=settings.llm_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            temperature=settings.llm_temperature,
        )
    return LLMRuntime(
        profile_id=profile.profile_id,
        label=profile.label or profile.model,
        provider=profile.provider,
        base_url=profile.base_url,
        model=profile.model,
        timeout_seconds=profile.timeout_seconds,
        temperature=profile.temperature,
    )


def load_settings_and_paths(
    config_dir: Path | None = None,
) -> tuple[AppSettings, RuntimePaths, SettingsStore]:
    store = SettingsStore(config_dir)
    settings = store.load()
    paths = build_runtime(settings, store.config_dir)
    return settings, paths, store
