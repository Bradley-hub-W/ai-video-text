from __future__ import annotations

from datetime import UTC, datetime

from video_text_app.domain.models import (
    Evidence,
    ExtractionRequest,
    Finding,
    FindingStatus,
    SourceInfo,
    SourceItem,
    TaskRecord,
    TaskResult,
    Transcript,
    TranscriptSegment,
)
from video_text_app.domain.states import Platform, TaskStatus


def make_transcript() -> Transcript:
    segments = [
        TranscriptSegment(segment_id="s1", start=0.0, end=2.0, text="欢迎收看。"),
        TranscriptSegment(
            segment_id="s2",
            start=2.0,
            end=6.0,
            text="登录支持邮箱和手机号，退款需要订单号。",
            confidence=0.9,
        ),
    ]
    return Transcript(
        full_text="\n".join(segment.text for segment in segments),
        segments=segments,
        language="zh",
        engine="fixture",
        engine_model="fixture",
        duration_seconds=6,
    )


def make_result(task_id: str = "task_test_0001") -> TaskResult:
    now = datetime.now(UTC)
    transcript = make_transcript()
    finding = Finding(
        finding_id="find_1",
        topic="登录与退款",
        summary="视频原话：登录支持邮箱和手机号，退款需要订单号。",
        evidence=[
            Evidence(
                segment_id="s2",
                start=2.0,
                end=6.0,
                quote="登录支持邮箱和手机号，退款需要订单号。",
            )
        ],
        status=FindingStatus.FOUND,
        category="keyword_extract",
    )
    item = SourceItem(
        index=1,
        source=SourceInfo(
            index=1,
            kind="local",
            local_path="C:/media/sample.mp4",
            platform=Platform.LOCAL_FILE,
            title="示例视频",
            duration_seconds=6,
        ),
        transcript=transcript,
        related_content=[finding],
    )
    return TaskResult(
        task_id=task_id,
        status=TaskStatus.COMPLETED,
        created_at=now,
        completed_at=now,
        items=[item],
        warnings=[],
    )


def make_task(
    task_id: str = "task_test_0001",
    *,
    result: TaskResult | None = None,
    status: TaskStatus = TaskStatus.COMPLETED,
    instruction: str = "提取登录与退款",
) -> TaskRecord:
    now = datetime.now(UTC)
    request = ExtractionRequest(
        local_video_paths=["C:/media/sample.mp4"],
        task_instruction=instruction,
        output_formats=["json", "markdown", "txt", "srt", "vtt"],
    )
    return TaskRecord(
        task_id=task_id,
        name="示例任务",
        status=status,
        progress=100 if status is TaskStatus.COMPLETED else 0,
        request=request,
        created_at=now,
        updated_at=now,
        finished_at=now if status is TaskStatus.COMPLETED else None,
        result=result,
        stages=[],
    )
