"""Simplified task input widget: compact form for video extraction."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings, SettingsStore, llm_runtime, resolve_llm_api_key
from video_text_app.domain.constants import MODE_LABELS, VIDEO_EXTENSIONS
from video_text_app.domain.errors import AppError
from video_text_app.domain.states import OutputFormat
from video_text_app.domain.validators import detect_platform, validate_http_url
from video_text_app.infrastructure.llm.client import preset_for
from video_text_app.ui.widgets.common import Card, make_badge, make_label, repolish
from video_text_app.ui.widgets.flow_layout import FlowLayout

MODE_ITEMS = [
    ("自动判断（按说明）", None),
    (MODE_LABELS["summary"], "summary"),
    (MODE_LABELS["keyword_extract"], "keyword_extract"),
    (MODE_LABELS["qa"], "qa"),
    (MODE_LABELS["custom"], "custom"),
]

LANGUAGE_ITEMS = [
    ("自动检测", "auto"),
    ("中文", "zh"),
    ("English", "en"),
    ("日本語", "ja"),
]


class SimpleTaskInputWidget(QWidget):
    task_created = Signal(str)
    settings_requested = Signal()

    def __init__(
        self,
        service: TaskService,
        settings: AppSettings,
        settings_store: SettingsStore,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.settings = settings
        self.store = settings_store
        self._url_debounce = QTimer(self)
        self._url_debounce.setSingleShot(True)
        self._url_debounce.setInterval(220)
        self._url_debounce.timeout.connect(self._refresh_platform_chips)
        self._shortcuts: list[QShortcut] = []
        self._build_ui()
        self.refresh_model_summary()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        # Model banner
        root.addWidget(self._build_model_banner())

        # Main card
        card = Card(padding=20, spacing=14)
        card.body().addWidget(make_label("视频文字提取", role="h1"))
        card.body().addWidget(
            make_label("输入视频链接或选择本地文件，可选添加分析说明", role="muted")
        )

        # URL input
        card.body().addWidget(make_label("视频链接或本地文件路径", role="h3"))
        self.url_input = QPlainTextEdit()
        self.url_input.setPlaceholderText(
            "粘贴视频链接（YouTube、B站、抖音等），每行一个\n或点击下方按钮选择本地视频文件"
        )
        self.url_input.setFixedHeight(90)
        self.url_input.setAccessibleName("视频链接")
        self.url_input.textChanged.connect(self._url_changed)
        card.body().addWidget(self.url_input)

        # Platform chips
        chip_host = QWidget()
        self.platform_chips = FlowLayout(chip_host, margin=0, h_spacing=6, v_spacing=6)
        card.body().addWidget(chip_host)
        self.platform_hint = make_label("尚未输入链接", role="caption")
        card.body().addWidget(self.platform_hint)

        # File picker button
        file_btn_layout = QHBoxLayout()
        file_btn = QPushButton("+ 选择本地视频文件")
        file_btn.clicked.connect(self._pick_local_files)
        file_btn_layout.addWidget(file_btn)
        file_btn_layout.addStretch(1)
        card.body().addLayout(file_btn_layout)

        # Analysis instruction
        card.body().addWidget(make_label("分析说明（可选）", role="h3"))
        self.instruction = QPlainTextEdit()
        self.instruction.setPlaceholderText(
            "例如：提取视频中与产品功能、价格、使用步骤相关的内容\n留空则自动生成摘要"
        )
        self.instruction.setFixedHeight(76)
        self.instruction.setAccessibleName("分析说明")
        card.body().addWidget(self.instruction)

        # Options grid
        options_grid = QGridLayout()
        options_grid.setHorizontalSpacing(14)
        options_grid.setVerticalSpacing(10)

        options_grid.addWidget(make_label("输出模式", role="h3"), 0, 0)
        self.mode_combo = QComboBox()
        for label, value in MODE_ITEMS:
            self.mode_combo.addItem(label, value)
        self.mode_combo.setAccessibleName("输出模式")
        options_grid.addWidget(self.mode_combo, 1, 0)

        options_grid.addWidget(make_label("识别语言", role="h3"), 0, 1)
        self.language_combo = QComboBox()
        for label, value in LANGUAGE_ITEMS:
            self.language_combo.addItem(label, value)
        self.language_combo.setAccessibleName("识别语言")
        options_grid.addWidget(self.language_combo, 1, 1)

        options_grid.addWidget(make_label("分析引擎", role="h3"), 0, 2)
        self.analysis_combo = QComboBox()
        self.analysis_combo.addItem("跟随设置", "auto")
        self.analysis_combo.addItem("本地规则（离线）", "local")
        self.analysis_combo.addItem("云端大模型", "llm")
        self.analysis_combo.setAccessibleName("分析引擎")
        options_grid.addWidget(self.analysis_combo, 1, 2)

        card.body().addLayout(options_grid)

        # Error banner
        self.error_banner = make_label("", role="error", object_name="InlineError", word_wrap=True)
        self.error_banner.setVisible(False)
        card.body().addWidget(self.error_banner)

        # Footer with start button
        footer = QHBoxLayout()
        self.status_label = make_label("至少输入一个视频链接或选择本地文件", role="muted")
        footer.addWidget(self.status_label, 1)

        self.start_button = QPushButton("开始提取")
        self.start_button.setProperty("role", "primary")
        self.start_button.setAccessibleName("开始提取任务")
        self.start_button.clicked.connect(self._start_task)
        self.start_button.setEnabled(False)
        footer.addWidget(self.start_button)

        card.body().addLayout(footer)
        root.addWidget(card)

        # Keyboard shortcut
        for key in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(self._start_task)
            self._shortcuts.append(shortcut)

    def _build_model_banner(self) -> QFrame:
        strip = QFrame()
        strip.setObjectName("ModelBanner")
        layout = QHBoxLayout(strip)
        layout.setContentsMargins(12, 9, 10, 9)
        layout.setSpacing(10)

        layout.addWidget(make_label("转写：", role="caption"))
        self.whisper_badge = make_badge("", "neutral")
        layout.addWidget(self.whisper_badge)

        divider = QFrame()
        divider.setObjectName("Divider")
        divider.setFixedSize(1, 16)
        layout.addWidget(divider)

        layout.addWidget(make_label("分析：", role="caption"))
        self.analysis_badge = make_badge("", "neutral")
        layout.addWidget(self.analysis_badge)

        self.model_hint = make_label("", role="caption")
        layout.addWidget(self.model_hint)
        layout.addStretch(1)

        settings_button = QPushButton("模型设置")
        settings_button.setProperty("role", "ghost")
        settings_button.clicked.connect(self.settings_requested.emit)
        layout.addWidget(settings_button)

        return strip

    def refresh_model_summary(self) -> None:
        self.whisper_badge.setText(f"{self.settings.whisper_model} · 本地")
        self.whisper_badge.setProperty("badge", "success")
        repolish(self.whisper_badge)

        label, tone, hint = self._analysis_summary()
        self.analysis_badge.setText(label)
        self.analysis_badge.setProperty("badge", tone)
        self.model_hint.setText(hint)
        repolish(self.analysis_badge)

    def _analysis_summary(self) -> tuple[str, str, str]:
        if self.settings.analysis_engine != "llm":
            return ("本地规则", "neutral", "抽取原文与时间戳")

        runtime = llm_runtime(self.settings)
        name = runtime.label or runtime.model
        preset = preset_for(runtime.provider)
        if preset is not None and not runtime.label:
            name = preset.label.split("（")[0]

        has_key = bool(resolve_llm_api_key(self.store.config_dir, profile_id=runtime.profile_id))
        base_url = runtime.base_url.lower()
        local_endpoint = any(host in base_url for host in ("localhost", "127.0.0.1", "[::1]"))

        if has_key or local_endpoint:
            return (f"{name}", "accent", "只发送文本")
        return (f"{name} · 未配置", "warning", "将回退本地规则")

    def _urls(self) -> list[str]:
        raw = self.url_input.toPlainText()
        return [part.strip() for part in re.split(r"[\r\n,，]+", raw) if part.strip()]

    def _url_changed(self) -> None:
        self._url_debounce.start()
        self._update_state()

    def _refresh_platform_chips(self) -> None:
        # Clear existing chips
        while self.platform_chips.count():
            item = self.platform_chips.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        urls = self._urls()
        valid = 0
        local = 0
        seen: set[str] = set()

        for entry in urls:
            if entry in seen:
                continue
            seen.add(entry)

            if not entry.lower().startswith(("http://", "https://")):
                if self._add_local_chip(entry):
                    local += 1
                continue

            try:
                cleaned = validate_http_url(entry)
            except AppError:
                chip = make_badge("链接无效", "danger")
                chip.setToolTip(entry)
                self.platform_chips.addWidget(chip)
                continue

            platform = detect_platform(cleaned)
            label = {
                "youtube": "YouTube",
                "bilibili": "哔哩哔哩",
                "douyin": "抖音",
                "kuaishou": "快手",
                "xigua": "西瓜视频",
                "xiaohongshu": "小红书",
                "direct_file": "视频直链",
                "unknown": "通用下载器",
            }.get(platform.value, platform.value)

            chip = make_badge(label, "accent" if platform.value != "unknown" else "neutral")
            chip.setToolTip(cleaned)
            self.platform_chips.addWidget(chip)
            valid += 1

        if not urls:
            self.platform_hint.setText("尚未输入链接")
        elif valid or local:
            self.platform_hint.setText(f"已识别 {valid + local} 个视频源")
        else:
            self.platform_hint.setText("没有有效链接，请检查格式")

        self._update_state()

    def _add_local_chip(self, path: str) -> bool:
        candidate = Path(path).expanduser()
        suffix = candidate.suffix.lower()
        supported = suffix in VIDEO_EXTENSIONS
        if supported:
            chip = make_badge(f"本地 · {suffix.lstrip('.').upper()}", "success")
        else:
            chip = make_badge("文件类型不支持", "danger")
        chip.setToolTip(str(candidate))
        self.platform_chips.addWidget(chip)
        return supported

    def _pick_local_files(self) -> None:
        from PySide6.QtWidgets import QFileDialog

        extensions = " ".join(f"*{ext}" for ext in VIDEO_EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择视频文件", "", f"视频文件 ({extensions});;所有文件 (*.*)"
        )

        if files:
            current = self.url_input.toPlainText().strip()
            new_lines = "\n".join(files)
            if current:
                self.url_input.setPlainText(f"{current}\n{new_lines}")
            else:
                self.url_input.setPlainText(new_lines)
            self._hide_error()

    def _update_state(self) -> None:
        has_input = bool(self._urls())
        self.start_button.setEnabled(has_input and not self.start_button.text().startswith("正在"))

        if has_input:
            self.status_label.setText(f"{len(self._urls())} 个视频源 · 可以开始")
        else:
            self.status_label.setText("至少输入一个视频链接或选择本地文件")

    def _start_task(self) -> None:
        if not self.start_button.isEnabled():
            return

        urls = self._urls()
        formats = [OutputFormat.JSON.value, OutputFormat.MARKDOWN.value, OutputFormat.SRT.value]

        options = {
            "include_timestamps": True,
            "summarize": True,
            "remove_ads": False,
            "max_duration_seconds": self.settings.max_video_duration_seconds,
            "output_mode": self.mode_combo.currentData(),
            "analysis_engine": self.analysis_combo.currentData() or "auto",
        }

        payload = {
            "video_urls": [u for u in urls if u.startswith(("http://", "https://"))],
            "local_video_paths": [u for u in urls if not u.startswith(("http://", "https://"))],
            "attachment_paths": [],
            "attachment_text": "",
            "task_instruction": self.instruction.toPlainText().strip(),
            "language": self.language_combo.currentData() or "auto",
            "output_formats": formats,
            "options": options,
        }

        self.start_button.setEnabled(False)
        self.start_button.setText("正在创建…")
        self._hide_error()

        try:
            task = self.service.create_task(payload)
        except AppError as exc:
            self._show_error(f"{exc.message}")
            return
        except Exception as exc:
            self._show_error(f"创建任务失败：{type(exc).__name__}")
            return
        finally:
            self.start_button.setText("开始提取")
            self._update_state()

        self.task_created.emit(task.task_id)

    def clear_form(self, *, silent: bool = False) -> None:
        self.url_input.clear()
        self.instruction.clear()
        self.mode_combo.setCurrentIndex(0)
        self.language_combo.setCurrentIndex(0)
        self._hide_error()
        self._refresh_platform_chips()
        if not silent:
            self.url_input.setFocus()

    def _show_error(self, message: str) -> None:
        self.error_banner.setText(message)
        self.error_banner.setVisible(True)

    def _hide_error(self) -> None:
        self.error_banner.setVisible(False)
        self.error_banner.setText("")

    def focus_first(self) -> None:
        self.url_input.setFocus()
