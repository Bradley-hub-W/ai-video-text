"""Settings page for engine, quotas, storage, privacy and diagnostics."""

from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings, SettingsStore
from video_text_app.paths import RuntimePaths
from video_text_app.ui.widgets.common import Card, PageHeader, make_badge, make_label


class SettingsPage(QWidget):
    theme_changed = Signal(str)
    settings_saved = Signal()
    toast = Signal(str)

    def __init__(
        self,
        service: TaskService,
        settings: AppSettings,
        store: SettingsStore,
        paths: RuntimePaths,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.settings = settings
        self.store = store
        self.paths = paths
        self._build_ui()
        self._load()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 18)
        root.setSpacing(14)
        root.addWidget(
            PageHeader(
                "设置",
                "转写引擎、处理配额、存储位置和隐私保留策略。敏感凭据只从环境变量读取。",
                eyebrow="偏好",
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(14)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        # Appearance
        appearance = Card()
        appearance.body().addWidget(make_label("外观", role="h2"))
        form = _form()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        self.theme_combo = QComboBox()
        self.theme_combo.setMinimumWidth(160)
        self.theme_combo.setMaximumWidth(240)
        self.theme_combo.addItem("跟随系统", "system")
        self.theme_combo.addItem("亮色", "light")
        self.theme_combo.addItem("暗色", "dark")
        self.theme_combo.currentIndexChanged.connect(
            lambda _index: self.theme_changed.emit(self.theme_combo.currentData())
        )
        form.addRow("主题", self.theme_combo)
        appearance.body().addLayout(form)
        appearance.body().addWidget(
            make_label(
                "界面支持键盘导航；主要文本对比度不低于 4.5:1。", role="caption", word_wrap=True
            )
        )
        layout.addWidget(appearance)

        # Engine
        engine = Card()
        engine.body().addWidget(make_label("转写引擎", role="h2"))
        engine.body().addWidget(
            make_label(
                "默认使用本地 faster-whisper，在独立进程中运行，模型不会阻塞界面。"
                "首次使用某个模型时需要联网下载；之后可离线转写。",
                role="muted",
                word_wrap=True,
            )
        )
        form = _form()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        self.engine_label = make_label("faster-whisper（本地进程）", role="h3")
        form.addRow("引擎", self.engine_label)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(180)
        self.model_combo.setMaximumWidth(280)
        for model in ("tiny", "base", "small", "medium", "large-v3"):
            self.model_combo.addItem(model)
        form.addRow("模型", self.model_combo)
        self.device_combo = QComboBox()
        self.device_combo.setMinimumWidth(160)
        self.device_combo.setMaximumWidth(220)
        for label, value in (("自动", "auto"), ("CPU", "cpu"), ("CUDA（如可用）", "cuda")):
            self.device_combo.addItem(label, value)
        form.addRow("运行设备", self.device_combo)
        self.compute_combo = QComboBox()
        self.compute_combo.setMinimumWidth(140)
        self.compute_combo.setMaximumWidth(180)
        for value in ("int8", "int8_float16", "float16", "float32"):
            self.compute_combo.addItem(value)
        form.addRow("计算精度", self.compute_combo)
        engine.body().addLayout(form)
        engine.body().addWidget(
            make_label(
                "模型越大通常越准确，但需要更多内存和处理时间。建议中文内容先使用 small 或 medium 测试。",
                role="caption",
                word_wrap=True,
            )
        )
        layout.addWidget(engine)

        # Processing
        processing = Card()
        processing.body().addWidget(make_label("处理与配额", role="h2"))
        form = _form()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        self.concurrent_spin = _spin(1, 4)
        self.max_videos_spin = _spin(1, 50)
        self.max_duration_spin = _spin(1, 24 * 60, suffix=" 分钟")
        self.max_video_mb_spin = _spin(64, 102400, suffix=" MB")
        self.max_attachment_mb_spin = _spin(1, 2048, suffix=" MB")
        self.audio_chunk_spin = _spin(1, 120, suffix=" 分钟")
        self.findings_spin = _spin(1, 50)
        form.addRow("并发任务数（重启生效）", self.concurrent_spin)
        form.addRow("单任务最多视频数", self.max_videos_spin)
        form.addRow("单视频时长上限", self.max_duration_spin)
        form.addRow("单视频文件上限", self.max_video_mb_spin)
        form.addRow("单个附件大小上限", self.max_attachment_mb_spin)
        form.addRow("长音频分片长度", self.audio_chunk_spin)
        form.addRow("最多关联结论数", self.findings_spin)
        processing.body().addLayout(form)
        layout.addWidget(processing)

        # Storage & privacy
        storage = Card()
        storage.body().addWidget(make_label("存储与隐私", role="h2"))
        storage.body().addWidget(
            make_label(
                "原视频、音频和转写默认保留 7 天；到期后由启动清理任务删除。"
                "本地视频原文件不会被复制、修改或删除。",
                role="muted",
                word_wrap=True,
            )
        )
        path_form = _form()
        path_form.setHorizontalSpacing(18)
        path_form.setVerticalSpacing(10)
        data_row = QHBoxLayout()
        self.data_root_edit = QLineEdit(str(self.paths.root))
        self.data_root_edit.setAccessibleName("数据目录")
        data_row.addWidget(self.data_root_edit, 1)
        browse_data = QPushButton("更改…")
        browse_data.clicked.connect(self._browse_data_root)
        data_row.addWidget(browse_data)
        open_data = QPushButton("打开")
        open_data.clicked.connect(lambda: self._open_folder(self.paths.root))
        data_row.addWidget(open_data)
        path_form.addRow("数据目录", data_row)
        export_row = QHBoxLayout()
        export_value = QLineEdit(str(self.paths.exports))
        export_value.setReadOnly(True)
        export_row.addWidget(export_value, 1)
        open_export = QPushButton("打开")
        open_export.clicked.connect(lambda: self._open_folder(self.paths.exports))
        export_row.addWidget(open_export)
        path_form.addRow("导出目录", export_row)
        self.retention_spin = _spin(1, 365, suffix=" 天")
        path_form.addRow("数据保留", self.retention_spin)
        storage.body().addLayout(path_form)
        storage_actions = QHBoxLayout()
        cleanup = QPushButton("立即清理过期数据")
        cleanup.clicked.connect(self._cleanup)
        reset_compliance = QPushButton("重新显示合规提示")
        reset_compliance.clicked.connect(self._reset_compliance)
        storage_actions.addWidget(cleanup)
        storage_actions.addWidget(reset_compliance)
        storage_actions.addStretch(1)
        storage.body().addLayout(storage_actions)
        storage.body().addWidget(
            make_label(
                "更改数据目录后需要重启应用；已有数据不会自动迁移，请先手动移动。"
                "环境变量 VIDEO_TEXT_DATA_DIR 的优先级高于此设置。",
                role="caption",
                word_wrap=True,
            )
        )
        layout.addWidget(storage)

        # Runtime
        runtime = Card()
        runtime.body().addWidget(make_label("运行环境与诊断", role="h2"))
        form = _form()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(10)
        ffmpeg_row = QHBoxLayout()
        self.ffmpeg_edit = QLineEdit()
        self.ffmpeg_edit.setPlaceholderText("留空自动从 PATH 查找 ffmpeg")
        ffmpeg_row.addWidget(self.ffmpeg_edit, 1)
        browse_ffmpeg = QPushButton("浏览")
        browse_ffmpeg.clicked.connect(self._browse_ffmpeg)
        ffmpeg_row.addWidget(browse_ffmpeg)
        self.ffmpeg_badge = make_badge("检测中", "neutral")
        ffmpeg_row.addWidget(self.ffmpeg_badge)
        form.addRow("FFmpeg 路径", ffmpeg_row)
        ffprobe_row = QHBoxLayout()
        self.ffprobe_edit = QLineEdit()
        self.ffprobe_edit.setPlaceholderText("留空自动从 PATH 查找 ffprobe")
        ffprobe_row.addWidget(self.ffprobe_edit, 1)
        browse_ffprobe = QPushButton("浏览")
        browse_ffprobe.clicked.connect(self._browse_ffprobe)
        ffprobe_row.addWidget(browse_ffprobe)
        form.addRow("ffprobe 路径", ffprobe_row)
        log_row = QHBoxLayout()
        log_value = QLineEdit(str(self.paths.logs))
        log_value.setReadOnly(True)
        log_row.addWidget(log_value, 1)
        open_logs = QPushButton("打开日志")
        open_logs.clicked.connect(lambda: self._open_folder(self.paths.logs))
        log_row.addWidget(open_logs)
        form.addRow("诊断日志", log_row)
        env_status = self.settings.redacted_environment_status()
        key_label = (
            "已配置（仅环境变量）" if env_status["openai_api_key"] else "未配置（不影响本地模式）"
        )
        form.addRow("云端密钥", make_label(key_label, role="caption"))
        form.addRow("开发者接口", make_label("CLI · Python API · AI Skill 适配器", role="caption"))
        runtime.body().addLayout(form)
        layout.addWidget(runtime)
        layout.addStretch(1)

        footer = QFrame()
        footer.setObjectName("Panel")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 10, 12, 10)
        self.save_status = make_label("", role="caption")
        footer_layout.addWidget(self.save_status, 1)
        save = QPushButton("保存设置")
        save.setProperty("role", "primary")
        save.clicked.connect(self._save)
        footer_layout.addWidget(save)
        root.addWidget(footer)

    def _load(self) -> None:
        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.settings.theme)))
        if self.model_combo.findText(self.settings.whisper_model) < 0:
            self.model_combo.addItem(self.settings.whisper_model)
        self.model_combo.setCurrentText(self.settings.whisper_model)
        self.device_combo.setCurrentIndex(
            max(0, self.device_combo.findData(self.settings.whisper_device))
        )
        self.compute_combo.setCurrentText(self.settings.whisper_compute_type)
        self.concurrent_spin.setValue(self.settings.max_concurrent_tasks)
        self.max_videos_spin.setValue(self.settings.max_videos_per_task)
        self.max_duration_spin.setValue(self.settings.max_video_duration_seconds // 60)
        self.max_video_mb_spin.setValue(self.settings.max_video_bytes // (1024**2))
        self.max_attachment_mb_spin.setValue(self.settings.max_attachment_bytes // (1024**2))
        self.audio_chunk_spin.setValue(self.settings.audio_chunk_seconds // 60)
        self.findings_spin.setValue(self.settings.analysis_max_findings)
        self.retention_spin.setValue(self.settings.retention_days)
        self.ffmpeg_edit.setText(self.settings.ffmpeg_path or "")
        self.ffprobe_edit.setText(self.settings.ffprobe_path or "")
        self._refresh_ffmpeg_badge()

    def _save(self) -> None:
        old_root = self.paths.root.resolve()
        ffmpeg_path = self.ffmpeg_edit.text().strip() or None
        ffprobe_path = self.ffprobe_edit.text().strip() or None
        for label, value in (("FFmpeg", ffmpeg_path), ("ffprobe", ffprobe_path)):
            if value and not (Path(value).is_file() or shutil.which(value)):
                QMessageBox.warning(self, "路径无效", f"找不到 {label} 可执行文件：{value}")
                return
        data_root_text = self.data_root_edit.text().strip()
        if not data_root_text:
            QMessageBox.warning(self, "数据目录无效", "数据目录不能为空。")
            return
        data_root = Path(data_root_text).expanduser()
        if data_root.exists() and not data_root.is_dir():
            QMessageBox.warning(self, "数据目录无效", "数据目录必须是一个文件夹。")
            return
        try:
            data_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "数据目录不可用", str(exc))
            return
        self.settings.data_root = str(data_root.resolve())
        self.settings.theme = self.theme_combo.currentData()
        self.settings.whisper_model = self.model_combo.currentText().strip() or "small"
        self.settings.whisper_device = self.device_combo.currentData()
        self.settings.whisper_compute_type = self.compute_combo.currentText()
        self.settings.max_concurrent_tasks = self.concurrent_spin.value()
        self.settings.max_videos_per_task = self.max_videos_spin.value()
        self.settings.max_video_duration_seconds = self.max_duration_spin.value() * 60
        self.settings.max_video_bytes = self.max_video_mb_spin.value() * 1024**2
        self.settings.max_attachment_bytes = self.max_attachment_mb_spin.value() * 1024**2
        self.settings.audio_chunk_seconds = max(60, self.audio_chunk_spin.value() * 60)
        self.settings.analysis_max_findings = self.findings_spin.value()
        self.settings.retention_days = self.retention_spin.value()
        self.settings.ffmpeg_path = ffmpeg_path
        self.settings.ffprobe_path = ffprobe_path
        try:
            self.store.save(self.settings)
        except OSError as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.save_status.setText(
            "设置已保存；数据目录将在重启后生效"
            if Path(self.settings.data_root or "").resolve() != old_root
            else "设置已保存"
        )
        self._refresh_ffmpeg_badge()
        self.theme_changed.emit(self.settings.theme)
        self.settings_saved.emit()
        self.toast.emit("设置已保存，部分选项将在下一任务生效")

    def _browse_data_root(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "选择数据目录", self.data_root_edit.text() or str(Path.home())
        )
        if directory:
            self.data_root_edit.setText(directory)

    def _browse_ffmpeg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 ffmpeg", "", "可执行文件 (*.exe);;所有文件 (*)"
        )
        if path:
            self.ffmpeg_edit.setText(path)
            self._refresh_ffmpeg_badge()

    def _browse_ffprobe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 ffprobe", "", "可执行文件 (*.exe);;所有文件 (*)"
        )
        if path:
            self.ffprobe_edit.setText(path)

    def _refresh_ffmpeg_badge(self) -> None:
        candidate = self.ffmpeg_edit.text().strip() or shutil.which("ffmpeg") or ""
        available = bool(candidate) and (Path(candidate).is_file() or bool(shutil.which(candidate)))
        self.ffmpeg_badge.setText("可用" if available else "未找到")
        self.ffmpeg_badge.setProperty("badge", "success" if available else "danger")
        from video_text_app.ui.widgets.common import repolish

        repolish(self.ffmpeg_badge)
        self.ffmpeg_badge.setToolTip(candidate or "请安装 FFmpeg 或指定路径")

    def _cleanup(self) -> None:
        try:
            removed = self.service.cleanup_expired()
        except Exception as exc:
            QMessageBox.warning(self, "清理失败", str(exc))
            return
        self.toast.emit(f"已清理 {removed} 个过期任务")

    def _reset_compliance(self) -> None:
        self.settings.compliance_acknowledged = False
        try:
            self.store.save(self.settings)
        except OSError:
            pass
        self.settings_saved.emit()
        self.toast.emit("合规提示将在新建任务页重新显示")

    def _open_folder(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def focus_first(self) -> None:
        self.theme_combo.setFocus()


def _spin(minimum: int, maximum: int, suffix: str = "") -> QSpinBox:
    spin = QSpinBox()
    spin.setRange(minimum, maximum)
    if suffix:
        spin.setSuffix(suffix)
    spin.setMinimumWidth(150)
    spin.setMaximumWidth(190)
    return spin


def _form() -> QFormLayout:
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    form.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    return form
