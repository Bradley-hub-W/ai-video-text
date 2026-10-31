"""CSV attachment parser preserving row numbers."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import DocumentChunk, Location, ParsedDocument
from video_text_app.infrastructure.parsers.base import BaseAttachmentParser, read_text_auto


class CsvAttachmentParser(BaseAttachmentParser):
    extensions = (".csv",)

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument:
        raw, _encoding = read_text_auto(path)
        try:
            dialect = csv.Sniffer().sniff(raw[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        try:
            rows = list(csv.reader(io.StringIO(raw), dialect))
        except csv.Error as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "CSV 文件格式无效。",
                details={"file_name": path.name, "reason": str(exc)[:200]},
            ) from exc
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        if not rows:
            raise AppError(ErrorCode.ATTACHMENT_UNREADABLE, "CSV 文件为空。")
        headers = [cell.strip() or f"列{index + 1}" for index, cell in enumerate(rows[0])]
        data_rows = rows[1:]
        if not data_rows:
            data_rows = [headers]
            headers = [f"列{index + 1}" for index in range(len(headers))]
        rendered_header = " | ".join(headers)
        content_parts = [rendered_header]
        chunks: list[DocumentChunk] = []
        buffer: list[str] = []
        first_line: int | None = None
        last_line = 0
        current_length = 0

        def flush() -> None:
            nonlocal buffer, first_line, last_line, current_length
            if not buffer or first_line is None:
                return
            text = "\n".join(buffer)
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{document_id}_chunk_{len(chunks) + 1:03d}",
                    text=text,
                    location=Location(
                        line=first_line,
                        line_end=last_line,
                        char_start=0,
                        char_end=len(text),
                    ),
                )
            )
            # Keep the previous row as an overlap row for continuity.
            buffer = buffer[-1:] if len(buffer) > 1 else []
            first_line = last_line if buffer else None
            current_length = len(buffer[0]) if buffer else 0

        for row_index, row in enumerate(data_rows, start=2):
            pairs = []
            for index, value in enumerate(row):
                key = headers[index] if index < len(headers) else f"列{index + 1}"
                pairs.append(f"{key}: {value.strip()}")
            line_text = " | ".join(pairs)
            content_parts.append(line_text)
            if buffer and current_length + len(line_text) + 1 > self.max_chars:
                flush()
            if first_line is None:
                first_line = row_index
            buffer.append(line_text)
            last_line = row_index
            current_length += len(line_text) + 1
        if buffer:
            text = "\n".join(buffer)
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{document_id}_chunk_{len(chunks) + 1:03d}",
                    text=text,
                    location=Location(line=first_line or 1, line_end=last_line),
                )
            )
        return self.finalize(
            path=path,
            document_id=document_id,
            content="\n".join(content_parts),
            chunks=chunks,
        )
