"""Simplified result widget: inline progress, completion summary and actions."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.domain.models import ProgressEvent, TaskRecord
from video_text_app.domain.states import STAGE_LABELS, TaskStatus
from video_text_app.ui.theme.theme import ThemeManager
from video_text_app.ui.widgets.common import (
    STATUS_TONES,
    TASK_STATUS_TEXT,
    Card,
    make_badge,
    make_label,
    repolish,
)
from video_text_app.utils import format_clock

_TERMINAL_STATUSES = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}


class SimpleTaskResultWidget(QWidget):
    """Shows progress for the current task and exposes result actions."""

    result_view_requested = Signal(str)
    export_requested = Signal(str)
    new_task_requested = Signal()

    def __init__(
        self,
        service: TaskService,
        theme_manager: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.theme_manager = theme_manager
        self._task_id: str | None = None
        self._finished = False
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        card = Card(padding=20, spacing=12)

        header = QHBoxLayout()
        header.addWidget(make_label("任务进度", role="h2"))
        header.addStretch(1)
        self.status_badge = make_badge(TASK_STATUS_TEXT[TaskStatus.PENDING], "neutral")
        header.addWidget(self.status_badge)
        card.body().addLayout(header)

        self.title_label = make_label("", role="muted", word_wrap=True)
        card.body().addWidget(self.title_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setAccessibleName("任务进度")
        card.body().addWidget(self.progress_bar)

        stage_row = QHBoxLayout()
        stage_row.setSpacing(8)
        self.stage_label = make_label("准备开始…", role="caption")
        stage_row.addWidget(self.stage_label, 1)
        self.percent_label = make_label("0%", role="caption")
        stage_row.addWidget(self.percent_label)
        card.body().addLayout(stage_row)

        self.summary_label = make_label("", role="muted", word_wrap=True)
        self.summary_label.setVisible(False)
        card.body().addWidget(self.summary_label)

        self.error_label = make_label("", role="error", object_name="InlineError", word_wrap=True)
        self.error_label.setVisible(False)
        card.body().addWidget(self.error_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.open_button = QPushButton("查看完整结果")
        self.open_button.setProperty("role", "primary")
        self.open_button.setAccessibleName("查看完整结果")
        self.open_button.setVisible(False)
        self.open_button.clicked.connect(self._request_open)
        actions.addWidget(self.open_button)

        self.export_button = QPushButton("导出")
        self.export_button.setProperty("role", "secondary")
        self.export_button.setAccessibleName("导出结果")
        self.export_button.setVisible(False)
        self.export_button.clicked.connect(self._request_export)
        actions.addWidget(self.export_button)

        actions.addStretch(1)
        self.new_button = QPushButton("新建任务")
        self.new_button.setProperty("role", "ghost")
        self.new_button.setAccessibleName("新建任务")
        self.new_button.clicked.connect(self._request_new_task)
        actions.addWidget(self.new_button)
        card.body().addLayout(actions)

        root.addWidget(card)

    # ------------------------------------------------------------------ public
    def set_task(self, task_id: str) -> None:
        self._task_id = task_id
        self._finished = False
        self.open_button.setVisible(False)
        self.export_button.setVisible(False)
        self.summary_label.clear()
        self.summary_label.setVisible(False)
        self.error_label.clear()
        self.error_label.setVisible(False)
        self.stage_label.setText("已创建，等待处理…")
        self._set_progress(0)
        self._set_status(TaskStatus.PENDING)

        try:
            task = self.service.get_task(task_id)
        except Exception:
            task = None
        if task is not None:
            self.title_label.setText(task.display_title)
            self._set_progress(float(task.progress))
            self._set_status(task.status)
            if task.status in _TERMINAL_STATUSES:
                self._finish(task)

    def update_progress(self, event: ProgressEvent) -> None:
        if event.task_id != self._task_id:
            return

        self._set_status(event.task_status)
        self._set_progress(float(event.progress))

        stage_text = event.message.strip()
        if not stage_text and event.stage is not None:
            stage_text = STAGE_LABELS.get(event.stage, "")
        if stage_text:
            self.stage_label.setText(stage_text)

        if event.task_status in _TERMINAL_STATUSES and not self._finished:
            try:
                task = self.service.get_task(event.task_id)
            except Exception:
                task = None
            if task is None:
                self._finish_from_event(event)
            else:
                self._finish(task, event)

    def clear(self) -> None:
        self._task_id = None
        self._finished = False
        self.title_label.clear()
        self.summary_label.clear()
        self.summary_label.setVisible(False)
        self.error_label.clear()
        self.error_label.setVisible(False)
        self.open_button.setVisible(False)
        self.export_button.setVisible(False)
        self.stage_label.setText("准备开始…")
        self._set_progress(0)
        self._set_status(TaskStatus.PENDING)

    # ----------------------------------------------------------------- private
    def _set_progress(self, value: float) -> None:
        percent = max(0, min(100, round(value)))
        self.progress_bar.setValue(percent)
        self.percent_label.setText(f"{percent}%")

    def _set_status(self, status: TaskStatus) -> None:
        self.status_badge.setText(TASK_STATUS_TEXT.get(status, str(status)))
        self.status_badge.setProperty("badge", STATUS_TONES.get(status, "neutral"))
        repolish(self.status_badge)

    def _finish(self, task: TaskRecord, event: ProgressEvent | None = None) -> None:
        self._finished = True
        status = task.status
        self._set_status(status)
        self.title_label.setText(task.display_title)

        if status is TaskStatus.COMPLETED:
            self._set_progress(100)
            self.stage_label.setText("已完成")
            self.summary_label.setText(self._completion_summary(task))
            self.summary_label.setVisible(True)
            self.open_button.setVisible(True)
            self.export_button.setVisible(True)
            return

        if status is TaskStatus.FAILED:
            message = ""
            if task.error is not None and task.error.message:
                message = task.error.message
            elif event is not None and event.error is not None:
                message = event.error.message
            if not message:
                message = "任务处理失败，请查看日志或稍后重试。"
            self.error_label.setText(message)
            self.error_label.setVisible(True)
            self.stage_label.setText("处理失败")
            return

        self.stage_label.setText("已取消")
        self.summary_label.setText("任务已取消，已完成的下载和转写检查点会保留。")
        self.summary_label.setVisible(True)

    def _finish_from_event(self, event: ProgressEvent) -> None:
        self._finished = True
        if event.task_status is TaskStatus.COMPLETED:
            self._set_progress(100)
            self.stage_label.setText("已完成")
            self.open_button.setVisible(True)
            self.export_button.setVisible(True)
        elif event.task_status is TaskStatus.FAILED:
            self.stage_label.setText("处理失败")
            message = event.error.message if event.error is not None else ""
            self.error_label.setText(message or "任务处理失败，请查看日志或稍后重试。")
            self.error_label.setVisible(True)
        else:
            self.stage_label.setText("已取消")

    def _completion_summary(self, task: TaskRecord) -> str:
        result = task.result
        if result is None:
            return "任务已完成。"

        sources = len(result.items)
        segments = sum(
            len(item.transcript.segments) for item in result.items if item.transcript is not None
        )
        chars = sum(
            len(item.transcript.full_text) for item in result.items if item.transcript is not None
        )
        duration = sum(float(item.source.duration_seconds or 0) for item in result.items)

        parts = [f"{sources} 个视频源"]
        if segments:
            parts.append(f"{segments} 段转写")
        if chars:
            parts.append(f"{chars} 字")
        if duration:
            parts.append(f"时长 {format_clock(duration)}")

        text = " · ".join(parts)
        if result.warnings:
            first = result.warnings[0]
            text += f"\n{len(result.warnings)} 条提示：{first}"
        return text

    def _request_open(self) -> None:
        if self._task_id:
            self.result_view_requested.emit(self._task_id)

    def _request_export(self) -> None:
        if self._task_id:
            self.export_requested.emit(self._task_id)

    def _request_new_task(self) -> None:
        self.new_task_requested.emit()
