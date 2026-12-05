"""Settings page: models and API, transcription engine, quotas, storage, diagnostics."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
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
from video_text_app.config import (
    AppSettings,
    LlmProfile,
    SettingsStore,
    llm_key_store,
)
from video_text_app.infrastructure.llm.client import (
    PROVIDERS,
    ChatClient,
    LLMError,
    ProviderPreset,
    preset_for,
)
from video_text_app.paths import RuntimePaths
from video_text_app.security.secrets import SecretStoreError
from video_text_app.ui.widgets.common import Card, PageHeader, make_badge, make_label

_ENGINES = (
    ("本地规则引擎（离线、无需 Key）", "local"),
    ("云端大模型（OpenAI 兼容）", "llm"),
)


class _ConnectionWorker(QThread):
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(
        self, base_url: str, model: str, api_key: str, timeout: int, temperature: float
    ) -> None:
        super().__init__()
        self.base_url = base_url
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.temperature = temperature

    def run(self) -> None:
        client = ChatClient(
            base_url=self.base_url,
            model=self.model,
            api_key=self.api_key,
            timeout_seconds=float(self.timeout),
            temperature=self.temperature,
        )
        try:
            reply = client.ping()
        except LLMError as exc:
            self.failed.emit(exc.message)
        except Exception as exc:  # pragma: no cover - defensive
            self.failed.emit(f"{type(exc).__name__}: {exc}")
        else:
            self.succeeded.emit(reply or "OK")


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
        self._worker: _ConnectionWorker | None = None
        self._profiles: list[LlmProfile] = []
        self._profile_id = ""
        self._draft_keys: dict[str, str] = {}
        self._build_ui()
        self._load()

    # ------------------------------------------------------------------- build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 16)
        root.setSpacing(12)
        root.addWidget(
            PageHeader(
                "设置",
                "配置转写模型与内容分析模型、API Key、处理配额和本地数据策略。",
                eyebrow="偏好",
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 8)
        layout.setSpacing(12)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        layout.addWidget(self._build_model_card())
        layout.addWidget(self._build_transcription_card())
        layout.addWidget(self._build_appearance_card())
        layout.addWidget(self._build_processing_card())
        layout.addWidget(self._build_storage_card())
        layout.addWidget(self._build_runtime_card())
        layout.addStretch(1)

        footer = QFrame()
        footer.setObjectName("Panel")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(14, 10, 12, 10)
        self.save_status = make_label("", role="caption")
        footer_layout.addWidget(self.save_status, 1)
        save = QPushButton("保存设置")
        save.setProperty("role", "primary")
        save.clicked.connect(lambda _checked=False: self._save())
        footer_layout.addWidget(save)
        root.addWidget(footer)

    # ------------------------------------------------------------- model card
    def _build_model_card(self) -> Card:
        card = Card(padding=18, spacing=10)
        card.body().addWidget(make_label("模型与 API", role="h2"))
        card.body().addWidget(
            make_label(
                "转写和内容理解是两条独立链路：本地 faster-whisper 只负责把语音变成文字；"
                "摘要、问答、要点整理由下面的「分析模型」完成。选择云端模型后，"
                "发送给服务商的只有转写文本与附件片段，不会上传视频或音频。",
                role="muted",
                word_wrap=True,
            )
        )
        self.cloud_banner = make_label(
            "当前：本地规则引擎 · 完全离线，结论是从转写中抽取的原话，不会改写或归纳。",
            role="caption",
            object_name="ModelBanner",
            word_wrap=True,
        )
        self.cloud_banner.setProperty("tone", "local")
        card.body().addWidget(self.cloud_banner)

        form = _form()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        self.analysis_engine_combo = QComboBox()
        for label, value in _ENGINES:
            self.analysis_engine_combo.addItem(label, value)
        self.analysis_engine_combo.setMinimumWidth(280)
        self.analysis_engine_combo.currentIndexChanged.connect(self._engine_changed)
        form.addRow("分析引擎", self.analysis_engine_combo)

        profile_row = QHBoxLayout()
        profile_row.setSpacing(8)
        self.profiles_combo = QComboBox()
        self.profiles_combo.setMinimumWidth(240)
        self.profiles_combo.setAccessibleName("模型配置")
        self.profiles_combo.currentIndexChanged.connect(self._profile_selected)
        profile_row.addWidget(self.profiles_combo, 1)
        self.profile_state = make_badge("当前使用", "success")
        profile_row.addWidget(self.profile_state)
        self.new_profile_button = QPushButton("新建")
        self.new_profile_button.setToolTip("再保存一套供应商、模型和 Key，随时切换")
        self.new_profile_button.clicked.connect(self._new_profile)
        profile_row.addWidget(self.new_profile_button)
        self.delete_profile_button = QPushButton("删除")
        self.delete_profile_button.setProperty("role", "ghost")
        self.delete_profile_button.setToolTip("删除当前选中的配置，包括它的 API Key")
        self.delete_profile_button.clicked.connect(self._delete_profile)
        profile_row.addWidget(self.delete_profile_button)
        form.addRow("配置", profile_row)

        self.profile_name_edit = QLineEdit()
        self.profile_name_edit.setPlaceholderText("给这条配置起个名字，例如「DeepSeek 主力」")
        self.profile_name_edit.setMinimumWidth(300)
        form.addRow("名称", self.profile_name_edit)

        self.provider_combo = QComboBox()
        for preset in PROVIDERS:
            self.provider_combo.addItem(preset.label, preset.key)
        self.provider_combo.setMinimumWidth(280)
        self.provider_combo.currentIndexChanged.connect(self._provider_changed)
        form.addRow("供应商", self.provider_combo)

        self.base_url_edit = QLineEdit()
        self.base_url_edit.setPlaceholderText("https://api.deepseek.com/v1")
        self.base_url_edit.setMinimumWidth(380)
        self.base_url_edit.setAccessibleName("模型接口地址")
        form.addRow("接口地址", self.base_url_edit)

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(280)
        self.model_combo.setAccessibleName("模型名")
        form.addRow("模型", self.model_combo)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setMinimumWidth(300)
        self.key_edit.setAccessibleName("API Key")
        key_row.addWidget(self.key_edit, 1)
        self.key_badge = make_badge("未保存", "neutral")
        key_row.addWidget(self.key_badge)
        form.addRow("API Key", key_row)
        card.body().addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.test_button = QPushButton("保存并测试连接")
        self.test_button.clicked.connect(self._save_and_test)
        actions.addWidget(self.test_button)
        clear_key = QPushButton("清除已保存的 Key")
        clear_key.setProperty("role", "ghost")
        clear_key.clicked.connect(self._clear_key)
        actions.addWidget(clear_key)
        actions.addStretch(1)
        open_config = QPushButton("打开配置目录")
        open_config.setProperty("role", "ghost")
        open_config.clicked.connect(lambda: self._open_folder(self.paths.config_dir))
        actions.addWidget(open_config)
        card.body().addLayout(actions)

        self.connection_status = make_label("", role="caption", word_wrap=True)
        card.body().addWidget(self.connection_status)

        advanced = QHBoxLayout()
        advanced.setSpacing(10)
        self.timeout_spin = _spin(10, 600, suffix=" 秒")
        self.timeout_spin.setMinimumWidth(120)
        self.timeout_spin.setMaximumWidth(130)
        advanced.addWidget(make_label("超时", role="caption"))
        advanced.addWidget(self.timeout_spin)
        self.context_spin = _spin(2000, 200_000, suffix=" 字符")
        self.context_spin.setSingleStep(1000)
        self.context_spin.setMinimumWidth(150)
        self.context_spin.setMaximumWidth(170)
        advanced.addWidget(make_label("上下文预算", role="caption"))
        advanced.addWidget(self.context_spin)
        self.temperature_spin = QDoubleSpinBox()
        self.temperature_spin.setRange(0.0, 1.5)
        self.temperature_spin.setSingleStep(0.1)
        self.temperature_spin.setDecimals(1)
        self.temperature_spin.setMinimumWidth(100)
        self.temperature_spin.setMaximumWidth(110)
        advanced.addWidget(make_label("温度", role="caption"))
        advanced.addWidget(self.temperature_spin)
        advanced.addStretch(1)
        card.body().addLayout(advanced)

        card.body().addWidget(
            make_label(
                "可以保存多条配置（不同供应商、模型或 Key），但同一时刻只有一条「当前使用」；"
                "切换后点「保存设置」生效。API Key 使用 Windows DPAPI 按当前用户加密后保存在"
                "配置目录，不会写入 config.json、数据库、导出文件或日志；也可以改用环境变量 "
                "VIDEO_TEXT_LLM_API_KEY。",
                role="caption",
                word_wrap=True,
            )
        )
        return card

    def _build_transcription_card(self) -> Card:
        card = Card(padding=18, spacing=10)
        card.body().addWidget(make_label("转写模型（本地语音识别）", role="h2"))
        card.body().addWidget(
            make_label(
                "faster-whisper 在本机独立进程中运行，模型越大越准确、也越慢。"
                "首次使用某个模型需要联网下载，之后可离线转写。",
                role="muted",
                word_wrap=True,
            )
        )
        form = _form()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        form.addRow("引擎", make_label("faster-whisper（本地进程）", role="h3"))
        self.model_combo_whisper = QComboBox()
        self.model_combo_whisper.setEditable(True)
        self.model_combo_whisper.setMinimumWidth(180)
        self.model_combo_whisper.setMaximumWidth(280)
        for model in ("tiny", "base", "small", "medium", "large-v3"):
            self.model_combo_whisper.addItem(model)
        form.addRow("模型", self.model_combo_whisper)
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
        card.body().addLayout(form)
        card.body().addWidget(
            make_label(
                "建议中文内容先用 small 或 medium 试跑；模型与本机内存不匹配时，"
                "任务会给出明确错误而不是静默降级。",
                role="caption",
                word_wrap=True,
            )
        )
        return card

    def _build_appearance_card(self) -> Card:
        card = Card(padding=18, spacing=10)
        card.body().addWidget(make_label("外观", role="h2"))
        form = _form()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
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
        card.body().addLayout(form)
        card.body().addWidget(
            make_label(
                "界面支持键盘导航；主要文本对比度不低于 4.5:1。",
                role="caption",
                word_wrap=True,
            )
        )
        return card

    def _build_processing_card(self) -> Card:
        card = Card(padding=18, spacing=10)
        card.body().addWidget(make_label("处理与配额", role="h2"))
        form = _form()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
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
        card.body().addLayout(form)
        return card

    def _build_storage_card(self) -> Card:
        card = Card(padding=18, spacing=10)
        card.body().addWidget(make_label("存储与隐私", role="h2"))
        card.body().addWidget(
            make_label(
                "原视频、音频和转写默认保留 7 天；到期后由启动清理任务删除。"
                "本地视频原文件不会被复制、修改或删除。",
                role="muted",
                word_wrap=True,
            )
        )
        form = _form()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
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
        form.addRow("数据目录", data_row)
        export_row = QHBoxLayout()
        export_value = QLineEdit(str(self.paths.exports))
        export_value.setReadOnly(True)
        export_row.addWidget(export_value, 1)
        open_export = QPushButton("打开")
        open_export.clicked.connect(lambda: self._open_folder(self.paths.exports))
        export_row.addWidget(open_export)
        form.addRow("导出目录", export_row)
        self.retention_spin = _spin(1, 365, suffix=" 天")
        form.addRow("数据保留", self.retention_spin)
        card.body().addLayout(form)
        storage_actions = QHBoxLayout()
        cleanup = QPushButton("立即清理过期数据")
        cleanup.clicked.connect(self._cleanup)
        reset_compliance = QPushButton("重新显示合规提示")
        reset_compliance.clicked.connect(self._reset_compliance)
        storage_actions.addWidget(cleanup)
        storage_actions.addWidget(reset_compliance)
        storage_actions.addStretch(1)
        card.body().addLayout(storage_actions)
        card.body().addWidget(
            make_label(
                "更改数据目录后需要重启应用；已有数据不会自动迁移，请先手动移动。"
                "环境变量 VIDEO_TEXT_DATA_DIR 的优先级高于此设置。",
                role="caption",
                word_wrap=True,
            )
        )
        return card

    def _build_runtime_card(self) -> Card:
        card = Card(padding=18, spacing=10)
        card.body().addWidget(make_label("运行环境与诊断", role="h2"))
        form = _form()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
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
        form.addRow("开发者接口", make_label("CLI · Python API · AI Skill 适配器", role="caption"))
        card.body().addLayout(form)
        return card

    # -------------------------------------------------------------------- load
    def _load(self) -> None:
        self.analysis_engine_combo.setCurrentIndex(
            max(0, self.analysis_engine_combo.findData(self.settings.analysis_engine))
        )
        self.context_spin.setValue(self.settings.llm_max_input_chars)
        self._load_profiles()

        self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(self.settings.theme)))
        if self.model_combo_whisper.findText(self.settings.whisper_model) < 0:
            self.model_combo_whisper.addItem(self.settings.whisper_model)
        self.model_combo_whisper.setCurrentText(self.settings.whisper_model)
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
        self._engine_changed()

    # ---------------------------------------------------------------- profiles
    def _load_profiles(self) -> None:
        self._profiles = [profile.model_copy(deep=True) for profile in self.settings.llm_profiles]
        active = self.settings.llm_active_profile
        if not self._profiles:
            preset = preset_for(self.settings.llm_provider)
            profile = LlmProfile(
                profile_id=uuid.uuid4().hex[:12],
                label=preset.label.split("（")[0] if preset else "默认配置",
                provider=self.settings.llm_provider,
                base_url=self.settings.llm_base_url,
                model=self.settings.llm_model,
                timeout_seconds=self.settings.llm_timeout_seconds,
                temperature=self.settings.llm_temperature,
            )
            self._profiles = [profile]
            active = profile.profile_id
        if not any(profile.profile_id == active for profile in self._profiles):
            active = self._profiles[0].profile_id
        self._profile_id = active
        self.settings.llm_active_profile = active
        self._refresh_profiles_combo(active)
        self._load_profile(active)

    def _refresh_profiles_combo(self, select_id: str) -> None:
        self.profiles_combo.blockSignals(True)
        self.profiles_combo.clear()
        for profile in self._profiles:
            label = profile.label.strip() or "未命名配置"
            if profile.model.strip():
                label = f"{label} · {profile.model}"
            self.profiles_combo.addItem(label, profile.profile_id)
        index = self.profiles_combo.findData(select_id)
        self.profiles_combo.setCurrentIndex(max(0, index))
        self.profiles_combo.blockSignals(False)
        self.delete_profile_button.setEnabled(len(self._profiles) > 1)

    def _current_profile(self) -> LlmProfile:
        for profile in self._profiles:
            if profile.profile_id == self._profile_id:
                return profile
        return self._profiles[0]

    def _profile_selected(self, index: int) -> None:
        profile_id = self.profiles_combo.itemData(index)
        if not profile_id or profile_id == self._profile_id:
            return
        self._capture_key_draft()
        self._flush_profile()
        self._profile_id = str(profile_id)
        self._load_profile(self._profile_id)

    def _capture_key_draft(self) -> None:
        if not self._profile_id:
            return
        key = self.key_edit.text().strip()
        if key:
            self._draft_keys[self._profile_id] = key
        else:
            self._draft_keys.pop(self._profile_id, None)

    def _load_profile(self, profile_id: str) -> None:
        profile = next(
            (item for item in self._profiles if item.profile_id == profile_id),
            self._profiles[0],
        )
        self._profile_id = profile.profile_id
        self.profiles_combo.blockSignals(True)
        self.profiles_combo.setCurrentIndex(
            max(0, self.profiles_combo.findData(profile.profile_id))
        )
        self.profiles_combo.blockSignals(False)
        self.profile_name_edit.setText(profile.label)
        self.provider_combo.blockSignals(True)
        self.provider_combo.setCurrentIndex(max(0, self.provider_combo.findData(profile.provider)))
        self.provider_combo.blockSignals(False)
        self._populate_models(preset_for(profile.provider), keep_current=False)
        self.base_url_edit.setText(profile.base_url)
        self.model_combo.setCurrentText(profile.model)
        self.timeout_spin.setValue(profile.timeout_seconds)
        self.temperature_spin.setValue(profile.temperature)
        self.key_edit.setText(self._draft_keys.get(profile.profile_id, ""))
        self._refresh_key_badge()
        self._update_profile_state()

    def _flush_profile(self) -> None:
        if not self._profiles:
            return
        profile = self._current_profile()
        profile.label = self.profile_name_edit.text().strip()
        profile.provider = self.provider_combo.currentData() or profile.provider
        profile.base_url = self.base_url_edit.text().strip()
        profile.model = self.model_combo.currentText().strip()
        profile.timeout_seconds = self.timeout_spin.value()
        profile.temperature = round(self.temperature_spin.value(), 2)

    def _new_profile(self) -> None:
        self._capture_key_draft()
        self._flush_profile()
        preset = preset_for("deepseek")
        profile = LlmProfile(
            profile_id=uuid.uuid4().hex[:12],
            label=f"配置 {len(self._profiles) + 1}",
            provider=preset.key if preset else "deepseek",
            base_url=preset.base_url if preset else "",
            model=preset.default_model if preset else "",
            timeout_seconds=90,
            temperature=0.2,
        )
        self._profiles.append(profile)
        self._profile_id = profile.profile_id
        self._refresh_profiles_combo(profile.profile_id)
        self._load_profile(profile.profile_id)
        self.toast.emit("已新建配置，填写后请保存设置")

    def _delete_profile(self) -> None:
        if len(self._profiles) <= 1:
            return
        profile = self._current_profile()
        answer = QMessageBox.question(
            self,
            "删除配置",
            f"删除「{profile.label or profile.model}」及其 API Key？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            llm_key_store(self.paths.config_dir).clear(profile.profile_id)
        except SecretStoreError as exc:
            QMessageBox.warning(self, "删除 Key 失败", str(exc))
            return
        index = self._profiles.index(profile)
        self._profiles.remove(profile)
        self._draft_keys.pop(profile.profile_id, None)
        next_profile = self._profiles[min(index, len(self._profiles) - 1)]
        self._refresh_profiles_combo(next_profile.profile_id)
        self._load_profile(next_profile.profile_id)
        self.toast.emit("已删除配置，保存设置后生效")

    def _update_profile_state(self) -> None:
        if not self._profiles:
            return
        profile = self._current_profile()
        is_active = profile.profile_id == self.settings.llm_active_profile
        self.profile_state.setText("当前使用" if is_active else "保存后切换")
        self.profile_state.setProperty("badge", "success" if is_active else "neutral")
        from video_text_app.ui.widgets.common import repolish

        repolish(self.profile_state)

    # ---------------------------------------------------------------- actions
    def _engine_changed(self) -> None:
        enabled = self.analysis_engine_combo.currentData() == "llm"
        has_key = self._has_usable_key() if self._profiles else False
        name = ""
        if self._profiles:
            profile = self._current_profile()
            name = profile.label or profile.model
        if enabled:
            prefix = f"当前：云端模型（{name}）" if name else "当前：云端模型"
            self.cloud_banner.setText(
                f"{prefix} · 转写在本机完成，只有文本会发送给所选服务商；"
                + ("已检测到 API Key。" if has_key else "尚未配置 API Key，请先保存并测试连接。")
            )
            self.cloud_banner.setProperty("tone", "ok" if has_key else "warn")
        else:
            self.cloud_banner.setText(
                "当前：本地规则引擎 · 完全离线，结论是从转写中抽取的原话，不会改写或归纳。"
                "需要真正的摘要与问答，请切换到云端大模型。"
            )
            self.cloud_banner.setProperty("tone", "local")
        from video_text_app.ui.widgets.common import repolish

        repolish(self.cloud_banner)

    def _provider_changed(self) -> None:
        preset = preset_for(self.provider_combo.currentData())
        if preset is None:
            return
        if preset.base_url:
            self.base_url_edit.setText(preset.base_url)
        self._populate_models(preset)
        if preset.default_model:
            self.model_combo.setCurrentText(preset.default_model)
        self.connection_status.setText(preset.hint)

    def _populate_models(self, preset: ProviderPreset | None, *, keep_current: bool = True) -> None:
        current = self.model_combo.currentText().strip() if keep_current else ""
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if preset is not None:
            for model in preset.models:
                self.model_combo.addItem(model)
        if current and self.model_combo.findText(current) < 0:
            self.model_combo.addItem(current)
        self.model_combo.blockSignals(False)

    def _has_usable_key(self) -> bool:
        return bool(self.key_edit.text().strip() or self._stored_key())

    def _stored_key(self) -> str:
        try:
            keys = llm_key_store(self.paths.config_dir).load_all()
        except SecretStoreError:
            return ""
        if self._profile_id and keys.get(self._profile_id):
            return keys[self._profile_id]
        return keys.get("") or ""

    def _refresh_key_badge(self) -> None:
        store = llm_key_store(self.paths.config_dir)
        encrypted = store.encryption
        draft = self._draft_keys.get(self._profile_id, "")
        if draft:
            self.key_badge.setText("待保存")
            self.key_badge.setProperty("badge", "warning")
        elif self._stored_key():
            label = "已保存 · DPAPI 加密" if encrypted == "dpapi" else "已保存（文件权限保护）"
            self.key_badge.setText(label)
            self.key_badge.setProperty("badge", "success")
        else:
            self.key_badge.setText("未保存")
            self.key_badge.setProperty("badge", "neutral")
        from video_text_app.ui.widgets.common import repolish

        repolish(self.key_badge)
        if draft:
            placeholder = "已填写，保存后加密写入本机"
        elif self._stored_key():
            placeholder = "该配置已保存 Key，留空保持不变"
        else:
            placeholder = "粘贴 API Key（sk-…）"
        self.key_edit.setPlaceholderText(placeholder)

    def _clear_key(self) -> None:
        profile = self._current_profile()
        answer = QMessageBox.question(
            self,
            "清除 API Key",
            f"将删除「{profile.label or profile.model}」在本机保存的 API Key。确定继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            store = llm_key_store(self.paths.config_dir)
            store.clear(self._profile_id)
            if store.get(""):
                store.clear("")
        except SecretStoreError as exc:
            QMessageBox.warning(self, "清除失败", str(exc))
            return
        self.key_edit.clear()
        self._draft_keys.pop(self._profile_id, None)
        self._refresh_key_badge()
        self._engine_changed()
        self.toast.emit("已清除该配置的 API Key")

    def _save_and_test(self) -> None:
        if not self._save(silent=True):
            return
        self._test_connection()

    def _test_connection(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        base_url = self.base_url_edit.text().strip()
        model = self.model_combo.currentText().strip()
        if not base_url or not model:
            self.connection_status.setText("请先填写接口地址与模型名。")
            return
        api_key = self.key_edit.text().strip() or self._stored_key()
        self.test_button.setEnabled(False)
        self.connection_status.setText(f"正在连接 {model} …")
        worker = _ConnectionWorker(
            base_url,
            model,
            api_key,
            self.timeout_spin.value(),
            self.temperature_spin.value(),
        )
        worker.succeeded.connect(self._test_succeeded)
        worker.failed.connect(self._test_failed)
        worker.finished.connect(self._test_finished)
        self._worker = worker
        worker.start()

    def _test_succeeded(self, reply: str) -> None:
        self.connection_status.setText(f"连接成功，模型回复：{reply}")
        self.key_badge.setProperty("badge", "success")
        from video_text_app.ui.widgets.common import repolish

        repolish(self.key_badge)
        self.toast.emit("模型连接成功")

    def _test_failed(self, message: str) -> None:
        self.connection_status.setText(f"连接失败：{message}")
        self.toast.emit("模型连接失败，请检查地址、模型名与 Key")

    def _test_finished(self) -> None:
        self.test_button.setEnabled(True)
        self._worker = None

    def _save(self, *, silent: bool = False) -> bool:
        old_root = self.paths.root.resolve()
        ffmpeg_path = self.ffmpeg_edit.text().strip() or None
        ffprobe_path = self.ffprobe_edit.text().strip() or None
        for label, value in (("FFmpeg", ffmpeg_path), ("ffprobe", ffprobe_path)):
            if value and not (Path(value).is_file() or shutil.which(value)):
                QMessageBox.warning(self, "路径无效", f"找不到 {label} 可执行文件：{value}")
                return False
        data_root_text = self.data_root_edit.text().strip()
        if not data_root_text:
            QMessageBox.warning(self, "数据目录无效", "数据目录不能为空。")
            return False
        data_root = Path(data_root_text).expanduser()
        if data_root.exists() and not data_root.is_dir():
            QMessageBox.warning(self, "数据目录无效", "数据目录必须是一个文件夹。")
            return False
        try:
            data_root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "数据目录不可用", str(exc))
            return False

        self._flush_profile()
        engine = self.analysis_engine_combo.currentData()
        profile = self._current_profile()
        base_url = profile.base_url
        model = profile.model
        if engine == "llm":
            if not base_url.startswith(("http://", "https://")):
                QMessageBox.warning(
                    self, "接口地址无效", "接口地址必须以 http:// 或 https:// 开头。"
                )
                return False
            if not model:
                QMessageBox.warning(self, "缺少模型名", "请填写或选择模型名。")
                return False
        self._capture_key_draft()
        if self._draft_keys:
            try:
                store = llm_key_store(self.paths.config_dir)
                known = {item.profile_id for item in self._profiles}
                for profile_id, key in self._draft_keys.items():
                    if profile_id in known:
                        store.save(key, profile_id)
            except SecretStoreError as exc:
                QMessageBox.warning(self, "保存 Key 失败", str(exc))
                return False
            self._draft_keys.clear()
            self.key_edit.clear()

        self.settings.data_root = str(data_root.resolve())
        self.settings.theme = self.theme_combo.currentData()
        self.settings.analysis_engine = engine
        self.settings.llm_profiles = [item.model_copy(deep=True) for item in self._profiles]
        self.settings.llm_active_profile = profile.profile_id
        self.settings.llm_provider = profile.provider
        self.settings.llm_base_url = profile.base_url
        self.settings.llm_model = profile.model
        self.settings.llm_timeout_seconds = profile.timeout_seconds
        self.settings.llm_max_input_chars = self.context_spin.value()
        self.settings.llm_temperature = profile.temperature
        self.settings.whisper_model = self.model_combo_whisper.currentText().strip() or "small"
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
            return False
        self.save_status.setText(
            "设置已保存；数据目录将在重启后生效"
            if Path(self.settings.data_root or "").resolve() != old_root
            else "设置已保存"
        )
        self._refresh_ffmpeg_badge()
        self._refresh_profiles_combo(profile.profile_id)
        self._update_profile_state()
        self._refresh_key_badge()
        self._engine_changed()
        self.theme_changed.emit(self.settings.theme)
        self.settings_saved.emit()
        if not silent:
            self.toast.emit("设置已保存，部分选项将在下一任务生效")
        return True

    # ---------------------------------------------------------------- helpers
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
        self.analysis_engine_combo.setFocus()

    def shutdown(self) -> None:
        """Give a running connection probe a moment to finish before exit."""

        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.wait(2000)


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
