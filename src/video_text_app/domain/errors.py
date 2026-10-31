"""Typed application errors with stable public error codes."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    INVALID_REQUEST = "INVALID_REQUEST"
    INVALID_URL = "INVALID_URL"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    PLATFORM_RESTRICTED = "PLATFORM_RESTRICTED"
    VIDEO_NOT_FOUND = "VIDEO_NOT_FOUND"
    DOWNLOAD_FAILED = "DOWNLOAD_FAILED"
    MEDIA_INVALID = "MEDIA_INVALID"
    AUDIO_EXTRACTION_FAILED = "AUDIO_EXTRACTION_FAILED"
    TRANSCRIPTION_FAILED = "TRANSCRIPTION_FAILED"
    ATTACHMENT_UNREADABLE = "ATTACHMENT_UNREADABLE"
    ATTACHMENT_UNSUPPORTED = "ATTACHMENT_UNSUPPORTED"
    CONTEXT_TOO_LARGE = "CONTEXT_TOO_LARGE"
    GENERATION_FAILED = "GENERATION_FAILED"
    TASK_CANCELLED = "TASK_CANCELLED"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    # Application extensions for resource lookup and output failures.
    TASK_NOT_FOUND = "TASK_NOT_FOUND"
    EXPORT_FAILED = "EXPORT_FAILED"


@dataclass(frozen=True)
class ErrorInfo:
    title: str
    retryable: bool
    next_action: str


ERROR_CATALOG: dict[ErrorCode, ErrorInfo] = {
    ErrorCode.INVALID_REQUEST: ErrorInfo("请求参数无效", False, "检查输入后重新提交。"),
    ErrorCode.INVALID_URL: ErrorInfo(
        "链接格式无效", False, "请使用以 http:// 或 https:// 开头的公开链接。"
    ),
    ErrorCode.UNSUPPORTED_PLATFORM: ErrorInfo(
        "暂不支持该平台", False, "可以改用本地视频文件，或提交公开直链。"
    ),
    ErrorCode.PLATFORM_RESTRICTED: ErrorInfo(
        "平台要求登录或验证", False, "本软件不会绕过访问控制。请改用你有权处理的本地视频。"
    ),
    ErrorCode.VIDEO_NOT_FOUND: ErrorInfo("视频不存在", False, "确认链接有效且视频未被删除。"),
    ErrorCode.DOWNLOAD_FAILED: ErrorInfo(
        "下载失败", True, "检查网络与链接，或稍后重试；也可改用本地文件。"
    ),
    ErrorCode.MEDIA_INVALID: ErrorInfo("媒体文件无效", False, "检查文件是否完整，或换用其他格式。"),
    ErrorCode.AUDIO_EXTRACTION_FAILED: ErrorInfo(
        "音频提取失败", True, "确认 FFmpeg 可用，并检查视频是否包含音轨。"
    ),
    ErrorCode.TRANSCRIPTION_FAILED: ErrorInfo(
        "语音识别失败", True, "检查转写引擎与模型设置，然后重试。"
    ),
    ErrorCode.ATTACHMENT_UNREADABLE: ErrorInfo(
        "附件无法读取", False, "检查文件是否损坏或受密码保护，然后重新添加。"
    ),
    ErrorCode.ATTACHMENT_UNSUPPORTED: ErrorInfo(
        "附件格式不支持", False, "第一版支持 TXT、MD、PDF、DOCX、JSON、CSV。"
    ),
    ErrorCode.CONTEXT_TOO_LARGE: ErrorInfo(
        "输入内容超过限制", False, "缩小附件或任务说明，或减少视频数量后重试。"
    ),
    ErrorCode.GENERATION_FAILED: ErrorInfo(
        "结果生成失败", True, "重试该阶段；若持续失败，请导出诊断日志。"
    ),
    ErrorCode.TASK_CANCELLED: ErrorInfo("任务已取消", False, "如需继续，请重新创建或重试任务。"),
    ErrorCode.INTERNAL_ERROR: ErrorInfo("内部错误", True, "重试任务；若持续失败，请导出诊断日志。"),
    ErrorCode.TASK_NOT_FOUND: ErrorInfo("任务不存在", False, "刷新任务列表后重试。"),
    ErrorCode.EXPORT_FAILED: ErrorInfo("导出失败", True, "检查目标目录写入权限后重试。"),
}


@dataclass
class AppError(Exception):
    """An expected, user-readable failure.

    Unexpected exceptions are mapped to INTERNAL_ERROR at the boundaries; internal
    stack traces are written to diagnostics, never to result JSON or normal logs.
    """

    code: ErrorCode
    message: str
    retryable: bool | None = None
    details: dict[str, Any] = field(default_factory=dict)
    stage: str | None = None

    def __post_init__(self) -> None:
        Exception.__init__(self, self.message)
        if self.retryable is None:
            info = ERROR_CATALOG.get(self.code)
            object.__setattr__(self, "retryable", info.retryable if info else True)

    @property
    def info(self) -> ErrorInfo:
        return ERROR_CATALOG.get(
            self.code,
            ErrorInfo("未分类错误", bool(self.retryable), "重试；若持续失败请查看诊断日志。"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "retryable": bool(self.retryable),
            "next_action": self.info.next_action,
            "stage": self.stage,
            "details": self.details,
        }


class TaskCancelled(AppError):
    def __init__(self, message: str = "任务已取消。") -> None:
        super().__init__(ErrorCode.TASK_CANCELLED, message, retryable=False)


def as_app_error(exc: BaseException, *, stage: str | None = None) -> AppError:
    if isinstance(exc, AppError):
        if stage and not exc.stage:
            exc.stage = stage
        return exc
    return AppError(
        ErrorCode.INTERNAL_ERROR,
        "处理过程中发生未预期错误。",
        retryable=True,
        details={"exception": type(exc).__name__},
        stage=stage,
    )
