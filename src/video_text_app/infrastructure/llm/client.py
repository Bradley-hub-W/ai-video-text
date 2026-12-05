"""OpenAI-compatible model providers: presets and a tiny chat client."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import httpx

from video_text_app.logging_config import get_logger

logger = get_logger(__name__)

# Provider error bodies sometimes echo the submitted key; never persist that.
_SECRET_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}")


def redact_secrets(text: str) -> str:
    return _SECRET_PATTERN.sub("sk-***", text)


class LLMError(RuntimeError):
    """A user-readable failure from the cloud model endpoint."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass(frozen=True)
class ProviderPreset:
    key: str
    label: str
    base_url: str
    default_model: str
    models: tuple[str, ...] = field(default_factory=tuple)
    hint: str = ""


PROVIDERS: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        key="deepseek",
        label="DeepSeek（深度求索）",
        base_url="https://api.deepseek.com/v1",
        default_model="deepseek-chat",
        models=("deepseek-chat", "deepseek-reasoner"),
        hint="在 platform.deepseek.com 创建 API Key，按 token 计费。",
    ),
    ProviderPreset(
        key="openai",
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        default_model="gpt-4o-mini",
        models=("gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "o4-mini"),
    ),
    ProviderPreset(
        key="dashscope",
        label="阿里云百炼（通义千问）",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        default_model="qwen-plus",
        models=("qwen-plus", "qwen-max", "qwen-turbo", "qwen-long"),
        hint="使用阿里云百炼的 OpenAI 兼容模式地址。",
    ),
    ProviderPreset(
        key="zhipu",
        label="智谱 GLM",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        default_model="glm-4-flash",
        models=("glm-4-flash", "glm-4-air", "glm-4-plus"),
    ),
    ProviderPreset(
        key="moonshot",
        label="Moonshot（Kimi）",
        base_url="https://api.moonshot.cn/v1",
        default_model="moonshot-v1-8k",
        models=("moonshot-v1-8k", "moonshot-v1-32k", "kimi-k2-0905-preview"),
    ),
    ProviderPreset(
        key="ollama",
        label="本地 Ollama（无需 Key）",
        base_url="http://localhost:11434/v1",
        default_model="qwen2.5:7b",
        models=("qwen2.5:7b", "qwen3:8b", "llama3.1:8b"),
        hint="先运行 ollama serve 并 ollama pull 模型；API Key 可填 ollama。",
    ),
    ProviderPreset(
        key="custom",
        label="自定义（任何 OpenAI 兼容接口）",
        base_url="",
        default_model="",
        hint="填入服务商文档中的 /v1 地址与模型名，例如中转站或私有网关。",
    ),
)

PROVIDER_BY_KEY: dict[str, ProviderPreset] = {preset.key: preset for preset in PROVIDERS}


def preset_for(key: str) -> ProviderPreset | None:
    return PROVIDER_BY_KEY.get((key or "").strip())


def _chat_url(base_url: str) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        raise LLMError("未填写接口地址（Base URL）。")
    if not cleaned.startswith(("http://", "https://")):
        raise LLMError("接口地址必须以 http:// 或 https:// 开头。")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


_STATUS_HINTS: dict[int, str] = {
    400: "请求被拒绝，请检查模型名与接口地址。",
    401: "API Key 无效或已过期。",
    403: "API Key 没有该模型的访问权限。",
    404: "接口地址或模型名不存在。",
    413: "输入内容过长，请缩短转写或附件。",
    429: "请求过于频繁或余额不足，请稍后重试。",
    500: "模型服务内部错误。",
    502: "模型服务网关错误。",
    503: "模型服务暂时不可用。",
}


class ChatClient:
    """Minimal OpenAI-compatible ``/chat/completions`` client."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout_seconds: float = 90,
        temperature: float = 0.2,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.api_key = api_key or ""
        self.timeout_seconds = timeout_seconds
        self.temperature = temperature

    # ------------------------------------------------------------------- api
    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
        json_mode: bool = True,
    ) -> str:
        if not self.model.strip():
            raise LLMError("未填写模型名。")
        payload: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "stream": False,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            return self._post(payload)
        except LLMError as exc:
            # Some gateways reject response_format; retry once without it.
            if json_mode and exc.status in {400, 422}:
                payload.pop("response_format", None)
                return self._post(payload)
            raise

    def ping(self) -> str:
        reply = self.complete(
            [
                {"role": "system", "content": "You are a connectivity probe."},
                {"role": "user", "content": "Reply with exactly: OK"},
            ],
            max_tokens=8,
            json_mode=False,
        )
        return reply.strip()[:80]

    # -------------------------------------------------------------- internals
    def _post(self, payload: dict[str, object]) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        timeout = httpx.Timeout(self.timeout_seconds, connect=min(15.0, self.timeout_seconds))
        try:
            response = httpx.post(
                _chat_url(self.base_url),
                headers=headers,
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise LLMError(
                f"连接超时（{self.timeout_seconds:.0f} 秒），请检查网络或代理。"
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"无法连接到模型服务：{type(exc).__name__}") from exc
        if response.status_code >= 400:
            hint = _STATUS_HINTS.get(response.status_code, "模型服务返回错误。")
            detail = _error_detail(response)
            logger.warning(
                "LLM request failed",
                extra={
                    "event": "llm_error",
                    "status": response.status_code,
                    "model": self.model,
                },
            )
            raise LLMError(
                f"{hint}（HTTP {response.status_code}{detail}）", status=response.status_code
            )
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("模型返回格式无法解析。") from exc
        if isinstance(content, list):  # some gateways return content parts
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        text = str(content or "").strip()
        if not text:
            raise LLMError("模型返回了空内容。")
        return text


def _error_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    if isinstance(error, dict):
        message = str(error.get("message") or "").strip()
    else:
        message = str(data.get("message") or "").strip()
    message = " ".join(message.split())
    if len(message) > 160:
        message = message[:157] + "…"
    return f"：{redact_secrets(message)}" if message else ""


def parse_json_object(text: str) -> dict:
    """Parse a JSON object, tolerating code fences and small preamble text."""

    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else ""
        if cleaned.rstrip().endswith("```"):
            cleaned = cleaned.rstrip()[:-3]
    cleaned = cleaned.strip()
    try:
        value = json.loads(cleaned)
    except ValueError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise LLMError("模型没有返回合法 JSON。") from None
        try:
            value = json.loads(cleaned[start : end + 1])
        except ValueError as exc:
            raise LLMError("模型返回的 JSON 无法解析。") from exc
    if not isinstance(value, dict):
        raise LLMError("模型返回的 JSON 顶层不是对象。")
    return value
