"""Desktop application entry point and frozen transcription worker dispatch."""

from __future__ import annotations

import multiprocessing
import sys
import traceback

from video_text_app import APP_DISPLAY_NAME, __version__
from video_text_app.application.task_service import AppContext, TaskService
from video_text_app.config import load_settings_and_paths
from video_text_app.logging_config import configure_logging, get_logger
from video_text_app.ui.theme.icons import app_icon
from video_text_app.ui.theme.theme import apply_initial_theme

logger = get_logger(__name__)


def _run_transcription_worker(argv: list[str]) -> int:
    from video_text_app.workers.transcribe_worker import main as worker_main

    return worker_main(argv)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--transcribe-worker" in args:
        index = args.index("--transcribe-worker")
        return _run_transcription_worker(args[index + 1 :])
    if args and args[0] in {"--version", "-V"}:
        print(f"{APP_DISPLAY_NAME} {__version__}")
        return 0

    try:
        multiprocessing.freeze_support()
    except Exception:
        pass

    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv if argv is None else [sys.argv[0], *args])
    app.setApplicationName(APP_DISPLAY_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setOrganizationName("AIVideoText")
    app.setOrganizationDomain("ai-video-text.local")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(True)

    settings, paths, store = load_settings_and_paths()
    configure_logging(paths.logs, settings.log_level, console=False)
    theme = apply_initial_theme(app, settings.theme)
    app.setWindowIcon(app_icon(theme.resolved))

    def handle_uncaught(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        logger.error(
            "Unhandled UI exception",
            exc_info=(exc_type, exc_value, exc_tb),
            extra={"event": "unhandled_ui_exception"},
        )
        try:
            QMessageBox.critical(
                None,
                "发生未预期错误",
                "界面发生未预期错误。诊断信息已写入日志目录：\n"
                f"{paths.logs}\n\n{exc_type.__name__}: {exc_value}",
            )
        except Exception:
            traceback.print_exception(exc_type, exc_value, exc_tb)

    sys.excepthook = handle_uncaught

    try:
        service = TaskService(settings=settings, paths=paths)
    except Exception as exc:
        logger.exception("Could not initialize application service")
        QMessageBox.critical(
            None,
            "无法启动 AI Video Text",
            f"应用服务初始化失败：{exc}\n\n日志目录：{paths.logs}",
        )
        return 1
    context = AppContext(
        settings=settings,
        paths=paths,
        settings_store=store,
        service=service,
    )
    from video_text_app.ui.main_window_simple import SimpleMainWindow

    window = SimpleMainWindow(context, theme)
    window.show()
    code = app.exec()
    try:
        service.shutdown(wait_seconds=1.0)
    except Exception:
        pass
    return code


if __name__ == "__main__":
    raise SystemExit(main())
