"""Application service: the single use-case boundary for UI, CLI and Skill."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from video_text_app.application.events import EventBus
from video_text_app.application.pipeline import ExtractionPipeline
from video_text_app.config import AppSettings, SettingsStore, load_settings_and_paths
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import (
    ExportArtifact,
    ExtractionRequest,
    ProgressEvent,
    TaskError,
    TaskFilter,
    TaskRecord,
    TaskStage,
)
from video_text_app.domain.ports import TranscriptionEngine
from video_text_app.domain.states import (
    STAGE_ORDER,
    TERMINAL_STATUSES,
    OutputFormat,
    StageStatus,
    TaskStatus,
)
from video_text_app.export.service import ExportService
from video_text_app.infrastructure.database.repository import Database, TaskRepository
from video_text_app.infrastructure.storage.files import TaskStorage
from video_text_app.infrastructure.transcription.subprocess_engine import (
    SubprocessTranscriptionEngine,
)
from video_text_app.logging_config import configure_logging, get_logger
from video_text_app.paths import RuntimePaths
from video_text_app.utils import new_task_id, truncate, utc_now

logger = get_logger(__name__)


def _task_name(request: ExtractionRequest) -> str:
    if request.task_instruction.strip():
        first_line = request.task_instruction.strip().splitlines()[0]
        return truncate(first_line, 72)
    if request.video_urls:
        return truncate(request.video_urls[0], 72)
    if request.local_video_paths:
        return truncate(Path(request.local_video_paths[0]).name, 72)
    return "视频提取任务"


def _initial_stages() -> list[TaskStage]:
    return [TaskStage(stage=stage, status=StageStatus.PENDING) for stage in STAGE_ORDER]


class TaskService:
    def __init__(
        self,
        *,
        settings: AppSettings,
        paths: RuntimePaths,
        repository: TaskRepository | None = None,
        storage: TaskStorage | None = None,
        engine: TranscriptionEngine | None = None,
        event_bus: EventBus | None = None,
        initialize: bool = True,
    ) -> None:
        self.settings = settings
        self.paths = paths
        if repository is None:
            database = Database(paths.database)
            database.initialize()
            repository = TaskRepository(database)
        self.repository = repository
        self.storage = storage or TaskStorage(paths, settings)
        self.engine = engine or SubprocessTranscriptionEngine(settings, paths.models)
        self.events = event_bus or EventBus()
        self._executor = ThreadPoolExecutor(
            max_workers=settings.max_concurrent_tasks,
            thread_name_prefix="video-text",
        )
        self._futures: dict[str, Future] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._closed = False
        if initialize:
            self._startup()

    def _startup(self) -> None:
        interrupted = self.repository.mark_interrupted_tasks()
        if interrupted:
            logger.info(
                "Marked interrupted tasks as retryable",
                extra={"event": "startup_interrupted", "item_count": len(interrupted)},
            )
        if self.settings.cleanup_on_start:
            try:
                self.cleanup_expired()
            except Exception:
                logger.warning("Retention cleanup failed at startup", exc_info=True)

    # ------------------------------------------------------------------ create
    def create_task(
        self, request: ExtractionRequest | dict[str, Any], *, start: bool = True
    ) -> TaskRecord:
        parsed = self._parse_request(request)
        self._validate_request(parsed)
        task_id = new_task_id()
        now = utc_now()
        task = TaskRecord(
            task_id=task_id,
            name=_task_name(parsed),
            status=TaskStatus.PENDING,
            progress=0,
            request=parsed,
            created_at=now,
            updated_at=now,
            stages=_initial_stages(),
        )
        self.repository.create_task(task)
        self._cancel_events[task_id] = threading.Event()
        self._publish(
            task,
            message="任务已创建，等待处理。",
            stage_status=None,
        )
        if start:
            self._submit(task_id)
        logger.info(
            "Task created",
            extra={
                "task_id": task_id,
                "event": "task_created",
                "item_count": parsed.total_sources,
            },
        )
        return task

    def _parse_request(self, request: ExtractionRequest | dict[str, Any]) -> ExtractionRequest:
        if isinstance(request, ExtractionRequest):
            return request
        try:
            return ExtractionRequest.model_validate(request)
        except ValidationError as exc:
            errors = exc.errors()
            messages = []
            for error in errors[:4]:
                message = str(error.get("msg") or "参数无效").replace("Value error, ", "")
                location = ".".join(str(part) for part in error.get("loc", ()))
                messages.append(f"{location}: {message}" if location else message)
            raise AppError(
                ErrorCode.INVALID_REQUEST,
                "请求参数无效：" + "；".join(messages),
                retryable=False,
                details={"errors": errors[:4]},
            ) from exc

    def _validate_request(self, request: ExtractionRequest) -> None:
        if request.total_sources > self.settings.max_videos_per_task:
            raise AppError(
                ErrorCode.INVALID_REQUEST,
                f"单个任务最多处理 {self.settings.max_videos_per_task} 个视频。",
            )
        if not self.settings.ffmpeg_available:
            raise AppError(
                ErrorCode.AUDIO_EXTRACTION_FAILED,
                "未找到 FFmpeg。请先安装 FFmpeg，或在设置中指定可执行文件路径。",
                retryable=False,
            )
        if not self.settings.ffprobe_available:
            raise AppError(
                ErrorCode.AUDIO_EXTRACTION_FAILED,
                "未找到 ffprobe。请安装完整的 FFmpeg，或在设置中指定可执行文件路径。",
                retryable=False,
            )
        for path in request.local_video_paths:
            self.storage.validate_local_video(path)
        for path in request.attachment_paths:
            self.storage.validate_attachment(path)
        for output_format in request.output_formats:
            if output_format not in set(OutputFormat):
                raise AppError(ErrorCode.INVALID_REQUEST, f"不支持的输出格式：{output_format}")

    # ------------------------------------------------------------------ queue
    def _submit(self, task_id: str) -> None:
        with self._lock:
            if self._closed:
                raise AppError(ErrorCode.INTERNAL_ERROR, "应用正在关闭，无法启动新任务。")
            if task_id not in self._cancel_events:
                self._cancel_events[task_id] = threading.Event()
            future = self._executor.submit(self._execute, task_id)
            self._futures[task_id] = future

    def _execute(self, task_id: str) -> None:
        cancel = self._cancel_events.setdefault(task_id, threading.Event())
        try:
            pipeline = ExtractionPipeline(
                settings=self.settings,
                paths=self.paths,
                repository=self.repository,
                storage=self.storage,
                engine=self.engine,
                event_bus=self.events,
                cancel_event=cancel,
            )
            pipeline.run(task_id)
        except Exception as exc:
            logger.exception(
                "Unhandled task runner failure",
                extra={"task_id": task_id, "event": "runner_failure"},
            )
            try:
                task = self.repository.get_task(task_id)
                task.status = TaskStatus.FAILED
                task.error = TaskError.from_app_error(
                    AppError(
                        ErrorCode.INTERNAL_ERROR,
                        "任务执行器发生未预期错误。",
                        details={"exception": type(exc).__name__},
                    )
                )
                task.finished_at = datetime.now(UTC)
                self.repository.save_task(task)
                self._publish(task, message=task.error.message, error=task.error)
            except Exception:
                logger.exception("Could not persist runner failure")

    def cancel_task(self, task_id: str) -> TaskRecord:
        task = self.get_task(task_id)
        if task.status in TERMINAL_STATUSES:
            return task
        with self._lock:
            event = self._cancel_events.setdefault(task_id, threading.Event())
            event.set()
        self.repository.request_cancel(task_id)
        task.cancel_requested = True
        self._publish(task, message="正在取消任务…")
        logger.info(
            "Task cancel requested",
            extra={"task_id": task_id, "event": "cancel_requested"},
        )
        # A queued task that has not started cannot observe the event yet. Mark it
        # cancelled if no runner exists; otherwise the pipeline finalizes it.
        with self._lock:
            future = self._futures.get(task_id)
            started = future is not None and future.running()
        if future is None or (not started and task.status is TaskStatus.PENDING):
            self._cancel_without_runner(task_id)
        return self.get_task(task_id)

    def _cancel_without_runner(self, task_id: str) -> None:
        task = self.get_task(task_id)
        task.status = TaskStatus.CANCELLED
        task.cancel_requested = True
        task.finished_at = utc_now()
        error = TaskError(
            code=ErrorCode.TASK_CANCELLED,
            message="任务已取消。",
            retryable=False,
            next_action="如需继续，请重试任务。",
        )
        task.error = error
        for stage in task.stages:
            if stage.status is StageStatus.RUNNING:
                stage.status = StageStatus.CANCELLED
                stage.finished_at = utc_now()
        self.repository.save_task(task)
        self._publish(task, message="任务已取消", error=error)

    def retry_task(self, task_id: str) -> TaskRecord:
        task = self.get_task(task_id)
        if task.status not in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
            raise AppError(ErrorCode.INVALID_REQUEST, "只有失败或已取消的任务可以重试。")
        task.status = TaskStatus.PENDING
        task.progress = 0
        task.current_stage = None
        task.result = None
        task.error = None
        task.errors = []
        task.warnings = []
        task.cancel_requested = False
        task.started_at = None
        task.finished_at = None
        for stage in task.stages:
            stage.status = StageStatus.PENDING
            stage.progress = 0
            stage.started_at = None
            stage.finished_at = None
            stage.duration_ms = None
            stage.message = ""
            stage.error = None
            stage.artifacts = []
            stage.attempt += 1
        task.updated_at = utc_now()
        self.repository.save_task(task)
        with self._lock:
            self._cancel_events[task_id] = threading.Event()
        self._publish(task, message="任务已重新排队。")
        self._submit(task_id)
        logger.info("Task retried", extra={"task_id": task_id, "event": "retry"})
        return task

    def wait_for_task(self, task_id: str, timeout: float | None = None) -> TaskRecord:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            task = self.get_task(task_id)
            if task.status in TERMINAL_STATUSES:
                return task
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"等待任务 {task_id} 超时。")
            time.sleep(0.2)

    # ------------------------------------------------------------------ reads
    def get_task(self, task_id: str) -> TaskRecord:
        return self.repository.get_task(task_id)

    def list_tasks(self, filters: TaskFilter | None = None) -> list[TaskRecord]:
        return self.repository.list_tasks(filters)

    def list_completed(self, limit: int = 100) -> list[TaskRecord]:
        return self.repository.list_completed(limit)

    def get_exports(self, task_id: str) -> list[ExportArtifact]:
        return self.repository.list_exports(task_id)

    # ------------------------------------------------------------------ edits
    def rename_task(self, task_id: str, name: str) -> TaskRecord:
        self.repository.rename_task(task_id, name)
        return self.get_task(task_id)

    def update_segment(
        self,
        task_id: str,
        item_index: int,
        segment_id: str,
        *,
        text: str | None = None,
        is_highlight: bool | None = None,
    ) -> TaskRecord:
        task = self.get_task(task_id)
        if task.result is None:
            raise AppError(ErrorCode.INVALID_REQUEST, "任务尚未生成可编辑的转写。")
        segment = self.repository.update_segment(
            task_id,
            item_index,
            segment_id,
            text=text,
            is_highlight=is_highlight,
        )
        for item in task.result.items:
            if item.index != item_index or item.transcript is None:
                continue
            item.transcript.segments = [
                segment if item_segment.segment_id == segment_id else item_segment
                for item_segment in item.transcript.segments
            ]
            item.transcript.full_text = "\n".join(
                item_segment.text for item_segment in item.transcript.segments
            )
        task.updated_at = utc_now()
        self.storage.write_json(
            self.storage.result_path(task_id),
            task.result.model_dump(mode="json"),
        )
        self.repository.save_result(task.result)
        return self.get_task(task_id)

    # ----------------------------------------------------------------- export
    def export_task(
        self,
        task_id: str,
        formats: Sequence[OutputFormat | str] | None = None,
        target_dir: str | Path | None = None,
        *,
        allow_external: bool = False,
    ) -> list[ExportArtifact]:
        exporter = ExportService(self.repository, self.storage)
        return exporter.export_task(
            task_id,
            formats=formats,
            target_dir=target_dir,
            allow_external=allow_external,
        )

    # ----------------------------------------------------------------- delete
    def delete_task(self, task_id: str) -> None:
        task = self.get_task(task_id)
        if task.status not in TERMINAL_STATUSES:
            raise AppError(ErrorCode.INVALID_REQUEST, "请先取消任务，再删除。")
        self.repository.delete_task(task_id)
        try:
            self.storage.cleanup_task(task_id)
        except Exception:
            logger.warning("Could not remove task files", extra={"task_id": task_id})
        with self._lock:
            self._futures.pop(task_id, None)
            self._cancel_events.pop(task_id, None)

    def cleanup_expired(self) -> int:
        task_ids = self.repository.expired_task_ids(self.settings.retention_days)
        removed = 0
        for task_id in task_ids:
            try:
                self.storage.cleanup_task(task_id)
                self.repository.delete_task(task_id)
                removed += 1
            except Exception:
                logger.warning("Retention cleanup skipped a task", extra={"task_id": task_id})
        if removed:
            logger.info(
                "Retention cleanup completed",
                extra={"event": "retention_cleanup", "item_count": removed},
            )
        return removed

    # --------------------------------------------------------------- lifecycle
    def shutdown(self, wait_seconds: float = 3.0) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            futures = list(self._futures.values())
            for event in self._cancel_events.values():
                event.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
        deadline = time.monotonic() + max(0.0, wait_seconds)
        for future in futures:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                future.result(timeout=remaining)
            except Exception:
                pass
        logger.info("Task service shut down", extra={"event": "shutdown"})

    def subscribe(self, listener: Callable[[ProgressEvent], None]) -> Callable[[], None]:
        return self.events.subscribe(listener)

    def _publish(
        self,
        task: TaskRecord,
        *,
        message: str = "",
        stage_status: StageStatus | None = StageStatus.PENDING,
        error: TaskError | None = None,
    ) -> None:
        self.events.publish(
            ProgressEvent(
                task_id=task.task_id,
                task_status=task.status,
                stage=task.current_stage,
                stage_status=stage_status,
                progress=task.progress,
                stage_progress=0,
                message=message,
                error=error,
            )
        )

    @property
    def is_closed(self) -> bool:
        return self._closed


@dataclass
class AppContext:
    settings: AppSettings
    paths: RuntimePaths
    settings_store: SettingsStore
    service: TaskService


def bootstrap_application(
    *,
    config_dir: Path | None = None,
    engine: TranscriptionEngine | None = None,
    event_bus: EventBus | None = None,
    initialize: bool = True,
) -> AppContext:
    settings, paths, store = load_settings_and_paths(config_dir)
    configure_logging(paths.logs, settings.log_level, console=False)
    service = TaskService(
        settings=settings,
        paths=paths,
        engine=engine,
        event_bus=event_bus,
        initialize=initialize,
    )
    return AppContext(settings=settings, paths=paths, settings_store=store, service=service)
