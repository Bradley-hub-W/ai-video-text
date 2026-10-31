"""New extraction task page: source, attachments, goal, options and start."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.config import AppSettings, SettingsStore
from video_text_app.domain.constants import (
    ATTACHMENT_EXTENSIONS,
    FORMAT_LABELS,
    MODE_LABELS,
    VIDEO_EXTENSIONS,
)
from video_text_app.domain.errors import AppError
from video_text_app.domain.states import OutputFormat
from video_text_app.domain.validators import detect_platform, validate_http_url
from video_text_app.ui.widgets.common import (
    Card,
    FileDropZone,
    FileRow,
    PageHeader,
    make_badge,
    make_label,
)
from video_text_app.ui.widgets.flow_layout import FlowLayout
from video_text_app.utils import human_bytes

MODE_ITEMS = [
    ("自动判断（按说明）", None),
    (MODE_LABELS["transcript"], "transcript"),
    (MODE_LABELS["summary"], "summary"),
    (MODE_LABELS["keyword_extract"], "keyword_extract"),
    (MODE_LABELS["qa"], "qa"),
    (MODE_LABELS["structured_notes"], "structured_notes"),
    (MODE_LABELS["script"], "script"),
    (MODE_LABELS["comparison"], "comparison"),
    (MODE_LABELS["custom"], "custom"),
]

LANGUAGE_ITEMS = [
    ("自动检测", "auto"),
    ("中文", "zh"),
    ("English", "en"),
    ("日本語", "ja"),
    ("한국어", "ko"),
    ("Español", "es"),
    ("Français", "fr"),
    ("Deutsch", "de"),
    ("Русский", "ru"),
]


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.deleteLater()


class NewTaskPage(QWidget):
    task_created = Signal(str)
    compliance_changed = Signal(bool)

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
        self._local_videos: dict[str, FileRow] = {}
        self._attachments: dict[str, FileRow] = {}
        self._url_debounce = QTimer(self)
        self._url_debounce.setSingleShot(True)
        self._url_debounce.setInterval(220)
        self._url_debounce.timeout.connect(self._refresh_platform_chips)
        self._shortcuts: list[QShortcut] = []
        self._build_ui()
        self._refresh_counts()
        self._update_start_state()

    # ------------------------------------------------------------------- build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 22, 28, 16)
        root.setSpacing(14)

        header_row = QHBoxLayout()
        header_row.setSpacing(12)
        header = PageHeader(
            "新建提取任务",
            "提交视频链接或本地视频，附加资料与任务说明；结果中的每条结论都会保留可追溯证据。",
            eyebrow="提取工作台",
        )
        header_row.addWidget(header, 1)
        local_badge = make_badge("本地优先", "success")
        local_badge.setToolTip("默认在本机处理，只有使用平台下载或云端引擎时才联网。")
        header_row.addWidget(local_badge, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(header_row)

        self.error_banner = make_label("", role="error", object_name="InlineError", word_wrap=True)
        self.error_banner.setVisible(False)
        root.addWidget(self.error_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content_wrapper = QWidget()
        wrapper_layout = QHBoxLayout(content_wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(0)
        wrapper_layout.addStretch(1)
        form_host = QWidget()
        form_host.setMaximumWidth(1040)
        form_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.form = QVBoxLayout(form_host)
        self.form.setContentsMargins(0, 0, 0, 8)
        self.form.setSpacing(14)
        wrapper_layout.addWidget(form_host, 8)
        wrapper_layout.addStretch(1)
        scroll.setWidget(content_wrapper)
        root.addWidget(scroll, 1)

        self.form.addWidget(self._build_source_card())
        self.form.addWidget(self._build_attachment_card())
        self.form.addWidget(self._build_goal_card())
        self.form.addWidget(self._build_output_card())
        self.form.addWidget(self._build_advanced())
        self.form.addWidget(self._build_compliance())
        self.form.addStretch(1)

        root.addWidget(self._build_footer())

        for key in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(self._start_task)
            self._shortcuts.append(shortcut)

    def _section_header(self, number: str, title: str, subtitle: str = "") -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        number_label = make_label(number, role="sectionNumber")
        number_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(number_label, alignment=Qt.AlignmentFlag.AlignTop)
        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        title_label = make_label(title, role="h2")
        text_box.addWidget(title_label)
        if subtitle:
            text_box.addWidget(make_label(subtitle, role="caption", word_wrap=True))
        layout.addLayout(text_box, 1)
        return widget

    def _build_source_card(self) -> Card:
        card = Card()
        card.body().addWidget(
            self._section_header(
                "1", "视频来源", "支持平台链接、通用直链与本地视频。每行一个链接。"
            )
        )
        self.url_input = QPlainTextEdit()
        self.url_input.setPlaceholderText(
            "粘贴视频链接，每行一个，例如：\nhttps://www.youtube.com/watch?v=...\nhttps://www.douyin.com/video/..."
        )
        self.url_input.setFixedHeight(96)
        self.url_input.setAccessibleName("视频链接")
        self.url_input.textChanged.connect(self._url_changed)
        card.body().addWidget(self.url_input)

        chip_host = QWidget()
        self.platform_chips = FlowLayout(chip_host, margin=0, h_spacing=6, v_spacing=6)
        card.body().addWidget(chip_host)
        self.platform_hint = make_label("尚未输入链接", role="caption")
        card.body().addWidget(self.platform_hint)

        divider = QFrame()
        divider.setObjectName("Divider")
        divider.setFixedHeight(1)
        card.body().addWidget(divider)

        self.video_drop = FileDropZone(
            title="拖放本地视频，或点击选择",
            hint="MP4、MOV、M4V、WEBM、MKV、AVI · 本地文件不会被修改或删除",
            extensions=set(VIDEO_EXTENSIONS),
            icon="⇪",
        )
        self.video_drop.files_dropped.connect(self._add_local_videos)
        card.body().addWidget(self.video_drop)
        self.local_video_box = QWidget()
        self.local_video_layout = QVBoxLayout(self.local_video_box)
        self.local_video_layout.setContentsMargins(0, 0, 0, 0)
        self.local_video_layout.setSpacing(6)
        card.body().addWidget(self.local_video_box)
        return card

    def _build_attachment_card(self) -> Card:
        card = Card()
        card.body().addWidget(
            self._section_header(
                "2",
                "附加资料",
                "上传关键词、问题清单、业务规则或对照资料。系统会保留文件名与页码、段落、行号等位置。",
            )
        )
        self.attachment_drop = FileDropZone(
            title="拖放附件，或点击选择",
            hint="TXT、MD、PDF、DOCX、JSON、CSV · 单个附件上限 "
            + human_bytes(self.settings.max_attachment_bytes),
            extensions=set(ATTACHMENT_EXTENSIONS),
            icon="＋",
        )
        self.attachment_drop.files_dropped.connect(self._add_attachments)
        card.body().addWidget(self.attachment_drop)
        self.attachment_box = QWidget()
        self.attachment_layout = QVBoxLayout(self.attachment_box)
        self.attachment_layout.setContentsMargins(0, 0, 0, 0)
        self.attachment_layout.setSpacing(6)
        card.body().addWidget(self.attachment_box)

        card.body().addWidget(make_label("补充说明或规则文本（可选）", role="h3"))
        self.attachment_text = QPlainTextEdit()
        self.attachment_text.setPlaceholderText(
            "例如：\n保留：与登录、支付、退款有关的内容\n忽略：抽奖、关注引导\n分类：功能问题 / 使用步骤 / 风险提示"
        )
        self.attachment_text.setFixedHeight(86)
        self.attachment_text.setAccessibleName("补充说明或规则文本")
        card.body().addWidget(self.attachment_text)
        return card

    def _build_goal_card(self) -> Card:
        card = Card()
        card.body().addWidget(
            self._section_header(
                "3", "提取目标", "选择输出模式；也可以直接描述你希望保留、排除或整理的内容。"
            )
        )
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(make_label("输出模式", role="h3"))
        self.mode_combo = QComboBox()
        for label, value in MODE_ITEMS:
            self.mode_combo.addItem(label, value)
        self.mode_combo.setAccessibleName("输出模式")
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        row.addWidget(self.mode_combo, 1)
        card.body().addLayout(row)

        self.instruction = QPlainTextEdit()
        self.instruction.setPlaceholderText(
            "例如：只提取视频中与登录、支付和退款有关的内容，按主题整理，并为每条结论引用时间戳。"
        )
        self.instruction.setFixedHeight(100)
        self.instruction.setAccessibleName("任务说明")
        card.body().addWidget(self.instruction)
        card.body().addWidget(
            make_label(
                "任务说明只用于筛选和整理；原始转写始终完整保留，推断内容不会被伪装成视频原话。",
                role="caption",
                word_wrap=True,
            )
        )
        return card

    def _build_output_card(self) -> Card:
        card = Card()
        card.body().addWidget(
            self._section_header(
                "4", "输出格式", "任务完成后自动生成到本地导出目录，也可在结果页重新导出。"
            )
        )
        row = QHBoxLayout()
        row.setSpacing(18)
        self.format_checks: dict[OutputFormat, QCheckBox] = {}
        defaults = {OutputFormat.JSON, OutputFormat.MARKDOWN, OutputFormat.SRT}
        for output_format in OutputFormat:
            checkbox = QCheckBox(FORMAT_LABELS.get(output_format.value, output_format.value))
            checkbox.setChecked(output_format in defaults)
            checkbox.setProperty("format", output_format.value)
            checkbox.setAccessibleName(
                f"输出 {FORMAT_LABELS.get(output_format.value, output_format.value)}"
            )
            self.format_checks[output_format] = checkbox
            row.addWidget(checkbox)
        row.addStretch(1)
        card.body().addLayout(row)
        return card

    def _build_advanced(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        toggle = QPushButton("高级设置  ▾")
        toggle.setProperty("role", "ghost")
        toggle.setCheckable(True)
        toggle.setAccessibleName("展开或收起高级设置")
        layout.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignLeft)

        panel = QFrame()
        panel.setProperty("card", True)
        panel.setVisible(False)
        grid = QGridLayout(panel)
        grid.setContentsMargins(20, 18, 20, 18)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)

        grid.addWidget(make_label("识别语言", role="h3"), 0, 0)
        self.language_combo = QComboBox()
        for label, value in LANGUAGE_ITEMS:
            self.language_combo.addItem(label, value)
        self.language_combo.setAccessibleName("识别语言")
        grid.addWidget(self.language_combo, 1, 0)

        self.timestamps_check = QCheckBox("在结果与导出中保留时间戳")
        self.timestamps_check.setChecked(True)
        grid.addWidget(self.timestamps_check, 0, 1, 1, 2)

        self.summarize_check = QCheckBox("生成摘要与要点")
        self.summarize_check.setChecked(True)
        grid.addWidget(self.summarize_check, 1, 1)

        self.remove_ads_check = QCheckBox("从关联结果中过滤推广片段")
        self.remove_ads_check.setToolTip("只影响结论筛选，完整转写不会删除内容。")
        grid.addWidget(self.remove_ads_check, 1, 2)

        self.speaker_check = QCheckBox("说话人分离")
        self.speaker_check.setEnabled(False)
        self.speaker_check.setToolTip(
            "当前本地转写引擎不提供说话人分离，后续版本可通过外部引擎启用。"
        )
        grid.addWidget(self.speaker_check, 2, 0)

        translate_label = make_label("翻译", role="h3")
        self.translate_combo = QComboBox()
        self.translate_combo.addItem("暂不支持", None)
        self.translate_combo.setEnabled(False)
        self.translate_combo.setToolTip("翻译需要额外的云端引擎；本版本保留原文并给出明确提示。")
        grid.addWidget(translate_label, 3, 0)
        grid.addWidget(self.translate_combo, 4, 0)

        limit = make_label(
            f"单视频时长上限：{self.settings.max_video_duration_seconds // 60} 分钟 · "
            f"单个任务最多 {self.settings.max_videos_per_task} 个视频",
            role="caption",
            word_wrap=True,
        )
        grid.addWidget(limit, 3, 1, 2, 2)

        layout.addWidget(panel)

        def toggle_panel(checked: bool) -> None:
            panel.setVisible(checked)
            toggle.setText("高级设置  ▴" if checked else "高级设置  ▾")

        toggle.toggled.connect(toggle_panel)
        return container

    def _build_compliance(self) -> QWidget:
        card = Card(padding=16, spacing=8)
        title = make_label("合规提示", role="h3")
        card.body().addWidget(title)
        card.body().addWidget(
            make_label(
                "请仅处理你有权访问和使用的内容，并遵守各平台服务条款、版权、隐私与适用法律。"
                "本软件不会绕过登录、验证码、付费墙、地域限制或 DRM；遇到访问控制会停止并说明原因。",
                role="muted",
                word_wrap=True,
            )
        )
        self.compliance_check = QCheckBox(
            "我确认对提交的内容拥有合法处理权限，并遵守平台条款与版权要求。"
        )
        self.compliance_check.setVisible(not self.settings.compliance_acknowledged)
        self.compliance_check.setChecked(self.settings.compliance_acknowledged)
        self.compliance_check.stateChanged.connect(lambda _state: self._update_start_state())
        card.body().addWidget(self.compliance_check)
        return card

    def _build_footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("Panel")
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(16, 10, 12, 10)
        layout.setSpacing(12)
        self.count_label = make_label("0 个视频 · 0 份附件", role="muted")
        layout.addWidget(self.count_label, 1)
        clear_button = QPushButton("清空")
        clear_button.setProperty("role", "ghost")
        clear_button.clicked.connect(self.clear_form)
        layout.addWidget(clear_button)
        self.start_button = QPushButton("开始提取")
        self.start_button.setProperty("role", "primary")
        self.start_button.setToolTip("Ctrl+Enter")
        self.start_button.setAccessibleName("开始提取任务")
        self.start_button.clicked.connect(self._start_task)
        layout.addWidget(self.start_button)
        return footer

    # -------------------------------------------------------------------- data
    def _urls(self) -> list[str]:
        raw = self.url_input.toPlainText()
        return [part.strip() for part in re.split(r"[\r\n,，]+", raw) if part.strip()]

    def _url_changed(self) -> None:
        self._url_debounce.start()
        self._refresh_counts()

    def _refresh_platform_chips(self) -> None:
        _clear_layout(self.platform_chips)
        urls = self._urls()
        valid = 0
        seen: set[str] = set()
        for url in urls:
            if url in seen:
                continue
            seen.add(url)
            try:
                cleaned = validate_http_url(url)
            except AppError:
                chip = make_badge("链接无效", "danger")
                chip.setToolTip(url)
                self.platform_chips.addWidget(chip)
                continue
            platform = detect_platform(cleaned)
            label = {
                "youtube": "YouTube",
                "douyin": "抖音",
                "kuaishou": "快手",
                "xigua": "西瓜视频",
                "xiaohongshu": "小红书",
                "direct_file": "视频直链",
                "unknown": "通用适配器",
            }.get(platform.value, platform.value)
            chip = make_badge(label, "accent" if platform.value != "unknown" else "neutral")
            chip.setToolTip(cleaned)
            self.platform_chips.addWidget(chip)
            valid += 1
        if not urls:
            self.platform_hint.setText("尚未输入链接")
        elif valid:
            self.platform_hint.setText(f"已识别 {valid} 个链接；平台适配器会在任务中逐个解析。")
        else:
            self.platform_hint.setText("没有可用的视频链接，请检查格式。")
        self._refresh_counts()

    def _mode_changed(self) -> None:
        mode = self.mode_combo.currentData()
        if mode == "qa":
            self.instruction.setPlaceholderText(
                "请粘贴问题清单，或输入希望根据视频回答的问题。也可以上传包含问题的附件。"
            )
        elif mode == "comparison":
            self.instruction.setPlaceholderText("说明要对照附件的哪些主题，以及希望如何组织差异。")
        else:
            self.instruction.setPlaceholderText(
                "例如：只提取视频中与登录、支付和退款有关的内容，按主题整理，并为每条结论引用时间戳。"
            )

    def _add_local_videos(self, paths: list[str]) -> None:
        added = 0
        for raw in paths:
            path = str(Path(raw).expanduser().resolve())
            if path in self._local_videos:
                continue
            suffix = Path(path).suffix.lower()
            if suffix not in VIDEO_EXTENSIONS:
                continue
            self._local_videos[path] = self._make_file_row(
                path, self.local_video_layout, self._remove_local_video
            )
            added += 1
        if added:
            self._hide_error()
        self._refresh_counts()

    def _remove_local_video(self, path: str) -> None:
        row = self._local_videos.pop(path, None)
        if row is not None:
            row.deleteLater()
        self._refresh_counts()

    def _add_attachments(self, paths: list[str]) -> None:
        added = 0
        for raw in paths:
            path = str(Path(raw).expanduser().resolve())
            if path in self._attachments:
                continue
            if Path(path).suffix.lower() not in ATTACHMENT_EXTENSIONS:
                continue
            self._attachments[path] = self._make_file_row(
                path, self.attachment_layout, self._remove_attachment
            )
            added += 1
        if added:
            self._hide_error()
        self._refresh_counts()

    def _remove_attachment(self, path: str) -> None:
        row = self._attachments.pop(path, None)
        if row is not None:
            row.deleteLater()
        self._refresh_counts()

    def _make_file_row(self, path: str, layout: QVBoxLayout, remover) -> FileRow:
        row = FileRow(path)
        row.removed.connect(remover)
        layout.addWidget(row)
        return row

    def _refresh_counts(self) -> None:
        if not hasattr(self, "count_label"):
            return
        videos = len(self._urls()) + len(self._local_videos)
        files = len(self._attachments)
        self.count_label.setText(f"{videos} 个视频 · {files} 份附件")
        self._update_start_state()

    def _update_start_state(self) -> None:
        if not hasattr(self, "start_button"):
            return
        has_video = bool(self._urls() or self._local_videos)
        compliance_ok = (
            self.settings.compliance_acknowledged
            or self.compliance_check.isHidden()
            or self.compliance_check.isChecked()
        )
        self.start_button.setEnabled(
            has_video and compliance_ok and not self.start_button.text().startswith("正在")
        )

    # ------------------------------------------------------------------ action
    def _selected_formats(self) -> list[str]:
        return [
            output_format.value
            for output_format, checkbox in self.format_checks.items()
            if checkbox.isChecked()
        ]

    def _start_task(self) -> None:
        if not self.start_button.isEnabled():
            return
        urls = self._urls()
        local_paths = list(self._local_videos)
        attachment_paths = list(self._attachments)
        formats = self._selected_formats()
        if not formats:
            self._show_error("请至少选择一种输出格式。")
            return
        options = {
            "include_timestamps": self.timestamps_check.isChecked(),
            "speaker_diarization": False,
            "translate_to": None,
            "summarize": self.summarize_check.isChecked(),
            "remove_ads": self.remove_ads_check.isChecked(),
            "max_duration_seconds": self.settings.max_video_duration_seconds,
            "output_mode": self.mode_combo.currentData(),
        }
        payload = {
            "video_urls": urls,
            "local_video_paths": local_paths,
            "attachment_paths": attachment_paths,
            "attachment_text": self.attachment_text.toPlainText().strip(),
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
            self._show_error(f"{exc.message} {exc.info.next_action}")
            return
        except Exception as exc:
            self._show_error(f"创建任务失败：{type(exc).__name__}")
            return
        finally:
            self.start_button.setText("开始提取")
            self._update_start_state()
        if self.compliance_check.isVisible() and self.compliance_check.isChecked():
            self.compliance_changed.emit(True)
        self.task_created.emit(task.task_id)
        self.clear_form(silent=True)

    def clear_form(self, *, silent: bool = False) -> None:
        self.url_input.clear()
        self.instruction.clear()
        self.attachment_text.clear()
        self.mode_combo.setCurrentIndex(0)
        self.language_combo.setCurrentIndex(0)
        self.timestamps_check.setChecked(True)
        self.summarize_check.setChecked(True)
        self.remove_ads_check.setChecked(False)
        for path in list(self._local_videos):
            self._remove_local_video(path)
        for path in list(self._attachments):
            self._remove_attachment(path)
        if not self.settings.compliance_acknowledged:
            self.compliance_check.setChecked(False)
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

    def set_compliance_acknowledged(self, acknowledged: bool) -> None:
        self.compliance_check.setChecked(acknowledged)
        self.compliance_check.setVisible(not acknowledged)
        self._update_start_state()

    def focus_first(self) -> None:
        self.url_input.setFocus()
