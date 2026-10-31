"""Bridge worker-thread events into Qt's queued signal/slot delivery."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from video_text_app.application.events import EventBus
from video_text_app.domain.models import ProgressEvent


class QtEventBridge(QObject):
    progress = Signal(object)

    def __init__(self, events: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._events = events
        self._unsubscribe = events.subscribe(self._on_event)

    def _on_event(self, event: ProgressEvent) -> None:
        # Emitting a signal is safe from a worker thread; receiving widgets get it
        # through the Qt event loop on the GUI thread.
        self.progress.emit(event)

    def close(self) -> None:
        try:
            self._unsubscribe()
        except Exception:
            pass
