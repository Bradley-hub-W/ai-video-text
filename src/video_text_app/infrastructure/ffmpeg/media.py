"""FFmpeg/ffprobe wrapper for validation and chunked audio extraction."""

from __future__ import annotations

import json
import shutil
import wave
from pathlib import Path

from pydantic import BaseModel, Field

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import AudioBundle, AudioChunk
from video_text_app.domain.ports import CancelToken, ProgressReporter
from video_text_app.infrastructure.process import ProcessError, run_process
from video_text_app.logging_config import get_logger
from video_text_app.utils import human_bytes

logger = get_logger(__name__)


class MediaInfo(BaseModel):
    path: str
    duration_seconds: float = Field(default=0, ge=0)
    size_bytes: int = 0
    format_name: str = ""
    has_audio: bool = False
    has_video: bool = False
    audio_codec: str = ""
    video_codec: str = ""
    width: int | None = None
    height: int | None = None
    warnings: list[str] = Field(default_factory=list)


class MediaService:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    def probe(self, path: Path, *, timeout: int = 60) -> MediaInfo:
        if not path.is_file():
            raise AppError(
                ErrorCode.MEDIA_INVALID, "媒体文件不存在。", details={"file_name": path.name}
            )
        args = [
            self.settings.ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
        try:
            result = run_process(args, timeout_seconds=timeout)
        except ProcessError as exc:
            if exc.details.get("returncode") is None:
                raise
            raise AppError(
                ErrorCode.MEDIA_INVALID,
                "无法解析媒体文件，文件可能损坏或不是有效视频。",
                details={"file_name": path.name},
            ) from exc
        try:
            payload = json.loads(result.stdout or "{}")
        except ValueError as exc:
            raise AppError(ErrorCode.MEDIA_INVALID, "媒体探测结果无效。") from exc
        streams = payload.get("streams") or []
        fmt = payload.get("format") or {}
        audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        duration = _to_float(fmt.get("duration"))
        if duration <= 0 and video:
            duration = _to_float(video.get("duration"))
        if duration <= 0 and audio:
            duration = _to_float(audio.get("duration"))
        size = int(_to_float(fmt.get("size")) or path.stat().st_size)
        info = MediaInfo(
            path=str(path),
            duration_seconds=max(0.0, duration),
            size_bytes=size,
            format_name=str(fmt.get("format_name") or ""),
            has_audio=audio is not None,
            has_video=video is not None,
            audio_codec=str((audio or {}).get("codec_name") or ""),
            video_codec=str((video or {}).get("codec_name") or ""),
            width=int(video["width"]) if video and video.get("width") else None,
            height=int(video["height"]) if video and video.get("height") else None,
        )
        if not info.has_audio:
            raise AppError(
                ErrorCode.MEDIA_INVALID,
                "媒体文件不包含音轨，无法进行语音转写。",
                details={"file_name": path.name},
            )
        if info.duration_seconds <= 0:
            raise AppError(ErrorCode.MEDIA_INVALID, "无法确定媒体时长，文件可能不完整。")
        return info

    def validate(self, path: Path, *, max_duration_seconds: int) -> MediaInfo:
        info = self.probe(path)
        if info.duration_seconds > max_duration_seconds:
            raise AppError(
                ErrorCode.MEDIA_INVALID,
                f"视频时长超过限制（{max_duration_seconds // 60} 分钟）。",
                details={
                    "duration_seconds": info.duration_seconds,
                    "max_duration_seconds": max_duration_seconds,
                },
            )
        if info.size_bytes > self.settings.max_video_bytes:
            raise AppError(
                ErrorCode.MEDIA_INVALID,
                f"视频大小超过限制（{human_bytes(self.settings.max_video_bytes)}）。",
                details={"size_bytes": info.size_bytes},
            )
        if not shutil.which(self.settings.ffmpeg) and not Path(self.settings.ffmpeg).is_file():
            raise AppError(
                ErrorCode.AUDIO_EXTRACTION_FAILED,
                "未找到 FFmpeg。请安装 FFmpeg 并在设置中指定可执行文件路径。",
            )
        return info

    def extract_audio(
        self,
        source: Path,
        output_dir: Path,
        *,
        duration_seconds: float,
        chunk_seconds: int | None = None,
        cancel: CancelToken | None = None,
        progress: ProgressReporter | None = None,
        sample_rate: int = 16_000,
    ) -> AudioBundle:
        if output_dir.exists():
            for old in output_dir.glob("chunk_*.wav"):
                old.unlink(missing_ok=True)
            for old in output_dir.glob("audio.wav"):
                old.unlink(missing_ok=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        chunk_seconds = chunk_seconds or self.settings.audio_chunk_seconds
        long_audio = duration_seconds > chunk_seconds
        common = [
            self.settings.ffmpeg,
            "-y",
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            "-af",
            "dynaudnorm=f=150:g=15",
        ]
        if progress:
            progress(5, "正在提取音频")
        try:
            if long_audio:
                pattern = output_dir / "chunk_%03d.wav"
                args = [
                    *common,
                    "-f",
                    "segment",
                    "-segment_time",
                    str(chunk_seconds),
                    "-segment_format",
                    "wav",
                    "-reset_timestamps",
                    "1",
                    str(pattern),
                ]
            else:
                target = output_dir / "audio.wav"
                args = [*common, str(target)]
            timeout = min(3600, max(180, int(duration_seconds * 1.5) + 120))
            run_process(args, timeout_seconds=timeout, cancel=cancel)
        except ProcessError as exc:
            if exc.code == ErrorCode.TASK_CANCELLED:
                raise
            raise AppError(
                ErrorCode.AUDIO_EXTRACTION_FAILED,
                "音频提取失败。请确认 FFmpeg 可用且视频包含有效音轨。",
                retryable=True,
                details=exc.details,
            ) from exc
        if progress:
            progress(90, "正在检查音频分片")

        files = sorted(output_dir.glob("chunk_*.wav")) if long_audio else [output_dir / "audio.wav"]
        files = [file for file in files if file.is_file() and file.stat().st_size > 44]
        if not files:
            raise AppError(ErrorCode.AUDIO_EXTRACTION_FAILED, "未生成有效音频文件。")
        chunks: list[AudioChunk] = []
        offset = 0.0
        for file in files:
            chunk_duration = _wav_duration(file)
            chunks.append(
                AudioChunk(
                    path=str(file),
                    offset_seconds=round(offset, 3),
                    duration_seconds=round(chunk_duration, 3),
                )
            )
            offset += chunk_duration
        if progress:
            progress(100, "音频处理完成")
        warnings: list[str] = []
        if long_audio:
            warnings.append(f"长音频已按 {chunk_seconds} 秒切分为 {len(chunks)} 段。")
        return AudioBundle(
            chunks=chunks,
            duration_seconds=round(offset, 3),
            sample_rate=sample_rate,
            normalized=True,
            warnings=warnings,
        )


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as handle:
            frames = handle.getnframes()
            rate = handle.getframerate() or 1
            return frames / rate
    except (wave.Error, OSError):
        return max(0.0, path.stat().st_size / (16_000 * 2))


def _to_float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
