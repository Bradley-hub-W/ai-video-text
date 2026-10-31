from __future__ import annotations

from itertools import pairwise

import pytest

from video_text_app.domain.errors import AppError
from video_text_app.domain.states import (
    OutputMode,
    StageName,
    TaskStatus,
    can_transition,
    require_transition,
)


def test_happy_path_state_machine() -> None:
    chain = [
        TaskStatus.PENDING,
        TaskStatus.VALIDATING,
        TaskStatus.RESOLVING,
        TaskStatus.DOWNLOADING,
        TaskStatus.MEDIA_READY,
        TaskStatus.TRANSCRIBING,
        TaskStatus.ENRICHING,
        TaskStatus.GENERATING,
        TaskStatus.COMPLETED,
    ]
    for current, target in pairwise(chain):
        assert can_transition(current, target)
        require_transition(current, target)


def test_failed_and_cancelled_paths() -> None:
    assert can_transition(TaskStatus.PENDING, TaskStatus.FAILED)
    assert can_transition(TaskStatus.TRANSCRIBING, TaskStatus.CANCELLED)
    assert can_transition(TaskStatus.FAILED, TaskStatus.PENDING)
    assert not can_transition(TaskStatus.COMPLETED, TaskStatus.PENDING)
    with pytest.raises(AppError):
        require_transition(TaskStatus.COMPLETED, TaskStatus.PENDING)


def test_stage_and_mode_values() -> None:
    assert StageName.VALIDATE.value == "VALIDATE"
    assert OutputMode.KEYWORD_EXTRACT.value == "keyword_extract"
