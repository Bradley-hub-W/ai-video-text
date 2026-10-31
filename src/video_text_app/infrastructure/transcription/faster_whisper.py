"""Local faster-whisper transcription engine (runs in a dedicated process)."""

from __future__ import annotations

import math
import threading
from pathlib import Path
from typing import Any, ClassVar

from video_text_app.domain.errors import AppError, ErrorCode, TaskCancelled
from video_text_app.domain.models import AudioBundle, Transcript, TranscriptSegment
from video_text_app.domain.ports import CancelToken, ProgressReporter
from video_text_app.logging_config import get_logger
from video_text_app.utils import new_id

logger = get_logger(__name__)


class FasterWhisperEngine:
    name = "faster-whisper"

    _models: ClassVar[dict[tuple[str, str, str, str], Any]] = {}
    _lock: ClassVar[threading.Lock] = threading.Lock()

    def __init__(
        self,
        *,
        model_name: str = "small",
        device: str = "auto",
        compute_type: str = "int8",
        download_root: Path | None = None,
        language: str = "auto",
    ) -> None:
        self.model_name = model_name
        self.device = device
        self.compute_type = compute_type
        self.download_root = download_root
        self.language = language

    def _get_model(self):
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise AppError(
                ErrorCode.TRANSCRIPTION_FAILED,
                "未安装 faster-whisper 本地转写组件。",
                retryable=False,
                details={"install": "pip install faster-whisper"},
            ) from exc
        key = (
            self.model_name,
            self.device,
            self.compute_type,
            str(self.download_root or ""),
        )
        with self._lock:
            if key not in self._models:
                try:
                    self._models[key] = WhisperModel(
                        self.model_name,
                        device=self.device,
                        compute_type=self.compute_type,
                        download_root=str(self.download_root) if self.download_root else None,
                    )
                except Exception as exc:
                    raise AppError(
                        ErrorCode.TRANSCRIPTION_FAILED,
                        "加载本地语音模型失败。首次使用需要下载模型，请检查网络和磁盘空间。",
                        retryable=True,
                        details={"model": self.model_name, "exception": type(exc).__name__},
                    ) from exc
            return self._models[key]

    def transcribe(
        self,
        audio: AudioBundle,
        *,
        language: str = "auto",
        cancel: CancelToken | None = None,
        progress: ProgressReporter | None = None,
    ) -> Transcript:
        if not audio.chunks:
            raise AppError(ErrorCode.TRANSCRIPTION_FAILED, "没有可转写的音频。")
        model = self._get_model()
        selected_language = None
        if (language or "auto").lower() != "auto":
            selected_language = language.split("-", 1)[0].lower()
        total_duration = max(audio.duration_seconds, 0.1)
        all_segments: list[TranscriptSegment] = []
        detected_language = "unknown"
        warnings: list[str] = list(audio.warnings)
        for chunk_index, chunk in enumerate(audio.chunks):
            if cancel is not None and cancel.is_set():
                raise TaskCancelled()
            if progress:
                base = (chunk.offset_seconds / total_duration) * 100
                progress(
                    max(1, min(99, base)), f"正在转写第 {chunk_index + 1}/{len(audio.chunks)} 段"
                )
            try:
                raw_segments, info = model.transcribe(
                    chunk.path,
                    language=selected_language,
                    beam_size=5,
                    vad_filter=True,
                    condition_on_previous_text=False,
                    word_timestamps=False,
                )
                detected_language = getattr(info, "language", None) or detected_language
                for raw in raw_segments:
                    if cancel is not None and cancel.is_set():
                        raise TaskCancelled()
                    text = (raw.text or "").strip()
                    if not text:
                        continue
                    start = float(raw.start or 0) + chunk.offset_seconds
                    end = float(raw.end or raw.start or 0) + chunk.offset_seconds
                    avg_logprob = getattr(raw, "avg_logprob", None)
                    confidence = None
                    if avg_logprob is not None:
                        try:
                            confidence = max(0.0, min(1.0, math.exp(float(avg_logprob))))
                        except (OverflowError, ValueError):
                            confidence = None
                    all_segments.append(
                        TranscriptSegment(
                            segment_id=new_id("seg"),
                            start=round(max(0.0, start), 3),
                            end=round(max(start, end), 3),
                            text=text,
                            confidence=confidence,
                            language=detected_language,
                        )
                    )
                    if progress:
                        position = min(total_duration, end)
                        progress(
                            max(2, min(99, position / total_duration * 100)),
                            "正在转写",
                        )
            except TaskCancelled:
                raise
            except AppError:
                raise
            except Exception as exc:
                logger.exception(
                    "Transcription chunk failed",
                    extra={"stage": "TRANSCRIBE", "event": "chunk_error"},
                )
                raise AppError(
                    ErrorCode.TRANSCRIPTION_FAILED,
                    f"第 {chunk_index + 1} 段音频转写失败。",
                    retryable=True,
                    details={"exception": type(exc).__name__},
                ) from exc
        all_segments.sort(key=lambda segment: (segment.start, segment.end))
        if not all_segments:
            warnings.append("未识别到语音内容；视频可能只有音乐、静音或音量过低。")
        if progress:
            progress(100, "转写完成")
        full_text = "\n".join(segment.text for segment in all_segments)
        return Transcript(
            full_text=full_text,
            segments=all_segments,
            language=detected_language,
            engine=self.name,
            engine_model=self.model_name,
            duration_seconds=audio.duration_seconds,
            warnings=warnings,
        )
