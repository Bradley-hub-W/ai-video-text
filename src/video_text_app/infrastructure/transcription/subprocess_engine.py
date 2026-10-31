"""Parent-side wrapper that runs transcription in a separate Python process."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError, ErrorCode, TaskCancelled
from video_text_app.domain.models import AudioBundle, Transcript
from video_text_app.domain.ports import CancelToken, ProgressReporter
from video_text_app.infrastructure.process import ProcessError, run_process
from video_text_app.utils import atomic_write_json


def worker_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--transcribe-worker"]
    return [sys.executable, "-m", "video_text_app.workers.transcribe_worker"]


class SubprocessTranscriptionEngine:
    """Runs :class:`FasterWhisperEngine` out of process with a hard timeout."""

    name = "faster-whisper"

    def __init__(self, settings: AppSettings, model_root: Path) -> None:
        self.settings = settings
        self.model_root = model_root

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
        job = {
            "audio": audio.model_dump(mode="json"),
            "options": {
                "model": self.settings.whisper_model,
                "device": self.settings.whisper_device,
                "compute_type": self.settings.whisper_compute_type,
                "download_root": str(self.model_root),
                "language": language,
            },
        }
        with tempfile.TemporaryDirectory(
            prefix="vtt-transcribe-", dir=self._work_dir(audio)
        ) as temp:
            temp_dir = Path(temp)
            job_path = temp_dir / "job.json"
            out_path = temp_dir / "result.json"
            atomic_write_json(job_path, job)
            command = [*worker_command(), "--job", str(job_path), "--out", str(out_path)]
            timeout = min(8 * 3600, max(900, int(audio.duration_seconds * 2.5) + 900))

            def on_line(line: str) -> None:
                try:
                    payload = json.loads(line)
                except ValueError:
                    return
                if payload.get("type") == "progress" and progress:
                    progress(
                        float(payload.get("value") or 0),
                        str(payload.get("message") or ""),
                    )

            try:
                run_process(
                    command,
                    timeout_seconds=timeout,
                    cancel=cancel,
                    on_stdout_line=on_line,
                )
            except TaskCancelled:
                raise
            except ProcessError as exc:
                payload = _read_result(out_path)
                if payload:
                    self._raise_from_payload(payload)
                raise AppError(
                    ErrorCode.TRANSCRIPTION_FAILED,
                    "转写进程异常退出。",
                    retryable=True,
                    details=exc.details,
                ) from exc
            except OSError as exc:
                raise AppError(
                    ErrorCode.TRANSCRIPTION_FAILED,
                    "无法启动转写进程。",
                    retryable=True,
                    details={"exception": type(exc).__name__},
                ) from exc
            payload = _read_result(out_path)
            if not payload:
                raise AppError(
                    ErrorCode.TRANSCRIPTION_FAILED,
                    "转写进程没有返回结果。",
                    retryable=True,
                )
            self._raise_from_payload(payload)
            transcript = Transcript.model_validate(payload["transcript"])
            if progress:
                progress(100, "转写完成")
            return transcript

    def _work_dir(self, audio: AudioBundle) -> Path | None:
        try:
            parent = Path(audio.chunks[0].path).parent
            return parent if parent.is_dir() else None
        except (IndexError, OSError):
            return None

    @staticmethod
    def _raise_from_payload(payload: dict) -> None:
        status = payload.get("status")
        if status == "ok":
            return
        if status == "cancelled":
            raise TaskCancelled()
        error = payload.get("error") or {}
        try:
            code = ErrorCode(error.get("code", ErrorCode.TRANSCRIPTION_FAILED.value))
        except ValueError:
            code = ErrorCode.TRANSCRIPTION_FAILED
        raise AppError(
            code,
            str(error.get("message") or "语音识别失败。"),
            retryable=bool(error.get("retryable", True)),
            details=error.get("details") or {},
        )


def _read_result(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None
