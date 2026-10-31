from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if fonts.is_dir():
        os.environ.setdefault("QT_QPA_FONTDIR", str(fonts))

from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings
from video_text_app.domain.models import AudioBundle, Transcript, TranscriptSegment
from video_text_app.infrastructure.storage.files import TaskStorage
from video_text_app.paths import build_paths


class FakeEngine:
    name = "fixture"

    def __init__(self, duration: float = 5.0) -> None:
        self.duration = duration
        self.calls = 0

    def transcribe(
        self,
        audio: AudioBundle,
        *,
        language: str = "auto",
        cancel=None,
        progress=None,
    ) -> Transcript:
        self.calls += 1
        if progress:
            progress(100, "fixture transcription")
        texts = [
            ("欢迎来到本期产品说明。", 0.0, 1.0),
            ("登录支持手机号与邮箱两种方式，验证码有效期为五分钟。", 1.0, 2.2),
            ("支付环节支持微信与支付宝，企业账户可以申请月结。", 2.2, 3.4),
            ("退款需要在下单后七天内提交，审核通过后原路退回。", 3.4, 4.7),
        ]
        segments = [
            TranscriptSegment(
                segment_id=f"seg_{index}",
                start=start,
                end=end,
                text=text,
                confidence=0.9 - index * 0.03,
                language="zh",
            )
            for index, (text, start, end) in enumerate(texts, start=1)
        ]
        return Transcript(
            full_text="\n".join(item[0] for item in texts),
            segments=segments,
            language="zh",
            engine="fixture",
            engine_model="fixture",
            duration_seconds=audio.duration_seconds or self.duration,
        )


class SlowEngine(FakeEngine):
    def __init__(self) -> None:
        super().__init__()
        self.started = False

    def transcribe(self, audio, *, language="auto", cancel=None, progress=None):
        import time

        self.started = True
        for _ in range(100):
            if cancel is not None and cancel.is_set():
                from video_text_app.domain.errors import TaskCancelled

                raise TaskCancelled()
            time.sleep(0.05)
        return super().transcribe(audio, language=language, cancel=cancel, progress=progress)


@pytest.fixture
def settings(tmp_path: Path) -> AppSettings:
    return AppSettings(
        data_root=str(tmp_path / "appdata"),
        cleanup_on_start=False,
        theme="light",
        max_video_duration_seconds=60,
        max_concurrent_tasks=2,
        attachment_chunk_chars=300,
        attachment_chunk_overlap=40,
    )


@pytest.fixture
def paths(settings: AppSettings, tmp_path: Path):
    return build_paths(settings.data_root, config_dir=tmp_path / "config")


@pytest.fixture
def storage(settings: AppSettings, paths) -> TaskStorage:
    return TaskStorage(paths, settings)


@pytest.fixture
def fake_engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def service(settings: AppSettings, paths, fake_engine):
    svc = TaskService(settings=settings, paths=paths, engine=fake_engine)
    try:
        yield svc
    finally:
        svc.shutdown(wait_seconds=2.0)


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not (os.name == "nt" or sys.platform.startswith("linux") or sys.platform == "darwin"):
        pytest.skip("unsupported platform")
    directory = tmp_path_factory.mktemp("media")
    path = directory / "sample.mp4"
    args = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=320x240:rate=10:duration=5",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=5",
        "-shortest",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        str(path),
    ]
    try:
        subprocess.run(args, check=True, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        pytest.skip(f"ffmpeg fixture generation failed: {exc}")
    return path


@pytest.fixture
def brief_txt(tmp_path: Path) -> Path:
    path = tmp_path / "brief.txt"
    path.write_text(
        "关键词：登录、支付、退款\n请为每个主题标注时间戳，并保留视频原话。\n",
        encoding="utf-8",
    )
    return path


def make_pdf(path: Path, lines: list[str]) -> Path:
    """Create a tiny, valid PDF with extractable ASCII text.

    Kept dependency-free so CI can validate the PDF parser without a PDF library.
    """

    content_lines = ["BT", "/F1 12 Tf", "72 730 Td", "14 TL"]
    for line in lines:
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content_lines.append(f"({escaped}) Tj T*")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1", errors="replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode())
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    path.write_bytes(bytes(output))
    return path


@pytest.fixture
def pdf_factory():
    return make_pdf
