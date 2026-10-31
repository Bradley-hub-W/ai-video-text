from __future__ import annotations

import sys
import threading

import pytest

from video_text_app.domain.errors import TaskCancelled
from video_text_app.infrastructure.process import ProcessError, run_process


def test_run_process_captures_stdout() -> None:
    result = run_process([sys.executable, "-c", "print('hello')"], timeout_seconds=20)
    assert result.returncode == 0
    assert "hello" in result.stdout


def test_run_process_honors_cancel() -> None:
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(TaskCancelled):
        run_process(
            [sys.executable, "-c", "import time; time.sleep(5)"],
            timeout_seconds=20,
            cancel=cancel,
        )


def test_run_process_timeout() -> None:
    with pytest.raises(ProcessError):
        run_process([sys.executable, "-c", "import time; time.sleep(5)"], timeout_seconds=0.5)
