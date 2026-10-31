"""Non-modal task detail dialog with live stage timeline, cancel and retry."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.domain.errors import AppError
from video_text_app.domain.models import TaskRecord, TaskStage
from video_text_app.domain.states import STAGE_LABELS, STAGE_ORDER, StageStatus, TaskStatus
from video_text_app.ui.widgets.common import (
    STATUS_TONES,
    TASK_STATUS_TEXT,
    make_badge,
    make_label,
    repolish,
    stage_status_text,
)
from video_text_app.utils import truncate


class _StageRow(QWidget):
    def __init__(self, stage: TaskStage, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.stage = stage
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 6)
        root.setSpacing(12)
        self.dot = QFrame()
        self.dot.setObjectName("StageDot")
        self.dot.setFixedSize(12, 12)
        root.addWidget(self.dot, alignment=Qt.AlignmentFlag.AlignTop)
        content = QVBoxLayout()
        content.setSpacing(2)
        header = QHBoxLayout()
        header.setSpacing(8)
        self.name = make_label(STAGE_LABELS.get(stage.stage, stage.stage.value), role="h3")
        header.addWidget(self.name)
        self.status = make_label("等待", role="caption")
        header.addWidget(self.status)
        self.duration = make_label("", role="caption")
        header.addWidget(self.duration)
        header.addStretch(1)
        content.addLayout(header)
        self.message = make_label("", role="muted", word_wrap=True)
        self.message.setVisible(False)
        content.addWidget(self.message)
        self.error = make_label("", role="error", word_wrap=True)
        self.error.setVisible(False)
        content.addWidget(self.error)
        root.addLayout(content, 1)
        self.update_stage(stage)

    def update_stage(self, stage: TaskStage) -> None:
        self.stage = stage
        state = {
            StageStatus.PENDING: "pending",
            StageStatus.RUNNING: "running",
            StageStatus.SUCCEEDED: "done",
            StageStatus.FAILED: "failed",
            StageStatus.CANCELLED: "cancelled",
            StageStatus.SKIPPED: "pending",
        }.get(stage.status, "pending")
        self.dot.setProperty("state", state)
        repolish(self.dot)
        self.status.setText(stage_status_text(stage.status))
        if stage.duration_ms is not None:
            duration = stage.duration_ms / 1000
            self.duration.setText(
                f"{duration:.1f}s" if duration < 60 else f"{duration / 60:.1f}min"
            )
        else:
            self.duration.setText("")
        message = stage.message or ""
        self.message.setText(message)
        self.message.setVisible(bool(message) and stage.status is not StageStatus.PENDING)
        error_text = ""
        if stage.error:
            error_text = f"{stage.error.code.value}：{stage.error.message}"
            if stage.error.next_action:
                error_text += f"\n{stage.error.next_action}"
        self.error.setText(error_text)
        self.error.setVisible(bool(error_text))


class TaskDetailDialog(QDialog):
    task_changed = Signal(str)
    result_requested = Signal(str)
    toast = Signal(str)

    def __init__(self, service: TaskService, task_id: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service
        self.task_id = task_id
        self._stage_rows: dict[str, _StageRow] = {}
        self._last_status: TaskStatus | None = None
        self.setWindowTitle("任务详情 · AI Video Text")
        self.setMinimumSize(760, 680)
        self.resize(860, 760)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self._build_ui()
        self._timer = QTimer(self)
        self._timer.setInterval(800)
        self._timer.timeout.connect(self.refresh)
        self.refresh()
        self._timer.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 16)
        root.setSpacing(14)
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_box.addWidget(make_label("任务详情", role="eyebrow"))
        self.title_label = make_label("", role="h1", word_wrap=True)
        title_box.addWidget(self.title_label)
        self.meta_label = make_label("", role="caption")
        title_box.addWidget(self.meta_label)
        header.addLayout(title_box, 1)
        self.status_badge = make_badge("等待中", "neutral")
        header.addWidget(self.status_badge, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(10)
        self.progress_bar = QProgressBar()
        self.progress_bar.setProperty("role", "large")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(False)
        progress_row.addWidget(self.progress_bar, 1)
        self.progress_label = make_label("0%", role="h3")
        progress_row.addWidget(self.progress_label)
        root.addLayout(progress_row)
        self.stage_hint = make_label("", role="muted", word_wrap=True)
        root.addWidget(self.stage_hint)

        self.error_panel = QFrame()
        self.error_panel.setObjectName("Panel")
        error_layout = QVBoxLayout(self.error_panel)
        error_layout.setContentsMargins(14, 12, 14, 12)
        error_layout.setSpacing(4)
        self.error_title = make_label("", role="error")
        self.error_title.setStyleSheet("font-weight: 700;")
        error_layout.addWidget(self.error_title)
        self.error_detail = make_label("", role="muted", word_wrap=True)
        error_layout.addWidget(self.error_detail)
        self.error_panel.setVisible(False)
        root.addWidget(self.error_panel)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(14)
        stages_card = QFrame()
        stages_card.setObjectName("Panel")
        stages_layout = QVBoxLayout(stages_card)
        stages_layout.setContentsMargins(16, 12, 16, 12)
        stages_layout.setSpacing(0)
        stages_layout.addWidget(make_label("处理阶段", role="h2"))
        for stage in STAGE_ORDER:
            row = _StageRow(TaskStage(stage=stage))
            self._stage_rows[stage.value] = row
            stages_layout.addWidget(row)
        body_layout.addWidget(stages_card)

        source_card = QFrame()
        source_card.setObjectName("Panel")
        source_layout = QVBoxLayout(source_card)
        source_layout.setContentsMargins(16, 12, 16, 12)
        source_layout.setSpacing(6)
        source_layout.addWidget(make_label("视频来源", role="h2"))
        self.sources_label = make_label("", word_wrap=True)
        source_layout.addWidget(self.sources_label)
        body_layout.addWidget(source_card)

        warnings_card = QFrame()
        warnings_card.setObjectName("Panel")
        warnings_layout = QVBoxLayout(warnings_card)
        warnings_layout.setContentsMargins(16, 12, 16, 12)
        warnings_layout.setSpacing(6)
        warnings_layout.addWidget(make_label("警告与说明", role="h2"))
        self.warnings_label = make_label("暂无警告。", role="muted", word_wrap=True)
        warnings_layout.addWidget(self.warnings_label)
        self.warnings_card = warnings_card
        body_layout.addWidget(warnings_card)
        body_layout.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.rename_button = QPushButton("重命名")
        self.rename_button.clicked.connect(self._rename)
        footer.addWidget(self.rename_button)
        footer.addStretch(1)
        self.cancel_button = QPushButton("取消任务")
        self.cancel_button.clicked.connect(self._cancel)
        footer.addWidget(self.cancel_button)
        self.retry_button = QPushButton("重试（复用检查点）")
        self.retry_button.clicked.connect(self._retry)
        footer.addWidget(self.retry_button)
        self.result_button = QPushButton("查看结果")
        self.result_button.setProperty("role", "primary")
        self.result_button.clicked.connect(self._open_result)
        footer.addWidget(self.result_button)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.close)
        footer.addWidget(close_button)
        root.addLayout(footer)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        try:
            task = self.service.get_task(self.task_id)
        except AppError:
            self._timer.stop()
            self.close()
            return
        self._last_task = task
        self.title_label.setText(task.display_title)
        self.meta_label.setText(
            f"{task.task_id} · 创建于 {_local_time(task.created_at)} · "
            f"{task.request.total_sources} 个视频"
        )
        self.status_badge.setText(TASK_STATUS_TEXT.get(task.status, task.status.value))
        self.status_badge.setProperty("badge", STATUS_TONES.get(task.status, "neutral"))
        repolish(self.status_badge)
        self.progress_bar.setValue(round(task.progress))
        self.progress_label.setText(f"{task.progress:.0f}%")
        if task.current_stage:
            self.stage_hint.setText(
                f"当前阶段：{STAGE_LABELS.get(task.current_stage, task.current_stage.value)}"
                + (f" · {_status_hint(task.status)}" if _status_hint(task.status) else "")
            )
        else:
            self.stage_hint.setText(_status_hint(task.status) or "等待开始")
        stage_map = {stage.stage.value: stage for stage in task.stages}
        for stage_name, row in self._stage_rows.items():
            if stage_name in stage_map:
                row.update_stage(stage_map[stage_name])
        if not task.stages:
            for stage in STAGE_ORDER:
                self._stage_rows[stage.value].update_stage(
                    TaskStage(stage=stage, status=StageStatus.PENDING)
                )

        self.sources_label.setText(self._sources_text(task))
        warnings = list(task.warnings)
        if task.result:
            for item in task.result.items:
                for warning in item.warnings:
                    warnings.append(f"{item.source.display_label}：{warning}")
        if task.error:
            self.error_panel.setVisible(True)
            self.error_title.setText(f"{task.error.code.value}：{task.error.message}")
            action = task.error.next_action or ""
            retry = "可以重试。" if task.error.retryable else "此错误不可自动重试。"
            self.error_detail.setText(f"{action} {retry}".strip())
        else:
            self.error_panel.setVisible(False)
        if warnings:
            self.warnings_label.setText("\n".join(f"• {warning}" for warning in warnings[:8]))
            self.warnings_card.setVisible(True)
        else:
            self.warnings_label.setText("暂无警告。")
            self.warnings_card.setVisible(False)
        self._update_actions(task)
        if task.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            self._timer.stop()
            if self._last_status is not None and self._last_status is not task.status:
                if task.status is TaskStatus.COMPLETED:
                    self.toast.emit("任务已完成")
                self.task_changed.emit(task.task_id)
        self._last_status = task.status

    def _update_actions(self, task: TaskRecord) -> None:
        active = task.status not in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
        self.cancel_button.setEnabled(active)
        self.retry_button.setEnabled(task.status in {TaskStatus.FAILED, TaskStatus.CANCELLED})
        self.result_button.setEnabled(
            task.status is TaskStatus.COMPLETED and task.result is not None
        )
        self.rename_button.setEnabled(not active)

    def _sources_text(self, task: TaskRecord) -> str:
        lines: list[str] = []
        for index, url in enumerate(task.request.video_urls, start=1):
            lines.append(f"{index}. {truncate(url, 96)}")
        for path in task.request.local_video_paths:
            index = len(task.request.video_urls) + task.request.local_video_paths.index(path) + 1
            lines.append(f"{index}. 本地文件 · {truncate(path, 92)}")
        if task.result:
            lines.append("")
            for item in task.result.items:
                state = {
                    "completed": "完成",
                    "partial": "部分完成",
                    "failed": "失败",
                }.get(item.status.value, item.status.value)
                suffix = f" · {item.error.message}" if item.error else ""
                lines.append(f"• {item.source.display_label} — {state}{suffix}")
        return "\n".join(lines) or "尚未记录来源。"

    # ------------------------------------------------------------------ actions
    def _cancel(self) -> None:
        if not hasattr(self, "_last_task"):
            return
        task = self._last_task
        if (
            QMessageBox.question(
                self,
                "取消任务",
                "取消后当前阶段会停止；已下载的媒体和转写检查点会保留，之后可以重试。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self.service.cancel_task(task.task_id)
            self.toast.emit("已请求取消任务")
            self._timer.start()
            self.refresh()
        except AppError as exc:
            QMessageBox.warning(self, "无法取消", exc.message)

    def _retry(self) -> None:
        try:
            self.service.retry_task(self.task_id)
        except AppError as exc:
            QMessageBox.warning(self, "无法重试", exc.message)
            return
        self._last_status = None
        self.toast.emit("任务已重新排队")
        self.task_changed.emit(self.task_id)
        self._timer.start()
        self.refresh()

    def _rename(self) -> None:
        if not hasattr(self, "_last_task"):
            return
        name, ok = QInputDialog.getText(
            self, "重命名任务", "任务名称", text=self._last_task.display_title
        )
        if not ok:
            return
        try:
            self.service.rename_task(self.task_id, name)
        except AppError as exc:
            QMessageBox.warning(self, "无法重命名", exc.message)
            return
        self.refresh()
        self.task_changed.emit(self.task_id)

    def _open_result(self) -> None:
        self.result_requested.emit(self.task_id)
        self.accept()


def _status_hint(status: TaskStatus) -> str:
    return {
        TaskStatus.PENDING: "任务正在排队",
        TaskStatus.VALIDATING: "正在校验输入",
        TaskStatus.RESOLVING: "正在解析平台链接",
        TaskStatus.DOWNLOADING: "正在下载或读取视频",
        TaskStatus.MEDIA_READY: "正在提取音频",
        TaskStatus.TRANSCRIBING: "正在语音转写",
        TaskStatus.ENRICHING: "正在解析附件并关联证据",
        TaskStatus.GENERATING: "正在整理结果与导出文件",
        TaskStatus.COMPLETED: "任务完成",
        TaskStatus.FAILED: "任务失败",
        TaskStatus.CANCELLED: "任务已取消",
    }.get(status, "")


def _local_time(value: datetime) -> str:
    try:
        return value.astimezone().strftime("%m-%d %H:%M")
    except (OSError, ValueError):
        return value.strftime("%m-%d %H:%M")
