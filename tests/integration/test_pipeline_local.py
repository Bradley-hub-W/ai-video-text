from __future__ import annotations

import shutil
import time
from pathlib import Path

from tests.conftest import SlowEngine

from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings
from video_text_app.domain.states import StageStatus, TaskStatus
from video_text_app.paths import build_paths


def _payload(video: Path, brief: Path | None = None) -> dict:
    payload = {
        "local_video_paths": [str(video)],
        "task_instruction": "只提取与登录、支付和退款有关的内容，按主题整理并引用时间戳。",
        "output_formats": ["json", "markdown", "srt"],
        "options": {"output_mode": "custom", "max_duration_seconds": 60},
    }
    if brief is not None:
        payload["attachment_paths"] = [str(brief)]
    return payload


def test_local_pipeline_end_to_end(service, sample_video: Path, brief_txt: Path) -> None:
    task = service.create_task(_payload(sample_video, brief_txt))
    finished = service.wait_for_task(task.task_id, timeout=90)
    assert finished.status is TaskStatus.COMPLETED, finished.error
    assert finished.result is not None
    assert finished.result.items
    item = finished.result.items[0]
    assert item.transcript is not None
    assert len(item.transcript.segments) >= 4
    topics = {finding.topic for finding in item.related_content}
    assert {"登录", "支付", "退款"}.issubset(topics)
    segment_by_id = {segment.segment_id: segment for segment in item.transcript.segments}
    for finding in item.related_content:
        for evidence in finding.evidence:
            if evidence.segment_id:
                assert evidence.quote == segment_by_id[evidence.segment_id].text
    assert all(stage.status is StageStatus.SUCCEEDED for stage in finished.stages)
    artifacts = service.get_exports(finished.task_id)
    assert len(artifacts) >= 3
    assert all(Path(artifact.path).is_file() for artifact in artifacts)

    segment = item.transcript.segments[1]
    updated = service.update_segment(
        finished.task_id, item.index, segment.segment_id, text="用户修订后的登录说明。"
    )
    refreshed = updated.result.items[0].transcript
    assert refreshed is not None
    assert "用户修订后的登录说明。" in refreshed.full_text
    edited = next(entry for entry in refreshed.segments if entry.segment_id == segment.segment_id)
    assert edited.edited is True
    assert edited.original_text == segment.text


def test_multiple_local_videos(service, sample_video: Path, tmp_path: Path) -> None:
    second = tmp_path / "sample2.mp4"
    shutil.copy2(sample_video, second)
    task = service.create_task(
        {
            "local_video_paths": [str(sample_video), str(second)],
            "task_instruction": "提取登录和支付内容",
            "output_formats": ["json", "srt"],
            "options": {"output_mode": "custom"},
        }
    )
    finished = service.wait_for_task(task.task_id, timeout=120)
    assert finished.status is TaskStatus.COMPLETED, finished.error
    assert finished.result is not None
    assert len(finished.result.items) == 2
    assert all(item.transcript is not None for item in finished.result.items)
    assert service.engine.calls == 2
    subtitles = [
        artifact
        for artifact in service.get_exports(finished.task_id)
        if artifact.format.value == "srt"
    ]
    assert len(subtitles) == 2


def test_cancel_running_task(settings: AppSettings, tmp_path: Path, sample_video: Path) -> None:
    cancellation_settings = settings.model_copy(
        update={"data_root": str(tmp_path / "cancel-appdata")}
    )
    paths = build_paths(cancellation_settings.data_root, config_dir=tmp_path / "cancel-config")
    engine = SlowEngine()
    service = TaskService(settings=cancellation_settings, paths=paths, engine=engine)
    try:
        task = service.create_task(_payload(sample_video))
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            current = service.get_task(task.task_id)
            if current.status is TaskStatus.TRANSCRIBING and engine.started:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("task did not reach transcription")
        service.cancel_task(task.task_id)
        finished = service.wait_for_task(task.task_id, timeout=30)
        assert finished.status is TaskStatus.CANCELLED
        assert any(stage.status is StageStatus.CANCELLED for stage in finished.stages)
    finally:
        service.shutdown(wait_seconds=2)


def test_retry_reuses_transcript_checkpoint(
    service, sample_video: Path, tmp_path: Path, pdf_factory
) -> None:
    bad_pdf = tmp_path / "brief.pdf"
    bad_pdf.write_bytes(b"not a pdf")
    task = service.create_task(_payload(sample_video, bad_pdf))
    failed = service.wait_for_task(task.task_id, timeout=90)
    assert failed.status is TaskStatus.FAILED
    assert service.engine.calls == 1
    pdf_factory(bad_pdf, ["Login and refund policy", "Refund requires an order number."])
    retried = service.retry_task(task.task_id)
    assert retried.status is TaskStatus.PENDING
    finished = service.wait_for_task(task.task_id, timeout=90)
    assert finished.status is TaskStatus.COMPLETED, finished.error
    assert service.engine.calls == 1
    assert finished.result is not None
