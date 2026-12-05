"""Thin AI Skill adapter over the public application service.

This module intentionally contains no database or filesystem business logic. It is an
in-process adapter: if an agent runtime needs a network boundary, expose it through a
separate loopback-only host that authenticates and calls these same methods.
"""

from __future__ import annotations

from typing import Any

from video_text_app.api import VideoTextClient
from video_text_app.domain.errors import AppError
from video_text_app.domain.models import ExtractionRequest
from video_text_app.domain.states import OutputFormat


class ExtractionSkill:
    name = "ai-video-text"
    version = "0.2.0"

    def __init__(self, client: VideoTextClient | None = None) -> None:
        self._owns_client = client is None
        self.client = client or VideoTextClient()

    # ------------------------------------------------------------------ tools
    def create_extraction_task(
        self,
        *,
        video_urls: list[str] | None = None,
        local_video_paths: list[str] | None = None,
        attachment_paths: list[str] | None = None,
        attachment_text: str = "",
        task_instruction: str = "",
        language: str = "auto",
        output_formats: list[str] | None = None,
        include_timestamps: bool = True,
        remove_ads: bool = False,
        analysis_engine: str = "auto",
    ) -> dict[str, Any]:
        try:
            request = ExtractionRequest.model_validate(
                {
                    "video_urls": video_urls or [],
                    "local_video_paths": local_video_paths or [],
                    "attachment_paths": attachment_paths or [],
                    "attachment_text": attachment_text,
                    "task_instruction": task_instruction,
                    "language": language,
                    "output_formats": output_formats
                    or [OutputFormat.JSON.value, OutputFormat.MARKDOWN.value],
                    "options": {
                        "include_timestamps": include_timestamps,
                        "remove_ads": remove_ads,
                        "analysis_engine": analysis_engine,
                    },
                }
            )
            task = self.client.create_task(request)
            return {
                "ok": True,
                "task_id": task.task_id,
                "status": task.status.value,
                "message": "任务已创建。请轮询 get_extraction_task 或 get_extraction_result。",
            }
        except AppError as exc:
            return _error(exc)
        except Exception as exc:
            return {
                "ok": False,
                "error": {
                    "code": "INVALID_REQUEST",
                    "message": "无法创建任务。",
                    "details": {"exception": type(exc).__name__},
                },
            }

    def get_extraction_task(self, task_id: str) -> dict[str, Any]:
        try:
            task = self.client.get_task(task_id)
            return {
                "ok": True,
                "task": {
                    "task_id": task.task_id,
                    "name": task.display_title,
                    "status": task.status.value,
                    "progress": task.progress,
                    "current_stage": task.current_stage.value if task.current_stage else None,
                    "error": task.error.model_dump(mode="json") if task.error else None,
                    "created_at": task.created_at.isoformat(),
                    "updated_at": task.updated_at.isoformat(),
                    "stages": [
                        {
                            "stage": stage.stage.value,
                            "status": stage.status.value,
                            "progress": stage.progress,
                            "message": stage.message,
                        }
                        for stage in task.stages
                    ],
                },
            }
        except AppError as exc:
            return _error(exc)

    def cancel_extraction_task(self, task_id: str) -> dict[str, Any]:
        try:
            task = self.client.cancel_task(task_id)
            return {"ok": True, "task_id": task.task_id, "status": task.status.value}
        except AppError as exc:
            return _error(exc)

    def get_extraction_result(self, task_id: str) -> dict[str, Any]:
        try:
            task = self.client.get_task(task_id)
            if task.result is None:
                return {
                    "ok": True,
                    "task_id": task_id,
                    "status": task.status.value,
                    "progress": task.progress,
                    "result": None,
                    "message": "任务尚未生成结果。",
                }
            return {
                "ok": True,
                "task_id": task_id,
                "status": task.status.value,
                "result": task.result.model_dump(mode="json"),
            }
        except AppError as exc:
            return _error(exc)

    def export_extraction_result(
        self,
        task_id: str,
        formats: list[str] | None = None,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        try:
            artifacts = self.client.export_result(
                task_id,
                formats=formats or ["markdown", "json"],
                target_dir=output_dir,
            )
            return {
                "ok": True,
                "task_id": task_id,
                "files": [artifact.model_dump(mode="json") for artifact in artifacts],
            }
        except AppError as exc:
            return _error(exc)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> ExtractionSkill:
        return self

    def __exit__(self, exc_type, exc, exc_tb) -> None:
        self.close()


def _error(exc: AppError) -> dict[str, Any]:
    return {"ok": False, "error": exc.to_dict()}
