"""Main desktop window: navigation, pages, dialogs and lifecycle."""

from __future__ import annotations

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from video_text_app import APP_DISPLAY_NAME, __version__
from video_text_app.application.task_service import AppContext
from video_text_app.domain.models import ProgressEvent, TaskFilter
from video_text_app.domain.states import TaskStatus
from video_text_app.ui.event_bridge import QtEventBridge
from video_text_app.ui.pages.export_dialog import ExportDialog
from video_text_app.ui.pages.help import HelpPage
from video_text_app.ui.pages.library import LibraryPage
from video_text_app.ui.pages.new_task import NewTaskPage
from video_text_app.ui.pages.result_reader import ResultReaderDialog
from video_text_app.ui.pages.settings import SettingsPage
from video_text_app.ui.pages.task_detail import TaskDetailDialog
from video_text_app.ui.pages.tasks import TasksPage
from video_text_app.ui.theme.icons import app_icon, nav_icon
from video_text_app.ui.theme.theme import ThemeManager
from video_text_app.ui.widgets.common import Toast, make_label

PAGES = [
    ("new", "新建任务"),
    ("tasks", "任务列表"),
    ("library", "结果库"),
    ("settings", "设置"),
    ("help", "帮助"),
]

PAGE_NAMES = ["新建任务", "任务列表", "结果库", "设置", "帮助"]


class MainWindow(QMainWindow):
    def __init__(self, context: AppContext, theme: ThemeManager) -> None:
        super().__init__()
        self.context = context
        self.service = context.service
        self.settings = context.settings
        self.theme_manager = theme
        self._details: dict[str, TaskDetailDialog] = {}
        self._readers: set[ResultReaderDialog] = set()
        self._shortcuts: list[QShortcut] = []
        self._qt_settings = QSettings("AIVideoText", "AIVideoText")
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.setMinimumSize(940, 660)
        self.resize(1400, 880)
        self.setWindowIcon(app_icon(theme.resolved))
        self._bridge = QtEventBridge(self.service.events, self)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(260)
        self._refresh_timer.timeout.connect(self._refresh_current)
        self._retention_timer = QTimer(self)
        self._retention_timer.setInterval(6 * 60 * 60 * 1000)
        self._retention_timer.timeout.connect(self._run_retention_cleanup)
        self._retention_timer.start()
        self._build_ui()
        self._connect()
        self.theme_manager.changed.connect(self._theme_changed)
        self._restore_geometry()
        self.toast = Toast(self)
        self.set_page(0)
        self._update_window_title()

    # ------------------------------------------------------------------- build
    def _build_ui(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        self.sidebar = self._build_sidebar()
        root.addWidget(self.sidebar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self.mobile_bar = self._build_mobile_bar()
        self.mobile_bar.setVisible(False)
        content_layout.addWidget(self.mobile_bar)
        self.stack = QStackedWidget()
        self.stack.setObjectName("PageStack")
        content_layout.addWidget(self.stack, 1)
        root.addWidget(content, 1)

        self.new_task_page = NewTaskPage(self.service, self.settings, self.context.settings_store)
        self.tasks_page = TasksPage(self.service)
        self.library_page = LibraryPage(self.service)
        self.settings_page = SettingsPage(
            self.service, self.settings, self.context.settings_store, self.context.paths
        )
        self.help_page = HelpPage(self.settings, self.context.paths)
        for page in (
            self.new_task_page,
            self.tasks_page,
            self.library_page,
            self.settings_page,
            self.help_page,
        ):
            self.stack.addWidget(page)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(228)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 18, 16, 16)
        layout.setSpacing(6)
        brand = QHBoxLayout()
        brand.setSpacing(10)
        mark = make_label("VT", role="brandMark")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(mark)
        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        brand_box.addWidget(make_label("AI Video Text", role="brandName"))
        brand_box.addWidget(make_label("视频文字提取工作台", role="caption"))
        brand.addLayout(brand_box, 1)
        layout.addLayout(brand)
        layout.addSpacing(18)
        layout.addWidget(make_label("工作区", role="caption"))
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        for index, (key, text) in enumerate(PAGES):
            button = QPushButton(text)
            button.setProperty("role", "nav")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName(PAGE_NAMES[index])
            button.setIcon(nav_icon(key, self.theme_manager.resolved))
            button.setIconSize(QSize(18, 18))
            button.clicked.connect(lambda _checked=False, page=index: self.set_page(page))
            self.nav_group.addButton(button, index)
            self.nav_buttons.append(button)
            layout.addWidget(button)
        layout.addStretch(1)
        compliance = QFrame()
        compliance.setObjectName("Panel")
        compliance_layout = QVBoxLayout(compliance)
        compliance_layout.setContentsMargins(10, 9, 10, 9)
        compliance_layout.setSpacing(3)
        compliance_layout.addWidget(make_label("本地优先 · 证据可追溯", role="caption"))
        compliance_layout.addWidget(
            make_label("不绕过登录、验证码或 DRM", role="caption", word_wrap=True)
        )
        layout.addWidget(compliance)
        layout.addSpacing(8)
        layout.addWidget(
            make_label(
                f"数据保留 {self.settings.retention_days} 天 · v{__version__}",
                role="caption",
            )
        )
        return sidebar

    def _build_mobile_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("Panel")
        bar.setFixedHeight(58)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(10)
        mark = make_label("VT", role="brandMark")
        mark.setFixedSize(32, 32)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(mark)
        layout.addWidget(make_label("AI Video Text", role="brandName"))
        layout.addStretch(1)
        self.page_combo = QComboBox()
        for index, name in enumerate(PAGE_NAMES):
            self.page_combo.addItem(name, index)
        self.page_combo.setAccessibleName("主导航")
        self.page_combo.currentIndexChanged.connect(self.set_page)
        layout.addWidget(self.page_combo)
        return bar

    def _connect(self) -> None:
        self.new_task_page.task_created.connect(self._on_task_created)
        self.new_task_page.compliance_changed.connect(self._ack_compliance)
        self.new_task_page.settings_requested.connect(lambda: self.set_page(3))
        self.tasks_page.task_open.connect(self.open_task)
        self.tasks_page.result_open.connect(self.open_result)
        self.tasks_page.new_task_requested.connect(lambda: self.set_page(0))
        self.tasks_page.task_changed.connect(self._schedule_refresh)
        self.tasks_page.toast.connect(self.show_toast)
        self.library_page.result_open.connect(self.open_result)
        self.library_page.export_requested.connect(self._export_task)
        self.library_page.new_task_requested.connect(lambda: self.set_page(0))
        self.library_page.toast.connect(self.show_toast)
        self.settings_page.theme_changed.connect(self._apply_theme)
        self.settings_page.settings_saved.connect(self._settings_saved)
        self.settings_page.toast.connect(self.show_toast)
        self._bridge.progress.connect(self._on_progress)
        for index in range(5):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda page=index: self.set_page(page))
            self._shortcuts.append(shortcut)
        for key, page in (("Ctrl+N", 0), ("Ctrl+,", 3)):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(lambda target=page: self.set_page(target))
            self._shortcuts.append(shortcut)

    # -------------------------------------------------------------------- pages
    def set_page(self, index: int) -> None:
        if index < 0 or index >= self.stack.count():
            return
        self.stack.setCurrentIndex(index)
        for button_index, button in enumerate(self.nav_buttons):
            active = button_index == index
            button.setChecked(active)
            button.setIcon(
                nav_icon(PAGES[button_index][0], self.theme_manager.resolved, active=active)
            )
        if hasattr(self, "page_combo") and self.page_combo.currentIndex() != index:
            self.page_combo.blockSignals(True)
            self.page_combo.setCurrentIndex(index)
            self.page_combo.blockSignals(False)
        if index == 1:
            self.tasks_page.refresh()
        elif index == 2:
            self.library_page.refresh()
        elif index == 0:
            self.new_task_page.focus_first()

    def _refresh_current(self) -> None:
        if self.stack.currentIndex() == 1:
            self.tasks_page.refresh()
        elif self.stack.currentIndex() == 2:
            self.library_page.refresh()
        self._update_window_title()

    def _schedule_refresh(self) -> None:
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    # ------------------------------------------------------------------- events
    def _on_progress(self, event: ProgressEvent) -> None:
        self._schedule_refresh()
        if event.task_status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}:
            # Make the final state visible immediately.
            self._refresh_timer.stop()
            self._refresh_current()

    def _on_task_created(self, task_id: str) -> None:
        self.set_page(1)
        self.tasks_page.refresh()
        self.show_toast("任务已创建，正在后台处理")
        self.open_task(task_id)

    def _ack_compliance(self, acknowledged: bool) -> None:
        if not acknowledged:
            return
        self.settings.compliance_acknowledged = True
        try:
            self.context.settings_store.save(self.settings)
        except OSError:
            pass
        self.new_task_page.set_compliance_acknowledged(True)

    def _settings_saved(self) -> None:
        self.new_task_page.set_compliance_acknowledged(self.settings.compliance_acknowledged)
        self.new_task_page.refresh_model_summary()
        self.library_page.refresh()
        self._update_window_title()

    def _apply_theme(self, theme: str) -> None:
        self.theme_manager.apply(theme)

    def _theme_changed(self, tokens) -> None:
        icon = app_icon(tokens)
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setWindowIcon(icon)
        for index, button in enumerate(self.nav_buttons):
            button.setIcon(nav_icon(PAGES[index][0], tokens, active=button.isChecked()))

    def _run_retention_cleanup(self) -> None:
        try:
            removed = self.service.cleanup_expired()
        except Exception:
            return
        if removed:
            self.show_toast(f"已按保留策略清理 {removed} 个过期任务")

    def _update_window_title(self) -> None:
        active = 0
        try:
            tasks = self.service.list_tasks(TaskFilter(limit=100))
            active = sum(1 for task in tasks if task.is_active)
        except Exception:
            pass
        suffix = f" · {active} 个任务进行中" if active else ""
        self.setWindowTitle(f"{APP_DISPLAY_NAME}{suffix}")

    # ------------------------------------------------------------------ dialogs
    def open_task(self, task_id: str) -> None:
        existing = self._details.get(task_id)
        if existing is not None and existing.isVisible():
            existing.raise_()
            existing.activateWindow()
            existing.refresh()
            return
        dialog = TaskDetailDialog(self.service, task_id, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.task_changed.connect(self._schedule_refresh)
        dialog.result_requested.connect(self.open_result)
        dialog.toast.connect(self.show_toast)
        self._details[task_id] = dialog

        def cleanup(_result: int = 0, tid: str = task_id) -> None:
            self._details.pop(tid, None)

        dialog.finished.connect(cleanup)
        dialog.show()
        dialog.raise_()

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
        dialog.exec()
        self.library_page.refresh()

    def show_toast(self, message: str) -> None:
        self.toast.show_message(message)

    # ----------------------------------------------------------------- lifecycle
    def _restore_geometry(self) -> None:
        geometry = self._qt_settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        else:
            screen = QApplication.primaryScreen()
            if screen:
                available = screen.availableGeometry()
                self.resize(min(1400, available.width() - 80), min(880, available.height() - 80))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = self.width() < 1040
        self.sidebar.setVisible(not compact)
        self.mobile_bar.setVisible(compact)
        if hasattr(self, "toast"):
            self.toast.reposition()

    def closeEvent(self, event: QCloseEvent) -> None:
        try:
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
        self.settings_page.shutdown()
        self._bridge.close()
        for reader in list(self._readers):
            reader.close()
        for dialog in list(self._details.values()):
            dialog.close()
        self.service.shutdown(wait_seconds=3.0)
        event.accept()
