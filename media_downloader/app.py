"""Application bootstrap: runtime flags, logging and the single-instance guard."""

from __future__ import annotations

import logging
import os
import sys
import traceback

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from .config import APP_NAME, APP_SLUG, APP_VERSION, AUTHOR, LOG_DIR, Settings
from .core.utils import extract_urls, normalize_url
from .i18n import set_language
from .icons import logo_icon
from .theme import build_qss, get_palette, load_fonts
from .ui.main_window import MainWindow

INSTANCE_KEY = f"{APP_SLUG}-single-instance"
LOGGER = logging.getLogger("media_downloader")


def _configure_runtime(argv: list[str]) -> None:
    """Prepare Chromium and HiDPI flags before Qt is instantiated."""
    os.environ.setdefault(
        "QTWEBENGINE_CHROMIUM_FLAGS",
        "--disable-gpu --no-sandbox --disable-software-rasterizer",
    )
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    for flag in ("--disable-gpu", "--no-sandbox"):
        if flag not in argv:
            argv.append(flag)
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)


def _configure_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=str(LOG_DIR / "app.log"),
        filemode="a",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        encoding="utf-8",
    )
    logging.getLogger("urllib3").setLevel(logging.WARNING)

    def handle_exception(exc_type, exc, tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        LOGGER.error(
            "Unhandled exception:\n%s",
            "".join(traceback.format_exception(exc_type, exc, tb)),
        )
        traceback.print_exception(exc_type, exc, tb)

    sys.excepthook = handle_exception


def _cli_target(argv: list[str]) -> str:
    """Return the first usable URL passed on the command line."""
    candidates: list[str] = []
    for index, arg in enumerate(argv[1:]):
        if arg == "--url" and index + 2 < len(argv):
            candidates.append(argv[index + 2])
        elif not arg.startswith("-"):
            candidates.append(arg)
    for candidate in candidates:
        urls = extract_urls(candidate)
        if urls:
            return urls[0]
        normalized = normalize_url(candidate)
        if normalized:
            return normalized
    return ""


def _send_to_primary(target: str) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_KEY)
    if not socket.waitForConnected(350):
        return False
    socket.write((target or "SHOW").encode("utf-8"))
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def _listen() -> QLocalServer | None:
    server = QLocalServer()
    if server.listen(INSTANCE_KEY):
        return server
    # A crashed instance can leave a stale pipe behind. Try once more after
    # clearing it; a live primary was already ruled out by _send_to_primary.
    QLocalServer.removeServer(INSTANCE_KEY)
    if server.listen(INSTANCE_KEY):
        return server
    return None


def _attach_server(server: QLocalServer, window: MainWindow) -> None:
    def handle_connection() -> None:
        connection = server.nextPendingConnection()
        if connection is None:
            return
        state = {"text": "", "done": False}

        def read_available() -> None:
            state["text"] += bytes(connection.readAll()).decode("utf-8", "ignore")

        def finish() -> None:
            if state["done"]:
                return
            state["done"] = True
            window.handle_external_message(state["text"].strip())
            connection.deleteLater()

        connection.readyRead.connect(read_available)
        connection.disconnected.connect(finish)
        QTimer.singleShot(700, finish)

    server.newConnection.connect(handle_connection)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    _configure_runtime(args)
    _configure_logging()

    app = QApplication(args)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(AUTHOR)
    app.setOrganizationDomain("bt2.studio")
    app.setStyle("Fusion")
    app.setWindowIcon(logo_icon())
    app.setQuitOnLastWindowClosed(True)

    settings = Settings.load()
    set_language(settings.language)
    load_fonts()
    palette = get_palette(settings.theme)
    app.setStyleSheet(build_qss(palette))

    target = _cli_target(args)
    if _send_to_primary(target):
        LOGGER.info("Forwarded launch to the running instance: %s", target or "SHOW")
        return 0

    server = _listen()
    window = MainWindow(settings, palette, target)
    if server is not None:
        _attach_server(server, window)

    window.show()
    LOGGER.info("Started %s %s (%s)", APP_NAME, APP_VERSION, settings.language)
    try:
        code = app.exec()
    finally:
        if server is not None:
            server.close()
        LOGGER.info("Stopped %s", APP_NAME)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
