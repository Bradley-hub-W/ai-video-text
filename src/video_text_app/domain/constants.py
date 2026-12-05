"""Shared limits and accepted formats."""

from __future__ import annotations

VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"})
ATTACHMENT_EXTENSIONS = frozenset({".txt", ".md", ".markdown", ".pdf", ".docx", ".json", ".csv"})
MEDIA_CONTENT_HINTS = ("video/", "audio/", "application/octet-stream")
LANGUAGE_CODE_PATTERN = r"^(auto|[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?)$"
MAX_URL_LENGTH = 2048
MAX_INSTRUCTION_CHARS = 20_000
MAX_ATTACHMENT_TEXT_CHARS = 50_000
MAX_REQUEST_VIDEOS = 50
SCHEMA_VERSION = "1.0"

MODE_LABELS = {
    "transcript": "完整转写",
    "summary": "摘要与要点",
    "qa": "问题回答",
    "keyword_extract": "关键词提取",
    "structured_notes": "结构化笔记",
    "script": "脚本整理",
    "comparison": "附件对照分析",
    "custom": "自定义说明",
}

FORMAT_LABELS = {
    "json": "JSON 数据",
    "markdown": "Markdown 文档",
    "txt": "纯文本",
    "srt": "SRT 字幕",
    "vtt": "WebVTT 字幕",
    "docx": "Word 文档",
}

PLATFORM_LABELS = {
    "youtube": "YouTube",
    "bilibili": "哔哩哔哩",
    "douyin": "抖音",
    "kuaishou": "快手",
    "xigua": "西瓜视频",
    "xiaohongshu": "小红书",
    "direct_file": "视频直链",
    "local_file": "本地视频",
    "generic": "通用下载器",
    "unknown": "未知平台",
}
