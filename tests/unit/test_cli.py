from __future__ import annotations

import pytest

from video_text_app.integrations.cli.main import build_parser, main


def test_cli_parser_extract() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "extract",
            "--url",
            "https://example.com/video",
            "--attachment",
            "brief.pdf",
            "--instruction",
            "提取退款内容",
            "--format",
            "markdown,srt",
            "--output",
            "out",
        ]
    )
    assert args.command == "extract"
    assert args.url == ["https://example.com/video"]
    assert args.attachment == ["brief.pdf"]
    assert args.format == "markdown,srt"
    assert args.output == "out"
    assert args.analysis_engine == "auto"
    assert callable(args.func)


def test_cli_parser_analysis_engine() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["extract", "--url", "https://example.com/v", "--analysis-engine", "llm"]
    )
    assert args.analysis_engine == "llm"


def test_cli_parser_batch_defaults() -> None:
    parser = build_parser()
    args = parser.parse_args(["batch", "--input", "urls.txt"])
    assert args.command == "batch"
    assert args.input == "urls.txt"


def test_cli_version(capsys) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0
    assert "AI Video Text" in capsys.readouterr().out
