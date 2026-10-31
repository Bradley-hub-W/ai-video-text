"""DOCX attachment parser preserving paragraph and table locations."""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path

from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import Location, ParsedDocument
from video_text_app.infrastructure.parsers.base import (
    BaseAttachmentParser,
    build_chunks,
    line_index,
    normalize_text,
)


@dataclass
class _Block:
    start: int
    end: int
    location: Location


class DocxAttachmentParser(BaseAttachmentParser):
    extensions = (".docx",)

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument:
        try:
            from docx import Document
            from docx.table import Table
            from docx.text.paragraph import Paragraph
        except ImportError as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "未安装 DOCX 解析组件。",
                retryable=False,
            ) from exc
        try:
            document = Document(str(path))
            blocks: list[tuple[str, Location]] = []
            paragraph_index = 0
            table_index = 0
            for child in document.element.body.iterchildren():
                tag = child.tag.rsplit("}", 1)[-1]
                if tag == "p":
                    paragraph_index += 1
                    text = normalize_text(Paragraph(child, document).text)
                    if text:
                        blocks.append(
                            (
                                text,
                                Location(paragraph=paragraph_index, paragraph_end=paragraph_index),
                            )
                        )
                elif tag == "tbl":
                    table_index += 1
                    table = Table(child, document)
                    for row_index, row in enumerate(table.rows, start=1):
                        cells = [normalize_text(cell.text).replace("\n", " ") for cell in row.cells]
                        if any(cells):
                            blocks.append(
                                (
                                    " | ".join(cells),
                                    Location(json_path=f"table[{table_index}].row[{row_index}]"),
                                )
                            )
        except Exception as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "DOCX 文件损坏或无法解析。",
                details={"file_name": path.name, "exception": type(exc).__name__},
            ) from exc
        if not blocks:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "DOCX 中没有可读取的段落或表格文字。",
                details={"file_name": path.name},
            )

        content_parts: list[str] = []
        ranges: list[_Block] = []
        cursor = 0
        for text, location in blocks:
            if content_parts:
                cursor += 2
            location = location.model_copy(
                update={"char_start": cursor, "char_end": cursor + len(text)}
            )
            ranges.append(_Block(start=cursor, end=cursor + len(text), location=location))
            content_parts.append(text)
            cursor += len(text)
        content = "\n\n".join(content_parts)
        starts = line_index(content)
        range_starts = [item.start for item in ranges]

        def locate(start: int, end: int) -> Location:
            first = max(0, bisect.bisect_right(range_starts, start) - 1)
            last = min(
                len(ranges) - 1,
                max(first, bisect.bisect_right(range_starts, max(start, end - 1)) - 1),
            )
            first_block = ranges[first]
            last_block = ranges[last]
            base = first_block.location.model_copy(
                update={
                    "char_start": start,
                    "char_end": end,
                    "line": bisect.bisect_right(starts, start),
                    "line_end": bisect.bisect_right(starts, max(start, end - 1)),
                }
            )
            if first_block.location.paragraph is not None:
                base.paragraph = first_block.location.paragraph
                base.paragraph_end = last_block.location.paragraph or first_block.location.paragraph
                base.json_path = None
            else:
                base.json_path = first_block.location.json_path
                base.paragraph = None
                base.paragraph_end = None
            return base

        chunks = build_chunks(
            document_id=document_id,
            text=content,
            max_chars=self.max_chars,
            overlap=self.overlap,
            location_factory=locate,
        )
        return self.finalize(
            path=path,
            document_id=document_id,
            content=content,
            chunks=chunks,
        )
