"""Deterministic, grounded analysis over transcripts and attachment chunks.

The default analyzer is intentionally extractive: every conclusion points to an
exact quote with a timestamp or a document location. It never invents a statement
that is absent from the transcript. This makes the product useful offline and
gives a future LLM analyzer a strict evidence contract to implement.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from video_text_app.domain.models import (
    Evidence,
    Finding,
    FindingStatus,
    ParsedDocument,
    Transcript,
    TranscriptSegment,
)
from video_text_app.domain.states import OutputMode
from video_text_app.utils import format_clock, new_id, truncate

_CJK_RUN = re.compile(r"[\u3400-\u9fff]{2,}")
_EN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_+.-]{2,29}")
_QUOTED = re.compile(r"[“\"「『']([^”\"」』']{2,40})[”\"」』']")
_QUESTION_RE = re.compile(r"[?？]\s*$")
_QUESTION_START = re.compile(
    r"^(如何|怎么|怎样|哪些|哪个|是否|为什么|什么|谁|何时|多少|请问|能否|可否)"
)
_NUMBER_CN = {
    "一": 1,
    "二": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
    "十": 10,
}
_COUNT_RE = re.compile(r"([0-9]+|[一二三四五六七八九十])\s*(?:个|条|点)")
AD_MARKERS = re.compile(
    r"关注|点赞|订阅|转发|评论|小黄车|购物车|下单|优惠|折扣|领券|广告|赞助|"
    r"商务合作|加微信|链接在|购买|商城|直播间|粉丝团|一键三连|投币|收藏"
)
_STOP_TERMS = {
    "视频",
    "内容",
    "提取",
    "相关",
    "以下",
    "我们",
    "这个",
    "那个",
    "可以",
    "需要",
    "进行",
    "一个",
    "以及",
    "如果",
    "因为",
    "所以",
    "但是",
    "然后",
    "没有",
    "什么",
    "怎么",
    "如何",
    "是否",
    "哪些",
    "任务",
    "说明",
    "文件",
    "资料",
    "附件",
    "以下为",
    "请根据",
    "输出",
    "整理",
    "分析",
    "只提取",
    "有关",
    "时间戳",
    "the",
    "and",
    "for",
    "with",
    "this",
    "that",
    "from",
    "video",
    "content",
    "extract",
}
_STOP_CHARS = set("的了是在和与及或就都而极其这那有为对将从被把让给还也但很着过地得")
_EXPLICIT_PREFIX = re.compile(
    r"^(?:关键词|关键字|产品名|人物名|术语|主题|分类|需要忽略|忽略|排除|保留|关注点|问题)\s*[:：]\s*"
)
_SEPARATORS = re.compile(r"[,，、;；/|]+|(?:\band\b)|(?:以及)|(?:和)|(?:及)|(?:与)")
_BULLET_PREFIX = re.compile(r"^\s*(?:[-*•·]|\d+[.)、]|[（(]\d+[)）])\s*")


@dataclass
class _Context:
    transcript: Transcript
    documents: list[ParsedDocument]
    instruction: str
    segments: list[TranscriptSegment]
    terms: list[str]
    questions: list[str]
    warnings: list[str] = field(default_factory=list)
    ads_filtered: int = 0


class LocalGroundedAnalyzer:
    name = "local-grounded"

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
        ads_filtered = 0
        if remove_ads:
            kept = [segment for segment in segments if not AD_MARKERS.search(segment.text)]
            ads_filtered = len(segments) - len(kept)
            segments = kept
            if ads_filtered:
                warnings.append(f"已从关联结果中过滤 {ads_filtered} 个推广片段；完整转写保持不变。")
        if not segments:
            warnings.append("没有可用于关联分析的转写片段。")
        context = _Context(
            transcript=transcript,
            documents=documents,
            instruction=instruction,
            segments=segments,
            terms=[],
            questions=_extract_questions(documents, instruction),
            warnings=warnings,
            ads_filtered=ads_filtered,
        )
        context.terms = _extract_terms(context)
        if not context.terms and output_mode not in {OutputMode.TRANSCRIPT, OutputMode.SUMMARY}:
            warnings.append("未能从任务说明或附件中提取出可用关键词。")

        if not segments:
            return [
                Finding(
                    finding_id=new_id("find"),
                    topic="未找到内容",
                    summary="视频没有可分析的转写内容，无法提供证据。",
                    status=FindingStatus.NOT_FOUND,
                    category=output_mode.value,
                )
            ]

        if output_mode is OutputMode.TRANSCRIPT:
            return []
        if output_mode is OutputMode.QA and not context.questions:
            warnings.append("未找到问题清单，已改为按关键词提取。")
            output_mode = OutputMode.KEYWORD_EXTRACT
        if output_mode is OutputMode.SUMMARY:
            findings = [self._summary_finding(context)]
        elif output_mode is OutputMode.QA:
            findings = self._qa_findings(context)
        elif output_mode is OutputMode.KEYWORD_EXTRACT:
            findings = self._keyword_findings(context)
        elif output_mode is OutputMode.STRUCTURED_NOTES:
            findings = self._structured_notes(context)
        elif output_mode is OutputMode.SCRIPT:
            findings = [self._script_finding(context)]
        elif output_mode is OutputMode.COMPARISON:
            findings = self._comparison_findings(context)
        else:
            findings = self._custom_findings(context)

        findings = findings[:max_findings]
        validate_evidence(findings, segments, context.documents, warnings)
        return findings

    # --------------------------------------------------------------- summary
    def _summary_finding(self, context: _Context) -> Finding:
        count = _requested_point_count(context.instruction)
        chosen = _select_summary_segments(context.segments, context.terms, count)
        if not chosen:
            return Finding(
                finding_id=new_id("find"),
                topic="内容摘要",
                summary="视频中没有可提取的有效语句。",
                status=FindingStatus.NOT_FOUND,
                category=OutputMode.SUMMARY.value,
            )
        lines = [
            f"{index}. [{format_clock(segment.start)}] {truncate(segment.text, 220)}"
            for index, segment in enumerate(chosen, start=1)
        ]
        return Finding(
            finding_id=new_id("find"),
            topic="内容摘要",
            summary="\n".join(lines),
            evidence=_evidence_for_segments(chosen),
            category=OutputMode.SUMMARY.value,
            confidence=_average_confidence(chosen),
        )

    # --------------------------------------------------------------------- QA
    def _qa_findings(self, context: _Context) -> list[Finding]:
        findings: list[Finding] = []
        for question in context.questions:
            terms = _terms_for_question(question, context)
            scored: list[tuple[float, TranscriptSegment]] = []
            for segment in context.segments:
                hits = sum(1 for term in terms if term.casefold() in segment.text.casefold())
                if hits:
                    scored.append((hits, segment))
            scored.sort(key=lambda item: (-item[0], item[1].start))
            chosen = _dedupe_segments([segment for _, segment in scored[:4]])
            if chosen:
                answer = "视频原话：" + " ".join(truncate(seg.text, 240) for seg in chosen)
                findings.append(
                    Finding(
                        finding_id=new_id("find"),
                        topic=truncate(question, 80),
                        summary=answer,
                        evidence=_evidence_for_segments(
                            chosen, documents=context.documents, terms=terms
                        ),
                        category=OutputMode.QA.value,
                        confidence=_average_confidence(chosen),
                    )
                )
            else:
                findings.append(
                    Finding(
                        finding_id=new_id("find"),
                        topic=truncate(question, 80),
                        summary="视频中未找到足够证据。",
                        evidence=[],
                        status=FindingStatus.NOT_FOUND,
                        category=OutputMode.QA.value,
                    )
                )
        return findings

    # ---------------------------------------------------------------- keyword
    def _keyword_findings(self, context: _Context) -> list[Finding]:
        findings: list[Finding] = []
        for term in context.terms:
            indexes = _matching_segments(term, context.segments)
            if indexes:
                findings.append(self._term_finding(term, context, indexes))
        if not findings:
            findings.append(
                Finding(
                    finding_id=new_id("find"),
                    topic="未找到相关内容",
                    summary="视频中未找到足够证据支持任务说明中的关键词。",
                    evidence=[],
                    status=FindingStatus.NOT_FOUND,
                    category=OutputMode.KEYWORD_EXTRACT.value,
                )
            )
        return findings

    def _term_finding(self, term: str, context: _Context, indexes: list[int]) -> Finding:
        chosen = [context.segments[index] for index in indexes[:4]]
        summary = "视频原话：" + " ".join(truncate(segment.text, 240) for segment in chosen)
        return Finding(
            finding_id=new_id("find"),
            topic=truncate(term, 80),
            summary=summary,
            evidence=_evidence_for_segments(chosen, documents=context.documents, terms=[term]),
            category=OutputMode.KEYWORD_EXTRACT.value,
            confidence=_average_confidence(chosen),
        )

    # -------------------------------------------------------- structured notes
    def _structured_notes(self, context: _Context) -> list[Finding]:
        findings: list[Finding] = [self._summary_finding(context)]
        used_topics = 0
        for term in context.terms:
            indexes = _matching_segments(term, context.segments)
            if not indexes:
                continue
            findings.append(self._term_finding(term, context, indexes))
            used_topics += 1
            if used_topics >= 6:
                break
        if used_topics == 0:
            context.warnings.append("结构化笔记没有匹配到附件关键词，仅提供摘要。")
        return findings

    # ----------------------------------------------------------------- script
    def _script_finding(self, context: _Context) -> Finding:
        scored: list[tuple[float, TranscriptSegment]] = []
        for segment in context.segments:
            hits = sum(1 for term in context.terms if term.casefold() in segment.text.casefold())
            score = hits * 2 + min(len(segment.text), 200) / 200
            scored.append((score, segment))
        scored.sort(key=lambda item: (-item[0], item[1].start))
        chosen = _select_non_adjacent([segment for _, segment in scored], 8)
        chosen.sort(key=lambda segment: segment.start)
        if not chosen:
            return Finding(
                finding_id=new_id("find"),
                topic="脚本素材",
                summary="视频中没有可用于脚本的语句。",
                status=FindingStatus.NOT_FOUND,
                category=OutputMode.SCRIPT.value,
            )
        lines = [f"[{format_clock(seg.start)}] {seg.text}" for seg in chosen]
        return Finding(
            finding_id=new_id("find"),
            topic="脚本素材（按原话整理）",
            summary="\n".join(lines),
            evidence=_evidence_for_segments(chosen),
            category=OutputMode.SCRIPT.value,
            confidence=_average_confidence(chosen),
        )

    # ------------------------------------------------------------- comparison
    def _comparison_findings(self, context: _Context) -> list[Finding]:
        findings: list[Finding] = []
        for term in context.terms:
            indexes = _matching_segments(term, context.segments)
            doc_evidence = _document_evidence(context.documents, [term])
            if indexes:
                chosen = [context.segments[index] for index in indexes[:3]]
                findings.append(
                    Finding(
                        finding_id=new_id("find"),
                        topic=truncate(term, 80),
                        summary="视频与附件均提及该主题，视频原话："
                        + " ".join(truncate(seg.text, 220) for seg in chosen),
                        evidence=[
                            *_evidence_for_segments(chosen),
                            *doc_evidence,
                        ],
                        category=OutputMode.COMPARISON.value,
                        confidence=_average_confidence(chosen),
                    )
                )
            elif doc_evidence:
                findings.append(
                    Finding(
                        finding_id=new_id("find"),
                        topic=truncate(term, 80),
                        summary="附件提及该主题，但视频中未找到足够证据。",
                        evidence=doc_evidence,
                        status=FindingStatus.NOT_FOUND,
                        category=OutputMode.COMPARISON.value,
                    )
                )
        if not findings:
            findings.append(self._summary_finding(context))
        return findings

    # ----------------------------------------------------------------- custom
    def _custom_findings(self, context: _Context) -> list[Finding]:
        keyword_findings = self._keyword_findings(context)
        if any(item.status is FindingStatus.FOUND for item in keyword_findings):
            return keyword_findings
        context.warnings.append("自定义说明没有直接匹配到视频关键词，已提供摘要作为兜底。")
        return [self._summary_finding(context), *keyword_findings]


def _normalise_term(term: str) -> str:
    return re.sub(r"\s+", " ", term).strip(" \t\r\n,，。.;；:：!?！？-—*•·")


def _extract_terms(context: _Context) -> list[str]:
    explicit: set[str] = set()
    texts = [context.instruction] + [document.content for document in context.documents]
    for text in texts:
        for match in _QUOTED.findall(text):
            cleaned = _normalise_term(match)
            if 2 <= len(cleaned) <= 30:
                explicit.add(cleaned)
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            prefix_match = _EXPLICIT_PREFIX.match(line)
            if prefix_match:
                for part in _SEPARATORS.split(line[prefix_match.end() :]):
                    term = _normalise_term(part)
                    if 2 <= len(term) <= 30:
                        explicit.add(term)
            bullet = _BULLET_PREFIX.match(line)
            if bullet and len(line) <= 60:
                term = _normalise_term(line[bullet.end() :])
                if 2 <= len(term) <= 24:
                    explicit.add(term)
            if len(line) <= 60:
                parts = [part for part in _SEPARATORS.split(line) if part.strip()]
                if len(parts) > 1 or len(line) <= 18:
                    for part in parts:
                        term = _normalise_term(part)
                        term = re.sub(r"^(?:只|请|并|把|将|从|提取|输出|整理|分析|筛选)+", "", term)
                        if 2 <= len(term) <= 24:
                            explicit.add(term)
        if text is context.instruction:
            for part in _SEPARATORS.split(text):
                term = _normalise_term(part)
                term = re.sub(r"^(?:只|请|并|把|将|从|提取|输出|整理|分析|筛选)+", "", term)
                if 2 <= len(term) <= 16:
                    explicit.add(term)

    context_texts = [
        "\n".join(line for line in text.splitlines() if len(line.strip()) <= 80)[:60_000]
        for text in texts
    ]
    candidates: Counter[str] = Counter()
    for text in context_texts:
        for match in _CJK_RUN.finditer(text):
            run = match.group(0)
            for size in (2, 3, 4):
                if len(run) < size:
                    continue
                for index in range(0, len(run) - size + 1):
                    term = run[index : index + size]
                    if term in _STOP_TERMS or any(char in _STOP_CHARS for char in term):
                        continue
                    candidates[term] += 1
        for match in _EN_WORD.finditer(text):
            term = match.group(0).lower()
            if term not in _STOP_TERMS:
                candidates[term] += 1
    for term in explicit:
        candidates[term] += 8

    transcript_lower = context.transcript.full_text.casefold()
    instruction_lower = context.instruction.casefold()
    scored: list[tuple[float, str]] = []
    for term, frequency in candidates.items():
        if len(term) < 2 or len(term) > 30:
            continue
        term_lower = term.casefold()
        occurrences = transcript_lower.count(term_lower)
        explicit_boost = 4.0 if term in explicit else 1.0
        instruction_boost = 2.5 if term_lower in instruction_lower else 1.0
        if occurrences == 0 and term not in explicit:
            continue
        length_factor = 1.0 + min(len(term), 8) / 10
        score = (occurrences + 0.2) * explicit_boost * instruction_boost * length_factor
        score += min(frequency, 50) * 0.05
        scored.append((score, term))
    scored.sort(key=lambda item: (-item[0], -len(item[1]), item[1]))
    selected: list[str] = []
    for _score, term in scored:
        if any(term != other and term in other for other in selected):
            continue
        if any(term != other and other in term for other in selected):
            continue
        selected.append(term)
        if len(selected) >= 10:
            break
    if not selected:
        # A missing evidence term should still appear in comparison output.
        for term in list(explicit)[:8]:
            selected.append(term)
    return selected


def _matching_segments(term: str, segments: list[TranscriptSegment]) -> list[int]:
    needle = term.casefold()
    return [
        index
        for index, segment in enumerate(segments)
        if needle and needle in segment.text.casefold()
    ]


def _extract_questions(documents: list[ParsedDocument], instruction: str) -> list[str]:
    questions: list[str] = []
    texts = [instruction] + [document.content for document in documents]
    for text in texts:
        for raw_line in text.splitlines():
            line = _BULLET_PREFIX.sub("", raw_line.strip()).strip()
            if not line:
                continue
            if 4 <= len(line) <= 240 and (_QUESTION_RE.search(line) or _QUESTION_START.match(line)):
                questions.append(line)
    return list(dict.fromkeys(questions))[:12]


def _terms_for_question(question: str, context: _Context) -> list[str]:
    text = question.casefold()
    pieces: list[str] = [term for term in context.terms if term.casefold() in text]
    for run in _CJK_RUN.findall(question):
        for size in range(2, min(5, len(run) + 1)):
            for index in range(0, len(run) - size + 1):
                piece = run[index : index + size]
                if piece not in _STOP_TERMS:
                    pieces.append(piece)
    for match in _EN_WORD.finditer(question):
        if match.group(0).lower() not in _STOP_TERMS:
            pieces.append(match.group(0).lower())
    unique = list(dict.fromkeys(pieces))
    transcript = context.transcript.full_text.casefold()
    unique.sort(key=lambda term: (term.casefold() not in transcript, -len(term)))
    return unique[:6]


def _select_summary_segments(
    segments: list[TranscriptSegment], terms: list[str], count: int
) -> list[TranscriptSegment]:
    if not segments:
        return []
    target = max(1, min(10, count))
    scored: list[tuple[float, TranscriptSegment]] = []
    for segment in segments:
        text = segment.text.casefold()
        keyword_hits = sum(1 for term in terms if term.casefold() in text)
        informative = min(len(segment.text), 180) / 180
        digit_bonus = 0.4 if re.search(r"\d", segment.text) else 0.0
        score = keyword_hits * 2.5 + informative + digit_bonus
        scored.append((score, segment))
    scored.sort(key=lambda item: (-item[0], item[1].start))
    chosen = _select_non_adjacent([segment for _, segment in scored], target)
    if len(chosen) < target:
        # Preserve chronological coverage when keyword scores are sparse.
        step = max(1, len(segments) // (target + 1))
        for segment in segments[::step]:
            if segment not in chosen:
                chosen.append(segment)
            if len(chosen) >= target:
                break
    chosen.sort(key=lambda segment: segment.start)
    return chosen


def _requested_point_count(instruction: str) -> int:
    match = _COUNT_RE.search(instruction)
    if not match:
        return 5
    raw = match.group(1)
    if raw.isdigit():
        return max(1, min(10, int(raw)))
    return max(1, min(10, _NUMBER_CN.get(raw, 5)))


def _select_non_adjacent(segments: list[TranscriptSegment], limit: int) -> list[TranscriptSegment]:
    chosen: list[TranscriptSegment] = []
    selected_ids: set[str] = set()
    for segment in segments:
        if segment.segment_id in selected_ids:
            continue
        if chosen and abs(chosen[-1].start - segment.start) < 1.0:
            continue
        chosen.append(segment)
        selected_ids.add(segment.segment_id)
        if len(chosen) >= limit:
            break
    return chosen


def _dedupe_segments(segments: list[TranscriptSegment]) -> list[TranscriptSegment]:
    seen: set[str] = set()
    result: list[TranscriptSegment] = []
    for segment in segments:
        if segment.segment_id in seen:
            continue
        seen.add(segment.segment_id)
        result.append(segment)
    return result


def _evidence_for_segments(
    segments: list[TranscriptSegment],
    *,
    documents: list[ParsedDocument] | None = None,
    terms: list[str] | None = None,
) -> list[Evidence]:
    evidence = [
        Evidence(
            segment_id=segment.segment_id,
            start=segment.start,
            end=segment.end,
            quote=segment.text,
        )
        for segment in segments
    ]
    if documents and terms:
        evidence.extend(_document_evidence(documents, terms))
    return evidence


def _document_evidence(documents: list[ParsedDocument], terms: list[str]) -> list[Evidence]:
    evidence: list[Evidence] = []
    for document in documents:
        for chunk in document.chunks:
            if not any(term.casefold() in chunk.text.casefold() for term in terms):
                continue
            snippet = _snippet_around_terms(chunk.text, terms)
            evidence.append(
                Evidence(
                    document_id=document.document_id,
                    file_name=document.file_name,
                    location=chunk.location,
                    quote=snippet,
                )
            )
            break
        if len(evidence) >= 2:
            break
    return evidence


def _snippet_around_terms(text: str, terms: list[str], limit: int = 280) -> str:
    lower = text.casefold()
    positions = [lower.find(term.casefold()) for term in terms]
    positions = [position for position in positions if position >= 0]
    if not positions:
        return text[:limit]
    center = min(positions)
    start = max(0, center - limit // 3)
    end = min(len(text), start + limit)
    snippet = text[start:end]
    return snippet if start == 0 else f"…{snippet}"


def _average_confidence(segments: list[TranscriptSegment]) -> float | None:
    values = [segment.confidence for segment in segments if segment.confidence is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 3)


def validate_evidence(
    findings: list[Finding],
    segments: list[TranscriptSegment],
    documents: list[ParsedDocument],
    warnings: list[str],
) -> None:
    by_id = {segment.segment_id: segment for segment in segments}
    doc_contents = {document.document_id: document.content for document in documents}
    invalid = 0
    for finding in findings:
        valid_evidence: list[Evidence] = []
        for evidence in finding.evidence:
            if evidence.segment_id:
                segment = by_id.get(evidence.segment_id)
                if segment is None:
                    invalid += 1
                    continue
                quote = evidence.quote.strip()
                if quote and quote not in segment.text:
                    invalid += 1
                    continue
                valid_evidence.append(
                    evidence.model_copy(
                        update={"quote": segment.text, "start": segment.start, "end": segment.end}
                    )
                )
            elif evidence.document_id:
                content = doc_contents.get(evidence.document_id, "")
                if evidence.quote and evidence.quote.strip("…") not in content:
                    invalid += 1
                    continue
                valid_evidence.append(evidence)
            else:
                invalid += 1
        finding.evidence = valid_evidence
        if finding.status is FindingStatus.FOUND and not valid_evidence:
            finding.status = FindingStatus.NOT_FOUND
            finding.summary = "视频中未找到足够证据。"
    if invalid:
        warnings.append(f"证据完整性检查移除了 {invalid} 条无法追溯的引用。")
