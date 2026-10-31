"""PDF attachment parser with page-level source locations."""

from __future__ import annotations

from functools import partial
from pathlib import Path

from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import DocumentChunk, ParsedDocument
from video_text_app.infrastructure.parsers.base import (
    BaseAttachmentParser,
    build_chunks,
    line_index,
    location_for_offsets,
    normalize_text,
)


class PdfAttachmentParser(BaseAttachmentParser):
    extensions = (".pdf",)

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "未安装 PDF 解析组件。",
                retryable=False,
            ) from exc
        try:
            reader = PdfReader(str(path), strict=False)
            if reader.is_encrypted:
                try:
                    unlocked = bool(reader.decrypt(""))
                except Exception:
                    unlocked = False
                if not unlocked:
                    raise AppError(
                        ErrorCode.ATTACHMENT_UNREADABLE,
                        "PDF 受密码保护，无法读取。",
                        details={"file_name": path.name},
                    )
            pages: list[str] = []
            chunks: list[DocumentChunk] = []
            empty_pages: list[int] = []
            for page_number, page in enumerate(reader.pages, start=1):
                try:
                    text = normalize_text(page.extract_text() or "")
                except Exception:
                    text = ""
                pages.append(text)
                if not text:
                    empty_pages.append(page_number)
                    continue
                starts = line_index(text)
                page_chunks = build_chunks(
                    document_id=f"{document_id}_p{page_number}",
                    text=text,
                    max_chars=self.max_chars,
                    overlap=self.overlap,
                    location_factory=partial(location_for_offsets, text, starts, page=page_number),
                )
                for chunk in page_chunks:
                    chunk.chunk_id = f"{document_id}_chunk_{len(chunks) + 1:03d}"
                    chunks.append(chunk)
        except AppError:
            raise
        except Exception as exc:
            raise AppError(
                ErrorCode.ATTACHMENT_UNREADABLE,
                "PDF 文件损坏或无法解析。",
                details={"file_name": path.name, "exception": type(exc).__name__},
            ) from exc
        warnings = []
        if empty_pages:
            warnings.append(
                f"第 {', '.join(str(n) for n in empty_pages[:10])} 页没有可提取文字"
                "（可能是扫描图片，需要 OCR）。"
            )
        content = "\n\n".join(page for page in pages if page)
        return self.finalize(
            path=path,
            document_id=document_id,
            content=content,
            chunks=chunks,
            warnings=warnings,
        )
