"""Process-isolated transcription worker.

Invoked with a JSON job file; streams JSON progress lines on stdout and writes a
single result file atomically. This keeps model memory and CPU/GPU work out of the
UI process, so a crashed model cannot take down the desktop application.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from video_text_app.domain.errors import AppError, ErrorCode, TaskCancelled
from video_text_app.domain.models import AudioBundle
from video_text_app.infrastructure.transcription.faster_whisper import FasterWhisperEngine
from video_text_app.utils import atomic_write_json


def _emit(payload: dict) -> None:
    try:
        stream = sys.stdout or sys.__stdout__
        if stream is None:
            return
        stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        stream.flush()
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI Video Text transcription worker")
    parser.add_argument("--job", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    job_path = Path(args.job)
    output_path = Path(args.out)
    try:
        job = json.loads(job_path.read_text(encoding="utf-8"))
        audio = AudioBundle.model_validate(job["audio"])
        options = job.get("options") or {}
        engine = FasterWhisperEngine(
            model_name=options.get("model", "small"),
            device=options.get("device", "auto"),
            compute_type=options.get("compute_type", "int8"),
            download_root=Path(options["download_root"]) if options.get("download_root") else None,
        )
        _emit({"type": "progress", "value": 1, "message": "正在加载语音模型"})
        result = engine.transcribe(
            audio,
            language=options.get("language", "auto"),
            progress=lambda value, message="": _emit(
                {"type": "progress", "value": value, "message": message}
            ),
        )
        atomic_write_json(
            output_path, {"status": "ok", "transcript": result.model_dump(mode="json")}
        )
        _emit({"type": "progress", "value": 100, "message": "转写完成"})
        return 0
    except TaskCancelled as exc:
        atomic_write_json(
            output_path,
            {"status": "cancelled", "error": exc.to_dict()},
        )
        _emit({"type": "error", "message": exc.message})
        return 2
    except AppError as exc:
        atomic_write_json(output_path, {"status": "error", "error": exc.to_dict()})
        _emit({"type": "error", "message": exc.message, "code": exc.code.value})
        return 0
    except Exception as exc:
        atomic_write_json(
            output_path,
            {
                "status": "error",
                "error": {
                    "code": ErrorCode.INTERNAL_ERROR.value,
                    "message": "转写进程发生未预期错误。",
                    "exception": type(exc).__name__,
                },
            },
        )
        try:
            stream = sys.stderr or sys.__stderr__
            if stream is not None:
                stream.write(traceback.format_exc())
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
