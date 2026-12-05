from __future__ import annotations

import json

from video_text_app.application.analysis import LocalGroundedAnalyzer
from video_text_app.application.llm_analysis import LLMAnalyzer
from video_text_app.domain.models import (
    FindingStatus,
    Transcript,
    TranscriptSegment,
)
from video_text_app.domain.states import OutputMode
from video_text_app.infrastructure.llm.client import parse_json_object


class FakeClient:
    model = "fake-model"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[tuple[list[dict[str, str]], dict]] = []

    def complete(self, messages, **kwargs) -> str:
        self.calls.append((messages, kwargs))
        return self.reply


def _transcript(
    count: int = 4, *, text: str = "登录支持手机号与邮箱，验证码五分钟内有效。"
) -> Transcript:
    segments = [
        TranscriptSegment(
            segment_id=f"seg_{index}",
            start=float(index * 2),
            end=float(index * 2 + 2),
            text=f"{text}（第 {index} 段）" if count > 4 else text,
            confidence=0.9,
        )
        for index in range(1, count + 1)
    ]
    return Transcript(full_text="\n".join(segment.text for segment in segments), segments=segments)


def _analyze(analyzer: LLMAnalyzer, transcript: Transcript, mode: str = OutputMode.SUMMARY.value):
    warnings: list[str] = []
    findings = analyzer.analyze(
        transcript=transcript,
        documents=[],
        instruction="提炼要点",
        mode=mode,
        remove_ads=False,
        max_findings=8,
        warnings=warnings,
    )
    return findings, warnings


def _reply(*items: dict) -> str:
    return json.dumps({"findings": list(items)}, ensure_ascii=False)


def test_evidence_quote_comes_from_transcript() -> None:
    client = FakeClient(
        _reply(
            {
                "topic": "登录方式",
                "summary": "支持手机号与邮箱登录。",
                "evidence": ["S2", "S99"],
                "status": "found",
                "confidence": 0.8,
            }
        )
    )
    transcript = _transcript()
    findings, warnings = _analyze(LLMAnalyzer(client), transcript)

    assert len(findings) == 1
    finding = findings[0]
    assert finding.status is FindingStatus.FOUND
    assert finding.confidence == 0.8
    assert len(finding.evidence) == 1
    assert finding.evidence[0].segment_id == transcript.segments[1].segment_id
    assert finding.evidence[0].quote == transcript.segments[1].text
    assert not warnings
    assert client.calls[0][1]["json_mode"] is True


def test_hallucinated_reference_becomes_not_found() -> None:
    client = FakeClient(
        _reply(
            {
                "topic": "退款",
                "summary": "视频说可以随时退款。",
                "evidence": ["S404"],
                "status": "found",
            }
        )
    )
    findings, _warnings = _analyze(LLMAnalyzer(client), _transcript())

    assert findings[0].status is FindingStatus.NOT_FOUND
    assert findings[0].evidence == []
    assert findings[0].summary == "视频中未找到足够证据。"


def test_invalid_json_falls_back_to_local_rules() -> None:
    client = FakeClient("抱歉，我无法回答")
    transcript = _transcript()
    findings, warnings = _analyze(LLMAnalyzer(client), transcript)

    assert findings
    assert any("回退到本地规则" in warning for warning in warnings)


def test_model_error_falls_back_with_warning() -> None:
    class BrokenClient:
        model = "broken"

        def complete(self, messages, **kwargs):
            from video_text_app.infrastructure.llm.client import LLMError

            raise LLMError("API Key 无效或已过期（HTTP 401）")

    findings, warnings = _analyze(LLMAnalyzer(BrokenClient()), _transcript())
    assert findings
    assert any("API Key 无效" in warning for warning in warnings)


def test_transcript_mode_skips_model() -> None:
    client = FakeClient(_reply())
    findings, _warnings = _analyze(
        LLMAnalyzer(client), _transcript(), mode=OutputMode.TRANSCRIPT.value
    )
    assert findings == []
    assert client.calls == []


def test_sampling_keeps_original_segment_ids() -> None:
    transcript = _transcript(
        120, text="这是一段用于测试上下文预算的中文转写内容，包含登录与支付说明。"
    )
    client = FakeClient(
        _reply(
            {
                "topic": "末段",
                "summary": "最后一段说明了流程。",
                "evidence": ["S120"],
                "status": "found",
            }
        )
    )
    analyzer = LLMAnalyzer(client, max_input_chars=2000, fallback=LocalGroundedAnalyzer())
    findings, warnings = _analyze(analyzer, transcript)

    assert any("采样" in warning for warning in warnings)
    assert findings[0].evidence[0].segment_id == transcript.segments[119].segment_id
    prompt = client.calls[0][0][1]["content"]
    assert "[S120]" in prompt


def test_parse_json_object_accepts_code_fence() -> None:
    payload = parse_json_object('```json\n{"findings": []}\n```')
    assert payload["findings"] == []
