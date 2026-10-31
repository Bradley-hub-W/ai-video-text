from __future__ import annotations

from pathlib import Path

from tests.helpers import make_result, make_task

from video_text_app.domain.models import TaskFilter
from video_text_app.domain.states import TaskStatus
from video_text_app.infrastructure.database.repository import Database, TaskRepository


def _repository(tmp_path: Path) -> TaskRepository:
    database = Database(tmp_path / "app.db")
    database.initialize()
    return TaskRepository(database)


def test_create_list_and_update(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    task = make_task()
    repo.create_task(task)
    loaded = repo.get_task(task.task_id)
    assert loaded.status is TaskStatus.COMPLETED
    assert len(loaded.stages) == 8
    assert repo.list_tasks(TaskFilter(query="登录"))[0].task_id == task.task_id
    repo.rename_task(task.task_id, "新名称")
    assert repo.get_task(task.task_id).name == "新名称"


def test_result_and_segment_edits(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    result = make_result()
    task = make_task(result=result)
    repo.create_task(task)
    repo.save_result(result)
    loaded = repo.get_task(task.task_id)
    assert loaded.result is not None
    segment = repo.update_segment(task.task_id, 1, "s2", text="登录支持邮箱。")
    assert segment.text == "登录支持邮箱。"
    assert segment.original_text == "登录支持邮箱和手机号，退款需要订单号。"
    assert segment.edited is True
    highlighted = repo.update_segment(task.task_id, 1, "s2", is_highlight=True)
    assert highlighted.is_highlight is True


def test_delete_and_retention(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    task = make_task()
    repo.create_task(task)
    repo.delete_task(task.task_id)
    assert repo.list_tasks() == []

    old = make_task(task_id="task_old_0001")
    repo.create_task(old)
    with repo.db.connection() as conn:
        conn.execute(
            "UPDATE tasks SET created_at = ? WHERE task_id = ?",
            ("2020-01-01T00:00:00+00:00", old.task_id),
        )
    assert old.task_id in repo.expired_task_ids(7)


def test_mark_interrupted(tmp_path: Path) -> None:
    repo = _repository(tmp_path)
    active = make_task(task_id="task_active_001", status=TaskStatus.TRANSCRIBING)
    repo.create_task(active)
    interrupted = repo.mark_interrupted_tasks()
    assert active.task_id in interrupted
    loaded = repo.get_task(active.task_id)
    assert loaded.status is TaskStatus.FAILED
    assert loaded.error is not None


def test_export_artifacts(tmp_path: Path) -> None:
    from video_text_app.domain.models import ExportArtifact

    repo = _repository(tmp_path)
    task = make_task(task_id="task_export_01")
    repo.create_task(task)
    artifact = ExportArtifact(
        task_id=task.task_id,
        format="markdown",
        path=str(tmp_path / "result.md"),
    )
    repo.save_export(artifact)
    assert repo.list_exports(task.task_id)[0].format.value == "markdown"
