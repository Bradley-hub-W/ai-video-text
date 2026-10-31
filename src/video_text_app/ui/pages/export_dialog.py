"""Export dialog with format selection and destination directory."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from video_text_app.application.task_service import TaskService
from video_text_app.domain.constants import FORMAT_LABELS
from video_text_app.domain.errors import AppError
from video_text_app.domain.states import OutputFormat
from video_text_app.ui.widgets.common import make_label


class ExportDialog(QDialog):
    exported = Signal(list)
    toast = Signal(str)

    def __init__(
        self,
        service: TaskService,
        task_id: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.task_id = task_id
        self._outputs: list[str] = []
        self.setWindowTitle("导出结果 · AI Video Text")
        self.setMinimumWidth(560)
        self.setModal(True)
        self._build_ui()
        self._load_defaults()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 16)
        root.setSpacing(14)
        root.addWidget(make_label("导出结果", role="h1"))
        root.addWidget(
            make_label(
                "选择格式和目标目录。文件使用原子写入，不会覆盖同名旧文件。",
                role="muted",
                word_wrap=True,
            )
        )
        formats_frame = QFrame()
        formats_frame.setObjectName("Panel")
        grid = QGridLayout(formats_frame)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.addWidget(make_label("导出格式", role="h3"), 0, 0, 1, 3)
        self.checks: dict[OutputFormat, QCheckBox] = {}
        for index, output_format in enumerate(OutputFormat):
            checkbox = QCheckBox(FORMAT_LABELS.get(output_format.value, output_format.value))
            checkbox.setAccessibleName(f"导出 {output_format.value}")
            self.checks[output_format] = checkbox
            grid.addWidget(checkbox, 1 + index // 3, index % 3)
        root.addWidget(formats_frame)

        root.addWidget(make_label("目标目录", role="h3"))
        destination = QHBoxLayout()
        self.destination_edit = QLineEdit()
        self.destination_edit.setPlaceholderText("留空使用应用的导出目录")
        self.destination_edit.setAccessibleName("导出目标目录")
        destination.addWidget(self.destination_edit, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse)
        destination.addWidget(browse)
        root.addLayout(destination)

        self.status_label = make_label("", role="caption", word_wrap=True)
        root.addWidget(self.status_label)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.export_button = QPushButton("导出")
        self.export_button.setProperty("role", "primary")
        self.export_button.clicked.connect(self._export)
        footer.addWidget(self.export_button)
        root.addLayout(footer)

    def _load_defaults(self) -> None:
        try:
            task = self.service.get_task(self.task_id)
        except AppError:
            return
        for output_format in task.request.output_formats:
            if output_format in self.checks:
                self.checks[output_format].setChecked(True)
        if not any(check.isChecked() for check in self.checks.values()):
            self.checks[OutputFormat.MARKDOWN].setChecked(True)
        default_dir = self.service.storage.paths.exports / self.task_id
        self.destination_edit.setText(str(default_dir))
        subtitle = ", ".join(
            FORMAT_LABELS.get(fmt.value, fmt.value) for fmt in task.request.output_formats
        )
        self.status_label.setText(f"任务默认格式：{subtitle}")

    def _browse(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "选择导出目录", self.destination_edit.text() or str(Path.home())
        )
        if directory:
            self.destination_edit.setText(directory)

    def _export(self) -> None:
        formats = [fmt for fmt, checkbox in self.checks.items() if checkbox.isChecked()]
        if not formats:
            QMessageBox.information(self, "未选择格式", "请至少选择一种导出格式。")
            return
        target = self.destination_edit.text().strip() or None
        self.export_button.setEnabled(False)
        self.export_button.setText("正在导出…")
        self.status_label.setText("正在生成文件，请稍候…")
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            artifacts = self.service.export_task(
                self.task_id,
                formats=formats,
                target_dir=target,
                allow_external=True,
            )
        except AppError as exc:
            self.status_label.setText(f"{exc.code.value}：{exc.message}")
            QMessageBox.warning(self, "导出失败", f"{exc.message}\n\n{exc.info.next_action}")
            return
        except Exception as exc:
            self.status_label.setText(f"导出失败：{type(exc).__name__}")
            QMessageBox.warning(self, "导出失败", str(exc))
            return
        finally:
            self.export_button.setEnabled(True)
            self.export_button.setText("导出")
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self._outputs = [artifact.path for artifact in artifacts]
        self.exported.emit(self._outputs)
        self.status_label.setText(f"已导出 {len(self._outputs)} 个文件。")
        QMessageBox.information(
            self,
            "导出完成",
            "已导出到：\n"
            + "\n".join(self._outputs[:6])
            + ("\n…" if len(self._outputs) > 6 else ""),
        )
        self.accept()

    @property
    def outputs(self) -> list[str]:
        return self._outputs
