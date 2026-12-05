from __future__ import annotations

import pytest

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError
from video_text_app.domain.states import Platform
from video_text_app.infrastructure.adapters.direct import DirectFileAdapter
from video_text_app.infrastructure.adapters.registry import AdapterRegistry
from video_text_app.infrastructure.adapters.ytdlp import map_ytdlp_error


def test_registry_selects_platform_adapters(settings: AppSettings) -> None:
    registry = AdapterRegistry(settings)
    assert registry.for_url("https://youtu.be/abc").name == "youtube"
    assert registry.for_url("https://www.bilibili.com/video/BV1xx411c7mD").name == "bilibili"
    assert registry.for_url("https://v.douyin.com/abc").name == "douyin"
    assert registry.for_url("https://www.kuaishou.com/short-video/1").name == "kuaishou"
    assert registry.for_url("https://www.ixigua.com/1").name == "xigua"
    assert registry.for_url("https://www.xiaohongshu.com/explore/1").name == "xiaohongshu"
    assert registry.for_url("https://cdn.example.com/a.mp4").name == "direct_file"
    assert registry.for_url("https://example.com/page").name == "generic"


def test_direct_adapter_rejects_local_network(settings: AppSettings) -> None:
    adapter = DirectFileAdapter(settings)
    with pytest.raises(AppError):
        adapter.resolve("http://127.0.0.1/video.mp4")
    with pytest.raises(AppError):
        adapter.resolve("http://localhost/video.mp4")


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ("Sign in to confirm your age", "PLATFORM_RESTRICTED"),
        ("This video is unavailable", "VIDEO_NOT_FOUND"),
        ("Unsupported URL", "UNSUPPORTED_PLATFORM"),
        ("HTTP Error 503: Service Unavailable", "DOWNLOAD_FAILED"),
        ("Connection timed out", "DOWNLOAD_FAILED"),
    ],
)
def test_error_mapping(message: str, code: str) -> None:
    error = map_ytdlp_error(RuntimeError(message), Platform.YOUTUBE)
    assert error.code.value == code
