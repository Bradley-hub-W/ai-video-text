from __future__ import annotations

from video_text_app.application.analysis import LocalGroundedAnalyzer
from video_text_app.domain.models import (
    DocumentChunk,
    FindingStatus,
    Location,
    ParsedDocument,
    Transcript,
    TranscriptSegment,
)
from video_text_app.domain.states import OutputMode


def _transcript() -> Transcript:
    segments = [
        TranscriptSegment(segment_id="s1", start=0, end=2, text="欢迎收看产品说明。"),
        TranscriptSegment(
            segment_id="s2",
            start=2,
            end=6,
            text="登录支持手机号与邮箱，验证码五分钟内有效。",
            confidence=0.9,
        ),
        TranscriptSegment(
            segment_id="s3",
            start=6,
            end=10,
            text="支付支持微信和支付宝，企业账户可以月结。",
            confidence=0.8,
        ),
        TranscriptSegment(
            segment_id="s4",
            start=10,
            end=14,
            text="退款需要在下单后七天内提交，审核后原路退回。",
            confidence=0.85,
        ),
        TranscriptSegment(
            segment_id="s5",
            start=14,
            end=18,
            text="喜欢的话请关注、点赞、领取优惠券。",
        ),
    ]
    return Transcript(
        full_text="\n".join(segment.text for segment in segments),
        segments=segments,
        language="zh",
    )


def _document() -> ParsedDocument:
    return ParsedDocument(
        document_id="doc_001",
        file_name="brief.txt",
        file_type="txt",
        content="关键词：登录、支付、退款\n退款需要提供订单号。",
        chunks=[
            DocumentChunk(
                chunk_id="doc_001_chunk_001",
                text="关键词：登录、支付、退款\n退款需要提供订单号。",
                location=Location(line=1, line_end=2),
            )
        ],
        char_count=30,
    )


def test_keyword_findings_have_exact_evidence() -> None:
    analyzer = LocalGroundedAnalyzer()
    warnings: list[str] = []
    findings = analyzer.analyze(
        transcript=_transcript(),
        documents=[_document()],
        instruction="只提取与登录、支付和退款有关的内容，并引用时间戳。",
        mode=OutputMode.CUSTOM.value,
        remove_ads=False,
        max_findings=12,
        warnings=warnings,
    )
    topics = {finding.topic for finding in findings}
    assert {"登录", "支付", "退款"}.issubset(topics)
    segments = {segment.segment_id: segment for segment in _transcript().segments}
    for finding in findings:
        for evidence in finding.evidence:
            if evidence.segment_id:
                assert evidence.quote == segments[evidence.segment_id].text
                assert evidence.start == segments[evidence.segment_id].start
    assert any(evidence.document_id for finding in findings for evidence in finding.evidence)


def test_remove_ads_keeps_transcript() -> None:
    analyzer = LocalGroundedAnalyzer()
    transcript = _transcript()
    findings = analyzer.analyze(
        transcript=transcript,
        documents=[],
        instruction="提取与登录有关的内容",
        mode=OutputMode.KEYWORD_EXTRACT.value,
        remove_ads=True,
        max_findings=12,
        warnings=[],
    )
    joined = "\n".join(finding.summary for finding in findings)
    assert "关注、点赞" not in joined
    assert any("关注、点赞" in segment.text for segment in transcript.segments)


def test_qa_found_and_not_found() -> None:
    document = ParsedDocument(
        document_id="doc_q",
        file_name="questions.txt",
        file_type="txt",
        content="退款怎么处理？\n发票怎么开？",
        chunks=[
            DocumentChunk(
                chunk_id="doc_q_1",
                text="退款怎么处理？\n发票怎么开？",
                location=Location(line=1),
            )
        ],
        char_count=14,
    )
    analyzer = LocalGroundedAnalyzer()
    findings = analyzer.analyze(
        transcript=_transcript(),
        documents=[document],
        instruction="",
        mode=OutputMode.QA.value,
        remove_ads=False,
        max_findings=12,
        warnings=[],
    )
    by_topic = {finding.topic: finding for finding in findings}
    assert by_topic["退款怎么处理？"].status is FindingStatus.FOUND
    assert by_topic["发票怎么开？"].status is FindingStatus.NOT_FOUND
    assert not by_topic["发票怎么开？"].evidence


def test_comparison_marks_gaps() -> None:
    document = ParsedDocument(
        document_id="doc_cmp",
        file_name="brief.txt",
        file_type="txt",
        content="登录、支付、退款、发票",
        chunks=[
            DocumentChunk(
                chunk_id="doc_cmp_1",
                text="登录、支付、退款、发票",
                location=Location(line=1),
            )
        ],
        char_count=10,
    )
    findings = LocalGroundedAnalyzer().analyze(
        transcript=_transcript(),
        documents=[document],
        instruction="对照附件检查视频覆盖范围",
        mode=OutputMode.COMPARISON.value,
        remove_ads=False,
        max_findings=12,
        warnings=[],
    )
    by_topic = {finding.topic: finding for finding in findings}
    assert "发票" in by_topic
    assert by_topic["发票"].status is FindingStatus.NOT_FOUND


def test_summary_respects_requested_count() -> None:
    findings = LocalGroundedAnalyzer().analyze(
        transcript=_transcript(),
        documents=[],
        instruction="提炼 3 个观点",
        mode=OutputMode.SUMMARY.value,
        remove_ads=False,
        max_findings=12,
        warnings=[],
    )
    assert len(findings) == 1
    assert findings[0].summary.count("\n") == 2
    assert findings[0].evidence


def test_transcript_mode_returns_no_findings() -> None:
    findings = LocalGroundedAnalyzer().analyze(
        transcript=_transcript(),
        documents=[],
        instruction="",
        mode=OutputMode.TRANSCRIPT.value,
        remove_ads=False,
        max_findings=12,
        warnings=[],
    )
    assert findings == []
