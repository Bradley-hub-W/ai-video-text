"""Direct media URL adapter with redirect, size, timeout and SSRF guards."""

from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

import httpx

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

_EXT_BY_CONTENT_TYPE = {
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
}
_ALLOWED_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mp3", ".m4a", ".wav"}


class DirectFileAdapter(BaseAdapter):
    name = "direct_file"
    platform = Platform.DIRECT_FILE

    def can_handle(self, url: str) -> bool:
        return detect_platform(url) is Platform.DIRECT_FILE

    def resolve(self, url: str, *, cancel: CancelToken | None = None) -> VideoMetadata:
        check_cancelled(cancel)
        validated = validate_http_url(url)
        host = urlsplit(validated).hostname or ""
        validate_public_hostname(host)
        name = Path(unquote(urlsplit(validated).path)).name or "视频直链"
        return VideoMetadata(
            platform=Platform.DIRECT_FILE,
            original_url=validated,
            resolved_url=validated,
            webpage_url=validated,
            title=name[:500],
        )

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
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "缺少视频直链。")
        directory = Path(output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        part_path = directory / "source.part"
        final_path: Path | None = None
        started = time.monotonic()
        deadline = started + self.settings.download_timeout_seconds
        attempt = 0
        last_error: Exception | None = None
        while attempt < 3:
            attempt += 1
            check_cancelled(cancel)
            try:
                final_path = self._download_once(
                    metadata.original_url,
                    part_path,
                    directory,
                    cancel=cancel,
                    progress=progress,
                    deadline=deadline,
                )
                break
            except TaskCancelled:
                raise
            except AppError as exc:
                last_error = exc
                if not exc.retryable or attempt >= 3:
                    raise
                time.sleep(min(4, attempt * 1.5))
            except (httpx.HTTPError, OSError) as exc:
                last_error = exc
                if attempt >= 3:
                    raise AppError(
                        ErrorCode.DOWNLOAD_FAILED,
                        "直链下载失败，请检查网络后重试。",
                        retryable=True,
                        details={"reason": sanitize_text(str(exc))[:300]},
                    ) from exc
                time.sleep(min(4, attempt * 1.5))
        if final_path is None or not final_path.is_file():
            reason = sanitize_text(str(last_error or ""))[:300]
            raise AppError(
                ErrorCode.DOWNLOAD_FAILED,
                "直链下载失败。",
                retryable=True,
                details={"reason": reason},
            )
        size = final_path.stat().st_size
        if size <= 0:
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "下载的文件为空。")
        if size > self.settings.max_video_bytes:
            final_path.unlink(missing_ok=True)
            raise AppError(ErrorCode.DOWNLOAD_FAILED, "下载文件超过大小限制。")
        if progress:
            progress(99, "正在校验媒体文件")
        return DownloadedVideo(
            metadata=metadata.model_copy(
                update={"resolved_url": metadata.original_url, "platform": Platform.DIRECT_FILE}
            ),
            path=str(final_path),
            media_hash=sha256_file(final_path),
            size_bytes=size,
            container=final_path.suffix.lstrip("."),
        )

    def _download_once(
        self,
        url: str,
        part_path: Path,
        directory: Path,
        *,
        cancel: CancelToken | None,
        progress: ProgressReporter | None,
        deadline: float,
    ) -> Path:
        existing = part_path.stat().st_size if part_path.is_file() else 0
        headers = {
            "User-Agent": "AI-Video-Text/0.1 (local desktop app)",
            "Accept": "video/*,audio/*,application/octet-stream;q=0.8,*/*;q=0.5",
        }
        if existing > 0:
            headers["Range"] = f"bytes={existing}-"
        timeout = httpx.Timeout(self.settings.network_timeout_seconds)
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            response, final_url = self._open(client, url, headers, cancel)
            try:
                if response.status_code == 416 and existing > 0:
                    content_range = response.headers.get("content-range", "")
                    if content_range.endswith(f"/{existing}"):
                        return self._finish(part_path, directory, final_url)
                _raise_for_status(response)
                content_type = (response.headers.get("content-type") or "").split(";")[0].lower()
                if "text/html" in content_type:
                    raise AppError(
                        ErrorCode.DOWNLOAD_FAILED,
                        "该链接返回网页而非视频文件，请改用平台页面链接或本地文件。",
                        retryable=False,
                    )
                if progress:
                    progress(5, "正在连接视频直链")
                append = existing > 0 and response.status_code == 206
                mode = "ab" if append else "wb"
                written = existing if append else 0
                total = _content_length(response) + (existing if append else 0)
                max_bytes = self.settings.max_video_bytes
                last_report = 0.0
                with part_path.open(mode) as handle:
                    for data in response.iter_bytes(chunk_size=1024 * 256):
                        check_cancelled(cancel)
                        if time.monotonic() > deadline:
                            raise AppError(
                                ErrorCode.DOWNLOAD_FAILED,
                                "直链下载超时，已保留未完成部分供重试。",
                                retryable=True,
                            )
                        written += len(data)
                        if written > max_bytes:
                            raise AppError(
                                ErrorCode.DOWNLOAD_FAILED,
                                "下载内容超过大小限制，已停止。",
                                retryable=False,
                            )
                        handle.write(data)
                        now = time.monotonic()
                        if progress and now - last_report > 0.4:
                            percent = (written / total * 90) if total > 0 else 30
                            progress(max(5, min(90, percent)), "正在下载视频")
                            last_report = now
                if total > 0 and written < total:
                    raise AppError(
                        ErrorCode.DOWNLOAD_FAILED,
                        "下载提前结束，请重试。",
                        retryable=True,
                    )
                if progress:
                    progress(95, "下载完成，正在整理文件")
                return self._finish(part_path, directory, final_url)
            finally:
                response.close()

    def _open(
        self,
        client: httpx.Client,
        url: str,
        headers: dict[str, str],
        cancel: CancelToken | None,
    ) -> tuple[httpx.Response, str]:
        current = validate_http_url(url)
        for _ in range(6):
            check_cancelled(cancel)
            validate_public_hostname(urlsplit(current).hostname or "")
            request = client.build_request("GET", current, headers=headers)
            response = client.send(request, stream=True)
            if response.is_redirect:
                location = response.headers.get("location")
                response.close()
                if not location:
                    raise AppError(ErrorCode.DOWNLOAD_FAILED, "重定向缺少目标地址。")
                current = validate_http_url(urljoin(current, location))
                continue
            return response, current
        raise AppError(ErrorCode.DOWNLOAD_FAILED, "重定向次数过多。", retryable=False)

    def _finish(self, part_path: Path, directory: Path, final_url: str) -> Path:
        suffix = Path(unquote(urlsplit(final_url).path)).suffix.lower()
        if suffix not in _ALLOWED_SUFFIXES:
            suffix = ".mp4"
        target = directory / f"source{suffix}"
        os.replace(part_path, target)
        return target


def _content_length(response: httpx.Response) -> int:
    try:
        return max(0, int(response.headers.get("content-length") or 0))
    except ValueError:
        return 0


def _raise_for_status(response: httpx.Response) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status in {401, 403}:
        raise AppError(
            ErrorCode.PLATFORM_RESTRICTED,
            "视频链接要求登录或授权，本软件不会绕过访问控制。",
            retryable=False,
            details={"http_status": status},
        )
    if status in {404, 410}:
        raise AppError(
            ErrorCode.VIDEO_NOT_FOUND,
            "视频文件不存在或已删除。",
            retryable=False,
            details={"http_status": status},
        )
    if status == 429 or status >= 500:
        raise AppError(
            ErrorCode.DOWNLOAD_FAILED,
            "视频服务器暂时不可用或限流，请稍后重试。",
            retryable=True,
            details={"http_status": status},
        )
    raise AppError(
        ErrorCode.DOWNLOAD_FAILED,
        f"下载服务器返回 HTTP {status}。",
        retryable=status >= 500,
        details={"http_status": status},
    )
