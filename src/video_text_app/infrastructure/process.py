"""Safe subprocess execution: argv only, no shell, timeout and cancellation."""

from __future__ import annotations

import os
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from video_text_app.domain.errors import AppError, ErrorCode, TaskCancelled
from video_text_app.domain.ports import CancelToken
from video_text_app.logging_config import sanitize_text

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


@dataclass
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    duration_seconds: float


class ProcessError(AppError):
    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode = ErrorCode.INTERNAL_ERROR,
        stderr: str = "",
        returncode: int | None = None,
    ) -> None:
        details: dict[str, object] = {"returncode": returncode}
        if stderr:
            details["stderr_tail"] = sanitize_text(stderr[-1200:])
        super().__init__(code, message, details=details)


def _reader(stream, sink: list[str], on_line: Callable[[str], None] | None) -> None:
    try:
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", errors="replace")
            sink.append(line)
            if on_line:
                try:
                    on_line(line.rstrip("\r\n"))
                except Exception:
                    pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def run_process(
    args: Sequence[str],
    *,
    timeout_seconds: float = 600,
    cancel: CancelToken | None = None,
    on_stdout_line: Callable[[str], None] | None = None,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> ProcessResult:
    if not args:
        raise ValueError("args must not be empty")
    started = time.monotonic()
    try:
        process = subprocess.Popen(
            list(args),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            shell=False,
            cwd=str(cwd) if cwd else None,
            env=env,
            creationflags=_CREATE_NO_WINDOW,
        )
    except FileNotFoundError as exc:
        raise ProcessError(
            f"找不到可执行程序：{Path(args[0]).name}。请安装或在设置中指定路径。",
            code=ErrorCode.AUDIO_EXTRACTION_FAILED,
        ) from exc
    except OSError as exc:
        raise ProcessError(f"无法启动外部程序：{exc}", code=ErrorCode.INTERNAL_ERROR) from exc

    assert process.stdout is not None and process.stderr is not None
    stdout_lines: list[str] = []
    stderr_lines: list[str] = []
    out_thread = threading.Thread(
        target=_reader, args=(process.stdout, stdout_lines, on_stdout_line), daemon=True
    )
    err_thread = threading.Thread(
        target=_reader, args=(process.stderr, stderr_lines, None), daemon=True
    )
    out_thread.start()
    err_thread.start()

    cancelled = False
    while process.poll() is None:
        if cancel is not None and cancel.is_set():
            cancelled = True
            _terminate(process)
            break
        if time.monotonic() - started > timeout_seconds:
            _terminate(process)
            raise ProcessError(
                f"处理超时（>{int(timeout_seconds)} 秒），已停止。",
                code=ErrorCode.AUDIO_EXTRACTION_FAILED,
            )
        time.sleep(0.15)

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
    out_thread.join(timeout=3)
    err_thread.join(timeout=3)
    stdout = "".join(stdout_lines)
    stderr = "".join(stderr_lines)
    duration = time.monotonic() - started

    if cancelled:
        raise TaskCancelled("任务已取消。")
    if process.returncode != 0:
        raise ProcessError(
            "外部处理程序执行失败。",
            code=ErrorCode.INTERNAL_ERROR,
            stderr=stderr,
            returncode=process.returncode,
        )
    return ProcessResult(
        returncode=process.returncode,
        stdout=stdout,
        stderr=stderr,
        duration_seconds=duration,
    )


def _terminate(process: subprocess.Popen) -> None:
    try:
        process.terminate()
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
    except OSError:
        pass
