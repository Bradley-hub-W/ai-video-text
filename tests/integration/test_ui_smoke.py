from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from video_text_app.application.task_service import AppContext
from video_text_app.ui.main_window import MainWindow
from video_text_app.ui.pages.result_reader import ResultReaderDialog
from video_text_app.ui.theme.theme import apply_initial_theme

pytestmark = pytest.mark.gui


@pytest.fixture
def window(service, settings, paths, tmp_path, qtbot):
    store = type("Store", (), {"save": lambda self, _settings: None})()
    context = AppContext(settings=settings, paths=paths, settings_store=store, service=service)
    app = QApplication.instance() or QApplication([])
    theme = apply_initial_theme(app, "light")
    window = MainWindow(context, theme)
    qtbot.addWidget(window)
    window.resize(1440, 900)
    window.show()
    qtbot.wait(50)
    return window, theme


def test_main_window_pages(service, window, sample_video: Path, brief_txt: Path, qtbot) -> None:
    page, theme = window
    task = service.create_task(
        {
            "local_video_paths": [str(sample_video)],
            "attachment_paths": [str(brief_txt)],
            "task_instruction": "提取登录、支付和退款",
            "output_formats": ["markdown", "json"],
            "options": {"output_mode": "custom"},
        }
    )
    service.wait_for_task(task.task_id, timeout=90)
    page.set_page(1)
    page.tasks_page.refresh()
    qtbot.wait(50)
    assert page.tasks_page.table.rowCount() == 1
    page.tasks_page.table.selectRow(0)
    qtbot.wait(20)
    assert page.tasks_page.result_button.isEnabled()

    page.set_page(2)
    page.library_page.refresh()
    qtbot.wait(50)
    assert len(page.library_page._cards) == 1

    page.set_page(3)
    page.set_page(4)
    assert page.stack.currentIndex() == 4
    assert theme.resolved.name == "light"


def test_reader_search_edit_and_compact(service, window, sample_video: Path, qtbot) -> None:
    page, theme = window
    task = service.create_task(
        {
            "local_video_paths": [str(sample_video)],
            "task_instruction": "提取登录、支付和退款",
            "output_formats": ["markdown"],
            "options": {"output_mode": "custom"},
        }
    )
    finished = service.wait_for_task(task.task_id, timeout=90)
    reader = ResultReaderDialog(service, finished.task_id, theme, page)
    qtbot.addWidget(reader)
    reader.resize(1400, 880)
    reader.show()
    qtbot.wait(50)
    assert reader.table.rowCount() == 4
    reader.search_edit.setText("退款")
    qtbot.wait(20)
    visible = [row for row in range(reader.table.rowCount()) if not reader.table.isRowHidden(row)]
    assert visible
    reader.search_edit.clear()
    qtbot.wait(20)

    item = reader.table.item(1, 1)
    item.setText("登录支持邮箱。")
    qtbot.wait(20)
    refreshed = service.get_task(finished.task_id)
    assert "登录支持邮箱。" in refreshed.result.items[0].transcript.full_text

    reader.table.selectRow(1)
    reader._toggle_highlight()
    highlighted = service.get_task(finished.task_id)
    segment = next(
        seg for seg in highlighted.result.items[0].transcript.segments if seg.segment_id == "seg_2"
    )
    assert segment.is_highlight is True

    reader.resize(1000, 800)
    qtbot.wait(50)
    assert reader.left.isHidden()
    assert reader.source_combo.isVisible()
    reader.close()
