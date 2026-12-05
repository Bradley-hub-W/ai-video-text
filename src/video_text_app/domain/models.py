"""Pydantic domain models shared by the UI, CLI and automation interfaces."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from video_text_app.domain.constants import (
    MAX_ATTACHMENT_TEXT_CHARS,
    MAX_INSTRUCTION_CHARS,
    MAX_REQUEST_VIDEOS,
    SCHEMA_VERSION,
)
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.states import (
    OutputFormat,
    OutputMode,
    Platform,
    StageName,
    StageStatus,
    TaskStatus,
)
from video_text_app.domain.validators import (
    validate_attachment_extension,
    validate_http_url,
    validate_language_code,
    validate_video_extension,
)


def _now() -> datetime:
    return datetime.now(UTC)


class Schema(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class StrictRequestSchema(Schema):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ExtractionOptions(StrictRequestSchema):
    include_timestamps: bool = True
    speaker_diarization: bool = False
    translate_to: str | None = None
    summarize: bool = True
    remove_ads: bool = False
    max_duration_seconds: int = Field(default=7200, ge=30, le=86_400)
    output_mode: OutputMode | None = None
    # "auto" follows the app setting; "local" forces deterministic rules;
    # "llm" requests the configured OpenAI-compatible model (falls back locally).
    analysis_engine: Literal["auto", "local", "llm"] = "auto"

    @field_validator("translate_to")
    @classmethod
    def _check_translate(cls, value: str | None) -> str | None:
        if value:
            return validate_language_code(value)
        return None


class ExtractionRequest(StrictRequestSchema):
    request_id: str | None = Field(default=None, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    video_urls: list[str] = Field(default_factory=list, max_length=MAX_REQUEST_VIDEOS)
    local_video_paths: list[str] = Field(default_factory=list, max_length=MAX_REQUEST_VIDEOS)
    attachment_paths: list[str] = Field(default_factory=list, max_length=50)
    attachment_text: str = Field(default="", max_length=MAX_ATTACHMENT_TEXT_CHARS)
    task_instruction: str = Field(default="", max_length=MAX_INSTRUCTION_CHARS)
    language: str = "auto"
    output_formats: list[OutputFormat] = Field(
        default_factory=lambda: [OutputFormat.JSON, OutputFormat.MARKDOWN]
    )
    options: ExtractionOptions = Field(default_factory=ExtractionOptions)

    @field_validator("video_urls")
    @classmethod
    def _validate_urls(cls, values: list[str]) -> list[str]:
        cleaned = [validate_http_url(value) for value in values if str(value).strip()]
        if len(cleaned) > MAX_REQUEST_VIDEOS:
            raise ValueError("视频链接数量超过限制。")
        return cleaned

    @field_validator("local_video_paths")
    @classmethod
    def _validate_local_videos(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            text = str(value).strip()
            if not text:
                continue
            validate_video_extension(text)
            cleaned.append(str(Path(text).expanduser()))
        return cleaned

    @field_validator("attachment_paths")
    @classmethod
    def _validate_attachments(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            text = str(value).strip()
            if not text:
                continue
            validate_attachment_extension(text)
            cleaned.append(str(Path(text).expanduser()))
        return cleaned

    @field_validator("language")
    @classmethod
    def _validate_language(cls, value: str) -> str:
        return validate_language_code(value)

    @field_validator("output_formats")
    @classmethod
    def _dedupe_formats(cls, values: list[OutputFormat]) -> list[OutputFormat]:
        deduped = list(dict.fromkeys(values))
        if not deduped:
            raise ValueError("至少选择一种输出格式。")
        return deduped

    @model_validator(mode="after")
    def _validate_request(self) -> ExtractionRequest:
        self.video_urls = list(dict.fromkeys(self.video_urls))
        self.local_video_paths = list(dict.fromkeys(self.local_video_paths))
        self.attachment_paths = list(dict.fromkeys(self.attachment_paths))
        total = len(self.video_urls) + len(self.local_video_paths)
        if total == 0:
            raise ValueError("至少提供一个视频链接或一个本地视频。")
        if total > MAX_REQUEST_VIDEOS:
            raise ValueError(f"单个任务最多处理 {MAX_REQUEST_VIDEOS} 个视频。")
        if bool(self.options.translate_to) and bool(self.options.speaker_diarization):
            # Both can be requested; the runtime reports unsupported enrichments as
            # explicit warnings. Keeping the request accepted avoids silent drops.
            pass
        return self

    @property
    def total_sources(self) -> int:
        return len(self.video_urls) + len(self.local_video_paths)

    @property
    def effective_output_mode(self) -> OutputMode:
        if self.options.output_mode is not None:
            if self.options.output_mode is OutputMode.SUMMARY and not self.options.summarize:
                return OutputMode.TRANSCRIPT
            return self.options.output_mode
        if self.task_instruction.strip():
            return OutputMode.CUSTOM
        return OutputMode.SUMMARY if self.options.summarize else OutputMode.TRANSCRIPT


class TaskError(Schema):
    code: ErrorCode
    message: str
    retryable: bool = True
    next_action: str = ""
    stage: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_app_error(cls, error: AppError) -> TaskError:
        return cls(
            code=error.code,
            message=error.message,
            retryable=bool(error.retryable),
            next_action=error.info.next_action,
            stage=error.stage,
            details=error.details,
        )


class VideoMetadata(Schema):
    platform: Platform
    original_url: str | None = None
    resolved_url: str | None = None
    webpage_url: str | None = None
    title: str = "未命名视频"
    author: str = ""
    duration_seconds: float | None = Field(default=None, ge=0)
    published_at: str | None = None
    thumbnail_url: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class DownloadedVideo(Schema):
    metadata: VideoMetadata
    path: str
    media_hash: str
    size_bytes: int
    container: str = ""


class SourceInfo(Schema):
    index: int = Field(ge=1)
    kind: Literal["url", "local"] = "url"
    original_url: str | None = None
    local_path: str | None = None
    platform: Platform = Platform.UNKNOWN
    title: str = ""
    author: str = ""
    duration_seconds: float | None = Field(default=None, ge=0)
    thumbnail_url: str | None = None
    resolved_url: str | None = None
    media_path: str | None = None
    media_hash: str | None = None
    size_bytes: int | None = None

    @property
    def display_label(self) -> str:
        if self.title:
            return self.title
        if self.original_url:
            return self.original_url
        return Path(self.local_path or "本地视频").name


class TranscriptSegment(Schema):
    segment_id: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)
    text: str
    original_text: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    language: str | None = None
    speaker: str | None = None
    is_highlight: bool = False
    edited: bool = False

    @model_validator(mode="after")
    def _order(self) -> TranscriptSegment:
        if self.end < self.start:
            self.end = self.start
        return self


class Transcript(Schema):
    full_text: str = ""
    segments: list[TranscriptSegment] = Field(default_factory=list)
    language: str = "unknown"
    engine: str = ""
    engine_model: str = ""
    duration_seconds: float | None = Field(default=None, ge=0)
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _fill_text(self) -> Transcript:
        if not self.full_text.strip() and self.segments:
            self.full_text = "\n".join(segment.text for segment in self.segments)
        return self


class AudioChunk(Schema):
    path: str
    offset_seconds: float = Field(default=0, ge=0)
    duration_seconds: float = Field(default=0, ge=0)


class AudioBundle(Schema):
    chunks: list[AudioChunk] = Field(default_factory=list)
    duration_seconds: float = 0
    sample_rate: int = 16_000
    normalized: bool = True
    warnings: list[str] = Field(default_factory=list)


class Location(Schema):
    page: int | None = None
    paragraph: int | None = None
    paragraph_end: int | None = None
    line: int | None = None
    line_end: int | None = None
    json_path: str | None = None
    char_start: int | None = None
    char_end: int | None = None


class DocumentChunk(Schema):
    chunk_id: str
    text: str
    location: Location = Field(default_factory=Location)


class ParsedDocument(Schema):
    document_id: str
    file_name: str
    file_type: str
    path: str = ""
    content: str = ""
    chunks: list[DocumentChunk] = Field(default_factory=list)
    char_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class Evidence(Schema):
    segment_id: str | None = None
    start: float | None = Field(default=None, ge=0)
    end: float | None = Field(default=None, ge=0)
    quote: str = ""
    document_id: str | None = None
    file_name: str | None = None
    location: Location | None = None


class FindingStatus(StrEnum):
    FOUND = "found"
    NOT_FOUND = "not_found"
    INFERRED = "inferred"


class Finding(Schema):
    finding_id: str
    topic: str
    summary: str
    evidence: list[Evidence] = Field(default_factory=list)
    status: FindingStatus = FindingStatus.FOUND
    inference: bool = False
    category: str = ""
    confidence: float | None = Field(default=None, ge=0, le=1)


class ItemStatus(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    PARTIAL = "partial"


class SourceItem(Schema):
    index: int = Field(ge=1)
    source: SourceInfo
    status: ItemStatus = ItemStatus.COMPLETED
    transcript: Transcript | None = None
    related_content: list[Finding] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    error: TaskError | None = None


class TaskResult(Schema):
    task_id: str
    status: TaskStatus
    created_at: datetime = Field(default_factory=_now)
    completed_at: datetime | None = None
    items: list[SourceItem] = Field(default_factory=list)
    errors: list[TaskError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    schema_version: str = SCHEMA_VERSION


class TaskStage(Schema):
    stage: StageName
    status: StageStatus = StageStatus.PENDING
    progress: float = Field(default=0, ge=0, le=100)
    attempt: int = Field(default=1, ge=1)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    message: str = ""
    error: TaskError | None = None
    artifacts: list[str] = Field(default_factory=list)


class TaskRecord(Schema):
    task_id: str
    name: str
    status: TaskStatus = TaskStatus.PENDING
    progress: float = Field(default=0, ge=0, le=100)
    current_stage: StageName | None = None
    request: ExtractionRequest
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: TaskError | None = None
    errors: list[TaskError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    result: TaskResult | None = None
    stages: list[TaskStage] = Field(default_factory=list)
    cancel_requested: bool = False

    @property
    def is_active(self) -> bool:
        return self.status in {
            TaskStatus.PENDING,
            TaskStatus.VALIDATING,
            TaskStatus.RESOLVING,
            TaskStatus.DOWNLOADING,
            TaskStatus.MEDIA_READY,
            TaskStatus.TRANSCRIBING,
            TaskStatus.ENRICHING,
            TaskStatus.GENERATING,
        }

    @property
    def display_title(self) -> str:
        if self.name.strip():
            return self.name.strip()
        if self.request.task_instruction.strip():
            return self.request.task_instruction.strip().splitlines()[0][:80]
        if self.request.video_urls:
            return self.request.video_urls[0]
        if self.request.local_video_paths:
            return Path(self.request.local_video_paths[0]).name
        return self.task_id


class ProgressEvent(Schema):
    task_id: str
    task_status: TaskStatus
    stage: StageName | None = None
    stage_status: StageStatus | None = None
    progress: float = Field(default=0, ge=0, le=100)
    stage_progress: float = Field(default=0, ge=0, le=100)
    message: str = ""
    timestamp: datetime = Field(default_factory=_now)
    error: TaskError | None = None


class ExportArtifact(Schema):
    task_id: str
    format: OutputFormat
    path: str
    created_at: datetime = Field(default_factory=_now)
    schema_version: str = SCHEMA_VERSION


class TaskFilter(Schema):
    query: str = ""
    status: TaskStatus | None = None
    platform: Platform | None = None
    limit: int = Field(default=100, ge=1, le=500)
