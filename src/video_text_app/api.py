"""Public Python API for embedding AI Video Text in scripts and agents."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from video_text_app.application.events import EventBus
from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings, build_runtime, load_settings_and_paths
from video_text_app.domain.models import (
    ExportArtifact,
    ExtractionRequest,
    ProgressEvent,
    TaskFilter,
    TaskRecord,
    TaskResult,
)
from video_text_app.domain.ports import TranscriptionEngine
from video_text_app.domain.states import OutputFormat
from video_text_app.paths import RuntimePaths


class VideoTextClient:
    """One-stop synchronous API over the same application service as the desktop UI.

    The client owns a bounded background executor. Call :meth:`close` or use it as a
    context manager. Long jobs should use ``wait=False`` plus :meth:`wait_for_task`.
    """

    def __init__(
        self,
        *,
        settings: AppSettings | None = None,
        paths: RuntimePaths | None = None,
        engine: TranscriptionEngine | None = None,
        event_bus: EventBus | None = None,
        initialize: bool = True,
    ) -> None:
        if settings is None or paths is None:
            loaded_settings, loaded_paths, _store = load_settings_and_paths()
            settings = settings or loaded_settings
            paths = paths or loaded_paths
        self.settings = settings
        self.paths = paths or build_runtime(settings)
        self.service = TaskService(
            settings=self.settings,
            paths=self.paths,
            engine=engine,
            event_bus=event_bus,
            initialize=initialize,
        )

    # ------------------------------------------------------------------- tasks
    def create_task(
        self,
        request: ExtractionRequest | dict[str, Any],
        *,
        wait: bool = False,
        timeout: float | None = None,
    ) -> TaskRecord:
        task = self.service.create_task(request)
        if wait:
            return self.service.wait_for_task(task.task_id, timeout=timeout)
        return task

    def create_and_wait(
        self, request: ExtractionRequest | dict[str, Any], *, timeout: float | None = None
    ) -> TaskRecord:
        task = self.service.create_task(request)
        return self.service.wait_for_task(task.task_id, timeout=timeout)

    def get_task(self, task_id: str) -> TaskRecord:
        return self.service.get_task(task_id)

    def list_tasks(
        self,
        *,
        query: str = "",
        status: str | None = None,
        platform: str | None = None,
        limit: int = 100,
    ) -> list[TaskRecord]:
        from video_text_app.domain.states import Platform, TaskStatus

        filters = TaskFilter(query=query, limit=limit)
        if status:
            filters.status = TaskStatus(status)
        if platform:
            filters.platform = Platform(platform)
        return self.service.list_tasks(filters)

    def wait_for_task(self, task_id: str, timeout: float | None = None) -> TaskRecord:
        return self.service.wait_for_task(task_id, timeout=timeout)

    def subscribe(self, listener: Callable[[ProgressEvent], None]) -> Callable[[], None]:
        """Subscribe to ``ProgressEvent`` objects; returns an unsubscribe callable."""

        return self.service.subscribe(listener)

    def cancel_task(self, task_id: str) -> TaskRecord:
        return self.service.cancel_task(task_id)

    def retry_task(self, task_id: str) -> TaskRecord:
        return self.service.retry_task(task_id)

    def delete_task(self, task_id: str) -> None:
        self.service.delete_task(task_id)

    def rename_task(self, task_id: str, name: str) -> TaskRecord:
        return self.service.rename_task(task_id, name)

    # ----------------------------------------------------------------- results
    def get_result(self, task_id: str) -> TaskResult | None:
        return self.service.get_task(task_id).result

    def export_result(
        self,
        task_id: str,
        *,
        formats: Sequence[OutputFormat | str] | None = None,
        target_dir: str | Path | None = None,
        allow_external: bool = False,
    ) -> list[ExportArtifact]:
        return self.service.export_task(
            task_id,
            formats=formats,
            target_dir=target_dir,
            allow_external=allow_external,
        )

    def update_segment(
        self,
        task_id: str,
        item_index: int,
        segment_id: str,
        *,
        text: str | None = None,
        is_highlight: bool | None = None,
    ) -> TaskRecord:
        return self.service.update_segment(
            task_id, item_index, segment_id, text=text, is_highlight=is_highlight
        )

    def cleanup_expired(self) -> int:
        return self.service.cleanup_expired()

    # --------------------------------------------------------------- lifecycle
    def close(self) -> None:
        self.service.shutdown(wait_seconds=3.0)

    def __enter__(self) -> VideoTextClient:
        return self

    def __exit__(self, exc_type, exc, exc_tb) -> None:
        self.close()
