"""Human-readable and machine-readable result renderers."""

from __future__ import annotations

import json
from datetime import datetime

from video_text_app.domain.constants import PLATFORM_LABELS
from video_text_app.domain.models import (
    Evidence,
    FindingStatus,
    SourceItem,
    TaskResult,
)
from video_text_app.utils import format_clock


def render_json(result: TaskResult, *, task_name: str = "", include_timestamps: bool = True) -> str:
    payload = result.model_dump(mode="json")
    payload["task_name"] = task_name
    return json.dumps(payload, ensure_ascii=False, indent=2)


def render_markdown(
    result: TaskResult, *, task_name: str = "", include_timestamps: bool = True
) -> str:
    lines: list[str] = ["# 视频相关内容提取结果", ""]
    if task_name:
        lines.append(f"**任务**：{task_name}")
    lines.append(f"**生成时间**：{_local_time(result.completed_at or result.created_at)}")
    lines.append(f"**任务 ID**：`{result.task_id}`")
    lines.append("")
    if not result.items:
        lines.extend(["## 未找到内容", "任务没有产生可导出的视频结果。", ""])
    for index, item in enumerate(result.items, start=1):
        lines.extend(_markdown_item(index, item, include_timestamps))
    if result.errors:
        lines.extend(["## 错误", ""])
        for error in result.errors:
            lines.append(
                f"- **{error.code.value}**：{error.message}"
                + (f"（{error.next_action}）" if error.next_action else "")
            )
        lines.append("")
    if result.warnings:
        lines.extend(["## 全局警告", ""])
        lines.extend(f"- {warning}" for warning in result.warnings)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _markdown_item(index: int, item: SourceItem, include_timestamps: bool) -> list[str]:
    source = item.source
    title = source.title or f"视频 {index}"
    lines = [f"## 视频 {index}：{title}", ""]
    platform = PLATFORM_LABELS.get(source.platform.value, source.platform.value)
    lines.append(f"- **平台**：{platform}")
    if source.original_url:
        lines.append(f"- **链接**：{source.original_url}")
    if source.local_path:
        lines.append(f"- **本地文件**：{source.local_path}")
    if source.author:
        lines.append(f"- **作者**：{source.author}")
    if source.duration_seconds:
        lines.append(f"- **时长**：{format_clock(source.duration_seconds)}")
    lines.append(f"- **状态**：{item.status.value}")
    lines.append("")
    if item.error:
        lines.extend(
            [
                "## 未找到内容",
                f"- {item.error.message}",
                f"- 下一步：{item.error.next_action}",
                "",
            ]
        )
        return lines
    if not item.transcript:
        lines.extend(["## 未找到内容", "- 没有可用转写。", ""])
        return lines

    if item.related_content:
        lines.extend(["### 相关内容", ""])
        for finding in item.related_content:
            lines.append(f"#### {finding.topic}")
            lines.append("")
            if finding.status is FindingStatus.NOT_FOUND:
                lines.append("未在视频中找到足够证据。")
                lines.append("")
            if finding.summary:
                lines.append(finding.summary)
                lines.append("")
            if finding.evidence:
                lines.append("**证据**")
                lines.append("")
                lines.extend(_markdown_evidence(evidence) for evidence in finding.evidence)
                lines.append("")
    if item.warnings:
        lines.extend(["### 警告", ""])
        lines.extend(f"- {warning}" for warning in item.warnings)
        lines.append("")
    lines.extend(["### 完整转写", ""])
    if item.transcript.segments:
        for segment in item.transcript.segments:
            stamp = f"**[{format_clock(segment.start)}]** " if include_timestamps else ""
            speaker = f"{segment.speaker}: " if segment.speaker else ""
            lines.append(f"{stamp}{speaker}{segment.text}")
            lines.append("")
    else:
        lines.append("未识别到语音内容。")
        lines.append("")
    return lines


def _markdown_evidence(evidence: Evidence) -> str:
    quote = evidence.quote.replace("\n", " ").strip()
    if evidence.segment_id:
        if evidence.start is not None:
            stamp = f"[{format_clock(evidence.start)}–{format_clock(evidence.end)}]"
        else:
            stamp = "[视频]"
        return f"- {stamp} “{quote}”"
    location = _location_text(evidence)
    return f"- `{evidence.file_name or '附件'}`{location} “{quote}”"


def render_txt(result: TaskResult, *, task_name: str = "", include_timestamps: bool = True) -> str:
    lines: list[str] = ["视频相关内容提取结果", "=" * 24, ""]
    if task_name:
        lines.extend([f"任务：{task_name}", ""])
    for index, item in enumerate(result.items, start=1):
        source = item.source
        lines.append(f"视频 {index}：{source.title or '未命名视频'}")
        lines.append(f"平台：{PLATFORM_LABELS.get(source.platform.value, source.platform.value)}")
        if source.original_url:
            lines.append(f"链接：{source.original_url}")
        if source.duration_seconds:
            lines.append(f"时长：{format_clock(source.duration_seconds)}")
        lines.append("")
        if item.error:
            lines.append(f"未找到内容：{item.error.message}")
            lines.append("")
            continue
        for finding in item.related_content:
            lines.append(f"[{finding.topic}]")
            lines.append(finding.summary)
            for evidence in finding.evidence:
                if evidence.segment_id and evidence.start is not None:
                    stamp = f"[{format_clock(evidence.start)}] "
                else:
                    stamp = f"[{evidence.file_name or '附件'}] "
                lines.append(f"  {stamp}{evidence.quote}")
            lines.append("")
        if item.transcript and item.transcript.segments:
            lines.append("完整转写")
            for segment in item.transcript.segments:
                stamp = f"[{format_clock(segment.start)}] " if include_timestamps else ""
                lines.append(f"{stamp}{segment.text}")
            lines.append("")
    if result.errors:
        lines.append("错误")
        for error in result.errors:
            lines.append(f"- {error.code.value}: {error.message}")
    return "\n".join(lines).rstrip() + "\n"


def render_srt(item: SourceItem) -> str:
    if not item.transcript:
        return ""
    blocks: list[str] = []
    for index, segment in enumerate(item.transcript.segments, start=1):
        blocks.append(
            f"{index}\n{_srt_time(segment.start)} --> {_srt_time(segment.end)}\n{segment.text}\n"
        )
    return "\n".join(blocks)


def render_vtt(item: SourceItem) -> str:
    lines = ["WEBVTT", ""]
    if not item.transcript:
        return "\n".join(lines)
    for segment in item.transcript.segments:
        lines.append(f"{_vtt_time(segment.start)} --> {_vtt_time(segment.end)}")
        lines.append(segment.text)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def subtitle_filename_suffix(index: int, total: int) -> str:
    return f"_item{index:02d}" if total > 1 else ""


def render_docx(
    result: TaskResult,
    *,
    task_name: str = "",
    include_timestamps: bool = True,
    output_path: str = "",
) -> None:
    """Render a compact Word document. Raises ImportError if python-docx is absent."""

    from docx import Document
    from docx.shared import Pt

    document = Document()
    document.add_heading("视频相关内容提取结果", level=0)
    if task_name:
        document.add_paragraph(f"任务：{task_name}")
    document.add_paragraph(f"任务 ID：{result.task_id}")
    document.add_paragraph(f"生成时间：{_local_time(result.completed_at or result.created_at)}")
    for index, item in enumerate(result.items, start=1):
        source = item.source
        document.add_heading(f"视频 {index}：{source.title or '未命名视频'}", level=1)
        meta = [
            f"平台：{PLATFORM_LABELS.get(source.platform.value, source.platform.value)}",
        ]
        if source.original_url:
            meta.append(f"链接：{source.original_url}")
        if source.author:
            meta.append(f"作者：{source.author}")
        if source.duration_seconds:
            meta.append(f"时长：{format_clock(source.duration_seconds)}")
        for line in meta:
            document.add_paragraph(line)
        if item.error:
            document.add_heading("未找到内容", level=2)
            document.add_paragraph(item.error.message)
            continue
        for finding in item.related_content:
            document.add_heading(finding.topic, level=2)
            if finding.summary:
                document.add_paragraph(finding.summary)
            if finding.evidence:
                document.add_paragraph("证据")
                for evidence in finding.evidence:
                    text = (
                        f"[{format_clock(evidence.start)}] {evidence.quote}"
                        if evidence.segment_id
                        else f"{evidence.file_name or '附件'}{_location_text(evidence)} {evidence.quote}"
                    )
                    paragraph = document.add_paragraph(text, style="List Bullet")
                    for run in paragraph.runs:
                        run.font.size = Pt(9)
        if item.warnings:
            document.add_heading("警告", level=2)
            for warning in item.warnings:
                document.add_paragraph(warning, style="List Bullet")
        if item.transcript and item.transcript.segments:
            document.add_heading("完整转写", level=2)
            for segment in item.transcript.segments:
                stamp = f"[{format_clock(segment.start)}] " if include_timestamps else ""
                paragraph = document.add_paragraph(f"{stamp}{segment.text}")
                for run in paragraph.runs:
                    run.font.size = Pt(9)
    if result.errors:
        document.add_heading("错误", level=1)
        for error in result.errors:
            document.add_paragraph(f"{error.code.value}: {error.message}", style="List Bullet")
    if output_path:
        document.save(output_path)


def _srt_time(seconds: float | None) -> str:
    total_ms = max(0, round((seconds or 0) * 1000))
    hours, remainder = divmod(total_ms, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def _vtt_time(seconds: float | None) -> str:
    return _srt_time(seconds).replace(",", ".")


def _local_time(value: datetime) -> str:
    try:
        return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OSError):
        return value.isoformat()


def _location_text(evidence: Evidence) -> str:
    location = evidence.location
    if location is None:
        return ""
    parts: list[str] = []
    if location.page:
        parts.append(f"第 {location.page} 页")
    if location.paragraph:
        if location.paragraph_end and location.paragraph_end != location.paragraph:
            parts.append(f"第 {location.paragraph}–{location.paragraph_end} 段")
        else:
            parts.append(f"第 {location.paragraph} 段")
    if location.line:
        if location.line_end and location.line_end != location.line:
            parts.append(f"第 {location.line}–{location.line_end} 行")
        else:
            parts.append(f"第 {location.line} 行")
    if location.json_path:
        parts.append(location.json_path)
    return f" · {' · '.join(parts)}" if parts else ""
