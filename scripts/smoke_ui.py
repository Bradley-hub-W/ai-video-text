"""Render offscreen UI screenshots for manual visual inspection."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from video_text_app.application.task_service import AppContext, TaskService
from video_text_app.config import AppSettings, SettingsStore
from video_text_app.domain.models import AudioBundle, Transcript, TranscriptSegment
from video_text_app.paths import build_paths
from video_text_app.ui.main_window import MainWindow
from video_text_app.ui.pages.result_reader import ResultReaderDialog
from video_text_app.ui.pages.task_detail import TaskDetailDialog
from video_text_app.ui.theme.theme import apply_initial_theme


class FakeEngine:
    name = "fixture"

    def transcribe(self, audio: AudioBundle, *, language="auto", cancel=None, progress=None):
        if progress:
            progress(100, "fixture")
        return Transcript(
            full_text=(
                "欢迎来到本期产品说明。登录支持手机号与邮箱两种方式，验证码有效期为五分钟。"
                "支付环节支持微信与支付宝，企业账户可以申请月结。退款需要在下单后七天内提交，"
                "审核通过后原路退回。最后提醒大家关注账号安全，不要向任何人透露验证码。"
            ),
            segments=[
                TranscriptSegment(
                    segment_id="s1",
                    start=0.0,
                    end=4.2,
                    text="欢迎来到本期产品说明。",
                    confidence=0.91,
                ),
                TranscriptSegment(
                    segment_id="s2",
                    start=4.2,
                    end=12.6,
                    text="登录支持手机号与邮箱两种方式，验证码有效期为五分钟。",
                    confidence=0.88,
                ),
                TranscriptSegment(
                    segment_id="s3",
                    start=12.6,
                    end=21.4,
                    text="支付环节支持微信与支付宝，企业账户可以申请月结。",
                    confidence=0.84,
                ),
                TranscriptSegment(
                    segment_id="s4",
                    start=21.4,
                    end=31.8,
                    text="退款需要在下单后七天内提交，审核通过后原路退回。",
                    confidence=0.79,
                ),
                TranscriptSegment(
                    segment_id="s5",
                    start=31.8,
                    end=38.0,
                    text="最后提醒大家关注账号安全，不要向任何人透露验证码。",
                    confidence=0.9,
                ),
            ],
            language="zh",
            engine="fixture",
            engine_model="fixture",
            duration_seconds=audio.duration_seconds,
        )


def make_video(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x240:rate=10:duration=40",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=40",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )


def main() -> None:
    output = Path(__file__).resolve().parent.parent / "data" / "screenshots"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="video-text-ui-") as temp:
        root = Path(temp)
        settings = AppSettings(
            data_root=str(root / "app"),
            cleanup_on_start=False,
            theme="light",
            max_video_duration_seconds=60,
        )
        paths = build_paths(settings.data_root, root / "config")
        store = SettingsStore(root / "config")
        store.save(settings)
        app = QApplication([])
        theme = apply_initial_theme(app, "light")
        service = TaskService(settings=settings, paths=paths, engine=FakeEngine())
        note = root / "产品需求.txt"
        note.write_text("关键词：登录、支付、退款\n请对每个主题引用时间戳。", encoding="utf-8")
        video = root / "sample.mp4"
        make_video(video)
        task = service.create_task(
            {
                "local_video_paths": [str(video)],
                "attachment_paths": [str(note)],
                "task_instruction": "只提取与登录、支付和退款有关的内容，按主题整理并引用时间戳。",
                "output_formats": ["json", "markdown", "srt"],
                "options": {"output_mode": "custom"},
            }
        )
        finished = service.wait_for_task(task.task_id, timeout=60)
        pending = service.create_task(
            {
                "local_video_paths": [str(video)],
                "task_instruction": "提取适合短视频脚本的三个观点。",
                "output_formats": ["markdown"],
            },
            start=False,
        )
        theme = apply_initial_theme(app, "light")
        context = AppContext(settings=settings, paths=paths, settings_store=store, service=service)
        window = MainWindow(context, theme)
        window.resize(1440, 900)
        window.show()
        app.processEvents()
        window.grab().save(str(output / "new-task-light.png"))
        window.set_page(1)
        window.tasks_page.refresh()
        app.processEvents()
        window.grab().save(str(output / "tasks-light.png"))
        window.set_page(2)
        window.library_page.refresh()
        app.processEvents()
        window.grab().save(str(output / "library-light.png"))
        window.set_page(3)
        app.processEvents()
        window.grab().save(str(output / "settings-light.png"))
        window.set_page(4)
        app.processEvents()
        window.grab().save(str(output / "help-light.png"))
        detail = TaskDetailDialog(service, finished.task_id, window)
        detail.resize(880, 780)
        detail.show()
        app.processEvents()
        detail.grab().save(str(output / "task-detail-light.png"))
        reader = ResultReaderDialog(service, finished.task_id, theme, window)
        reader.resize(1400, 880)
        reader.show()
        app.processEvents()
        reader.grab().save(str(output / "reader-light.png"))
        theme.apply("dark")
        app.processEvents()
        reader.grab().save(str(output / "reader-dark.png"))
        window.set_page(3)
        app.processEvents()
        window.grab().save(str(output / "settings-dark.png"))
        window.set_page(1)
        window.tasks_page.refresh()
        app.processEvents()
        window.grab().save(str(output / "tasks-dark.png"))
        app.processEvents()
        print("status", finished.status.value, "pending", pending.status.value)
        print("saved", sorted(path.name for path in output.glob("*.png")))
        detail.close()
        reader.close()
        window.hide()
        service.shutdown(wait_seconds=1)
        if finished.status.value != "COMPLETED":
            raise SystemExit("UI smoke failed: completed task is not completed.")
        print("Script completed successfully, no errors.")


if __name__ == "__main__":
    main()
