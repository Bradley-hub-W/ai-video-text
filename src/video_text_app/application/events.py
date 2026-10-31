"""Thread-safe application event bus used by the UI and CLI progress output."""

from __future__ import annotations

import threading
from collections.abc import Callable

from video_text_app.domain.models import ProgressEvent
from video_text_app.logging_config import get_logger

logger = get_logger(__name__)
Listener = Callable[[ProgressEvent], None]


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._listeners: list[Listener] = []

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def publish(self, event: ProgressEvent) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception:
                logger.debug("Event listener failed", exc_info=True)
