"""Simplified main window: single-page design with inline task creation and results."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from video_text_app import APP_DISPLAY_NAME
from video_text_app.application.task_service import AppContext
from video_text_app.domain.models import ProgressEvent
from video_text_app.domain.states import TaskStatus
from video_text_app.ui.event_bridge import QtEventBridge
from video_text_app.ui.pages.export_dialog import ExportDialog
from video_text_app.ui.pages.result_reader import ResultReaderDialog
from video_text_app.ui.pages.settings import SettingsPage
from video_text_app.ui.theme.icons import app_icon
from video_text_app.ui.theme.theme import ThemeManager
from video_text_app.ui.widgets.common import Toast, make_label
from video_text_app.ui.widgets.simple_task_input import SimpleTaskInputWidget
from video_text_app.ui.widgets.simple_task_result import SimpleTaskResultWidget


class SimpleMainWindow(QMainWindow):
    """Simplified single-window UI: input at top, results below."""

    def __init__(self, context: AppContext, theme: ThemeManager) -> None:
        super().__init__()
        self.context = context
        self.service = context.service
        self.settings = context.settings
        self.theme_manager = theme
        self._readers: set[ResultReaderDialog] = set()
        self._shortcuts: list[QShortcut] = []
        self._qt_settings = QSettings("AIVideoText", "AIVideoText")
        self._current_task_id: str | None = None

        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setMinimumSize(880, 700)
        self.resize(1100, 820)
        self.setWindowIcon(app_icon(theme.resolved))

        self._bridge = QtEventBridge(self.service.events, self)
        self._retention_timer = QTimer(self)
        self._retention_timer.setInterval(6 * 60 * 60 * 1000)
        self._retention_timer.timeout.connect(self._run_retention_cleanup)
        self._retention_timer.start()

        self._build_ui()
        self._connect()
        self.theme_manager.changed.connect(self._theme_changed)
        self._restore_geometry()
        self.toast = Toast(self)

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        # Top bar
        root.addWidget(self._build_top_bar())

        # Scrollable content area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(24, 20, 24, 20)
        content_layout.setSpacing(18)

        # Input widget
        self.input_widget = SimpleTaskInputWidget(
            self.service, self.settings, self.context.settings_store
        )
        content_layout.addWidget(self.input_widget)

        # Result widget (initially hidden)
        self.result_widget = SimpleTaskResultWidget(self.service, self.theme_manager)
        self.result_widget.setVisible(False)
        content_layout.addWidget(self.result_widget)

        content_layout.addStretch(1)
        scroll.setWidget(content)
        self._scroll_area = scroll
        root.addWidget(scroll, 1)

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("Panel")
        bar.setFixedHeight(58)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(20, 10, 16, 10)
        layout.setSpacing(14)

        # App icon and name
        mark = make_label("VT", role="brandMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(mark)

        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        brand_box.addWidget(make_label("AI Video Text", role="brandName"))
        brand_box.addWidget(make_label("视频文字提取", role="caption"))
        layout.addLayout(brand_box)

        layout.addStretch(1)

        # Theme toggle
        self.theme_button = QPushButton("🌙")
        self.theme_button.setProperty("role", "icon")
        self.theme_button.setToolTip("切换主题")
        self.theme_button.setAccessibleName("切换深色/浅色主题")
        self.theme_button.clicked.connect(self._toggle_theme)
        layout.addWidget(self.theme_button)

        # Settings button
        settings_btn = QPushButton("设置")
        settings_btn.setProperty("role", "ghost")
        settings_btn.clicked.connect(self._open_settings)
        layout.addWidget(settings_btn)

        return bar

    def _connect(self) -> None:
        self.input_widget.task_created.connect(self._on_task_created)
        self.input_widget.settings_requested.connect(self._open_settings)
        self.result_widget.result_view_requested.connect(self.open_result)
        self.result_widget.export_requested.connect(self._export_task)
        self.result_widget.new_task_requested.connect(self._reset_to_input)
        self._bridge.progress.connect(self._on_progress)

        # Keyboard shortcuts
        new_shortcut = QShortcut(QKeySequence("Ctrl+N"), self)
        new_shortcut.activated.connect(self._reset_to_input)
        self._shortcuts.append(new_shortcut)

        settings_shortcut = QShortcut(QKeySequence("Ctrl+,"), self)
        settings_shortcut.activated.connect(self._open_settings)
        self._shortcuts.append(settings_shortcut)

    def _on_task_created(self, task_id: str) -> None:
        self._current_task_id = task_id
        self.result_widget.set_task(task_id)
        self.result_widget.setVisible(True)
        self.show_toast("任务已创建，正在后台处理")
        QTimer.singleShot(
            0, lambda: self._scroll_area.ensureWidgetVisible(self.result_widget, 24, 24)
        )

    def _on_progress(self, event: ProgressEvent) -> None:
        if self._current_task_id == event.task_id:
            self.result_widget.update_progress(event)

        if event.task_status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            self._update_window_title()

    def _reset_to_input(self) -> None:
        self._current_task_id = None
        self.result_widget.setVisible(False)
        self.result_widget.clear()
        self.input_widget.clear_form()
        self.input_widget.focus_first()
        self._scroll_area.verticalScrollBar().setValue(0)

    def _open_settings(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("设置 · AI Video Text")
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.resize(920, 720)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)

        page = SettingsPage(
            self.service, self.settings, self.context.settings_store, self.context.paths
        )
        layout.addWidget(page)
        page.theme_changed.connect(self._apply_theme)
        page.settings_saved.connect(self._settings_saved)
        page.toast.connect(self.show_toast)

        try:
            dialog.exec()
        finally:
            page.shutdown()

    def _settings_saved(self) -> None:
        self.input_widget.refresh_model_summary()
        self._update_window_title()

    def _apply_theme(self, theme: str) -> None:
        self.theme_manager.apply(theme)

    def _toggle_theme(self) -> None:
        self.theme_manager.toggle()

    def _theme_changed(self, tokens) -> None:
        icon = app_icon(tokens)
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setWindowIcon(icon)
        # Update theme button icon
        self.theme_button.setText("☀️" if tokens.name == "dark" else "🌙")

    def _run_retention_cleanup(self) -> None:
        try:
            removed = self.service.cleanup_expired()
        except Exception:
            return
        if removed:
            self.show_toast(f"已按保留策略清理 {removed} 个过期任务")

    def _update_window_title(self) -> None:
        try:
            from video_text_app.domain.models import TaskFilter

            tasks = self.service.list_tasks(TaskFilter(limit=100))
            active = sum(1 for task in tasks if task.is_active)
        except Exception:
            active = 0
        suffix = f" · {active} 个任务进行中" if active else ""
        self.setWindowTitle(f"{APP_DISPLAY_NAME}{suffix}")

    def open_result(self, task_id: str) -> None:
        try:
            task = self.service.get_task(task_id)
        except Exception as exc:
            QMessageBox.warning(self, "无法打开结果", str(exc))
            return
        if task.result is None or task.status is not TaskStatus.COMPLETED:
            QMessageBox.information(self, "结果尚未就绪", "任务完成后才能打开结果阅读器。")
            return

        reader = ResultReaderDialog(self.service, task_id, self.theme_manager, self)
        reader.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        reader.toast.connect(self.show_toast)
        reader.finished.connect(lambda _result: self._readers.discard(reader))
        self._readers.add(reader)
        reader.show()
        reader.raise_()

    def _export_task(self, task_id: str) -> None:
        dialog = ExportDialog(self.service, task_id, self)
        dialog.exported.connect(lambda paths: self.show_toast(f"已导出 {len(paths)} 个文件"))
        dialog.exec()

    def show_toast(self, message: str) -> None:
        self.toast.show_message(message)

    def _restore_geometry(self) -> None:
        geometry = self._qt_settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            screen = QApplication.primaryScreen()
            if screen:
                available = screen.availableGeometry()
                self.resize(min(1100, available.width() - 80), min(820, available.height() - 80))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast"):
            self.toast.reposition()

    def closeEvent(self, event: QCloseEvent) -> None:
        try:
            from video_text_app.domain.models import TaskFilter

            tasks = self.service.list_tasks(TaskFilter(limit=300))
            active = [task for task in tasks if task.is_active]
        except Exception:
            active = []

        if active:
            answer = QMessageBox.question(
                self,
                "退出 AI Video Text",
                f"还有 {len(active)} 个任务正在处理。退出会取消这些任务；"
                "已经完成的下载、音频和转写检查点会保留。\n\n确定退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        self._qt_settings.setValue("window/geometry", self.saveGeometry())
        self._bridge.close()

        for reader in list(self._readers):
            reader.close()

        self.service.shutdown(wait_seconds=3.0)
        event.accept()
