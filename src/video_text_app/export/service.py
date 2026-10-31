"""Export orchestration: render, write atomically and record artifacts."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import ExportArtifact, TaskRecord
from video_text_app.domain.states import OutputFormat, TaskStatus
from video_text_app.export import renderers
from video_text_app.infrastructure.database.repository import TaskRepository
from video_text_app.infrastructure.storage.files import TaskStorage
from video_text_app.utils import atomic_write_text


class ExportService:
    def __init__(self, repository: TaskRepository, storage: TaskStorage) -> None:
        self.repository = repository
        self.storage = storage

    def export_task(
        self,
        task_id: str,
        formats: Sequence[OutputFormat | str] | None = None,
        target_dir: str | Path | None = None,
        *,
        allow_external: bool = False,
    ) -> list[ExportArtifact]:
        task = self.repository.get_task(task_id)
        if task.result is None or task.status not in {
            TaskStatus.COMPLETED,
            TaskStatus.GENERATING,
        }:
            raise AppError(ErrorCode.INVALID_REQUEST, "任务尚未完成，暂时无法导出。")
        selected = self._normalise_formats(formats or task.request.output_formats)
        directory = self.storage.resolve_export_target(
            target_dir, task_id, allow_external=allow_external
        )
        artifacts: list[ExportArtifact] = []
        for output_format in selected:
            try:
                artifacts.extend(self._export_format(task, output_format, directory))
            except AppError:
                raise
            except Exception as exc:
                raise AppError(
                    ErrorCode.EXPORT_FAILED,
                    f"导出 {output_format.value} 失败。",
                    retryable=True,
                    details={"exception": type(exc).__name__, "format": output_format.value},
                ) from exc
        for artifact in artifacts:
            self.repository.save_export(artifact)
        return artifacts

    def _export_format(
        self, task: TaskRecord, output_format: OutputFormat, directory: Path
    ) -> list[ExportArtifact]:
        assert task.result is not None
        result = task.result
        include_timestamps = task.request.options.include_timestamps
        if output_format in {OutputFormat.SRT, OutputFormat.VTT}:
            items = [item for item in result.items if item.transcript and item.transcript.segments]
            if not items:
                raise AppError(ErrorCode.EXPORT_FAILED, "没有可导出的字幕片段。", retryable=False)
            artifacts: list[ExportArtifact] = []
            multiple = len(items) > 1
            for item in items:
                suffix = f"_item{item.index:02d}" if multiple else ""
                path = self._unique_path(directory, task.task_id, output_format.value, suffix)
                text = (
                    renderers.render_srt(item)
                    if output_format is OutputFormat.SRT
                    else renderers.render_vtt(item)
                )
                atomic_write_text(path, text)
                artifacts.append(
                    ExportArtifact(
                        task_id=task.task_id,
                        format=output_format,
                        path=str(path),
                        schema_version=result.schema_version,
                    )
                )
            return artifacts

        path = self._unique_path(directory, task.task_id, output_format.value)
        if output_format is OutputFormat.JSON:
            atomic_write_text(
                path,
                renderers.render_json(
                    result, task_name=task.name, include_timestamps=include_timestamps
                ),
            )
        elif output_format is OutputFormat.MARKDOWN:
            atomic_write_text(
                path,
                renderers.render_markdown(
                    result, task_name=task.name, include_timestamps=include_timestamps
                ),
            )
        elif output_format is OutputFormat.TXT:
            atomic_write_text(
                path,
                renderers.render_txt(
                    result, task_name=task.name, include_timestamps=include_timestamps
                ),
            )
        elif output_format is OutputFormat.DOCX:
            temp = path.with_suffix(".docx.tmp")
            renderers.render_docx(
                result,
                task_name=task.name,
                include_timestamps=include_timestamps,
                output_path=str(temp),
            )
            os.replace(temp, path)
        else:
            raise AppError(
                ErrorCode.EXPORT_FAILED,
                f"暂不支持导出格式 {output_format.value}。",
                retryable=False,
            )
        return [
            ExportArtifact(
                task_id=task.task_id,
                format=output_format,
                path=str(path),
                schema_version=result.schema_version,
            )
        ]

    def _unique_path(self, directory: Path, task_id: str, extension: str, suffix: str = "") -> Path:
        base = f"video-text-{task_id}{suffix}"
        path = directory / f"{base}.{extension}"
        counter = 2
        while path.exists():
            path = directory / f"{base}_{counter}.{extension}"
            counter += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @staticmethod
    def _normalise_formats(formats: Sequence[OutputFormat | str]) -> list[OutputFormat]:
        selected: list[OutputFormat] = []
        for item in formats:
            try:
                output_format = (
                    item if isinstance(item, OutputFormat) else OutputFormat(str(item).lower())
                )
            except ValueError as exc:
                raise AppError(
                    ErrorCode.INVALID_REQUEST,
                    f"不支持的导出格式：{item}",
                    retryable=False,
                ) from exc
            if output_format not in selected:
                selected.append(output_format)
        if not selected:
            raise AppError(ErrorCode.INVALID_REQUEST, "至少选择一种导出格式。")
        return selected
