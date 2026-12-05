"""Adapter registry: platform-specific first, direct media, generic fallback."""

from __future__ import annotations

from video_text_app.config import AppSettings
from video_text_app.domain.states import Platform
from video_text_app.infrastructure.adapters.base import BaseAdapter
from video_text_app.infrastructure.adapters.direct import DirectFileAdapter
from video_text_app.infrastructure.adapters.ytdlp import (
    BilibiliAdapter,
    DouyinAdapter,
    GenericAdapter,
    KuaishouAdapter,
    XiaohongshuAdapter,
    XiguaAdapter,
    YouTubeAdapter,
)


class AdapterRegistry:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self._specific: list[BaseAdapter] = [
            YouTubeAdapter(settings),
            BilibiliAdapter(settings),
            DouyinAdapter(settings),
            KuaishouAdapter(settings),
            XiguaAdapter(settings),
            XiaohongshuAdapter(settings),
            DirectFileAdapter(settings),
        ]
        self._generic: BaseAdapter = GenericAdapter(settings)

    @property
    def adapters(self) -> list[BaseAdapter]:
        return [*self._specific, self._generic]

    def for_url(self, url: str) -> BaseAdapter:
        for adapter in self._specific:
            if adapter.can_handle(url):
                return adapter
        return self._generic

    def platform_for(self, url: str) -> Platform:
        return self.for_url(url).platform

    def available_names(self) -> list[str]:
        return [adapter.name for adapter in self.adapters]
