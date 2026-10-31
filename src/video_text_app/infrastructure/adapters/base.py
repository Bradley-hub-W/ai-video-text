"""Platform adapter contract and shared error mapping."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from video_text_app.config import AppSettings
from video_text_app.domain.models import DownloadedVideo, VideoMetadata
from video_text_app.domain.ports import CancelToken, ProgressReporter
from video_text_app.domain.states import Platform


class BaseAdapter(ABC):
    name: str
    platform: Platform

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    @abstractmethod
    def can_handle(self, url: str) -> bool: ...

    @abstractmethod
    def resolve(self, url: str, *, cancel: CancelToken | None = None) -> VideoMetadata: ...

    @abstractmethod
    def download(
        self,
        metadata: VideoMetadata,
        output_dir: str | Path,
        *,
        cancel: CancelToken | None = None,
        progress: ProgressReporter | None = None,
    ) -> DownloadedVideo: ...


def check_cancelled(cancel: CancelToken | None) -> None:
    from video_text_app.domain.errors import TaskCancelled

    if cancel is not None and cancel.is_set():
        raise TaskCancelled()
