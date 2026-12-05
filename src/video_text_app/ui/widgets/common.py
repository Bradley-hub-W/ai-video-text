"""Small, reusable workbench widgets and helpers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QFontMetrics, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from video_text_app.domain.constants import FORMAT_LABELS, PLATFORM_LABELS
from video_text_app.domain.models import FindingStatus, TaskStatus
from video_text_app.domain.states import StageStatus
from video_text_app.utils import human_bytes


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def make_label(
    text: str = "",
    *,
    role: str | None = None,
    object_name: str | None = None,
    word_wrap: bool = False,
) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        label.setProperty("role", role)
    if object_name:
        label.setObjectName(object_name)
    label.setWordWrap(word_wrap)
    return label


def make_badge(text: str, tone: str = "neutral") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty("role", "badge")
    label.setProperty("badge", tone)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


STATUS_TONES: dict[TaskStatus, str] = {
    TaskStatus.PENDING: "neutral",
    TaskStatus.VALIDATING: "accent",
    TaskStatus.RESOLVING: "accent",
    TaskStatus.DOWNLOADING: "accent",
    TaskStatus.MEDIA_READY: "accent",
    TaskStatus.TRANSCRIBING: "accent",
    TaskStatus.ENRICHING: "accent",
    TaskStatus.GENERATING: "accent",
    TaskStatus.COMPLETED: "success",
    TaskStatus.FAILED: "danger",
    TaskStatus.CANCELLED: "warning",
}

TASK_STATUS_TEXT: dict[TaskStatus, str] = {
    TaskStatus.PENDING: "等待中",
    TaskStatus.VALIDATING: "校验中",
    TaskStatus.RESOLVING: "解析中",
    TaskStatus.DOWNLOADING: "下载中",
    TaskStatus.MEDIA_READY: "音频处理中",
    TaskStatus.TRANSCRIBING: "转写中",
    TaskStatus.ENRICHING: "关联分析中",
    TaskStatus.GENERATING: "生成结果中",
    TaskStatus.COMPLETED: "已完成",
    TaskStatus.FAILED: "失败",
    TaskStatus.CANCELLED: "已取消",
}


def status_badge(status: TaskStatus) -> QLabel:
    return make_badge(
        TASK_STATUS_TEXT.get(status, str(status)), STATUS_TONES.get(status, "neutral")
    )


def stage_status_text(status: StageStatus) -> str:
    return {
        StageStatus.PENDING: "等待",
        StageStatus.RUNNING: "进行中",
        StageStatus.SUCCEEDED: "完成",
        StageStatus.FAILED: "失败",
        StageStatus.SKIPPED: "跳过",
        StageStatus.CANCELLED: "已取消",
    }.get(status, status.value)


def finding_status_badge(status: FindingStatus) -> QLabel:
    if status is FindingStatus.NOT_FOUND:
        return make_badge("未找到证据", "warning")
    if status is FindingStatus.INFERRED:
        return make_badge("推断", "neutral")
    return make_badge("有证据", "success")


def platform_text(platform: str) -> str:
    return PLATFORM_LABELS.get(str(platform), str(platform))


def format_text(fmt: str) -> str:
    return FORMAT_LABELS.get(str(fmt), str(fmt))


class Card(QFrame):
    def __init__(
        self, parent: QWidget | None = None, *, padding: int = 18, spacing: int = 12
    ) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(padding, padding, padding, padding)
        self._layout.setSpacing(spacing)

    def body(self) -> QVBoxLayout:
        return self._layout

    def add(self, widget: QWidget) -> None:
        self._layout.addWidget(widget)


class PageHeader(QWidget):
    def __init__(
        self,
        title: str,
        subtitle: str = "",
        *,
        eyebrow: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)
        if eyebrow:
            root.addWidget(make_label(eyebrow.upper(), role="eyebrow"))
        title_label = make_label(title, role="h1")
        title_label.setAccessibleName(title)
        root.addWidget(title_label)
        self.subtitle_label = make_label(subtitle, role="muted", word_wrap=True)
        self.subtitle_label.setMaximumWidth(860)
        self.subtitle_label.setVisible(bool(subtitle))
        root.addWidget(self.subtitle_label)


class EmptyState(QWidget):
    def __init__(
        self,
        icon: str,
        title: str,
        body: str = "",
        action_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(8)
        icon_label = make_label(icon, object_name="EmptyIcon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(icon_label)
        title_label = make_label(title, object_name="EmptyTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)
        if body:
            body_label = make_label(body, object_name="EmptyBody", word_wrap=True)
            body_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            body_label.setMaximumWidth(440)
            layout.addWidget(body_label, alignment=Qt.AlignmentFlag.AlignCenter)
        self.action_button = QPushButton(action_text)
        self.action_button.setProperty("role", "secondary")
        self.action_button.setVisible(bool(action_text))
        layout.addWidget(self.action_button, alignment=Qt.AlignmentFlag.AlignCenter)


class FileDropZone(QFrame):
    files_dropped = Signal(list)

    def __init__(
        self,
        *,
        title: str,
        hint: str,
        extensions: set[str],
        icon: str = "＋",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.extensions = {ext.lower() for ext in extensions}
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(92)
        self.setAccessibleName(title)
        self.setAccessibleDescription(hint)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(3)
        self.icon_label = make_label(icon)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setStyleSheet("font-size: 22px;")
        self.title_label = make_label(title, role="h3")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label = make_label(hint, role="caption", word_wrap=True)
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label)
        layout.addWidget(self.title_label)
        layout.addWidget(self.hint_label)
        self._drag_active = False

    def _valid_paths(self, urls: list) -> list[str]:
        result: list[str] = []
        for url in urls:
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() in self.extensions:
                result.append(str(path))
        return result

    def dragEnterEvent(self, event) -> None:
        paths = self._valid_paths(event.mimeData().urls()) if event.mimeData().hasUrls() else []
        if paths:
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._set_drag_active(False)
        paths = self._valid_paths(event.mimeData().urls()) if event.mimeData().hasUrls() else []
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            event.ignore()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(
            event.position().toPoint()
        ):
            self._choose_files()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self._choose_files()
            event.accept()
            return
        super().keyPressEvent(event)

    def _choose_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(self.extensions))
        paths, _ = QFileDialog.getOpenFileNames(
            self, self.title_label.text(), "", f"支持的文件 ({patterns})"
        )
        if paths:
            self.files_dropped.emit(paths)

    def _set_drag_active(self, active: bool) -> None:
        self._drag_active = active
        self.setProperty("dragActive", "true" if active else "false")
        repolish(self)


class FileRow(QFrame):
    removed = Signal(str)

    def __init__(self, path: str, *, subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path
        self.setProperty("panel", True)
        self.setObjectName("Panel")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 8, 7)
        layout.setSpacing(10)
        suffix = Path(path).suffix.lstrip(".").upper() or "FILE"
        badge = make_badge(suffix, "neutral")
        badge.setFixedWidth(46)
        layout.addWidget(badge)
        text_box = QVBoxLayout()
        text_box.setSpacing(1)
        metrics = QFontMetrics(self.font())
        name_label = make_label(
            metrics.elidedText(Path(path).name, Qt.TextElideMode.ElideMiddle, 360)
        )
        name_label.setToolTip(path)
        name_label.setStyleSheet("font-weight: 600;")
        text_box.addWidget(name_label)
        meta = subtitle
        if not meta:
            try:
                meta = human_bytes(Path(path).stat().st_size)
            except OSError:
                meta = ""
        self.meta_label = make_label(meta, role="caption")
        text_box.addWidget(self.meta_label)
        layout.addLayout(text_box, 1)
        remove = QPushButton("×")
        remove.setProperty("role", "icon")
        remove.setToolTip("移除")
        remove.setAccessibleName(f"移除 {Path(path).name}")
        remove.clicked.connect(lambda: self.removed.emit(self.path))
        layout.addWidget(remove)


class Toast(QLabel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setVisible(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_message(self, message: str, duration_ms: int = 2600) -> None:
        self.setText(message)
        self.adjustSize()
        parent = self.parentWidget()
        if parent:
            x = max(12, (parent.width() - self.width()) // 2)
            y = parent.height() - self.height() - 28
            self.move(x, y)
        self.raise_()
        self.setVisible(True)
        self._timer.start(duration_ms)

    def reposition(self) -> None:
        parent = self.parentWidget()
        if not self.isVisible() or parent is None:
            return
        self.move(
            max(12, (parent.width() - self.width()) // 2),
            parent.height() - self.height() - 28,
        )


class ClickableFrame(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def copy_to_clipboard(text: str) -> None:
    QApplication.clipboard().setText(text)
