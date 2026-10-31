from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.helpers import make_result, make_task

from video_text_app.domain.errors import AppError
from video_text_app.export.service import ExportService
from video_text_app.infrastructure.database.repository import Database, TaskRepository


@pytest.fixture
def export_setup(tmp_path: Path, settings, storage):
    database = Database(tmp_path / "app.db")
    database.initialize()
    repo = TaskRepository(database)
    result = make_result("task_export_01")
    task = make_task("task_export_01", result=result)
    repo.create_task(task)
    repo.save_result(result)
    repo.save_task(task)
    service = ExportService(repo, storage)
    return service, task, settings, storage


def test_exports_all_supported_formats(export_setup, tmp_path: Path) -> None:
    service, task, _settings, _storage = export_setup
    artifacts = service.export_task(
        task.task_id,
        formats=["json", "markdown", "txt", "srt", "vtt", "docx"],
        target_dir=tmp_path / "exports",
        allow_external=True,
    )
    assert len(artifacts) == 6
    paths = [Path(artifact.path) for artifact in artifacts]
    assert all(path.is_file() and path.stat().st_size > 0 for path in paths)
    json_path = next(path for path in paths if path.suffix == ".json")
    markdown_path = next(path for path in paths if path.suffix == ".markdown")
    srt_path = next(path for path in paths if path.suffix == ".srt")
    docx_path = next(path for path in paths if path.suffix == ".docx")
    assert docx_path.read_bytes().startswith(b"PK")
    parsed = json.loads(json_path.read_text(encoding="utf-8"))
    assert parsed["items"][0]["transcript"]["segments"]
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "视频相关内容提取结果" in markdown
    assert "证据" in markdown
    srt = srt_path.read_text(encoding="utf-8")
    assert "-->" in srt and "00:00:02,000" in srt


def test_export_outside_allowed_roots_requires_explicit_authorization(
    export_setup, tmp_path: Path
) -> None:
    service, task, _settings, _storage = export_setup
    outside = tmp_path / "outside"
    with pytest.raises(AppError):
        service.export_task(task.task_id, formats=["markdown"], target_dir=outside)
    artifacts = service.export_task(
        task.task_id,
        formats=["markdown"],
        target_dir=outside,
        allow_external=True,
    )
    assert Path(artifacts[0].path).is_file()


def test_export_requires_completed_result(export_setup) -> None:
    _service, _task, settings, storage = export_setup
    from tests.helpers import make_task

    from video_text_app.infrastructure.database.repository import Database, TaskRepository

    database = Database(Path(settings.data_root) / "app.db")
    database.initialize()
    repo = TaskRepository(database)
    pending = make_task("task_pending_01", status="PENDING")
    repo.create_task(pending)
    with pytest.raises(AppError):
        ExportService(repo, storage).export_task(pending.task_id)
