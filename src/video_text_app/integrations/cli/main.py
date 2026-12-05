"""`video-text` command line interface."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path
from typing import Any

from video_text_app import APP_DISPLAY_NAME, __version__
from video_text_app.application.task_service import bootstrap_application
from video_text_app.domain.errors import AppError, ErrorCode
from video_text_app.domain.models import ProgressEvent, TaskFilter, TaskRecord
from video_text_app.domain.states import OutputFormat, Platform, TaskStatus


class ConsoleProgress:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, tuple[str, int]] = {}

    def __call__(self, event: ProgressEvent) -> None:
        bucket = int(event.progress // 5) * 5
        key = (event.stage.value if event.stage else event.task_status.value, bucket)
        with self._lock:
            if self._last.get(event.task_id) == key:
                return
            self._last[event.task_id] = key
            stage = event.stage.value if event.stage else event.task_status.value
            message = f" · {event.message}" if event.message else ""
            line = f"[{event.task_id}] {stage:<12} {event.progress:5.1f}%{message}"
            print(line, flush=True)


def _formats(value: str | None) -> list[OutputFormat]:
    if not value:
        return [OutputFormat.JSON, OutputFormat.MARKDOWN]
    result: list[OutputFormat] = []
    for part in value.split(","):
        name = part.strip().lower()
        if not name:
            continue
        try:
            result.append(OutputFormat(name))
        except ValueError as exc:
            supported = ", ".join(item.value for item in OutputFormat)
            raise AppError(
                ErrorCode.INVALID_REQUEST,
                f"不支持的输出格式：{name}（支持：{supported}）",
            ) from exc
    if not result:
        raise AppError(ErrorCode.INVALID_REQUEST, "至少选择一种输出格式。")
    return result


def _build_extract_payload(args: argparse.Namespace) -> dict[str, Any]:
    options: dict[str, Any] = {
        "include_timestamps": not args.no_timestamps,
        "speaker_diarization": args.speaker_diarization,
        "translate_to": args.translate_to,
        "summarize": not args.no_summarize,
        "remove_ads": args.remove_ads,
        "max_duration_seconds": args.max_duration,
        "analysis_engine": getattr(args, "analysis_engine", "auto"),
    }
    if args.mode and args.mode != "auto":
        options["output_mode"] = args.mode
    return {
        "request_id": args.request_id,
        "video_urls": args.url or [],
        "local_video_paths": args.local or [],
        "attachment_paths": args.attachment or [],
        "attachment_text": args.attachment_text or "",
        "task_instruction": args.instruction or "",
        "language": args.language,
        "output_formats": [fmt.value for fmt in _formats(args.format)],
        "options": options,
    }


def _task_exit_code(task: TaskRecord) -> int:
    if task.status is not TaskStatus.COMPLETED:
        return 1
    if task.errors or any(item.error for item in (task.result.items if task.result else [])):
        return 1
    return 0


def _print_task(task: TaskRecord) -> None:
    print(f"Task:     {task.task_id}")
    print(f"Name:     {task.display_title}")
    print(f"Status:   {task.status.value}")
    print(f"Progress: {task.progress:.0f}%")
    print(f"Created:  {task.created_at.isoformat()}")
    if task.result:
        print(f"Items:    {len(task.result.items)}")
        print(f"Findings: {sum(len(item.related_content) for item in task.result.items)}")
    if task.error:
        print(f"Error:    {task.error.code.value}: {task.error.message}")
    for stage in task.stages:
        duration = f" ({stage.duration_ms / 1000:.1f}s)" if stage.duration_ms else ""
        print(
            f"  {stage.stage.value:<12} {stage.status.value:<10}{duration} {stage.message}".rstrip()
        )


def _print_exports(paths: list[str]) -> None:
    if not paths:
        return
    print("Exports:")
    for path in paths:
        print(f"  {path}")


def _cmd_extract(args: argparse.Namespace) -> int:
    formats = _formats(args.format)
    context = bootstrap_application()
    service = context.service
    progress = ConsoleProgress()
    unsubscribe = service.subscribe(progress) if not args.json and not args.quiet else None
    try:
        payload = _build_extract_payload(args)
        task = service.create_task(payload)
        if not args.json and not args.quiet:
            print(f"Created task {task.task_id}")
        finished = service.wait_for_task(task.task_id, timeout=args.timeout)
        if unsubscribe:
            unsubscribe()
        if args.json:
            print(finished.model_dump_json(indent=2))
        else:
            print()
            _print_task(finished)
            artifacts = service.get_exports(finished.task_id)
            if args.output:
                artifacts = service.export_task(
                    finished.task_id,
                    formats=formats,
                    target_dir=args.output,
                    allow_external=True,
                )
            _print_exports([artifact.path for artifact in artifacts])
            if finished.result:
                for item in finished.result.items:
                    if item.error:
                        print(
                            f"  ! {item.source.display_label}: {item.error.code.value} {item.error.message}",
                            file=sys.stderr,
                        )
        return _task_exit_code(finished)
    finally:
        if unsubscribe:
            unsubscribe()
        service.shutdown(wait_seconds=3.0)


def _cmd_batch(args: argparse.Namespace) -> int:
    input_path = Path(args.input).expanduser()
    if not input_path.is_file():
        print(f"Input file not found: {input_path}", file=sys.stderr)
        return 2
    urls = [
        line.strip()
        for line in input_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not urls:
        print("Input file contains no URLs.", file=sys.stderr)
        return 2
    formats = _formats(args.format)
    args.url = []
    args.local = []
    context = bootstrap_application()
    service = context.service
    progress = ConsoleProgress()
    unsubscribe = service.subscribe(progress) if not args.json and not args.quiet else None
    try:
        tasks: list[TaskRecord] = []
        for url in urls:
            payload = _build_extract_payload(args)
            payload["video_urls"] = [url]
            task = service.create_task(payload)
            tasks.append(task)
            if not args.json and not args.quiet:
                print(f"Created task {task.task_id} for {url}")
        finished = [service.wait_for_task(task.task_id, timeout=args.timeout) for task in tasks]
        if args.json:
            print(
                json.dumps(
                    [task.model_dump(mode="json") for task in finished],
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print()
            for task in finished:
                print(
                    f"{task.task_id}  {task.status.value:<10}  "
                    f"{task.progress:5.1f}%  {task.display_title}"
                )
                if args.output:
                    service.export_task(
                        task.task_id,
                        formats=formats,
                        target_dir=args.output,
                        allow_external=True,
                    )
        return 0 if all(_task_exit_code(task) == 0 for task in finished) else 1
    finally:
        if unsubscribe:
            unsubscribe()
        service.shutdown(wait_seconds=3.0)


def _cmd_status(args: argparse.Namespace) -> int:
    context = bootstrap_application()
    try:
        task = context.service.get_task(args.task_id)
        if args.json:
            print(task.model_dump_json(indent=2))
        else:
            _print_task(task)
            artifacts = context.service.get_exports(task.task_id)
            _print_exports([artifact.path for artifact in artifacts])
        return _task_exit_code(task)
    finally:
        context.service.shutdown(wait_seconds=1.0)


def _cmd_cancel(args: argparse.Namespace) -> int:
    context = bootstrap_application()
    try:
        task = context.service.cancel_task(args.task_id)
        print(f"{task.task_id}: cancel requested")
        if args.wait:
            task = context.service.wait_for_task(task.task_id, timeout=args.timeout)
            print(f"{task.task_id}: {task.status.value}")
        return 0
    finally:
        context.service.shutdown(wait_seconds=1.0)


def _cmd_retry(args: argparse.Namespace) -> int:
    context = bootstrap_application()
    try:
        task = context.service.retry_task(args.task_id)
        print(f"{task.task_id}: retried")
        finished = context.service.wait_for_task(task.task_id, timeout=args.timeout)
        _print_task(finished)
        return _task_exit_code(finished)
    finally:
        context.service.shutdown(wait_seconds=1.0)


def _cmd_list(args: argparse.Namespace) -> int:
    context = bootstrap_application()
    try:
        filters = TaskFilter(limit=args.limit)
        if args.status:
            filters.status = TaskStatus(args.status)
        if args.platform:
            filters.platform = Platform(args.platform)
        tasks = context.service.list_tasks(filters)
        if args.json:
            print(
                json.dumps(
                    [task.model_dump(mode="json") for task in tasks], ensure_ascii=False, indent=2
                )
            )
        else:
            if not tasks:
                print("No tasks.")
            for task in tasks:
                print(
                    f"{task.task_id}  {task.status.value:<10} {task.progress:5.1f}%  "
                    f"{task.created_at.strftime('%Y-%m-%d %H:%M')}  {task.display_title}"
                )
        return 0
    finally:
        context.service.shutdown(wait_seconds=1.0)


def _cmd_export(args: argparse.Namespace) -> int:
    context = bootstrap_application()
    try:
        artifacts = context.service.export_task(
            args.task_id,
            formats=_formats(args.format),
            target_dir=args.output,
            allow_external=True,
        )
        for artifact in artifacts:
            print(artifact.path)
        return 0
    finally:
        context.service.shutdown(wait_seconds=1.0)


def _cmd_cleanup(args: argparse.Namespace) -> int:
    context = bootstrap_application()
    try:
        if args.days:
            context.settings.retention_days = args.days
        removed = context.service.cleanup_expired()
        print(f"Removed {removed} expired task(s).")
        return 0
    finally:
        context.service.shutdown(wait_seconds=1.0)


def _cmd_doctor(args: argparse.Namespace) -> int:
    import importlib.util
    import shutil

    context = bootstrap_application(initialize=False)
    settings = context.settings
    paths = context.paths
    checks: list[tuple[str, bool, str]] = []
    checks.append(
        (
            "ffmpeg",
            bool(shutil.which(settings.ffmpeg) or Path(settings.ffmpeg).is_file()),
            settings.ffmpeg,
        )
    )
    checks.append(
        (
            "ffprobe",
            bool(shutil.which(settings.ffprobe) or Path(settings.ffprobe).is_file()),
            settings.ffprobe,
        )
    )
    checks.append(("PySide6", importlib.util.find_spec("PySide6") is not None, "desktop UI"))
    checks.append(("yt-dlp", importlib.util.find_spec("yt_dlp") is not None, "platform adapters"))
    checks.append(
        (
            "faster-whisper",
            importlib.util.find_spec("faster_whisper") is not None,
            "local transcription",
        )
    )
    checks.append(("sqlite", True, str(paths.database)))
    try:
        test_path = paths.root / ".write-test"
        test_path.write_text("ok", encoding="utf-8")
        test_path.unlink(missing_ok=True)
        writable = True
    except OSError:
        writable = False
    checks.append(("data-writable", writable, str(paths.root)))
    checks.append(("data-root", paths.root.is_dir(), str(paths.root)))
    if args.json:
        print(
            json.dumps(
                [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for name, ok, detail in checks:
            print(f"[{'OK' if ok else '!!'}] {name:<16} {detail}")
        print(f"\nPython {sys.version.split()[0]} · {APP_DISPLAY_NAME} {__version__}")
    critical = {name for name, ok, _ in checks if not ok} & {"ffmpeg", "ffprobe", "data-writable"}
    context.service.shutdown(wait_seconds=0.1)
    return 1 if critical else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-text",
        description="AI Video Text: extract timestamped, evidence-grounded text from videos.",
    )
    parser.add_argument("--version", action="version", version=f"{APP_DISPLAY_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_extract_options(target: argparse.ArgumentParser, *, batch: bool = False) -> None:
        if not batch:
            target.add_argument("--url", action="append", default=[], help="公开视频链接，可重复")
            target.add_argument("--local", action="append", default=[], help="本地视频路径，可重复")
        target.add_argument("--attachment", action="append", default=[], help="附件路径，可重复")
        target.add_argument("--attachment-text", default="", help="补充说明或规则文本")
        target.add_argument("--instruction", default="", help="任务说明")
        target.add_argument(
            "--format",
            default="markdown,json",
            help="逗号分隔：json,markdown,txt,srt,vtt,docx",
        )
        target.add_argument("--output", help="导出目录；省略时使用应用导出目录")
        target.add_argument(
            "--mode",
            choices=[
                "auto",
                "transcript",
                "summary",
                "qa",
                "keyword_extract",
                "structured_notes",
                "script",
                "comparison",
                "custom",
            ],
            default="auto",
        )
        target.add_argument("--language", default="auto")
        target.add_argument("--max-duration", type=int, default=7200)
        target.add_argument("--translate-to", default=None)
        target.add_argument("--speaker-diarization", action="store_true")
        target.add_argument("--remove-ads", action="store_true")
        target.add_argument(
            "--analysis-engine",
            choices=["auto", "local", "llm"],
            default="auto",
            help="内容分析引擎：跟随设置、本地规则或已配置的云端大模型",
        )
        target.add_argument("--no-timestamps", action="store_true")
        target.add_argument("--no-summarize", action="store_true")
        target.add_argument("--request-id", default=None)
        target.add_argument("--timeout", type=float, default=None, help="等待超时秒数")
        target.add_argument("--json", action="store_true", help="仅输出机器可读 JSON")
        target.add_argument("--quiet", action="store_true")

    extract = sub.add_parser("extract", help="创建提取任务并等待结果")
    add_extract_options(extract)
    extract.set_defaults(func=_cmd_extract)

    batch = sub.add_parser("batch", help="批量读取 URL 文件，每个 URL 一个任务")
    batch.add_argument("--input", required=True, help="每行一个 URL 的文本文件")
    add_extract_options(batch, batch=True)
    batch.set_defaults(func=_cmd_batch)

    status = sub.add_parser("status", help="查看任务")
    status.add_argument("task_id")
    status.add_argument("--json", action="store_true")
    status.set_defaults(func=_cmd_status)

    cancel = sub.add_parser("cancel", help="取消任务")
    cancel.add_argument("task_id")
    cancel.add_argument("--wait", action="store_true")
    cancel.add_argument("--timeout", type=float, default=30)
    cancel.set_defaults(func=_cmd_cancel)

    retry = sub.add_parser("retry", help="重试失败或取消的任务（复用检查点）")
    retry.add_argument("task_id")
    retry.add_argument("--timeout", type=float, default=None)
    retry.set_defaults(func=_cmd_retry)

    listing = sub.add_parser("list", help="列出任务")
    listing.add_argument("--status", choices=[item.value for item in TaskStatus])
    listing.add_argument("--platform", choices=[item.value for item in Platform])
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(func=_cmd_list)

    export = sub.add_parser("export", help="重新导出已完成任务")
    export.add_argument("task_id")
    export.add_argument("--format", default="markdown,json")
    export.add_argument("--output")
    export.set_defaults(func=_cmd_export)

    cleanup = sub.add_parser("cleanup", help="清理过期任务数据")
    cleanup.add_argument("--days", type=int, default=None)
    cleanup.set_defaults(func=_cmd_cleanup)

    doctor = sub.add_parser("doctor", help="检查运行环境")
    doctor.add_argument("--json", action="store_true")
    doctor.set_defaults(func=_cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except AppError as exc:
        print(f"{exc.code.value}: {exc.message}", file=sys.stderr)
        if exc.details:
            print(f"Details: {json.dumps(exc.details, ensure_ascii=False)}", file=sys.stderr)
        return 1
    except TimeoutError as exc:
        print(f"TIMEOUT: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"INTERNAL_ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
