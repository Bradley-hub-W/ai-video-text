"""Result library: completed extractions, opening, exporting and cleanup."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.domain.models import TaskRecord
from video_text_app.domain.states import Platform
from video_text_app.ui.widgets.common import (
    Card,
    EmptyState,
    PageHeader,
    make_badge,
    make_label,
    platform_text,
)
from video_text_app.utils import format_clock, truncate

PLATFORM_FILTERS = [
    ("全部平台", None),
    ("YouTube", Platform.YOUTUBE.value),
    ("哔哩哔哩", Platform.BILIBILI.value),
    ("抖音", Platform.DOUYIN.value),
    ("快手", Platform.KUAISHOU.value),
    ("西瓜视频", Platform.XIGUA.value),
    ("小红书", Platform.XIAOHONGSHU.value),
    ("直链", Platform.DIRECT_FILE.value),
    ("本地视频", Platform.LOCAL_FILE.value),
    ("通用", Platform.GENERIC.value),
]

DATE_FILTERS = [
    ("全部日期", None),
    ("今天", "today"),
    ("近 7 天", "7d"),
    ("近 30 天", "30d"),
]


class LibraryPage(QWidget):
    result_open = Signal(str)
    export_requested = Signal(str)
    new_task_requested = Signal()
    toast = Signal(str)

    def __init__(self, service: TaskService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self._cards: list[QWidget] = []
        self._build_ui()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(
            PageHeader(
                "结果库",
                "已完成任务的结构化结果与原始转写。打开结果可搜索、编辑、复制证据并重新导出。",
                eyebrow="结果",
            ),
            1,
        )
        refresh_button = QPushButton("刷新")
        refresh_button.clicked.connect(self.refresh)
        header.addWidget(refresh_button, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        search_bar = QFrame()
        search_bar.setObjectName("Panel")
        search_layout = QHBoxLayout(search_bar)
        search_layout.setContentsMargins(10, 8, 10, 8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索任务、标题或结论…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索结果")
        self.search.textChanged.connect(lambda _text: self._search_timer.start())
        search_layout.addWidget(self.search, 1)
        self.platform_filter = QComboBox()
        for label, value in PLATFORM_FILTERS:
            self.platform_filter.addItem(label, value)
        self.platform_filter.setAccessibleName("按平台筛选结果")
        self.platform_filter.currentIndexChanged.connect(self.refresh)
        search_layout.addWidget(self.platform_filter)
        self.date_filter = QComboBox()
        for label, value in DATE_FILTERS:
            self.date_filter.addItem(label, value)
        self.date_filter.setAccessibleName("按日期筛选结果")
        self.date_filter.currentIndexChanged.connect(self.refresh)
        search_layout.addWidget(self.date_filter)
        self.count_label = make_label("", role="caption")
        search_layout.addWidget(self.count_label)
        root.addWidget(search_bar)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.cards_layout = QVBoxLayout(self.content)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.cards_layout.setSpacing(12)
        self.cards_layout.addStretch(1)
        self.scroll_area.setWidget(self.content)
        root.addWidget(self.scroll_area, 1)

        self.empty = EmptyState(
            "▤",
            "结果库还是空的",
            "任务完成后，带时间戳的原始转写、关联结论和证据会出现在这里。",
            "去新建任务",
        )
        self.empty.action_button.clicked.connect(self.new_task_requested.emit)
        root.addWidget(self.empty, 1)
        self.empty.setVisible(False)

    def refresh(self) -> None:
        try:
            tasks = self.service.list_completed(limit=200)
        except Exception:
            tasks = []
        query = self.search.text().strip().casefold()
        if query:
            tasks = [task for task in tasks if _matches(task, query)]
        platform_value = self.platform_filter.currentData()
        if platform_value:
            tasks = [task for task in tasks if _platform(task) == platform_value]
        date_value = self.date_filter.currentData()
        if date_value:
            today = date.today()
            if date_value == "today":
                tasks = [task for task in tasks if task.created_at.astimezone().date() == today]
            else:
                days = 7 if date_value == "7d" else 30
                cutoff = today - timedelta(days=days)
                tasks = [task for task in tasks if task.created_at.astimezone().date() >= cutoff]
        self._render(tasks)

    def _render(self, tasks: list[TaskRecord]) -> None:
        for card in self._cards:
            card.hide()
            card.setParent(None)
            card.deleteLater()
        self._cards.clear()
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        for task in tasks:
            card = self._make_card(task)
            self.cards_layout.addWidget(card)
            self._cards.append(card)
        self.cards_layout.addStretch(1)
        self.count_label.setText(f"{len(tasks)} 个结果")
        self.scroll_area.setVisible(bool(tasks))
        self.empty.setVisible(not tasks)
        if not tasks:
            self.empty.action_button.setText("去新建任务")

    def _make_card(self, task: TaskRecord) -> QWidget:
        card = Card(padding=18, spacing=10)
        header = QHBoxLayout()
        header.setSpacing(8)
        title = make_label(truncate(task.display_title, 95), role="h2")
        title.setToolTip(task.display_title)
        header.addWidget(title, 1)
        header.addWidget(make_badge(platform_text(_platform(task)), "accent"))
        date = make_label(_local_date(task.created_at), role="caption")
        header.addWidget(date)
        card.body().addLayout(header)

        result = task.result
        finding_count = sum(len(item.related_content) for item in result.items) if result else 0
        duration = (
            max((item.source.duration_seconds or 0 for item in result.items), default=0)
            if result
            else 0
        )
        warnings = len(task.warnings) + (
            sum(len(item.warnings) for item in result.items) if result else 0
        )
        meta_bits = [f"{len(result.items) if result else 0} 个视频"]
        if duration:
            meta_bits.append(format_clock(duration))
        meta_bits.append(f"{finding_count} 条结论")
        if warnings:
            meta_bits.append(f"{warnings} 条警告")
        card.body().addWidget(make_label(" · ".join(meta_bits), role="caption"))

        preview = _preview(task)
        preview_label = make_label(
            preview or "结果中没有可展示的摘要。", role="muted", word_wrap=True
        )
        preview_label.setMaximumHeight(52)
        card.body().addWidget(preview_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        open_button = QPushButton("打开结果")
        open_button.setProperty("role", "primary")
        open_button.clicked.connect(lambda: self.result_open.emit(task.task_id))
        export_button = QPushButton("导出")
        export_button.clicked.connect(lambda: self.export_requested.emit(task.task_id))
        delete_button = QPushButton("删除")
        delete_button.setProperty("role", "ghost")
        delete_button.clicked.connect(lambda: self._delete(task))
        actions.addWidget(open_button)
        actions.addWidget(export_button)
        actions.addStretch(1)
        actions.addWidget(delete_button)
        card.body().addLayout(actions)
        return card

    def _delete(self, task: TaskRecord) -> None:
        if (
            QMessageBox.warning(
                self,
                "删除结果",
                f"删除“{truncate(task.display_title, 60)}”及其所有文件？此操作不可撤销。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self.service.delete_task(task.task_id)
            self.toast.emit("结果已删除")
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "无法删除", str(exc))


def _matches(task: TaskRecord, query: str) -> bool:
    if query in task.display_title.casefold():
        return True
    if query in task.request.task_instruction.casefold():
        return True
    if not task.result:
        return False
    for item in task.result.items:
        if query in item.source.title.casefold():
            return True
        for finding in item.related_content:
            if query in finding.topic.casefold() or query in finding.summary.casefold():
                return True
    return False


def _preview(task: TaskRecord) -> str:
    if not task.result:
        return ""
    for item in task.result.items:
        for finding in item.related_content:
            if finding.summary:
                return truncate(finding.summary.replace("\n", " · "), 240)
    if task.result.items and task.result.items[0].transcript:
        return truncate(task.result.items[0].transcript.full_text.replace("\n", " "), 240)
    return ""


def _platform(task: TaskRecord) -> str:
    if task.result and task.result.items:
        return task.result.items[0].source.platform.value
    if task.request.local_video_paths:
        return "local_file"
    return "generic"


def _local_date(value: datetime) -> str:
    try:
        return value.astimezone().strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError):
        return value.strftime("%Y-%m-%d %H:%M")
