"""Plain text and Markdown attachment parser."""

from __future__ import annotations

from pathlib import Path

from video_text_app.domain.models import ParsedDocument
from video_text_app.infrastructure.parsers.base import (
    BaseAttachmentParser,
    build_chunks,
    line_index,
    location_for_offsets,
    normalize_text,
    read_text_auto,
)


class TextAttachmentParser(BaseAttachmentParser):
    extensions = (".txt", ".md", ".markdown")

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument:
        text, encoding = read_text_auto(path)
        content = normalize_text(text)
        starts = line_index(content)
        warnings = []
        if encoding == "gb18030":
            warnings.append("文件按 GB18030 编码读取。")
        chunks = build_chunks(
            document_id=document_id,
            text=content,
            max_chars=self.max_chars,
            overlap=self.overlap,
            location_factory=lambda start, end: location_for_offsets(content, starts, start, end),
        )
        return self.finalize(
            path=path,
            document_id=document_id,
            content=content,
            chunks=chunks,
            warnings=warnings,
        )
