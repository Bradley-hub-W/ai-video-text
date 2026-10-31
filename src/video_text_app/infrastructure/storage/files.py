"""Task workspace management, safe paths and retention cleanup."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.validators import validate_attachment_extension, validate_video_extension
from video_text_app.logging_config import get_logger
from video_text_app.paths import RuntimePaths
from video_text_app.utils import atomic_write_json, ensure_within, human_bytes, safe_json_loads

logger = get_logger(__name__)


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class TaskStorage:
    def __init__(self, paths: RuntimePaths, settings: AppSettings) -> None:
        self.paths = paths
        self.settings = settings

    def workspace(self, task_id: str) -> Path:
        workspace = self.paths.task_dir(task_id)
        for child in ("media", "audio", "transcripts", "documents"):
            (workspace / child).mkdir(parents=True, exist_ok=True)
        return workspace

    def media_path(self, task_id: str, index: int, extension: str) -> Path:
        ext = extension.lower().lstrip(".")
        if ext not in {"mp4", "mov", "m4v", "webm", "mkv", "avi"}:
            ext = "mp4"
        directory = self.workspace(task_id) / "media"
        return directory / f"source_{index:03d}.{ext}"

    def audio_dir(self, task_id: str) -> Path:
        directory = self.workspace(task_id) / "audio"
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def transcript_path(self, task_id: str, index: int) -> Path:
        directory = self.workspace(task_id) / "transcripts"
        return directory / f"item_{index:03d}.json"

    def document_path(self, task_id: str, document_id: str) -> Path:
        directory = self.workspace(task_id) / "documents"
        return directory / f"{document_id}.json"

    def result_path(self, task_id: str) -> Path:
        return self.workspace(task_id) / "result.json"

    def write_json(self, path: Path, value: Any) -> None:
        atomic_write_json(path, value)

    def read_json(self, path: Path) -> Any | None:
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def checkpoint_exists(self, path: Path) -> bool:
        return path.is_file() and path.stat().st_size > 0

    def validate_local_video(self, raw_path: str) -> Path:
        path = Path(raw_path).expanduser()
        try:
            path = path.resolve(strict=True)
        except OSError as exc:
            raise AppError(
                ErrorCode.INVALID_REQUEST,
                f"本地视频不存在：{path.name}",
                details={"path": str(path)},
            ) from exc
        if not path.is_file():
            raise AppError(ErrorCode.INVALID_REQUEST, f"本地路径不是文件：{path.name}")
        validate_video_extension(path)
        try:
            size = path.stat().st_size
        except OSError as exc:
            raise AppError(ErrorCode.INVALID_REQUEST, f"无法读取本地视频：{path.name}") from exc
        if size <= 0:
            raise AppError(ErrorCode.MEDIA_INVALID, "本地视频为空文件。")
        if size > self.settings.max_video_bytes:
            raise AppError(
                ErrorCode.MEDIA_INVALID,
                f"视频文件超过大小限制（{human_bytes(self.settings.max_video_bytes)}）。",
                details={"size_bytes": size},
            )
        return path

    def validate_attachment(self, raw_path: str) -> Path:
        path = Path(raw_path).expanduser()
        try:
            path = path.resolve(strict=True)
        except OSError as exc:
            raise AppError(
                ErrorCode.INVALID_REQUEST,
                f"附件不存在：{path.name}",
                details={"path": str(path)},
            ) from exc
        if not path.is_file():
            raise AppError(ErrorCode.INVALID_REQUEST, f"附件路径不是文件：{path.name}")
        validate_attachment_extension(path)
        size = path.stat().st_size
        if size <= 0:
            raise AppError(ErrorCode.ATTACHMENT_UNREADABLE, f"附件为空文件：{path.name}")
        if size > self.settings.max_attachment_bytes:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                f"附件超过大小限制（{human_bytes(self.settings.max_attachment_bytes)}）。",
                details={"file_name": path.name, "size_bytes": size},
            )
        return path

    def ensure_disk_space(self, required_bytes: int = 512 * 1024**2) -> None:
        self.paths.root.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(self.paths.root)
        if usage.free < required_bytes:
            raise AppError(
                ErrorCode.INTERNAL_ERROR,
                f"磁盘可用空间不足（剩余 {human_bytes(usage.free)}）。",
                details={"free_bytes": usage.free, "required_bytes": required_bytes},
            )

    def cleanup_task(self, task_id: str) -> None:
        workspace = self.paths.task_dir(task_id)
        if not workspace.exists():
            return
        resolved = workspace.resolve()
        try:
            resolved.relative_to(self.paths.tasks.resolve())
        except ValueError as exc:
            raise AppError(ErrorCode.INTERNAL_ERROR, "拒绝清理任务目录之外的路径。") from exc
        shutil.rmtree(resolved, ignore_errors=True)
        logger.info("Task workspace removed", extra={"event": "cleanup", "task_id": task_id})

    def cleanup_expired(self, task_ids: list[str]) -> int:
        removed = 0
        for task_id in task_ids:
            try:
                self.cleanup_task(task_id)
                removed += 1
            except AppError:
                logger.warning("Could not clean expired workspace", extra={"task_id": task_id})
        return removed

    def export_path(self, task_id: str, extension: str, stem: str = "result") -> Path:
        directory = self.paths.exports / task_id
        directory.mkdir(parents=True, exist_ok=True)
        suffix = extension.lower().lstrip(".")
        safe_stem = "".join(ch for ch in stem if ch.isalnum() or ch in "-_ ").strip() or "result"
        path = directory / f"{safe_stem}.{suffix}"
        counter = 2
        while path.exists():
            path = directory / f"{safe_stem}_{counter}.{suffix}"
            counter += 1
        return path

    def resolve_export_target(
        self,
        target_dir: str | Path | None,
        task_id: str,
        *,
        allow_external: bool = False,
    ) -> Path:
        if target_dir is None:
            directory = self.paths.exports / task_id
        else:
            directory = Path(target_dir).expanduser().resolve()
            if directory == directory.parent:
                raise AppError(ErrorCode.INVALID_REQUEST, "不能导出到文件系统根目录。")
            if not allow_external:
                allowed = [self.paths.exports.resolve(), Path.cwd().resolve()]
                extra = os.getenv("VIDEO_TEXT_EXPORT_ROOTS", "")
                allowed.extend(
                    Path(part).expanduser().resolve()
                    for part in extra.split(os.pathsep)
                    if part.strip()
                )
                if not any(_is_within(directory, root) for root in allowed):
                    raise AppError(
                        ErrorCode.INVALID_REQUEST,
                        "导出目录不在允许的范围内。请使用应用导出目录、当前工作目录，"
                        "或通过 VIDEO_TEXT_EXPORT_ROOTS 配置允许的根目录。",
                        details={"target": str(directory)},
                    )
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def export_file_path(self, directory: Path, task_id: str, extension: str) -> Path:
        suffix = extension.lower().lstrip(".")
        base = f"video-text-{task_id}"
        path = directory / f"{base}.{suffix}"
        counter = 2
        while path.exists():
            path = directory / f"{base}_{counter}.{suffix}"
            counter += 1
        return ensure_within(path, directory)

    def read_checkpoint(self, path: Path) -> dict[str, Any] | None:
        if not path.is_file():
            return None
        value = safe_json_loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None

    def diagnostics_files(self) -> list[Path]:
        return sorted(self.paths.logs.glob("*.log*"))
