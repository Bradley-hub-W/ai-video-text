from __future__ import annotations

from pathlib import Path

from tests.conftest import FakeEngine

from video_text_app.api import VideoTextClient
from video_text_app.integrations.ai_skill.skill import ExtractionSkill


def test_python_api_and_skill(settings, paths, sample_video: Path, brief_txt: Path) -> None:
    engine = FakeEngine()
    client = VideoTextClient(settings=settings, paths=paths, engine=engine)
    try:
        task = client.create_and_wait(
            {
                "local_video_paths": [str(sample_video)],
                "attachment_paths": [str(brief_txt)],
                "task_instruction": "提取与退款有关的内容",
                "output_formats": ["markdown", "json"],
                "options": {"output_mode": "custom"},
            },
            timeout=90,
        )
        assert task.result is not None
        result = client.get_result(task.task_id)
        assert result is not None
        artifacts = client.export_result(task.task_id, formats=["markdown"])
        assert artifacts and Path(artifacts[0].path).is_file()

        skill = ExtractionSkill(client)
        created = skill.create_extraction_task(
            local_video_paths=[str(sample_video)],
            task_instruction="提取登录相关内容",
            output_formats=["markdown"],
        )
        assert created["ok"] is True
        client.wait_for_task(created["task_id"], timeout=90)
        status = skill.get_extraction_task(created["task_id"])
        assert status["ok"] is True
        final = skill.get_extraction_result(created["task_id"])
        assert final["ok"] is True
        assert final["result"] is not None
    finally:
        client.close()
