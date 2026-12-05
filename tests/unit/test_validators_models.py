from __future__ import annotations

import pytest
from pydantic import ValidationError

from video_text_app.domain.errors import AppError
from video_text_app.domain.models import ExtractionOptions, ExtractionRequest
from video_text_app.domain.states import OutputMode
from video_text_app.domain.validators import (
    detect_platform,
    validate_http_url,
    validate_language_code,
)


def test_valid_http_urls() -> None:
    assert (
        validate_http_url("https://www.youtube.com/watch?v=abc")
        == "https://www.youtube.com/watch?v=abc"
    )
    assert validate_http_url("  https://example.com/a.mp4  ") == "https://example.com/a.mp4"


@pytest.mark.parametrize(
    "url",
    [
        "",
        "ftp://example.com/video.mp4",
        "javascript:alert(1)",
        "https://user:pass@example.com/video",
        "http://localhost/video.mp4",
        "http://127.0.0.1/video.mp4",
        "http://[::1]/video.mp4",
        "https://example.com/a b",
    ],
)
def test_invalid_urls(url: str) -> None:
    with pytest.raises(AppError):
        validate_http_url(url)


@pytest.mark.parametrize(
    ("url", "platform"),
    [
        ("https://youtu.be/xyz", "youtube"),
        ("https://www.youtube.com/watch?v=xyz", "youtube"),
        ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili"),
        ("https://b23.tv/xyz", "bilibili"),
        ("https://v.douyin.com/xyz", "douyin"),
        ("https://www.kuaishou.com/short-video/1", "kuaishou"),
        ("https://www.ixigua.com/123", "xigua"),
        ("https://www.xiaohongshu.com/explore/1", "xiaohongshu"),
        ("https://cdn.example.com/video.mp4", "direct_file"),
        ("https://example.com/page", "unknown"),
    ],
)
def test_detect_platform(url: str, platform: str) -> None:
    assert detect_platform(url).value == platform


def test_language_codes() -> None:
    assert validate_language_code("auto") == "auto"
    assert validate_language_code("zh") == "zh"
    assert validate_language_code("en-US") == "en-US"
    with pytest.raises(AppError):
        validate_language_code("not a language")


def test_request_defaults_and_effective_mode() -> None:
    request = ExtractionRequest(local_video_paths=["C:/media/a.mp4"])
    assert request.effective_output_mode is OutputMode.SUMMARY
    instructed = ExtractionRequest(
        local_video_paths=["C:/media/a.mp4"],
        task_instruction="只提取与退款有关的内容",
    )
    assert instructed.effective_output_mode is OutputMode.CUSTOM
    explicit = instructed.model_copy(
        update={"options": ExtractionOptions(output_mode=OutputMode.QA)}
    )
    assert explicit.effective_output_mode is OutputMode.QA
    no_summary = ExtractionRequest(
        local_video_paths=["C:/media/a.mp4"],
        options=ExtractionOptions(summarize=False),
    )
    assert no_summary.effective_output_mode is OutputMode.TRANSCRIPT


def test_request_requires_source() -> None:
    with pytest.raises(ValidationError):
        ExtractionRequest(task_instruction="no source")


def test_request_deduplicates_sources() -> None:
    request = ExtractionRequest(
        video_urls=["https://example.com/a", "https://example.com/a"],
        local_video_paths=["C:/a.mp4", "C:/a.mp4"],
    )
    assert len(request.video_urls) == 1
    assert len(request.local_video_paths) == 1


def test_request_rejects_unsupported_attachment() -> None:
    with pytest.raises(AppError):
        ExtractionRequest(
            local_video_paths=["C:/a.mp4"],
            attachment_paths=["C:/a.exe"],
        )


def test_request_rejects_empty_formats() -> None:
    with pytest.raises(ValidationError):
        ExtractionRequest(local_video_paths=["C:/a.mp4"], output_formats=[])


def test_translate_language_validation() -> None:
    with pytest.raises(AppError):
        ExtractionOptions(translate_to="???")
