"""Manual core smoke test with a generated video and a deterministic fake engine.

Usage: python scripts/smoke_core.py
This does not download a model. It validates the full local pipeline, SQLite,
attachments, analysis, exports and cancellation-free completion.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings
from video_text_app.domain.models import AudioBundle, Transcript, TranscriptSegment


class FakeEngine:
    name = "fixture"

    def transcribe(self, audio: AudioBundle, *, language="auto", cancel=None, progress=None):
        if progress:
            progress(100, "fixture")
        return Transcript(
            full_text="欢迎收看。今天介绍登录和支付流程。退款需要联系客服。",
            segments=[
                TranscriptSegment(
                    segment_id="s1", start=0.0, end=1.0, text="欢迎收看。", confidence=0.8
                ),
                TranscriptSegment(
                    segment_id="s2",
                    start=1.0,
                    end=2.0,
                    text="今天介绍登录和支付流程。",
                    confidence=0.8,
                ),
                TranscriptSegment(
                    segment_id="s3", start=2.0, end=3.0, text="退款需要联系客服。", confidence=0.8
                ),
            ],
            language="zh",
            engine="fixture",
            engine_model="fixture",
            duration_seconds=audio.duration_seconds,
        )


def make_video(path: Path) -> None:
    args = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x240:rate=10",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=3",
        "-shortest",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(path),
    ]
    subprocess.run(args, check=True)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="video-text-smoke-") as temp:
        root = Path(temp)
        video = root / "sample.mp4"
        make_video(video)
        note = root / "brief.txt"
        note.write_text("关键词：登录、支付、退款\n请对每个主题标注时间戳。", encoding="utf-8")
        settings = AppSettings(
            data_root=str(root / "app"), cleanup_on_start=False, max_video_duration_seconds=60
        )
        from video_text_app.paths import build_paths

        paths = build_paths(settings.data_root)
        service = TaskService(settings=settings, paths=paths, engine=FakeEngine())
        task = service.create_task(
            {
                "local_video_paths": [str(video)],
                "attachment_paths": [str(note)],
                "task_instruction": "只提取与登录、支付和退款有关的内容，引用时间戳。",
                "output_formats": ["json", "markdown", "srt"],
            }
        )
        finished = service.wait_for_task(task.task_id, timeout=30)
        print("status:", finished.status.value, "progress:", finished.progress)
        print("errors:", [error.model_dump() for error in finished.errors])
        print("warnings:", finished.warnings)
        if finished.result:
            print("result warnings:", finished.result.warnings)
            for item in finished.result.items:
                print("item:", item.status.value, item.source.title, item.source.duration_seconds)
                for finding in item.related_content:
                    print("  finding:", finding.topic, finding.status.value, len(finding.evidence))
            print("exports:", [artifact.path for artifact in service.get_exports(finished.task_id)])
        else:
            print("NO RESULT", finished.error)
        service.shutdown()
        if finished.status.value != "COMPLETED" or finished.errors or finished.result is None:
            raise SystemExit("Smoke test failed: task did not complete successfully.")
        print("Script completed successfully, no errors.")


if __name__ == "__main__":
    main()
