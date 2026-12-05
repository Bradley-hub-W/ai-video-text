"""LLM-backed analysis with a strict evidence contract and local fallback.

The remote model is only allowed to *select and summarise* statements that exist
in the transcript. Evidence quotes are filled from the transcript by this module,
never from model output, so a hallucinated quote can never reach a result file.
"""

from __future__ import annotations

import re

from video_text_app.application.analysis import (
    AD_MARKERS,
    LocalGroundedAnalyzer,
    validate_evidence,
)
from video_text_app.domain.models import (
    Evidence,
    Finding,
    FindingStatus,
    ParsedDocument,
    Transcript,
    TranscriptSegment,
)
from video_text_app.domain.states import OutputMode
from video_text_app.infrastructure.llm.client import LLMError, parse_json_object
from video_text_app.logging_config import get_logger
from video_text_app.utils import format_clock, new_id, truncate

logger = get_logger(__name__)

_SYSTEM_PROMPT = """你是「AI Video Text」的视频内容分析器。
输入包含：用户任务说明、可选的附件背景、以及带编号与时间戳的视频转写片段。

硬性规则：
1. 只能使用给定的转写与附件内容，不得引入外部知识，不得编造事实或数字。
2. 每条结论必须在 evidence 中列出支撑它的转写片段编号（如 "S12"），最多 4 个。
3. 转写中没有依据时，status 用 "not_found"，并明确说明「视频中未找到足够证据」。
4. 摘要要能替代观看：按任务要求归纳、对比或回答，不要只复述一整段原话。
5. 默认使用简体中文输出；若任务说明指定了其他语言，则跟随任务说明。
6. 只输出 JSON 对象，不要 Markdown 代码块、不要解释文字。

JSON 结构：
{"findings":[{"topic":"不超过40字","summary":"2-4句结论","evidence":["S12","S15"],"status":"found","confidence":0.0}]}"""

_MODE_INSTRUCTIONS: dict[OutputMode, str] = {
    OutputMode.SUMMARY: "输出 3-8 条按时间顺序的要点，覆盖视频主线。",
    OutputMode.KEYWORD_EXTRACT: "围绕任务说明中的主题逐条提取，每条给出视频中的具体说法。",
    OutputMode.QA: "逐条回答问题；每个问题一条结论，答案必须来自转写。",
    OutputMode.STRUCTURED_NOTES: "输出结构化笔记：主题、要点、可执行步骤或风险提示。",
    OutputMode.SCRIPT: "整理成可复用的脚本素材：钩子、论点、案例、结尾。",
    OutputMode.COMPARISON: "对照附件中的规则或主题，指出视频中一致、缺失或冲突的地方。",
    OutputMode.CUSTOM: "严格按用户的任务说明筛选与组织内容。",
    OutputMode.TRANSCRIPT: "只输出转写，不生成结论。",
}

_SEGMENT_REF = re.compile(r"S\s*(\d{1,5})", re.IGNORECASE)


class LLMAnalyzer:
    """Turns a transcript into findings through an OpenAI-compatible model."""

    name = "llm-grounded"

    def __init__(
        self,
        client,
        *,
        model_label: str = "",
        max_input_chars: int = 24_000,
        fallback: LocalGroundedAnalyzer | None = None,
    ) -> None:
        self.client = client
        self.model_label = model_label
        self.max_input_chars = max(2000, max_input_chars)
        self.fallback = fallback or LocalGroundedAnalyzer()

    # ------------------------------------------------------------------ entry
    def analyze(
        self,
        *,
        transcript: Transcript,
        documents: list[ParsedDocument],
        instruction: str,
        mode: str,
        remove_ads: bool,
        max_findings: int,
        warnings: list[str],
    ) -> list[Finding]:
        try:
            output_mode = OutputMode(mode)
        except ValueError:
            output_mode = OutputMode.CUSTOM
        segments = list(transcript.segments)
        if remove_ads:
            kept = [segment for segment in segments if not AD_MARKERS.search(segment.text)]
            filtered = len(segments) - len(kept)
            segments = kept
            if filtered:
                warnings.append(f"已过滤 {filtered} 个推广片段；完整转写保持不变。")
        if not segments or output_mode is OutputMode.TRANSCRIPT:
            return self.fallback.analyze(
                transcript=transcript,
                documents=documents,
                instruction=instruction,
                mode=mode,
                remove_ads=remove_ads,
                max_findings=max_findings,
                warnings=warnings,
            )

        try:
            findings = self._remote_findings(
                segments=segments,
                documents=documents,
                instruction=instruction,
                output_mode=output_mode,
                max_findings=max_findings,
                warnings=warnings,
            )
        except LLMError as exc:
            logger.warning(
                "Cloud analysis failed; falling back to local rules",
                extra={"event": "llm_fallback", "model": getattr(self.client, "model", "")},
            )
            warnings.append(f"云端模型分析失败：{exc.message} 已回退到本地规则分析。")
            return self.fallback.analyze(
                transcript=transcript,
                documents=documents,
                instruction=instruction,
                mode=mode,
                remove_ads=remove_ads,
                max_findings=max_findings,
                warnings=warnings,
            )

        if not findings:
            findings = [
                Finding(
                    finding_id=new_id("find"),
                    topic="未找到内容",
                    summary="视频中未找到与任务说明足够相关的证据。",
                    status=FindingStatus.NOT_FOUND,
                    category=output_mode.value,
                )
            ]
        findings = findings[:max_findings]
        validate_evidence(findings, segments, documents, warnings)
        return findings

    # --------------------------------------------------------------- request
    def _remote_findings(
        self,
        *,
        segments: list[TranscriptSegment],
        documents: list[ParsedDocument],
        instruction: str,
        output_mode: OutputMode,
        max_findings: int,
        warnings: list[str],
    ) -> list[Finding]:
        block, used, omitted = self._transcript_block(segments)
        if omitted:
            warnings.append(
                f"转写较长，已按上下文预算采样 {len(used)}/{len(segments)} 段送入模型。"
            )
        user_prompt = self._user_prompt(
            instruction=instruction,
            output_mode=output_mode,
            documents=documents,
            transcript_block=block,
            max_findings=max_findings,
        )
        reply = self.client.complete(
            [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=min(4096, 900 + max_findings * 220),
            json_mode=True,
        )
        return self._parse_findings(reply, segments, output_mode)

    def _user_prompt(
        self,
        *,
        instruction: str,
        output_mode: OutputMode,
        documents: list[ParsedDocument],
        transcript_block: str,
        max_findings: int,
    ) -> str:
        parts = [
            f"输出模式：{output_mode.value}",
            f"模式要求：{_MODE_INSTRUCTIONS.get(output_mode, _MODE_INSTRUCTIONS[OutputMode.CUSTOM])}",
            f"最多结论数：{max_findings}",
        ]
        if instruction.strip():
            parts.append("用户任务说明：\n" + truncate(instruction.strip(), 4000))
        else:
            parts.append("用户任务说明：（未提供，按模式要求自行归纳）")
        doc_block = self._document_block(documents)
        if doc_block:
            parts.append("附件背景（仅作规则与背景参考，证据仍必须来自转写片段）：\n" + doc_block)
        parts.append("视频转写片段（格式：[编号] 时间 文本）：\n" + transcript_block)
        return "\n\n".join(parts)

    def _transcript_block(
        self, segments: list[TranscriptSegment]
    ) -> tuple[str, list[TranscriptSegment], bool]:
        lines = [
            f"[S{index}] {format_clock(segment.start)} {truncate(segment.text, 400)}"
            for index, segment in enumerate(segments, start=1)
        ]
        total = sum(len(line) + 1 for line in lines)
        if total <= self.max_input_chars:
            return "\n".join(lines), segments, False
        budget = max(2000, self.max_input_chars)
        step = max(1, -(-total // budget))
        selected: list[TranscriptSegment] = []
        selected_lines: list[str] = []
        used_chars = 0
        for index, (segment, line) in enumerate(zip(segments, lines, strict=True), start=1):
            if (index - 1) % step and index != len(segments):
                continue
            if used_chars + len(line) > budget and selected:
                break
            selected.append(segment)
            selected_lines.append(line)
            used_chars += len(line) + 1
        selected_lines.append(
            f"（共 {len(segments)} 段，因长度限制按约每 {step} 段采样，未列出的片段未参与分析。）"
        )
        return "\n".join(selected_lines), selected, True

    @staticmethod
    def _document_block(documents: list[ParsedDocument]) -> str:
        if not documents:
            return ""
        blocks: list[str] = []
        budget = 6000
        for document in documents[:6]:
            text = document.content.strip()
            if not text:
                continue
            remaining = budget - sum(len(block) for block in blocks)
            if remaining < 400:
                break
            blocks.append(f"《{document.file_name}》\n{truncate(text, min(3000, remaining))}")
        return "\n\n".join(blocks)

    # ----------------------------------------------------------------- parse
    def _parse_findings(
        self,
        reply: str,
        segments: list[TranscriptSegment],
        output_mode: OutputMode,
    ) -> list[Finding]:
        payload = parse_json_object(reply)
        raw_findings = payload.get("findings")
        if not isinstance(raw_findings, list):
            raise LLMError("模型返回缺少 findings 数组。")
        by_ref = {f"S{index}": segment for index, segment in enumerate(segments, start=1)}
        findings: list[Finding] = []
        for item in raw_findings:
            if not isinstance(item, dict):
                continue
            summary = str(item.get("summary") or "").strip()
            topic = str(item.get("topic") or "").strip()
            if not summary and not topic:
                continue
            status_text = str(item.get("status") or "found").strip().lower()
            refs = _refs(item.get("evidence"))
            chosen = [by_ref[ref] for ref in refs if ref in by_ref]
            if not chosen:
                status = (
                    FindingStatus.INFERRED if status_text == "inferred" else FindingStatus.NOT_FOUND
                )
                if status is FindingStatus.NOT_FOUND and status_text != "not_found":
                    # The model claimed support but cited nothing traceable.
                    summary = "视频中未找到足够证据。"
            else:
                status = (
                    FindingStatus.INFERRED if status_text == "inferred" else FindingStatus.FOUND
                )
            confidence = _confidence(item.get("confidence"))
            if confidence is None and chosen:
                values = [
                    segment.confidence for segment in chosen if segment.confidence is not None
                ]
                confidence = round(sum(values) / len(values), 3) if values else None
            findings.append(
                Finding(
                    finding_id=new_id("find"),
                    topic=truncate(topic or summary, 80),
                    summary=truncate(summary or topic, 2000),
                    evidence=[
                        Evidence(
                            segment_id=segment.segment_id,
                            start=segment.start,
                            end=segment.end,
                            quote=segment.text,
                        )
                        for segment in chosen
                    ],
                    status=status,
                    category=output_mode.value,
                    confidence=confidence,
                )
            )
        return findings


def _refs(value: object) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    refs: list[str] = []
    for item in value:
        if isinstance(item, int):
            refs.append(f"S{item}")
            continue
        if isinstance(item, dict):
            item = (
                item.get("id")
                or item.get("segment")
                or item.get("ref")
                or item.get("segment_id")
                or ""
            )
        text = str(item).strip()
        match = _SEGMENT_REF.search(text)
        if match:
            refs.append(f"S{int(match.group(1))}")
        elif text.isdigit():
            refs.append(f"S{int(text)}")
    return list(dict.fromkeys(refs))[:4]


def _confidence(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return round(max(0.0, min(1.0, number)), 3)
