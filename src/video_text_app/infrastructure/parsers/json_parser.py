"""JSON attachment parser preserving JSON paths."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import DocumentChunk, Location, ParsedDocument
from video_text_app.infrastructure.parsers.base import (
    BaseAttachmentParser,
    build_chunks,
    read_text_auto,
)


class JsonAttachmentParser(BaseAttachmentParser):
    extensions = (".json",)

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument:
        raw, _encoding = read_text_auto(path)
        try:
            payload = json.loads(raw)
        except ValueError as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "JSON 文件格式无效。",
                details={"file_name": path.name, "line": getattr(exc, "lineno", None)},
            ) from exc
        entries = _top_level_entries(payload)
        content_parts: list[str] = []
        chunks: list[DocumentChunk] = []
        for json_path, value in entries:
            try:
                serialized = json.dumps(value, ensure_ascii=False, indent=2, default=str)
            except (TypeError, ValueError):
                serialized = str(value)
            text = f"{json_path}:\n{serialized}"
            content_parts.append(text)
            path_string = json_path
            chunk_text = text

            def locate(
                start: int, end: int, *, _path: str = path_string, _text: str = chunk_text
            ) -> Location:
                return Location(
                    json_path=_path,
                    char_start=start,
                    char_end=end,
                    line=_text.count("\n", 0, start) + 1,
                    line_end=_text.count("\n", 0, max(start, end - 1)) + 1,
                )

            entry_chunks = build_chunks(
                document_id=document_id,
                text=text,
                max_chars=self.max_chars,
                overlap=self.overlap,
                location_factory=locate,
            )
            chunks.extend(entry_chunks)
        for index, chunk in enumerate(chunks, start=1):
            chunk.chunk_id = f"{document_id}_chunk_{index:03d}"
        content = "\n\n".join(content_parts)
        return self.finalize(
            path=path,
            document_id=document_id,
            content=content,
            chunks=chunks,
        )


def _top_level_entries(payload: Any) -> list[tuple[str, Any]]:
    if isinstance(payload, dict):
        return [(_key_path("$", key), value) for key, value in payload.items()]
    if isinstance(payload, list):
        return [(f"$[{index}]", value) for index, value in enumerate(payload)]
    return [("$", payload)]


def _key_path(parent: str, key: str) -> str:
    if key.isidentifier():
        return f"{parent}.{key}"
    return f"{parent}[{json.dumps(key, ensure_ascii=False)}]"
