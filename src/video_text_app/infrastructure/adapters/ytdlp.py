"""yt-dlp based public-page adapters.

The adapters deliberately pass no cookies, credentials or impersonation settings.
When a platform demands login, CAPTCHA, DRM or another access control, the request
is stopped and reported as PLATFORM_RESTRICTED.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from video_text_app.domain.errors import AppError, ErrorCode, TaskCancelled
from video_text_app.domain.models import DownloadedVideo, VideoMetadata
from video_text_app.domain.ports import CancelToken, ProgressReporter
from video_text_app.domain.states import Platform
from video_text_app.domain.validators import (
    detect_platform,
    validate_http_url,
    validate_public_hostname,
)
from video_text_app.infrastructure.adapters.base import BaseAdapter, check_cancelled
from video_text_app.logging_config import sanitize_text
from video_text_app.utils import sha256_file

_RESTRICTED_PATTERNS = (
    "sign in",
    "log in",
    "login",
    "captcha",
    "verify you are human",
    "confirm your age",
    "age-restricted",
    "age restricted",
    "private video",
    "members-only",
    "member only",
    "cookies",
    "authentication",
    "not available in your country",
    "geo restricted",
    "drm",
    "付费",
    "登录",
    "验证码",
)
_NOT_FOUND_PATTERNS = (
    "video unavailable",
    "video is unavailable",
    "is not available",
    "does not exist",
    "has been removed",
    "deleted",
    "not found",
    "404",
    "作品不存在",
    "视频不存在",
)
_UNSUPPORTED_PATTERNS = ("unsupported url", "no suitable extractor", "not a valid url")
_NETWORK_PATTERNS = (
    "timed out",
    "timeout",
    "connection",
    "network",
    "temporary failure",
    "http error 5",
    "429",
    "rate limit",
    "too many requests",
    "read timed out",
)


def map_ytdlp_error(exc: BaseException, platform: Platform) -> AppError:
    text = sanitize_text(str(exc)).lower()
    reason = sanitize_text(str(exc))[:500]
    if isinstance(exc, TaskCancelled):
        return exc
    if any(pattern in text for pattern in _RESTRICTED_PATTERNS):
        return AppError(
            ErrorCode.PLATFORM_RESTRICTED,
            "平台要求登录、验证码或其他访问限制。本软件不会绕过访问控制。",
            retryable=False,
            details={"reason": reason, "platform": platform.value},
        )
    if "geo" in text or "region" in text:
        return AppError(
            ErrorCode.PLATFORM_RESTRICTED,
            "该视频受地区限制，无法直接处理。",
            retryable=False,
            details={"reason": reason, "platform": platform.value},
        )
    if any(pattern in text for pattern in _NOT_FOUND_PATTERNS):
        return AppError(
            ErrorCode.VIDEO_NOT_FOUND,
            "视频不存在、已删除或当前不可见。",
            retryable=False,
            details={"reason": reason, "platform": platform.value},
        )
    if any(pattern in text for pattern in _UNSUPPORTED_PATTERNS):
        return AppError(
            ErrorCode.UNSUPPORTED_PLATFORM,
            "无法识别该链接对应的视频。可改用本地视频文件。",
            retryable=False,
            details={"reason": reason, "platform": platform.value},
        )
    if any(pattern in text for pattern in _NETWORK_PATTERNS):
        return AppError(
            ErrorCode.DOWNLOAD_FAILED,
            "网络或平台限流导致下载失败，请稍后重试。",
            retryable=True,
            details={"reason": reason, "platform": platform.value},
        )
    return AppError(
        ErrorCode.DOWNLOAD_FAILED,
        "视频解析或下载失败。",
        retryable=True,
        details={"reason": reason, "platform": platform.value},
    )


class YtDlpAdapter(BaseAdapter):
    """One adapter class, configured for a specific public platform."""

    def __init__(self, settings, *, name: str, platform: Platform) -> None:
        super().__init__(settings)
        self.name = name
        self.platform = platform

    def can_handle(self, url: str) -> bool:
        if self.platform is Platform.GENERIC:
            return True
        return detect_platform(url) is self.platform

    def _base_options(self) -> dict[str, Any]:
        ffmpeg_dir = (
            str(Path(self.settings.ffmpeg).parent) if Path(self.settings.ffmpeg).is_file() else None
        )
        options: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "socket_timeout": self.settings.ytdlp_socket_timeout,
            "retries": 2,
            "fragment_retries": 2,
            "extractor_retries": 1,
            "file_access_retries": 2,
            "overwrites": False,
            "continuedl": True,
            "nopart": False,
            "restrictfilenames": True,
            "windowsfilenames": True,
            "max_filesize": self.settings.max_video_bytes,
            "format": "bv*[height<=1080]+ba/b[height<=1080]/b",
            "merge_output_format": "mp4",
            # No cookies, netrc, username/password or impersonation are supplied.
            "cachedir": False,
        }
        if ffmpeg_dir:
            options["ffmpeg_location"] = ffmpeg_dir
        return options

    def _load_ytdlp(self):
        try:
            import yt_dlp
        except ImportError as exc:
            raise AppError(
                ErrorCode.UNSUPPORTED_PLATFORM,
                "未安装平台下载组件 yt-dlp，暂时只能处理本地视频。",
                retryable=False,
                details={"install": "pip install yt-dlp"},
            ) from exc
        return yt_dlp

    def resolve(self, url: str, *, cancel: CancelToken | None = None) -> VideoMetadata:
        check_cancelled(cancel)
        validated = validate_http_url(url)
        validate_public_hostname(urlsplit(validated).hostname or "")
        yt_dlp = self._load_ytdlp()
        options = self._base_options()
        options.update({"skip_download": True})
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(validated, download=False)
        except TaskCancelled:
            raise
        except Exception as exc:
            if cancel is not None and cancel.is_set():
                raise TaskCancelled() from exc
            raise map_ytdlp_error(exc, self.platform) from exc
        check_cancelled(cancel)
        if not info:
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "平台没有返回视频信息。")
        if info.get("_type") == "playlist":
            raise AppError(
                ErrorCode.UNSUPPORTED_PLATFORM,
                "暂不支持播放列表，请逐个提交视频链接。",
                retryable=False,
            )
        return self._metadata_from_info(validated, info)

    def download(
        self,
        metadata: VideoMetadata,
        output_dir: str | Path,
        *,
        cancel: CancelToken | None = None,
        progress: ProgressReporter | None = None,
    ) -> DownloadedVideo:
        check_cancelled(cancel)
        if not metadata.original_url:
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "缺少视频链接。")
        validate_public_hostname(urlsplit(metadata.original_url).hostname or "")
        yt_dlp = self._load_ytdlp()
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        output_template = str(directory / "source.%(ext)s")

        def hook(status: dict[str, Any]) -> None:
            check_cancelled(cancel)
            if progress is None:
                return
            if status.get("status") == "downloading":
                downloaded = float(status.get("downloaded_bytes") or 0)
                total = float(status.get("total_bytes") or status.get("total_bytes_estimate") or 0)
                percent = (downloaded / total * 90) if total > 0 else 20
                progress(max(1, min(90, percent)), "正在下载视频")
            elif status.get("status") == "finished":
                progress(95, "下载完成，正在整理文件")

        options = self._base_options()
        options.update(
            {
                "outtmpl": output_template,
                "progress_hooks": [hook],
                "skip_download": False,
            }
        )
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(metadata.original_url, download=True)
        except TaskCancelled:
            raise
        except Exception as exc:
            if cancel is not None and cancel.is_set():
                raise TaskCancelled() from exc
            raise map_ytdlp_error(exc, self.platform) from exc
        check_cancelled(cancel)
        if not info:
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "下载没有返回文件信息。")
        updated = self._metadata_from_info(metadata.original_url, info)
        file_path = _locate_downloaded_file(directory, info)
        if file_path is None:
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "下载完成但找不到媒体文件。")
        size = file_path.stat().st_size
        if size <= 0:
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "下载的媒体文件为空。")
        if size > self.settings.max_video_bytes:
            file_path.unlink(missing_ok=True)
            raise AppError(
                ErrorCode.DOWNLOAD_FAILED,
                "下载文件超过大小限制，已清理。",
                details={"size_bytes": size, "max_bytes": self.settings.max_video_bytes},
            )
        if progress:
            progress(99, "正在校验媒体文件")
        return DownloadedVideo(
            metadata=updated.model_copy(update={"original_url": metadata.original_url}),
            path=str(file_path),
            media_hash=sha256_file(file_path),
            size_bytes=size,
            container=file_path.suffix.lstrip("."),
        )

    def _metadata_from_info(self, url: str, info: dict[str, Any]) -> VideoMetadata:
        webpage_url = str(info.get("webpage_url") or url)
        platform = detect_platform(webpage_url)
        if platform in {Platform.UNKNOWN, Platform.DIRECT_FILE}:
            platform = self.platform
        title = str(info.get("title") or "未命名视频")[:500]
        author = str(info.get("uploader") or info.get("channel") or info.get("creator") or "")[:300]
        duration = info.get("duration")
        try:
            duration_value = float(duration) if duration is not None else None
        except (TypeError, ValueError):
            duration_value = None
        published = None
        timestamp = info.get("timestamp")
        if timestamp:
            try:
                published = datetime.fromtimestamp(float(timestamp), tz=UTC).date().isoformat()
            except (OverflowError, OSError, ValueError):
                published = None
        thumbnail = info.get("thumbnail")
        return VideoMetadata(
            platform=platform,
            original_url=url,
            resolved_url=webpage_url,
            webpage_url=webpage_url,
            title=title or "未命名视频",
            author=author,
            duration_seconds=max(0.0, duration_value) if duration_value is not None else None,
            published_at=published,
            thumbnail_url=str(thumbnail)[:2000] if thumbnail else None,
            extra={
                "extractor": str(info.get("extractor_key") or info.get("extractor") or "")[:80],
                "video_id": str(info.get("id") or "")[:120],
            },
        )


def _locate_downloaded_file(directory: Path, info: dict[str, Any]) -> Path | None:
    candidates: list[Path] = []
    for item in info.get("requested_downloads") or []:
        filepath = item.get("filepath") or item.get("_filename")
        if filepath:
            candidate = Path(filepath)
            if candidate.is_file():
                candidates.append(candidate)
    for key in ("filepath", "_filename"):
        if info.get(key):
            candidate = Path(str(info[key]))
            if candidate.is_file():
                candidates.append(candidate)
    candidates.extend(
        path
        for path in directory.glob("source.*")
        if path.is_file() and not path.name.endswith((".part", ".ytdl", ".temp"))
    )
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_size, reverse=True)
    return candidates[0]


class YouTubeAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="youtube", platform=Platform.YOUTUBE)


class BilibiliAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="bilibili", platform=Platform.BILIBILI)


class DouyinAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="douyin", platform=Platform.DOUYIN)


class KuaishouAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="kuaishou", platform=Platform.KUAISHOU)


class XiguaAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="xigua", platform=Platform.XIGUA)


class XiaohongshuAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="xiaohongshu", platform=Platform.XIAOHONGSHU)


class GenericAdapter(YtDlpAdapter):
    def __init__(self, settings) -> None:
        super().__init__(settings, name="generic", platform=Platform.GENERIC)
