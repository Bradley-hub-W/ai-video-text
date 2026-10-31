"""Three-column result reader with search, inline edits and evidence navigation."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedLayout,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from video_text_app.application.task_service import TaskService
from video_text_app.domain.errors import AppError
from video_text_app.domain.models import (
    Evidence,
    Finding,
    SourceItem,
    TaskRecord,
    TranscriptSegment,
)
from video_text_app.ui.pages.export_dialog import ExportDialog
from video_text_app.ui.theme.theme import ThemeManager
from video_text_app.ui.theme.tokens import LIGHT, ThemeTokens
from video_text_app.ui.widgets.common import (
    STATUS_TONES,
    TASK_STATUS_TEXT,
    EmptyState,
    finding_status_badge,
    make_badge,
    make_label,
    platform_text,
    repolish,
)
from video_text_app.utils import format_clock, truncate


class ResultReaderDialog(QDialog):
    toast = Signal(str)

    def __init__(
        self,
        service: TaskService,
        task_id: str,
        theme: ThemeManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.task_id = task_id
        self.theme = theme
        self._tokens: ThemeTokens = theme.resolved if theme else LIGHT
        self._task: TaskRecord | None = None
        self._current_item: SourceItem | None = None
        self._loading = False
        self._segment_rows: dict[str, int] = {}
        self._rows: list[TranscriptSegment] = []
        self._shortcuts: list[QShortcut] = []
        self.setWindowTitle("结果阅读器 · AI Video Text")
        self.resize(1380, 860)
        self.setMinimumSize(980, 660)
        self._build_ui()
        self._load_task()
        if theme:
            theme.changed.connect(self._theme_changed)
        find_shortcut = QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self)
        find_shortcut.activated.connect(self.search_edit.setFocus)
        self._shortcuts.append(find_shortcut)
        export_shortcut = QShortcut(QKeySequence("Ctrl+E"), self)
        export_shortcut.activated.connect(self._export)
        self._shortcuts.append(export_shortcut)

    # ------------------------------------------------------------------- build
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 12)
        root.setSpacing(12)
        header = QHBoxLayout()
        header.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_box.addWidget(make_label("结果阅读器", role="eyebrow"))
        self.title_label = make_label("", role="h1", word_wrap=True)
        title_box.addWidget(self.title_label)
        self.meta_label = make_label("", role="caption")
        title_box.addWidget(self.meta_label)
        header.addLayout(title_box, 1)
        self.status_badge = make_badge("已完成", "success")
        header.addWidget(self.status_badge, alignment=Qt.AlignmentFlag.AlignTop)
        self.export_button = QPushButton("导出")
        self.export_button.setProperty("role", "primary")
        self.export_button.clicked.connect(self._export)
        header.addWidget(self.export_button, alignment=Qt.AlignmentFlag.AlignTop)
        self.copy_all_button = QPushButton("复制全文")
        self.copy_all_button.clicked.connect(self._copy_full_text)
        header.addWidget(self.copy_all_button, alignment=Qt.AlignmentFlag.AlignTop)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        header.addWidget(close, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        self.alert_banner = make_label(
            "", role="warning", object_name="InlineWarning", word_wrap=True
        )
        self.alert_banner.setVisible(False)
        root.addWidget(self.alert_banner)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.left = self._build_left()
        self.center = self._build_center()
        self.right = self._build_right()
        self.splitter.addWidget(self.left)
        self.splitter.addWidget(self.center)
        self.splitter.addWidget(self.right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setSizes([250, 720, 360])
        root.addWidget(self.splitter, 1)

        footer = QHBoxLayout()
        self.status_label = make_label("", role="caption")
        footer.addWidget(self.status_label, 1)
        self.count_label = make_label("", role="caption")
        footer.addWidget(self.count_label)
        root.addLayout(footer)

    def _build_left(self) -> QWidget:
        widget = QWidget()
        widget.setObjectName("ReaderLeft")
        widget.setMinimumWidth(230)
        widget.setMaximumWidth(300)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(make_label("视频来源", role="h2"))
        self.source_list = QListWidget()
        self.source_list.setMaximumHeight(180)
        self.source_list.setAccessibleName("视频列表")
        self.source_list.currentRowChanged.connect(self._load_source)
        layout.addWidget(self.source_list)
        self.meta_box = QVBoxLayout()
        self.meta_box.setSpacing(3)
        layout.addLayout(self.meta_box)
        self.source_link = QPushButton("打开原链接")
        self.source_link.setProperty("role", "link")
        self.source_link.clicked.connect(self._open_source_link)
        self.source_link.setVisible(False)
        layout.addWidget(self.source_link, alignment=Qt.AlignmentFlag.AlignLeft)
        divider = QFrame()
        divider.setObjectName("Divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addWidget(make_label("内容摘要", role="h2"))
        self.summary_label = make_label("", role="muted", word_wrap=True)
        self.summary_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.summary_label.setMaximumHeight(300)
        layout.addWidget(self.summary_label)
        layout.addStretch(1)
        return widget

    def _build_center(self) -> QWidget:
        widget = QWidget()
        widget.setObjectName("TranscriptPane")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.source_combo = QComboBox()
        self.source_combo.setAccessibleName("选择视频")
        self.source_combo.setVisible(False)
        self.source_combo.setMinimumWidth(180)
        self.source_combo.currentIndexChanged.connect(self._combo_source_changed)
        toolbar.addWidget(self.source_combo)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索转写…  Ctrl+F")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setAccessibleName("搜索转写")
        self.search_edit.textChanged.connect(self._apply_search)
        toolbar.addWidget(self.search_edit, 1)
        self.match_label = make_label("", role="caption")
        toolbar.addWidget(self.match_label)
        self.highlight_button = QPushButton("标记重点")
        self.highlight_button.setToolTip("标记当前转写片段")
        self.highlight_button.clicked.connect(self._toggle_highlight)
        toolbar.addWidget(self.highlight_button)
        self.copy_quote_button = QPushButton("复制引用")
        self.copy_quote_button.clicked.connect(self._copy_current_quote)
        toolbar.addWidget(self.copy_quote_button)
        layout.addLayout(toolbar)

        self.stack_host = QWidget()
        self.stack = QStackedLayout(self.stack_host)
        self.stack.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["时间", "转写内容（双击可编辑）"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(
            QTableWidget.EditTrigger.DoubleClicked | QTableWidget.EditTrigger.EditKeyPressed
        )
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 92)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellClicked.connect(self._cell_clicked)
        self.table.itemChanged.connect(self._item_changed)
        self.table.setAccessibleName("时间轴转写")
        self.stack.addWidget(self.table)
        self.empty_state = EmptyState("⌕", "没有可显示的转写", "该视频没有识别到语音片段。")
        self.stack.addWidget(self.empty_state)
        layout.addWidget(self.stack_host, 1)
        return widget

    def _build_right(self) -> QWidget:
        widget = QWidget()
        widget.setObjectName("FindingsPane")
        widget.setMinimumWidth(300)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        header = QHBoxLayout()
        header.addWidget(make_label("相关结论与证据", role="h2"))
        header.addStretch(1)
        self.findings_count = make_label("", role="caption")
        header.addWidget(self.findings_count)
        layout.addLayout(header)
        self.findings_scroll = QScrollArea()
        self.findings_scroll.setWidgetResizable(True)
        self.findings_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.findings_content = QWidget()
        self.findings_layout = QVBoxLayout(self.findings_content)
        self.findings_layout.setContentsMargins(0, 0, 0, 0)
        self.findings_layout.setSpacing(10)
        self.findings_layout.addStretch(1)
        self.findings_scroll.setWidget(self.findings_content)
        layout.addWidget(self.findings_scroll, 1)
        self.warnings_label = make_label("", role="caption", word_wrap=True)
        self.warnings_label.setVisible(False)
        layout.addWidget(self.warnings_label)
        return widget

    # -------------------------------------------------------------------- load
    def _load_task(self) -> None:
        try:
            self._task = self.service.get_task(self.task_id)
        except AppError as exc:
            QMessageBox.warning(self, "无法打开结果", exc.message)
            self.reject()
            return
        task = self._task
        self.title_label.setText(task.display_title)
        if not task.result:
            self.alert_banner.setText("该任务尚未生成结果。")
            self.alert_banner.setVisible(True)
            return
        self.status_badge.setText(TASK_STATUS_TEXT.get(task.status, task.status.value))
        self.status_badge.setProperty("badge", STATUS_TONES.get(task.status, "neutral"))
        repolish(self.status_badge)
        first = task.result.items[0] if task.result.items else None
        platform = platform_text(first.source.platform.value) if first else ""
        self.meta_label.setText(
            f"{task.task_id} · {platform} · {len(task.result.items)} 个视频 · "
            f"{sum(len(item.related_content) for item in task.result.items)} 条结论"
        )
        if task.errors:
            self.alert_banner.setText(
                f"{len(task.errors)} 个来源未完成处理，结果中已保留失败原因。"
            )
            self.alert_banner.setVisible(True)
        self._populate_sources()
        if task.result.items:
            row = 0
            self.source_list.blockSignals(True)
            self.source_combo.blockSignals(True)
            self.source_list.setCurrentRow(row)
            self.source_combo.setCurrentIndex(row)
            self.source_list.blockSignals(False)
            self.source_combo.blockSignals(False)
            self._load_source(row)
        self._set_status("提示：双击转写文字即可修订；所有修改自动保存。")

    def _populate_sources(self) -> None:
        self.source_list.blockSignals(True)
        self.source_combo.blockSignals(True)
        self.source_list.clear()
        self.source_combo.clear()
        if not self._task or not self._task.result:
            self.source_list.blockSignals(False)
            self.source_combo.blockSignals(False)
            return
        for index, item in enumerate(self._task.result.items):
            state = {"completed": "✓", "partial": "!", "failed": "×"}.get(item.status.value, "·")
            label = f"{state}  {item.source.display_label}"
            list_item = QListWidgetItem(label)
            list_item.setToolTip(item.source.display_label)
            self.source_list.addItem(list_item)
            self.source_combo.addItem(label, index)
        self.source_list.blockSignals(False)
        self.source_combo.blockSignals(False)
        self.source_link.setVisible(False)

    def _combo_source_changed(self, index: int) -> None:
        if index < 0:
            return
        if self.source_list.currentRow() != index:
            self.source_list.blockSignals(True)
            self.source_list.setCurrentRow(index)
            self.source_list.blockSignals(False)
            self._load_source(index)

    def _load_source(self, index: int) -> None:
        if (
            not self._task
            or not self._task.result
            or not (0 <= index < len(self._task.result.items))
        ):
            return
        item = self._task.result.items[index]
        self._current_item = item
        if self.source_combo.currentIndex() != index:
            self.source_combo.blockSignals(True)
            self.source_combo.setCurrentIndex(index)
            self.source_combo.blockSignals(False)
        self._update_meta(item)
        self._update_summary(item)
        self._render_findings(item)
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        self._loading = True
        self.table.setRowCount(0)
        self._segment_rows.clear()
        self._rows = []
        try:
            if item.error and item.transcript is None:
                self.table.setVisible(False)
                self.empty_state.setVisible(True)
                self.empty_state.action_button.setVisible(False)
                self._set_empty(
                    "该视频处理失败",
                    f"{item.error.code.value}：{item.error.message}\n{item.error.next_action}",
                )
                self.match_label.setText("")
            elif not item.transcript or not item.transcript.segments:
                self.table.setVisible(False)
                self.empty_state.setVisible(True)
                self._set_empty("没有识别到语音", "视频可能只有音乐、静音，或音轨为空。")
                self.match_label.setText("")
            else:
                self.empty_state.setVisible(False)
                self.table.setVisible(True)
                rows = item.transcript.segments
                self._rows = list(rows)
                self.table.setRowCount(len(rows))
                for row, segment in enumerate(rows):
                    time_item = QTableWidgetItem(_time_text(segment))
                    time_item.setFlags(Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled)
                    time_item.setTextAlignment(
                        Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
                    )
                    time_item.setForeground(QBrush(QColor(self._tokens.link)))
                    time_item.setData(Qt.ItemDataRole.UserRole, segment.segment_id)
                    self.table.setItem(row, 0, time_item)
                    text_item = QTableWidgetItem(segment.text)
                    text_item.setFlags(
                        Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsEnabled
                        | Qt.ItemFlag.ItemIsEditable
                    )
                    text_item.setData(Qt.ItemDataRole.UserRole, segment.segment_id)
                    text_item.setToolTip("双击编辑；修改会自动保存，原文仍保留在数据库中。")
                    self.table.setItem(row, 1, text_item)
                    self._segment_rows[segment.segment_id] = row
                self.table.resizeRowsToContents()
                self.match_label.setText(f"{len(rows)} 段")
                if rows:
                    self.table.selectRow(0)
                    self.table.setCurrentCell(0, 1)
        finally:
            self._loading = False
        self._apply_search(self.search_edit.text())

    def _set_empty(self, title: str, body: str) -> None:
        labels = self.empty_state.findChildren(QLabel)
        for label in labels:
            if label.objectName() == "EmptyTitle":
                label.setText(title)
            elif label.objectName() == "EmptyBody":
                label.setText(body)

    def _update_meta(self, item: SourceItem) -> None:
        while self.meta_box.count():
            child = self.meta_box.takeAt(0)
            if child is not None:
                child_widget = child.widget()
                if child_widget is not None:
                    child_widget.deleteLater()
        source = item.source
        self.meta_box.addWidget(make_label(platform_text(source.platform.value), role="h3"))
        if source.author:
            self.meta_box.addWidget(
                make_label(f"作者：{source.author}", role="caption", word_wrap=True)
            )
        if source.duration_seconds:
            self.meta_box.addWidget(
                make_label(f"时长：{format_clock(source.duration_seconds)}", role="caption")
            )
        if source.local_path:
            self.meta_box.addWidget(
                make_label(
                    f"本地：{truncate(source.local_path, 50)}", role="caption", word_wrap=True
                )
            )
        self.source_link.setVisible(bool(source.original_url))
        self.source_link.setToolTip(source.original_url or "")
        self.source_link.setProperty("url", source.original_url or "")

    def _update_summary(self, item: SourceItem) -> None:
        summary = ""
        for finding in item.related_content:
            if "摘要" in finding.topic or "脚本" in finding.topic:
                summary = finding.summary
                break
        if not summary:
            for finding in item.related_content:
                if finding.summary:
                    summary = finding.summary
                    break
        if not summary and item.transcript:
            summary = truncate(item.transcript.full_text, 400)
        self.summary_label.setText(summary or "该视频没有摘要。")
        self.summary_label.setToolTip(summary)

    # --------------------------------------------------------------- findings
    def _render_findings(self, item: SourceItem) -> None:
        while self.findings_layout.count() > 1:
            entry = self.findings_layout.takeAt(0)
            if entry is not None:
                entry_widget = entry.widget()
                if entry_widget is not None:
                    entry_widget.deleteLater()
        if not item.related_content:
            empty = EmptyState(
                "⌕",
                "暂无关联结论",
                "完整转写仍可查看。可以在新建任务时添加附件或任务说明，再重试分析。",
            )
            empty.action_button.setVisible(False)
            self.findings_layout.insertWidget(0, empty)
            self.findings_count.setText("0 条")
        else:
            for finding in item.related_content:
                card = self._finding_card(finding)
                self.findings_layout.insertWidget(self.findings_layout.count() - 1, card)
            self.findings_count.setText(f"{len(item.related_content)} 条")
        warnings = list(item.warnings)
        if self._task:
            warnings.extend(self._task.warnings)
        self.warnings_label.setText("\n".join(f"• {warning}" for warning in warnings[:5]))
        self.warnings_label.setVisible(bool(warnings))

    def _finding_card(self, finding: Finding) -> QWidget:
        card = QFrame()
        card.setObjectName("Panel")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        header = QHBoxLayout()
        header.setSpacing(6)
        topic = make_label(finding.topic, role="h3", word_wrap=True)
        header.addWidget(topic, 1)
        header.addWidget(finding_status_badge(finding.status))
        layout.addLayout(header)
        summary = make_label(finding.summary or "未提供摘要。", role="muted", word_wrap=True)
        summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(summary)
        for evidence in finding.evidence:
            layout.addWidget(self._evidence_widget(evidence))
        return card

    def _evidence_widget(self, evidence: Evidence) -> QWidget:
        frame = QFrame()
        frame.setObjectName("Evidence")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(3)
        header = QHBoxLayout()
        header.setSpacing(4)
        if evidence.segment_id:
            stamp = (
                f"[{format_clock(evidence.start)}–{format_clock(evidence.end)}]"
                if evidence.start is not None
                else "[视频]"
            )
            locate_button = QPushButton(stamp)
            locate_button.setProperty("role", "link")
            locate_button.setAccessibleName(f"定位到 {stamp}")
            locate_button.clicked.connect(
                lambda _checked=False, ev=evidence: self._locate_evidence(ev)
            )
            header.addWidget(locate_button)
        else:
            header.addWidget(make_badge(evidence.file_name or "附件", "neutral"))
            if evidence.location:
                header.addWidget(make_label(_location_text(evidence), role="caption"))
        header.addStretch(1)
        copy_button = QPushButton("复制")
        copy_button.setProperty("role", "link")
        copy_button.clicked.connect(lambda _checked=False, ev=evidence: self._copy_evidence(ev))
        header.addWidget(copy_button)
        layout.addLayout(header)
        quote = make_label(evidence.quote or "（无引文）", role="muted", word_wrap=True)
        quote.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(quote)
        return frame

    # ----------------------------------------------------------------- search
    def _apply_search(self, query: str = "") -> None:
        if self._loading:
            return
        needle = query.strip().casefold()
        matches = 0
        highlight = QColor(self._tokens.highlight_bg)
        text_color = QColor(self._tokens.text)
        for row in range(self.table.rowCount()):
            time_item = self.table.item(row, 0)
            text_item = self.table.item(row, 1)
            if text_item is None:
                continue
            text = text_item.text()
            is_match = bool(needle) and (
                needle in text.casefold()
                or needle in (time_item.text() if time_item else "").casefold()
            )
            self.table.setRowHidden(row, bool(needle) and not is_match)
            if is_match:
                matches += 1
                for item in (time_item, text_item):
                    if item is not None:
                        item.setBackground(QBrush(highlight))
                        item.setForeground(QBrush(text_color))
            else:
                for item in (time_item, text_item):
                    if item is not None:
                        item.setBackground(QBrush())
                if time_item is not None:
                    time_item.setForeground(QBrush(QColor(self._tokens.link)))
        if needle and self.table.isVisible():
            self.match_label.setText(f"{matches} 段匹配")
            self._set_status(f"搜索“{query}”：{matches} 段匹配")
        elif self.table.isVisible():
            self.match_label.setText(f"{self.table.rowCount()} 段")
        if needle and matches == 0:
            self._set_status("没有匹配的转写片段。")

    def _cell_clicked(self, row: int, column: int) -> None:
        if column == 0:
            self._locate_row(row, from_timestamp=True)

    def _locate_row(self, row: int, *, from_timestamp: bool = False) -> None:
        if row < 0 or row >= self.table.rowCount():
            return
        self.table.selectRow(row)
        item = self.table.item(row, 1)
        if item:
            self.table.scrollToItem(item, QTableWidget.ScrollHint.PositionAtCenter)
            self.table.setCurrentCell(row, 1)
        time_item = self.table.item(row, 0)
        if from_timestamp and time_item:
            self._set_status(f"已定位到 {time_item.text()}；原话已选中。")

    def _locate_evidence(self, evidence: Evidence) -> None:
        if evidence.segment_id:
            row = self._segment_rows.get(evidence.segment_id)
            if row is not None:
                self._locate_row(row)
                self.table.setFocus()
                self._set_status(
                    f"已定位证据 {format_clock(evidence.start)}–{format_clock(evidence.end)}。"
                )
                return
        if evidence.file_name:
            self._set_status(f"附件证据：{evidence.file_name}{_location_text(evidence)}")

    # ------------------------------------------------------------------ edits
    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != 1 or not self._current_item or not self._task:
            return
        segment_id = item.data(Qt.ItemDataRole.UserRole)
        if not segment_id:
            return
        text = item.text().strip()
        segment = None
        if self._current_item.transcript:
            segment = next(
                (
                    seg
                    for seg in self._current_item.transcript.segments
                    if seg.segment_id == segment_id
                ),
                None,
            )
        if segment is None:
            return
        if not text:
            self._loading = True
            item.setText(segment.text)
            self._loading = False
            self._set_status("转写片段不能为空，已恢复原文。")
            return
        if text == segment.text:
            return
        try:
            updated = self.service.update_segment(
                self.task_id, self._current_item.index, segment_id, text=text
            )
        except AppError as exc:
            self._loading = True
            item.setText(segment.text)
            self._loading = False
            QMessageBox.warning(self, "保存失败", exc.message)
            return
        self._task = updated
        updated_items = updated.result.items if updated.result else []
        self._current_item = next(
            (entry for entry in updated_items if entry.index == self._current_item.index),
            self._current_item,
        )
        if self._current_item.transcript:
            self._rows = list(self._current_item.transcript.segments)
        self.table.resizeRowToContents(item.row())
        self._set_status("已保存用户修订；原始转写仍保留在数据库。")
        self.toast.emit("修订已保存")

    def _segment_for_row(self, row: int) -> TranscriptSegment | None:
        if self._current_item is None or self._current_item.transcript is None:
            return None
        if 0 <= row < len(self._current_item.transcript.segments):
            return self._current_item.transcript.segments[row]
        return None

    def _toggle_highlight(self) -> None:
        row = self.table.currentRow()
        segment = self._segment_for_row(row)
        if segment is None or self._current_item is None:
            return
        try:
            updated = self.service.update_segment(
                self.task_id,
                self._current_item.index,
                segment.segment_id,
                is_highlight=not segment.is_highlight,
            )
        except AppError as exc:
            QMessageBox.warning(self, "无法标记", exc.message)
            return
        self._task = updated
        updated_items = updated.result.items if updated.result else []
        self._current_item = next(
            (entry for entry in updated_items if entry.index == self._current_item.index),
            self._current_item,
        )
        self._loading = True
        time_item = self.table.item(row, 0)
        if time_item:
            time_item.setText(
                _time_text(segment.model_copy(update={"is_highlight": not segment.is_highlight}))
            )
        self._loading = False
        self._set_status("已更新重点标记。")
        self.toast.emit("重点标记已更新")

    # ------------------------------------------------------------------ copy
    def _copy_current_quote(self) -> None:
        segment = self._segment_for_row(self.table.currentRow())
        if segment is None:
            self._set_status("请先选择一个转写片段。")
            return
        text = f"[{format_clock(segment.start)}] “{segment.text}”"
        QApplication.clipboard().setText(text)
        self._set_status("引用已复制到剪贴板。")
        self.toast.emit("引用已复制")

    def _copy_evidence(self, evidence: Evidence) -> None:
        if evidence.segment_id:
            text = f"[{format_clock(evidence.start)}] “{evidence.quote}”"
        else:
            text = f"{evidence.file_name or '附件'}{_location_text(evidence)}：“{evidence.quote}”"
        QApplication.clipboard().setText(text)
        self._set_status("证据引用已复制到剪贴板。")
        self.toast.emit("证据引用已复制")

    def _copy_full_text(self) -> None:
        if not self._current_item or not self._current_item.transcript:
            return
        lines = [
            f"[{format_clock(segment.start)}] {segment.text}"
            for segment in self._current_item.transcript.segments
        ]
        QApplication.clipboard().setText("\n".join(lines))
        self._set_status("当前视频的完整转写已复制。")
        self.toast.emit("完整转写已复制")

    # ------------------------------------------------------------------ other
    def _open_source_link(self) -> None:
        url = self.source_link.property("url")
        if url:
            QDesktopServices.openUrl(QUrl(str(url)))

    def _export(self) -> None:
        if not self._task:
            return
        dialog = ExportDialog(self.service, self.task_id, self)
        dialog.exported.connect(lambda paths: self._set_status(f"已导出 {len(paths)} 个文件。"))
        dialog.exec()
        if dialog.outputs:
            self.toast.emit(f"已导出 {len(dialog.outputs)} 个文件")

    def _set_status(self, message: str) -> None:
        self.status_label.setText(message)

    def _theme_changed(self, tokens: ThemeTokens) -> None:
        self._tokens = tokens
        self._apply_search(self.search_edit.text())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_compact_layout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_compact_layout()

    def _update_compact_layout(self) -> None:
        compact = self.width() < 1160
        if hasattr(self, "left"):
            self.left.setVisible(not compact)
            self.source_combo.setVisible(compact)


def _time_text(segment: TranscriptSegment) -> str:
    prefix = "★ " if segment.is_highlight else ""
    return f"{prefix}{format_clock(segment.start)}"


def _location_text(evidence: Evidence) -> str:
    location = evidence.location
    if location is None:
        return ""
    parts: list[str] = []
    if location.page:
        parts.append(f"第 {location.page} 页")
    if location.paragraph:
        parts.append(f"第 {location.paragraph} 段")
    if location.line:
        parts.append(f"第 {location.line} 行")
    if location.json_path:
        parts.append(location.json_path)
    return " · ".join(parts)
