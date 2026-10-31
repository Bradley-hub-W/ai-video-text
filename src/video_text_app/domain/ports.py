"""Ports the application layer depends on. Infrastructure implements them."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from video_text_app.domain.models import (
    AudioBundle,
    DownloadedVideo,
    Finding,
    ParsedDocument,
    Transcript,
    VideoMetadata,
)


class ProgressReporter(Protocol):
    def __call__(self, progress: float, message: str = "") -> None: ...


class CancelToken(Protocol):
    def is_set(self) -> bool: ...


@runtime_checkable
class PlatformAdapter(Protocol):
    name: str

    def can_handle(self, url: str) -> bool: ...

    def resolve(self, url: str, *, cancel: CancelToken | None = None) -> VideoMetadata: ...

    def download(
        self,
        metadata: VideoMetadata,
        output_dir: str | Path,
        *,
        cancel: CancelToken | None = None,
        progress: ProgressReporter | None = None,
    ) -> DownloadedVideo: ...


@runtime_checkable
class TranscriptionEngine(Protocol):
    name: str

    def transcribe(
        self,
        audio: AudioBundle,
        *,
        language: str = "auto",
        cancel: CancelToken | None = None,
        progress: ProgressReporter | None = None,
    ) -> Transcript: ...


@runtime_checkable
class DocumentParser(Protocol):
    extensions: tuple[str, ...]

    def parse(self, path: Path, *, document_id: str) -> ParsedDocument: ...


@runtime_checkable
class DocumentAnalyzer(Protocol):
    """Turns transcripts plus parsed documents into grounded findings."""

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
    ) -> list[Finding]: ...


@runtime_checkable
class EventListener(Protocol):
    def __call__(self, event: object) -> None: ...


@runtime_checkable
class Exporter(Protocol):
    format: str

    def render(self, result, *, task_name: str = "") -> str: ...
