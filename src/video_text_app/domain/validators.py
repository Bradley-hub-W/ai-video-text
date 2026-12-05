"""Validation helpers for untrusted URLs, paths and language codes."""

from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlsplit

from video_text_app.domain.constants import (
    ATTACHMENT_EXTENSIONS,
    LANGUAGE_CODE_PATTERN,
    MAX_URL_LENGTH,
    VIDEO_EXTENSIONS,
)
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.states import Platform

_LANGUAGE_RE = re.compile(LANGUAGE_CODE_PATTERN)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PLATFORM_HOSTS: tuple[tuple[Platform, tuple[str, ...]], ...] = (
    (
        Platform.YOUTUBE,
        ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "youtube-nocookie.com"),
    ),
    (Platform.BILIBILI, ("bilibili.com", "www.bilibili.com", "b23.tv", "m.bilibili.com")),
    (Platform.DOUYIN, ("douyin.com", "www.douyin.com", "v.douyin.com", "iesdouyin.com")),
    (Platform.KUAISHOU, ("kuaishou.com", "www.kuaishou.com", "v.kuaishou.com", "gifshow.com")),
    (Platform.XIGUA, ("xigua.com", "www.xigua.com", "ixigua.com", "m.ixigua.com")),
    (
        Platform.XIAOHONGSHU,
        ("xiaohongshu.com", "www.xiaohongshu.com", "xhslink.com", "xhslink.cn"),
    ),
)


def validate_http_url(url: str) -> str:
    """Validate a public HTTP(S) URL without following it or bypassing controls."""

    cleaned = (url or "").strip()
    if not cleaned:
        raise AppError(ErrorCode.INVALID_URL, "链接不能为空。")
    if len(cleaned) > MAX_URL_LENGTH:
        raise AppError(ErrorCode.INVALID_URL, "链接过长，请检查后重试。")
    if _CONTROL_RE.search(cleaned) or any(ch.isspace() for ch in cleaned):
        raise AppError(ErrorCode.INVALID_URL, "链接包含空白或控制字符。")
    try:
        parts = urlsplit(cleaned)
    except ValueError as exc:
        raise AppError(ErrorCode.INVALID_URL, "链接格式无法解析。") from exc
    if parts.scheme.lower() not in {"http", "https"}:
        raise AppError(ErrorCode.INVALID_URL, "仅支持 http:// 或 https:// 链接。")
    if parts.username or parts.password:
        raise AppError(ErrorCode.INVALID_URL, "链接中不能包含用户名或密码。")
    if not parts.hostname:
        raise AppError(ErrorCode.INVALID_URL, "链接缺少域名。")
    host = parts.hostname.strip().lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise AppError(ErrorCode.INVALID_URL, "不允许提交本机或局域网地址；请使用本地视频文件。")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and not ip.is_global:
        raise AppError(ErrorCode.INVALID_URL, "不允许提交私有、回环或保留地址。")
    try:
        _ = parts.port
    except ValueError as exc:
        raise AppError(ErrorCode.INVALID_URL, "链接端口无效。") from exc
    return cleaned


def detect_platform(url: str) -> Platform:
    """Classify a validated URL by host and extension."""

    try:
        parts = urlsplit(url)
    except ValueError:
        return Platform.UNKNOWN
    host = (parts.hostname or "").lower().rstrip(".")
    for platform, hosts in _PLATFORM_HOSTS:
        if any(host == candidate or host.endswith(f".{candidate}") for candidate in hosts):
            return platform
    suffix = Path(parts.path).suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
        return Platform.DIRECT_FILE
    return Platform.UNKNOWN


def validate_language_code(value: str) -> str:
    cleaned = (value or "auto").strip()
    if not _LANGUAGE_RE.fullmatch(cleaned):
        raise AppError(
            ErrorCode.INVALID_REQUEST,
            "语言代码应为 auto 或 ISO 639-1/639-3（可带地区后缀）。",
            details={"language": cleaned},
        )
    return cleaned


def validate_attachment_extension(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix not in ATTACHMENT_EXTENSIONS:
        supported = ", ".join(sorted(ATTACHMENT_EXTENSIONS))
        raise AppError(
            ErrorCode.ATTACHMENT_UNSUPPORTED,
            f"不支持附件格式 {suffix or '（无扩展名）'}；支持：{supported}。",
            details={"path": str(path)},
        )
    return suffix


def validate_video_extension(path: str | Path) -> str:
    suffix = Path(path).suffix.lower()
    if suffix not in VIDEO_EXTENSIONS:
        supported = ", ".join(sorted(VIDEO_EXTENSIONS))
        raise AppError(
            ErrorCode.MEDIA_INVALID,
            f"不支持的视频格式 {suffix or '（无扩展名）'}；支持：{supported}。",
            details={"path": str(path)},
        )
    return suffix


def validate_public_hostname(host: str) -> None:
    """Defence in depth for redirects and direct downloads.

    DNS failures are not treated as invalid at validation time. A host that resolves
    to a non-public address is rejected before any connection is made.
    """

    lowered = host.strip().lower().rstrip(".")
    if (
        not lowered
        or lowered in {"localhost", "localhost.localdomain"}
        or lowered.endswith(".local")
    ):
        raise AppError(ErrorCode.INVALID_URL, "不允许访问本机或局域网地址。")
    try:
        ip = ipaddress.ip_address(lowered)
        if not ip.is_global:
            raise AppError(ErrorCode.INVALID_URL, "不允许访问私有、回环或保留地址。")
        return
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(lowered, None, type=socket.SOCK_STREAM)
    except OSError:
        return
    for info in infos:
        candidate = info[4][0]
        try:
            ip = ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if not ip.is_global:
            raise AppError(ErrorCode.INVALID_URL, "该域名解析到私有或保留地址，已拒绝访问。")
