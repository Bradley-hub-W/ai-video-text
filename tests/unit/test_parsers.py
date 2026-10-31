from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from video_text_app.config import AppSettings
from video_text_app.domain.errors import AppError
from video_text_app.infrastructure.parsers.registry import AttachmentParserRegistry
from video_text_app.infrastructure.parsers.text import TextAttachmentParser


@pytest.fixture
def registry(settings: AppSettings) -> AttachmentParserRegistry:
    return AttachmentParserRegistry(settings)


def test_txt_locations_and_chunks(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "brief.txt"
    path.write_text("第一行：登录\n第二行：支付\n第三行：退款\n", encoding="utf-8")
    document = registry.parse(path, document_id="doc_001")
    assert document.file_type == "txt"
    assert document.chunks
    assert document.chunks[0].location.line == 1
    assert "登录" in document.chunks[0].text
    assert document.char_count > 0


def test_text_overlap(settings: AppSettings, tmp_path: Path) -> None:
    path = tmp_path / "long.txt"
    text = "\n".join(f"第 {index} 行：登录、支付与退款说明。" for index in range(30))
    path.write_text(text, encoding="utf-8")
    parser = TextAttachmentParser(settings, max_chars=80, overlap=20)
    document = parser.parse(path, document_id="doc_long")
    assert len(document.chunks) > 2
    # The overlap is allowed to repeat text across adjacent chunks.
    assert len({chunk.chunk_id for chunk in document.chunks}) == len(document.chunks)


def test_gb18030_text(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "gbk.txt"
    path.write_bytes("登录支付退款".encode("gb18030"))
    document = registry.parse(path, document_id="doc_gbk")
    assert "登录" in document.content
    assert any("GB18030" in warning for warning in document.warnings)


def test_pdf_parser(registry: AttachmentParserRegistry, pdf_factory, tmp_path: Path) -> None:
    path = pdf_factory(
        tmp_path / "brief.pdf",
        ["Login supports email and phone.", "Refund within seven days."],
    )
    document = registry.parse(path, document_id="doc_pdf")
    assert document.file_type == "pdf"
    assert "Login" in document.content
    assert document.chunks[0].location.page == 1


def test_docx_parser(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "brief.docx"
    document = Document()
    document.add_heading("产品说明", level=1)
    document.add_paragraph("登录支持手机号和邮箱。")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "支付"
    table.rows[0].cells[1].text = "微信与支付宝"
    document.save(path)
    parsed = registry.parse(path, document_id="doc_docx")
    assert "登录" in parsed.content
    assert "微信" in parsed.content
    assert any(chunk.location.paragraph for chunk in parsed.chunks)


def test_json_parser_paths(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_text(
        '{"keywords": ["登录", "退款"], "context": {"product": "示例产品"}}',
        encoding="utf-8",
    )
    parsed = registry.parse(path, document_id="doc_json")
    paths = {chunk.location.json_path for chunk in parsed.chunks}
    assert "$.keywords" in paths
    assert "$.context" in paths


def test_csv_parser_rows(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "questions.csv"
    path.write_text("问题,主题\n如何退款,退款\n怎么登录,登录\n", encoding="utf-8")
    parsed = registry.parse(path, document_id="doc_csv")
    assert "如何退款" in parsed.content
    assert any(chunk.location.line == 2 for chunk in parsed.chunks)


def test_unsupported_attachment(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "bad.exe"
    path.write_bytes(b"x")
    with pytest.raises(AppError):
        registry.parse(path, document_id="doc_bad")


def test_empty_attachment(registry: AttachmentParserRegistry, tmp_path: Path) -> None:
    path = tmp_path / "empty.txt"
    path.write_text("   \n", encoding="utf-8")
    with pytest.raises(AppError):
        registry.parse(path, document_id="doc_empty")


def test_context_too_large(settings: AppSettings, tmp_path: Path) -> None:
    small = settings.model_copy(update={"max_attachment_chars": 20})
    registry = AttachmentParserRegistry(small)
    path = tmp_path / "large.txt"
    path.write_text("登录支付退款" * 50, encoding="utf-8")
    with pytest.raises(AppError) as caught:
        registry.parse(path, document_id="doc_large")
    assert caught.value.code.value == "CONTEXT_TOO_LARGE"
