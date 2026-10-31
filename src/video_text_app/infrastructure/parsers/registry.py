"""Attachment parser registry selected by file extension."""

from __future__ import annotations

from pathlib import Path

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import ParsedDocument
from video_text_app.infrastructure.parsers.base import BaseAttachmentParser
from video_text_app.infrastructure.parsers.csv_parser import CsvAttachmentParser
from video_text_app.infrastructure.parsers.docx import DocxAttachmentParser
from video_text_app.infrastructure.parsers.json_parser import JsonAttachmentParser
from video_text_app.infrastructure.parsers.pdf import PdfAttachmentParser
from video_text_app.infrastructure.parsers.text import TextAttachmentParser


class AttachmentParserRegistry:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        max_chars = settings.attachment_chunk_chars
        overlap = min(settings.attachment_chunk_overlap, max_chars // 2)
        common = {"max_chars": max_chars, "overlap": overlap}
        self.parsers: dict[str, BaseAttachmentParser] = {}
        for parser in (
            TextAttachmentParser(settings, **common),
            PdfAttachmentParser(settings, **common),
            DocxAttachmentParser(settings, **common),
            JsonAttachmentParser(settings, **common),
            CsvAttachmentParser(settings, **common),
        ):
            for extension in parser.extensions:
                self.parsers[extension] = parser

    @property
    def supported_extensions(self) -> tuple[str, ...]:
        return tuple(sorted(self.parsers))

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument:
        suffix = path.suffix.lower()
        parser = self.parsers.get(suffix)
        if parser is None:
            raise AppError(
                ErrorCode.ATTACHMENT_UNSUPPORTED,
                f"不支持附件格式 {suffix or '（无扩展名）'}。",
                details={"supported": list(self.supported_extensions)},
            )
        if not path.is_file():
            raise AppError(ErrorCode.ATTACHMENT_UNREADABLE, "附件不存在。")
        size = path.stat().st_size
        if size > self.settings.max_attachment_bytes:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "附件超过大小限制。",
                details={"file_name": path.name, "size_bytes": size},
            )
        try:
            return parser.parse(path, document_id=document_id)
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                f"附件解析失败：{path.name}",
                details={"exception": type(exc).__name__},
            ) from exc
