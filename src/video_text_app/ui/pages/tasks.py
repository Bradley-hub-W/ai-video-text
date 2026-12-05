"""Task list page with filters, progress and lifecycle actions."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.domain.errors import AppError
from video_text_app.domain.models import TaskFilter, TaskRecord
from video_text_app.domain.states import Platform, TaskStatus
from video_text_app.ui.widgets.common import (
    TASK_STATUS_TEXT,
    EmptyState,
    PageHeader,
    make_label,
    platform_text,
    status_badge,
)
from video_text_app.utils import truncate

STATUS_FILTERS = [
    ("全部状态", None),
    ("进行中", "active"),
    ("已完成", TaskStatus.COMPLETED.value),
    ("失败", TaskStatus.FAILED.value),
    ("已取消", TaskStatus.CANCELLED.value),
]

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


class TasksPage(QWidget):
    task_open = Signal(str)
    result_open = Signal(str)
    new_task_requested = Signal()
    task_changed = Signal()
    toast = Signal(str)

    def __init__(self, service: TaskService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self._rows: dict[str, TaskRecord] = {}
        self._refreshing = False
        self._build_ui()
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self.refresh)
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(2200)
        self._auto_timer.timeout.connect(self._auto_refresh)
        self._auto_timer.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(14)
        header_row = QHBoxLayout()
        header_row.addWidget(
            PageHeader(
                "任务列表",
                "查看每个视频的处理阶段、失败原因与产物；运行中的任务可以取消。",
                eyebrow="任务",
            ),
            1,
        )
        new_button = QPushButton("＋ 新建任务")
        new_button.setProperty("role", "primary")
        new_button.clicked.connect(self.new_task_requested.emit)
        header_row.addWidget(new_button, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(header_row)

        filter_bar = QFrame()
        filter_bar.setObjectName("Panel")
        filter_layout = QHBoxLayout(filter_bar)
        filter_layout.setContentsMargins(10, 8, 10, 8)
        filter_layout.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索任务名称、链接或说明…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索任务")
        self.search.textChanged.connect(lambda _text: self._search_timer.start())
        filter_layout.addWidget(self.search, 1)
        self.status_filter = QComboBox()
        for label, value in STATUS_FILTERS:
            self.status_filter.addItem(label, value)
        self.status_filter.setAccessibleName("按状态筛选")
        self.status_filter.currentIndexChanged.connect(self.refresh)
        filter_layout.addWidget(self.status_filter)
        self.platform_filter = QComboBox()
        for label, value in PLATFORM_FILTERS:
            self.platform_filter.addItem(label, value)
        self.platform_filter.setAccessibleName("按平台筛选")
        self.platform_filter.currentIndexChanged.connect(self.refresh)
        filter_layout.addWidget(self.platform_filter)
        self.date_filter = QComboBox()
        for label, value in DATE_FILTERS:
            self.date_filter.addItem(label, value)
        self.date_filter.setAccessibleName("按日期筛选")
        self.date_filter.currentIndexChanged.connect(self.refresh)
        filter_layout.addWidget(self.date_filter)
        refresh_button = QPushButton("刷新")
        refresh_button.setProperty("role", "secondary")
        refresh_button.clicked.connect(self.refresh)
        filter_layout.addWidget(refresh_button)
        root.addWidget(filter_bar)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.open_button = QPushButton("打开详情")
        self.open_button.clicked.connect(self._open_selected)
        self.result_button = QPushButton("查看结果")
        self.result_button.clicked.connect(self._open_result)
        self.cancel_button = QPushButton("取消任务")
        self.cancel_button.clicked.connect(self._cancel_selected)
        self.retry_button = QPushButton("重试")
        self.retry_button.clicked.connect(self._retry_selected)
        self.rename_button = QPushButton("重命名")
        self.rename_button.clicked.connect(self._rename_selected)
        self.delete_button = QPushButton("删除")
        self.delete_button.setProperty("role", "danger")
        self.delete_button.clicked.connect(self._delete_selected)
        for button in (
            self.open_button,
            self.result_button,
            self.cancel_button,
            self.retry_button,
            self.rename_button,
            self.delete_button,
        ):
            button.setEnabled(False)
            actions.addWidget(button)
        actions.addStretch(1)
        self.selection_hint = make_label("选择一个任务以查看可用操作", role="caption")
        actions.addWidget(self.selection_hint)
        root.addLayout(actions)

        container = QWidget()
        stack = QStackedLayout(container)
        stack.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["任务名称", "来源", "平台", "状态", "进度", "创建时间"]
        )
        for column in (0, 1, 5):
            header_item = self.table.horizontalHeaderItem(column)
            if header_item:
                header_item.setTextAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                )
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.setAccessibleName("任务列表")
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 260)
        self.table.setColumnWidth(2, 92)
        self.table.setColumnWidth(3, 116)
        self.table.setColumnWidth(4, 130)
        self.table.setColumnWidth(5, 150)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.itemDoubleClicked.connect(lambda _item: self._open_selected())
        stack.addWidget(self.table)

        self.empty = EmptyState(
            "▤",
            "还没有任务",
            "提交一个视频链接或本地视频，开始带时间戳的提取。",
            "新建任务",
        )
        self.empty.action_button.clicked.connect(self.new_task_requested.emit)
        empty_host = QWidget()
        empty_layout = QVBoxLayout(empty_host)
        empty_layout.addWidget(self.empty)
        stack.addWidget(empty_host)
        self.stack = stack
        root.addWidget(container, 1)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        if self._refreshing:
            return
        self._refreshing = True
        selected_id = self.selected_task_id()
        try:
            status_value = self.status_filter.currentData()
            platform_value = self.platform_filter.currentData()
            if status_value == "active":
                tasks = self.service.list_tasks(
                    TaskFilter(query=self.search.text().strip(), limit=300)
                )
                tasks = [task for task in tasks if task.is_active]
            else:
                filters = TaskFilter(
                    query=self.search.text().strip(),
                    status=TaskStatus(status_value) if status_value else None,
                    platform=Platform(platform_value) if platform_value else None,
                    limit=300,
                )
                tasks = self.service.list_tasks(filters)
            if status_value == "active" and platform_value:
                tasks = [task for task in tasks if _task_platform(task) == platform_value]
            tasks = _filter_by_date(tasks, self.date_filter.currentData())
            self._populate(tasks, selected_id)
        except Exception as exc:
            self.toast.emit(f"读取任务失败：{type(exc).__name__}")
        finally:
            self._refreshing = False

    def _populate(self, tasks: list[TaskRecord], selected_id: str | None) -> None:
        self._rows = {task.task_id: task for task in tasks}
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        for row, task in enumerate(tasks):
            self.table.insertRow(row)
            self.table.setRowHeight(row, 48)
            name_item = QTableWidgetItem(task.display_title)
            name_item.setData(Qt.ItemDataRole.UserRole, task.task_id)
            name_item.setToolTip(task.display_title)
            self.table.setItem(row, 0, name_item)
            source_item = QTableWidgetItem(_source_text(task))
            source_item.setToolTip(_source_text(task, full=True))
            self.table.setItem(row, 1, source_item)
            self.table.setItem(row, 2, QTableWidgetItem(platform_text(_task_platform(task))))
            self.table.setCellWidget(row, 3, _badge_cell(status_badge(task.status)))
            self.table.setCellWidget(row, 4, _progress_cell(task))
            created = _local_time(task.created_at)
            created_item = QTableWidgetItem(created)
            created_item.setToolTip(task.created_at.astimezone().strftime("%Y-%m-%d %H:%M:%S"))
            self.table.setItem(row, 5, created_item)
            if selected_id == task.task_id:
                self.table.selectRow(row)
        self.table.setUpdatesEnabled(True)
        has_rows = bool(tasks)
        self.stack.setCurrentIndex(0 if has_rows else 1)
        has_filters = (
            bool(self.search.text())
            or self.status_filter.currentIndex() > 0
            or self.platform_filter.currentIndex() > 0
            or self.date_filter.currentIndex() > 0
        )
        if not has_rows and has_filters:
            self.empty.action_button.setText("清空筛选")
            try:
                self.empty.action_button.clicked.disconnect()
            except RuntimeError:
                pass
            self.empty.action_button.clicked.connect(self._clear_filters)
        else:
            try:
                self.empty.action_button.clicked.disconnect()
            except RuntimeError:
                pass
            self.empty.action_button.clicked.connect(self.new_task_requested.emit)
        self._selection_changed()

    def _auto_refresh(self) -> None:
        if not self.isVisible():
            return
        if any(task.is_active for task in self._rows.values()) or not self._rows:
            self.refresh()

    def _clear_filters(self) -> None:
        self.search.clear()
        self.status_filter.setCurrentIndex(0)
        self.platform_filter.setCurrentIndex(0)
        self.date_filter.setCurrentIndex(0)
        self.refresh()

    # ---------------------------------------------------------------- selection
    def selected_task_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return str(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def selected_task(self) -> TaskRecord | None:
        task_id = self.selected_task_id()
        return self._rows.get(task_id) if task_id else None

    def _selection_changed(self) -> None:
        task = self.selected_task()
        active = task is not None
        self.open_button.setEnabled(active)
        self.rename_button.setEnabled(active)
        self.delete_button.setEnabled(active and not task.is_active if task else False)
        self.cancel_button.setEnabled(bool(task and task.is_active))
        self.retry_button.setEnabled(
            bool(task and task.status in {TaskStatus.FAILED, TaskStatus.CANCELLED})
        )
        self.result_button.setEnabled(
            bool(task and task.status is TaskStatus.COMPLETED and task.result)
        )
        if not task:
            self.selection_hint.setText("选择一个任务以查看可用操作")
        elif task.is_active:
            self.selection_hint.setText(
                f"{TASK_STATUS_TEXT.get(task.status, task.status.value)} · {task.progress:.0f}%"
            )
        else:
            self.selection_hint.setText(f"{TASK_STATUS_TEXT.get(task.status, task.status.value)}")

    def _open_selected(self) -> None:
        task_id = self.selected_task_id()
        if task_id:
            self.task_open.emit(task_id)

    def _open_result(self) -> None:
        task_id = self.selected_task_id()
        if task_id:
            self.result_open.emit(task_id)

    def _cancel_selected(self) -> None:
        task = self.selected_task()
        if not task:
            return
        if (
            QMessageBox.question(
                self,
                "取消任务",
                f"确定取消“{truncate(task.display_title, 60)}”吗？当前阶段会停止，已完成的检查点会保留。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self.service.cancel_task(task.task_id)
            self.toast.emit("已请求取消任务")
            self.task_changed.emit()
            QTimer.singleShot(300, self.refresh)
        except AppError as exc:
            QMessageBox.warning(self, "无法取消", exc.message)

    def _retry_selected(self) -> None:
        task = self.selected_task()
        if not task:
            return
        try:
            refreshed = self.service.retry_task(task.task_id)
            self.toast.emit("任务已重新排队，将复用已有检查点")
            self.task_changed.emit()
            self.refresh()
            self.task_open.emit(refreshed.task_id)
        except AppError as exc:
            QMessageBox.warning(self, "无法重试", exc.message)

    def _rename_selected(self) -> None:
        task = self.selected_task()
        if not task:
            return
        name, ok = QInputDialog.getText(self, "重命名任务", "任务名称", text=task.display_title)
        if not ok:
            return
        try:
            self.service.rename_task(task.task_id, name)
            self.refresh()
            self.task_changed.emit()
        except AppError as exc:
            QMessageBox.warning(self, "无法重命名", exc.message)

    def _delete_selected(self) -> None:
        task = self.selected_task()
        if not task:
            return
        if task.is_active:
            QMessageBox.information(self, "任务运行中", "请先取消任务，再删除。")
            return
        if (
            QMessageBox.warning(
                self,
                "删除任务",
                f"删除“{truncate(task.display_title, 60)}”？\n\n"
                "任务记录、转写、关联结果与已生成文件都会从本机删除，此操作不可撤销。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self.service.delete_task(task.task_id)
            self.toast.emit("任务已删除")
            self.task_changed.emit()
            self.refresh()
        except AppError as exc:
            QMessageBox.warning(self, "无法删除", exc.message)

    def handle_task_event(self, task_id: str) -> None:
        if self.isVisible():
            self.refresh()


def _badge_cell(badge: QLabel) -> QWidget:
    host = QWidget()
    layout = QHBoxLayout(host)
    layout.setContentsMargins(8, 0, 8, 0)
    layout.addWidget(badge)
    layout.addStretch(1)
    return host


def _progress_cell(task: TaskRecord) -> QWidget:
    host = QWidget()
    layout = QHBoxLayout(host)
    layout.setContentsMargins(2, 0, 2, 0)
    layout.setSpacing(6)
    bar = QProgressBar()
    bar.setRange(0, 100)
    bar.setValue(round(task.progress))
    bar.setTextVisible(False)
    bar.setFixedWidth(62)
    bar.setAccessibleName(f"任务进度 {task.progress:.0f}%")
    layout.addWidget(bar)
    label = make_label(f"{task.progress:.0f}%", role="caption")
    label.setFixedWidth(34)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(label)
    return host


def _task_platform(task: TaskRecord) -> str:
    if task.request.local_video_paths:
        return Platform.LOCAL_FILE.value
    if task.request.video_urls:
        host = (urlsplit(task.request.video_urls[0]).hostname or "").lower()
        if "youtube" in host or host.endswith("youtu.be"):
            return Platform.YOUTUBE.value
        if "douyin" in host:
            return Platform.DOUYIN.value
        if "kuaishou" in host or "gifshow" in host:
            return Platform.KUAISHOU.value
        if "xigua" in host or "ixigua" in host:
            return Platform.XIGUA.value
        if "xiaohongshu" in host or "xhslink" in host:
            return Platform.XIAOHONGSHU.value
        return Platform.GENERIC.value
    return Platform.UNKNOWN.value


def _source_text(task: TaskRecord, *, full: bool = False) -> str:
    total = task.request.total_sources
    if total > 1:
        return f"{total} 个来源"
    if task.request.local_video_paths:
        return (
            task.request.local_video_paths[0]
            if full
            else Path(task.request.local_video_paths[0]).name
        )
    url = task.request.video_urls[0] if task.request.video_urls else ""
    if full:
        return url
    parts = urlsplit(url)
    host = parts.hostname or url
    path = parts.path.rstrip("/")
    return truncate(f"{host}{path}", 52)


def _local_time(value: datetime) -> str:
    try:
        return value.astimezone().strftime("%m-%d %H:%M")
    except (OSError, ValueError):
        return value.strftime("%m-%d %H:%M")


def _filter_by_date(tasks: list[TaskRecord], value: str | None) -> list[TaskRecord]:
    if not value:
        return tasks
    today = date.today()
    if value == "today":
        return [task for task in tasks if task.created_at.astimezone().date() == today]
    days = 7 if value == "7d" else 30
    cutoff = today - timedelta(days=days)
    return [task for task in tasks if task.created_at.astimezone().date() >= cutoff]
