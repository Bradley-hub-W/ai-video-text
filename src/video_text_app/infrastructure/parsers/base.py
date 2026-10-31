"""Shared text normalization and location-preserving chunking for attachments."""

from __future__ import annotations

import bisect
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import DocumentChunk, Location, ParsedDocument

_WS_RE = re.compile(r"[ \t\f\v]+")


def normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def read_text_auto(path: Path) -> tuple[str, str]:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    try:
        return raw.decode("gb18030"), "gb18030"
    except UnicodeDecodeError as exc:
        raise AppError(
            ErrorCode.ATTACHMENT_UNREADABLE,
            "无法识别文本文件编码，支持 UTF-8 和 GB18030。",
            details={"file_name": path.name},
        ) from exc


def split_text(text: str, max_chars: int, overlap: int) -> list[tuple[int, int]]:
    """Return (start, end) offsets on sentence/line-aware boundaries."""

    if not text:
        return []
    if len(text) <= max_chars:
        return [(0, len(text))]
    boundaries = "\n。！？!?；;."
    ranges: list[tuple[int, int]] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(length, start + max_chars)
        if end < length:
            window_start = max(start + int(max_chars * 0.55), start + 1)
            best = -1
            for char in boundaries:
                position = text.rfind(char, window_start, end)
                best = max(best, position)
            if best > start:
                end = best + 1
        ranges.append((start, end))
        if end >= length:
            break
        next_start = max(start + 1, end - max(0, min(overlap, max_chars // 2)))
        # Move forward to the next line so overlap begins at a clean boundary when
        # possible, without skipping the whole next block.
        newline = text.find("\n", next_start, min(end, next_start + 200))
        if newline != -1:
            next_start = newline + 1
        start = next_start
    return ranges


def line_index(text: str) -> list[int]:
    starts = [0]
    for match in re.finditer("\n", text):
        starts.append(match.end())
    return starts


def location_for_offsets(
    text: str,
    starts: list[int],
    start: int,
    end: int,
    *,
    page: int | None = None,
    paragraph: int | None = None,
    paragraph_ranges: list[tuple[int, int, int]] | None = None,
    json_path: str | None = None,
) -> Location:
    start_line = bisect.bisect_right(starts, start)
    end_line = bisect.bisect_right(starts, max(start, end - 1))
    paragraph_end = paragraph
    if paragraph_ranges:
        for range_start, range_end, index in paragraph_ranges:
            if range_start <= start < range_end:
                paragraph = index
            if range_start < end <= range_end:
                paragraph_end = index
        if paragraph is None:
            paragraph = paragraph_ranges[0][2]
    return Location(
        page=page,
        paragraph=paragraph,
        paragraph_end=paragraph_end,
        line=start_line,
        line_end=end_line,
        json_path=json_path,
        char_start=start,
        char_end=end,
    )


def build_chunks(
    *,
    document_id: str,
    text: str,
    max_chars: int,
    overlap: int,
    location_factory: Callable[[int, int], Location],
) -> list[DocumentChunk]:
    chunks: list[DocumentChunk] = []
    for index, (start, end) in enumerate(split_text(text, max_chars, overlap), start=1):
        raw = text[start:end]
        stripped = raw.strip()
        if not stripped:
            continue
        offset = raw.find(stripped)
        chunk_start = start + max(0, offset)
        chunk_end = chunk_start + len(stripped)
        location = location_factory(chunk_start, chunk_end)
        chunks.append(
            DocumentChunk(
                chunk_id=f"{document_id}_chunk_{index:03d}",
                text=stripped,
                location=location,
            )
        )
    return chunks


class BaseAttachmentParser(ABC):
    extensions: tuple[str, ...] = ()

    def __init__(
        self,
        settings: AppSettings,
        *,
        max_chars: int = 1800,
        overlap: int = 180,
    ) -> None:
        self.settings = settings
        self.max_chars = max_chars
        self.overlap = overlap

    @abstractmethod
    def parse(self, path: Path, *, document_id: str) -> ParsedDocument: ...

    def finalize(
        self,
        *,
        path: Path,
        document_id: str,
        content: str,
        chunks: list[DocumentChunk],
        warnings: list[str] | None = None,
    ) -> ParsedDocument:
        normalized = normalize_text(content)
        if not normalized:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                f"附件中没有可读取的文字：{path.name}",
                details={
                    "file_name": path.name,
                    "hint": "扫描版 PDF 需要 OCR，本版本暂不支持。",
                },
            )
        if len(normalized) > self.settings.max_attachment_chars:
            raise AppError(
                ErrorCode.CONTEXT_TOO_LARGE,
                f"附件文本超过长度限制（{self.settings.max_attachment_chars:,} 字符），"
                "请拆分文件后重新提交。",
                details={
                    "file_name": path.name,
                    "char_count": len(normalized),
                    "max_chars": self.settings.max_attachment_chars,
                },
            )
        if not chunks:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                f"附件未产生有效文本片段：{path.name}",
            )
        return ParsedDocument(
            document_id=document_id,
            file_name=path.name,
            file_type=path.suffix.lstrip(".").lower(),
            path=str(path),
            content=normalized,
            chunks=chunks,
            char_count=len(normalized),
            warnings=list(warnings or []),
        )
