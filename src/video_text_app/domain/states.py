"""Task lifecycle and pipeline stage state machine."""

from __future__ import annotations

from enum import StrEnum

from video_text_app.domain.errors import AppError, ErrorCode


class TaskStatus(StrEnum):
    PENDING = "PENDING"
    VALIDATING = "VALIDATING"
    RESOLVING = "RESOLVING"
    DOWNLOADING = "DOWNLOADING"
    MEDIA_READY = "MEDIA_READY"
    TRANSCRIBING = "TRANSCRIBING"
    ENRICHING = "ENRICHING"
    GENERATING = "GENERATING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class StageName(StrEnum):
    VALIDATE = "VALIDATE"
    RESOLVE = "RESOLVE"
    DOWNLOAD = "DOWNLOAD"
    AUDIO = "AUDIO"
    TRANSCRIBE = "TRANSCRIBE"
    ATTACHMENTS = "ATTACHMENTS"
    ANALYZE = "ANALYZE"
    GENERATE = "GENERATE"


class StageStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class Platform(StrEnum):
    XIAOHONGSHU = "xiaohongshu"
    DOUYIN = "douyin"
    KUAISHOU = "kuaishou"
    YOUTUBE = "youtube"
    BILIBILI = "bilibili"
    XIGUA = "xigua"
    DIRECT_FILE = "direct_file"
    LOCAL_FILE = "local_file"
    GENERIC = "generic"
    UNKNOWN = "unknown"


class OutputMode(StrEnum):
    TRANSCRIPT = "transcript"
    SUMMARY = "summary"
    QA = "qa"
    KEYWORD_EXTRACT = "keyword_extract"
    STRUCTURED_NOTES = "structured_notes"
    SCRIPT = "script"
    COMPARISON = "comparison"
    CUSTOM = "custom"


class OutputFormat(StrEnum):
    JSON = "json"
    MARKDOWN = "markdown"
    TXT = "txt"
    SRT = "srt"
    VTT = "vtt"
    DOCX = "docx"


ACTIVE_STATUSES = frozenset(
    {
        TaskStatus.PENDING,
        TaskStatus.VALIDATING,
        TaskStatus.RESOLVING,
        TaskStatus.DOWNLOADING,
        TaskStatus.MEDIA_READY,
        TaskStatus.TRANSCRIBING,
        TaskStatus.ENRICHING,
        TaskStatus.GENERATING,
    }
)
TERMINAL_STATUSES = frozenset({TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED})
CANCELLABLE_STATUSES = ACTIVE_STATUSES

_ALLOWED: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({TaskStatus.VALIDATING, TaskStatus.CANCELLED, TaskStatus.FAILED}),
    TaskStatus.VALIDATING: frozenset(
        {TaskStatus.RESOLVING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.RESOLVING: frozenset(
        {TaskStatus.DOWNLOADING, TaskStatus.MEDIA_READY, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.DOWNLOADING: frozenset(
        {TaskStatus.MEDIA_READY, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.MEDIA_READY: frozenset(
        {TaskStatus.TRANSCRIBING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.TRANSCRIBING: frozenset(
        {TaskStatus.ENRICHING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.ENRICHING: frozenset(
        {TaskStatus.GENERATING, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.GENERATING: frozenset(
        {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
    ),
    TaskStatus.FAILED: frozenset({TaskStatus.PENDING}),
    TaskStatus.CANCELLED: frozenset({TaskStatus.PENDING}),
    TaskStatus.COMPLETED: frozenset(),
}


def can_transition(current: TaskStatus, target: TaskStatus) -> bool:
    return target in _ALLOWED.get(current, frozenset())


def require_transition(current: TaskStatus, target: TaskStatus) -> None:
    if not can_transition(current, target):
        raise AppError(
            ErrorCode.INVALID_REQUEST,
            f"任务状态不能从 {TASK_STATUS_LABELS[current]} 变为 {TASK_STATUS_LABELS[target]}。",
            details={"from": current.value, "to": target.value},
        )


TASK_STATUS_LABELS: dict[TaskStatus, str] = {
    TaskStatus.PENDING: "等待中",
    TaskStatus.VALIDATING: "校验",
    TaskStatus.RESOLVING: "平台解析",
    TaskStatus.DOWNLOADING: "下载",
    TaskStatus.MEDIA_READY: "媒体就绪",
    TaskStatus.TRANSCRIBING: "转写",
    TaskStatus.ENRICHING: "关联分析",
    TaskStatus.GENERATING: "生成结果",
    TaskStatus.COMPLETED: "已完成",
    TaskStatus.FAILED: "失败",
    TaskStatus.CANCELLED: "已取消",
}

STAGE_LABELS: dict[StageName, str] = {
    StageName.VALIDATE: "校验输入",
    StageName.RESOLVE: "平台解析",
    StageName.DOWNLOAD: "下载 / 读取视频",
    StageName.AUDIO: "音频处理",
    StageName.TRANSCRIBE: "语音转写",
    StageName.ATTACHMENTS: "解析附件",
    StageName.ANALYZE: "关联分析",
    StageName.GENERATE: "生成结果",
}

STAGE_ORDER: tuple[StageName, ...] = (
    StageName.VALIDATE,
    StageName.RESOLVE,
    StageName.DOWNLOAD,
    StageName.AUDIO,
    StageName.TRANSCRIBE,
    StageName.ATTACHMENTS,
    StageName.ANALYZE,
    StageName.GENERATE,
)

STAGE_TO_STATUS: dict[StageName, TaskStatus] = {
    StageName.VALIDATE: TaskStatus.VALIDATING,
    StageName.RESOLVE: TaskStatus.RESOLVING,
    StageName.DOWNLOAD: TaskStatus.DOWNLOADING,
    StageName.AUDIO: TaskStatus.MEDIA_READY,
    StageName.TRANSCRIBE: TaskStatus.TRANSCRIBING,
    StageName.ATTACHMENTS: TaskStatus.ENRICHING,
    StageName.ANALYZE: TaskStatus.ENRICHING,
    StageName.GENERATE: TaskStatus.GENERATING,
}
