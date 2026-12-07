"""Frameless application shell that wires every page and service together."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_NAME, Settings
from ..core.analyzer import Analyzer
from ..core.downloader import DownloadManager
from ..core.models import DownloadJob, HistoryEntry, MediaItem, VideoFormat, VideoInfo
from ..core.store import HistoryStore, RecentStore
from ..core.utils import (
    extract_urls,
    normalize_url,
    open_path,
    reveal_in_explorer,
)
from ..i18n import set_language, tr
from ..icons import icon, icon_pixmap, logo_icon
from ..theme import Palette, body_font, build_qss, display_font, get_palette
from .components import Toast, label, repolish
from .home import HomePage
from .library_page import LibraryPage
from .preview import ConfirmDialog, PreviewDialog, WebPreviewDialog
from .queue_page import QueuePage
from .settings_page import SettingsPage
from .sidebar import Sidebar
from .topbar import TopBar

PAGE_META: dict[str, tuple[str, str]] = {
    "home": ("top.home.title", "top.home.subtitle"),
    "library": ("top.library.title", "top.library.subtitle"),
    "queue": ("top.queue.title", "top.queue.subtitle"),
    "settings": ("top.settings.title", "top.settings.subtitle"),
}

ACTIVE_STATUSES = {"queued", "downloading", "processing"}


class _ResizeHandle(QWidget):
    """Thin invisible strip that starts a native window resize."""

    def __init__(self, edges: Qt.Edge, cursor: Qt.CursorShape, parent: QWidget):
        super().__init__(parent)
        self._edges = edges
        self.setCursor(cursor)
        self.setStyleSheet("background: transparent;")
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemResize(self._edges)
                event.accept()
                return
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    """The complete Media Downloader BT2 desktop experience."""

    def __init__(
        self,
        settings: Settings,
        palette: Palette,
        initial_url: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.settings = settings
        self._palette = palette
        self._initial_url = initial_url
        self._page_key = "home"
        self._quitting = False
        self._shown_once = False
        self._restore_maximized = bool(getattr(settings, "window_maximized", False))
        self._hide_hint_shown = False
        self._shortcuts: list[QShortcut] = []
        self._handles: list[tuple[_ResizeHandle, str]] = []
        self._pages: dict[str, QWidget] = {}
        self._tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._tray_show_action: QAction | None = None
        self._tray_quit_action: QAction | None = None
        self._last_clipboard = ""

        self.setObjectName("AppWindow")
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(logo_icon())
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.setMinimumSize(1040, 700)

        self._build_shell()
        self._build_services()
        self._build_pages()
        self._build_overlays()
        self._build_handles()
        self._build_tray()
        self._connect_signals()
        self._build_shortcuts()
        self._restore_window()
        self._setup_clipboard()
        self._apply_language()
        self._update_badges()

        if self._initial_url:
            QTimer.singleShot(420, lambda: self._analyze_external(self._initial_url))
        QTimer.singleShot(0, self._sync_maximized)

    # ------------------------------------------------------------------ build
    def _build_shell(self) -> None:
        self._root = QFrame()
        self._root.setObjectName("RootFrame")
        self._root.setProperty("maximized", "false")
        root_layout = QHBoxLayout(self._root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.setCentralWidget(self._root)

        self.sidebar = Sidebar(self._palette, self._root)
        root_layout.addWidget(self.sidebar)

        right = QWidget(self._root)
        right.setObjectName("ContentHost")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.topbar = TopBar(self._palette, right)
        right_layout.addWidget(self.topbar)

        self.stack = QStackedWidget(right)
        self.stack.setObjectName("ContentArea")
        right_layout.addWidget(self.stack, 1)
        root_layout.addWidget(right, 1)

    def _build_services(self) -> None:
        self.analyzer = Analyzer(self.settings, self)
        self.downloader = DownloadManager(self.settings, self)
        self.history = HistoryStore(self)
        self.recent = RecentStore(self)

    def _build_pages(self) -> None:
        self.home = HomePage(self.settings, self._palette, self.stack)
        self.library = LibraryPage(self.history, self._palette, self.stack)
        self.library.set_download_dir(str(self.settings.download_path))
        self.queue_page = QueuePage(self.downloader, self._palette, self.stack)
        self.settings_page = SettingsPage(self.settings, self._palette, self.stack)

        self._pages = {
            "home": self.home,
            "library": self.library,
            "queue": self.queue_page,
            "settings": self.settings_page,
        }
        for key in ("home", "library", "queue", "settings"):
            self.stack.addWidget(self._pages[key])
        self._navigate("home", announce=False)

    def _build_overlays(self) -> None:
        self.toast = Toast(self._palette, self._root)

        self._drop_overlay = QFrame(self._root)
        self._drop_overlay.setObjectName("DropOverlay")
        self._drop_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        drop_layout = QVBoxLayout(self._drop_overlay)
        drop_layout.setContentsMargins(36, 36, 36, 36)
        drop_layout.setSpacing(10)
        drop_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_icon = QLabel()
        self._drop_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_title = label(tr("drop.title"), "h1", parent=self._drop_overlay)
        self._drop_title.setFont(display_font(25, 700))
        self._drop_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._drop_desc = label(tr("drop.desc"), "body", parent=self._drop_overlay)
        self._drop_desc.setFont(body_font(13))
        self._drop_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_layout.addWidget(self._drop_icon)
        drop_layout.addWidget(self._drop_title)
        drop_layout.addWidget(self._drop_desc)
        self._drop_overlay.hide()
        self._style_overlay()

    def _build_handles(self) -> None:
        specs = (
            ("left", Qt.Edge.LeftEdge, Qt.CursorShape.SizeHorCursor),
            ("right", Qt.Edge.RightEdge, Qt.CursorShape.SizeHorCursor),
            ("top", Qt.Edge.TopEdge, Qt.CursorShape.SizeVerCursor),
            ("bottom", Qt.Edge.BottomEdge, Qt.CursorShape.SizeVerCursor),
            (
                "tl",
                Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
                Qt.CursorShape.SizeFDiagCursor,
            ),
            (
                "tr",
                Qt.Edge.RightEdge | Qt.Edge.TopEdge,
                Qt.CursorShape.SizeBDiagCursor,
            ),
            (
                "bl",
                Qt.Edge.LeftEdge | Qt.Edge.BottomEdge,
                Qt.CursorShape.SizeBDiagCursor,
            ),
            (
                "br",
                Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
                Qt.CursorShape.SizeFDiagCursor,
            ),
        )
        for key, edges, cursor in specs:
            handle = _ResizeHandle(edges, cursor, self)
            handle.raise_()
            self._handles.append((handle, key))
        self._layout_handles()

    def _build_tray(self) -> None:
        self._tray_menu = QMenu(self)
        self._tray_show_action = self._tray_menu.addAction(tr("tray.show"))
        self._tray_show_action.setIcon(icon("home", self._palette.accent_glow, 16))
        self._tray_show_action.triggered.connect(self._show_from_tray)
        self._tray_menu.addSeparator()
        self._tray_quit_action = self._tray_menu.addAction(tr("tray.quit"))
        self._tray_quit_action.setIcon(icon("x", self._palette.danger, 16))
        self._tray_quit_action.triggered.connect(self._quit)

        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self._tray = QSystemTrayIcon(logo_icon(), self)
        self._tray.setToolTip(tr("tray.tooltip"))
        self._tray.setContextMenu(self._tray_menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _build_shortcuts(self) -> None:
        bindings = (
            ("Ctrl+L", self._focus_url),
            ("Ctrl+1", lambda: self._navigate("home")),
            ("Ctrl+2", lambda: self._navigate("library")),
            ("Ctrl+3", lambda: self._navigate("queue")),
            ("Ctrl+4", lambda: self._navigate("settings")),
            ("Ctrl+,", lambda: self._navigate("settings")),
            ("Ctrl+Shift+T", self._toggle_theme),
            ("Ctrl+Shift+L", self._toggle_language),
            ("F5", self._reanalyze),
            ("F11", self._toggle_maximize),
            ("Ctrl+Q", self._quit),
        )
        for sequence, callback in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

    # ----------------------------------------------------------------- wiring
    def _connect_signals(self) -> None:
        self.sidebar.navigate.connect(self._navigate)
        self.sidebar.language_toggle.connect(self._toggle_language)
        self.sidebar.theme_toggle.connect(self._toggle_theme)

        self.topbar.clipboard_toggled.connect(self._on_clipboard_toggled)
        self.topbar.theme_toggle.connect(self._toggle_theme)
        self.topbar.minimize_requested.connect(self.showMinimized)
        self.topbar.maximize_requested.connect(self._toggle_maximize)
        self.topbar.close_requested.connect(self.close)

        self.home.analyze_requested.connect(self._start_analysis)
        self.home.retry_deep_requested.connect(
            lambda url: self._start_analysis(url, True)
        )
        self.home.media_download_requested.connect(self._queue_media)
        self.home.video_download_requested.connect(self._queue_video)
        self.home.open_source_requested.connect(self._open_source)
        self.home.preview_requested.connect(self._show_preview)
        self.home.video_page_preview_requested.connect(self._show_video_page_preview)
        self.home.copy_requested.connect(self._copy_url)
        self.home.notify.connect(self._toast)
        self.home.smart_browser_changed.connect(self._on_smart_browser_changed)
        self.home.recent_clear_requested.connect(self._clear_recent)

        self.queue_page.open_downloader.connect(self._open_downloader)
        self.queue_page.open_folder.connect(self._open_queue_path)

        self.library.open_requested.connect(self._open_history_file)
        self.library.folder_requested.connect(self._reveal_history_file)
        self.library.source_requested.connect(self._open_history_source)
        self.library.remove_requested.connect(self._remove_history)
        self.library.clear_requested.connect(self._clear_history)
        self.library.open_folder.connect(self._open_folder)

        self.settings_page.changed.connect(self._on_settings_changed)
        self.settings_page.language_changed.connect(self._on_language_setting)
        self.settings_page.theme_changed.connect(self._on_theme_setting)
        self.settings_page.reset_requested.connect(self._reset_settings)
        self.settings_page.open_path.connect(self._open_any_path)
        self.settings_page.toast.connect(self._toast)

        self.analyzer.progress.connect(self._on_analysis_progress)
        self.analyzer.finished.connect(self._on_analysis_finished)
        self.analyzer.failed.connect(self._on_analysis_failed)

        self.downloader.job_added.connect(self._on_job_added)
        self.downloader.job_finished.connect(self._on_job_finished)
        self.downloader.job_removed.connect(lambda _id: self._update_badges())
        self.downloader.active_changed.connect(self._on_active_changed)
        self.downloader.message.connect(self._toast)

        self.history.changed.connect(self._update_badges)
        self.recent.changed.connect(self._refresh_recent)
        self.home.set_recent(self.recent.urls)

    # ---------------------------------------------------------------- window
    def _restore_window(self) -> None:
        screen = QGuiApplication.primaryScreen()
        available = (
            screen.availableGeometry() if screen is not None else QRect(0, 0, 1440, 900)
        )
        width = max(self.minimumWidth(), min(int(self.settings.window_width), available.width()))
        height = max(
            self.minimumHeight(), min(int(self.settings.window_height), available.height())
        )
        self.resize(width, height)
        self.move(
            available.x() + max(0, (available.width() - width) // 2),
            available.y() + max(0, (available.height() - height) // 2),
        )

    def _save_window_state(self) -> None:
        geometry = self.normalGeometry() if self.isMaximized() else self.geometry()
        if geometry.width() >= self.minimumWidth():
            self.settings.window_width = geometry.width()
        if geometry.height() >= self.minimumHeight():
            self.settings.window_height = geometry.height()
        self.settings.window_maximized = self.isMaximized()
        self.settings.save()

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _sync_maximized(self) -> None:
        maximized = self.isMaximized()
        state = "true" if maximized else "false"
        if self._root.property("maximized") != state:
            self._root.setProperty("maximized", state)
            repolish(self._root)
        if self.sidebar.property("maximized") != state:
            self.sidebar.setProperty("maximized", state)
            repolish(self.sidebar)
        self.topbar.set_maximized(maximized)
        self._layout_handles()

    def _layout_handles(self) -> None:
        width, height = self.width(), self.height()
        thickness, corner = 6, 12
        rects = {
            "left": QRect(0, corner, thickness, max(0, height - corner * 2)),
            "right": QRect(
                width - thickness, corner, thickness, max(0, height - corner * 2)
            ),
            "top": QRect(corner, 0, max(0, width - corner * 2), thickness),
            "bottom": QRect(
                corner, height - thickness, max(0, width - corner * 2), thickness
            ),
            "tl": QRect(0, 0, corner, corner),
            "tr": QRect(width - corner, 0, corner, corner),
            "bl": QRect(0, height - corner, corner, corner),
            "br": QRect(width - corner, height - corner, corner, corner),
        }
        visible = not self.isMaximized() and not self.isFullScreen()
        for handle, key in self._handles:
            handle.setGeometry(rects[key])
            handle.setVisible(visible)
            if visible:
                handle.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_handles()
        if hasattr(self, "_drop_overlay"):
            self._drop_overlay.setGeometry(self._root.rect())
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast._place()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_root"):
            QTimer.singleShot(0, self._sync_maximized)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._shown_once:
            self._shown_once = True
            if self._restore_maximized:
                self._restore_maximized = False
                QTimer.singleShot(0, self.showMaximized)

    def closeEvent(self, event) -> None:
        if not self._quitting and self._tray is not None and self.settings.minimize_to_tray:
            self._save_window_state()
            self.hide()
            event.ignore()
            if not self._hide_hint_shown:
                self._hide_hint_shown = True
                pending = sum(
                    1 for job in self.downloader.jobs.values() if job.status in ACTIVE_STATUSES
                )
                self._tray.showMessage(
                    APP_NAME,
                    tr("tray.active", n=pending) if pending else tr("tray.tooltip"),
                    QSystemTrayIcon.MessageIcon.Information,
                    3500,
                )
            return
        if not self._quitting and self.downloader.active_count > 0:
            if not self._confirm_quit():
                event.ignore()
                return
        self._quitting = True
        self._shutdown()
        event.accept()

    def _confirm_quit(self) -> bool:
        return ConfirmDialog.ask(
            self,
            self._palette,
            tr("quit.title"),
            tr("quit.desc"),
            confirm_text=tr("quit.ok"),
            cancel_text=tr("quit.stay"),
            danger=True,
        )

    def _quit(self) -> None:
        if self.downloader.active_count > 0 and not self._quitting:
            if not self._confirm_quit():
                return
        self._quitting = True
        self.close()

    def _shutdown(self) -> None:
        self._save_window_state()
        if hasattr(self, "_clipboard_timer"):
            self._clipboard_timer.stop()
        self.analyzer.cleanup()
        self.downloader.shutdown()
        if self._tray is not None:
            self._tray.hide()

    def _show_from_tray(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._show_from_tray()

    # --------------------------------------------------------------- navigation
    def _navigate(self, key: str, announce: bool = True) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self._page_key = key
        self.stack.setCurrentWidget(page)
        self.sidebar.set_active(key)
        title_key, subtitle_key = PAGE_META[key]
        self.topbar.set_page_keys(title_key, subtitle_key)
        if announce:
            if key == "library":
                self.library.refresh()
            elif key == "queue":
                self.queue_page.refresh()

    def _focus_url(self) -> None:
        self._navigate("home")
        self.home.focus_url()

    def _open_downloader(self) -> None:
        self._navigate("home")
        self.home.focus_url()

    def _reanalyze(self) -> None:
        url = self.home.current_url()
        if url:
            self._navigate("home")
            self.home.analyze_url(url)

    # --------------------------------------------------------------- language
    def _toggle_language(self) -> None:
        self.settings.language = "km" if self.settings.language == "en" else "en"
        self.settings.save()
        QTimer.singleShot(0, self._apply_language)

    def _on_language_setting(self, value: str) -> None:
        self.settings.language = value if value in {"en", "km"} else "en"
        self.settings.save()
        QTimer.singleShot(0, self._apply_language)

    def _apply_language(self) -> None:
        set_language(self.settings.language)
        self.sidebar.retranslate()
        self.topbar.set_page_keys(*PAGE_META[self._page_key])
        self.topbar.retranslate()
        self.home.retranslate()
        self.library.retranslate()
        self.queue_page.retranslate()
        self.settings_page.retranslate()
        self._drop_title.setText(tr("drop.title"))
        self._drop_desc.setText(tr("drop.desc"))
        self.setWindowTitle(APP_NAME)
        self._retranslate_tray()

    def _retranslate_tray(self) -> None:
        if self._tray_show_action is not None:
            self._tray_show_action.setText(tr("tray.show"))
        if self._tray_quit_action is not None:
            self._tray_quit_action.setText(tr("tray.quit"))
        if self._tray is not None:
            self._tray.setToolTip(tr("tray.tooltip"))

    # ------------------------------------------------------------------ theme
    def _toggle_theme(self) -> None:
        self._set_theme("light" if self.settings.theme == "dark" else "dark")

    def _on_theme_setting(self, value: str) -> None:
        self._set_theme(value if value in {"dark", "light"} else "dark")

    def _set_theme(self, name: str) -> None:
        self.settings.theme = name
        self.settings.save()
        QTimer.singleShot(0, self._apply_theme)

    def _apply_theme(self) -> None:
        palette = get_palette(self.settings.theme)
        self._palette = palette
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(palette))
        for widget in (
            self.sidebar,
            self.topbar,
            self.home,
            self.library,
            self.queue_page,
            self.settings_page,
        ):
            widget.set_palette(palette)
        self.toast.set_palette(palette)
        self._style_overlay()
        if self._tray_show_action is not None:
            self._tray_show_action.setIcon(icon("home", palette.accent_glow, 16))
        if self._tray_quit_action is not None:
            self._tray_quit_action.setIcon(icon("x", palette.danger, 16))
        repolish(self._root)
        self._sync_maximized()

    def _style_overlay(self) -> None:
        self._drop_icon.setPixmap(icon_pixmap("download-cloud", self._palette.accent_glow, 46))
        self._drop_title.setStyleSheet(f"color: {self._palette.text};")
        self._drop_desc.setStyleSheet(f"color: {self._palette.text_dim};")

    # -------------------------------------------------------------- clipboard
    def _setup_clipboard(self) -> None:
        self._last_clipboard = (QGuiApplication.clipboard().text() or "").strip()
        self._clipboard_timer = QTimer(self)
        self._clipboard_timer.setInterval(1100)
        self._clipboard_timer.timeout.connect(self._poll_clipboard)
        self._sync_clipboard_timer()

    def _sync_clipboard_timer(self) -> None:
        if self.settings.clipboard_watch:
            if not self._clipboard_timer.isActive():
                self._clipboard_timer.start()
        else:
            self._clipboard_timer.stop()

    def _on_clipboard_toggled(self, enabled: bool) -> None:
        self.settings.clipboard_watch = bool(enabled)
        self.settings.save()
        self.topbar.set_clipboard_enabled(enabled)
        self._sync_clipboard_timer()
        self._toast(tr("nav.clipboard_on") if enabled else tr("nav.clipboard_off"), "info")

    def _poll_clipboard(self) -> None:
        if not self.settings.clipboard_watch:
            return
        text = (QGuiApplication.clipboard().text() or "").strip()
        if not text or text == self._last_clipboard:
            return
        self._last_clipboard = text
        urls = extract_urls(text)
        if not urls:
            return
        url = urls[0]
        self._toast(
            tr("toast.clipboard"),
            "info",
            tr("toast.clipboard_action"),
            lambda target=url: self._clipboard_analyze(target),
            7000,
        )

    def _clipboard_analyze(self, url: str) -> None:
        self._navigate("home")
        self.home.analyze_url(url)

    # ---------------------------------------------------------------- analysis
    def _analyze_external(self, text: str) -> None:
        urls = extract_urls(text)
        url = urls[0] if urls else normalize_url(text)
        if not url:
            return
        self._show_from_tray()
        self._navigate("home")
        self.home.analyze_url(url)

    def handle_external_message(self, text: str) -> None:
        """Handle a link forwarded by a second instance of the app."""
        self._show_from_tray()
        if text.strip():
            self._analyze_external(text)

    def _start_analysis(self, url: str, deep: bool) -> None:
        self._navigate("home")
        if self.home.current_url() != url:
            self.home.set_url(url)
        self.home.show_loading()
        self.analyzer.analyze(url, deep)

    def _on_analysis_progress(self, stage: str) -> None:
        self.home.set_loading_stage(stage)

    def _on_analysis_finished(self, result) -> None:
        self.recent.add(result.final_url or result.url)
        self._navigate("home", announce=False)
        self.home.show_result(result)

    def _on_analysis_failed(self, message: str, code: str) -> None:
        hint = self._failure_hint(message, code)
        url = self.home.current_url()
        self._navigate("home", announce=False)
        self.home.show_error(tr("home.error.title"), hint, url, allow_deep=True)
        self._toast(tr("toast.analysis_failed"), "error")

    @staticmethod
    def _failure_hint(message: str, code: str) -> str:
        for candidate in (code, message):
            key = (candidate or "").strip()
            if not key:
                continue
            if key == "home.error.title":
                return tr("home.error.hint")
            if key == "home.no_media":
                return tr("home.no_media_hint")
            if key.startswith(("error.", "toast.", "home.")):
                localized = tr(key)
                if localized != key:
                    return localized
        if message and not message.startswith(("error.", "toast.", "home.")):
            return message
        return tr("home.error.hint")

    def _refresh_recent(self) -> None:
        self.home.set_recent(self.recent.urls)

    def _clear_recent(self) -> None:
        self.recent.clear()

    def _on_smart_browser_changed(self, enabled: bool) -> None:
        self.settings.smart_browser = bool(enabled)
        self.settings.save()
        QTimer.singleShot(0, self.settings_page.reload)

    # ---------------------------------------------------------------- downloads
    def _queue_media(self, payload) -> None:
        items = payload if isinstance(payload, list) else [payload]
        items = [item for item in items if isinstance(item, MediaItem)]
        if not items:
            self._toast(tr("toast.no_selection"), "info")
            return
        page_url = ""
        result = self.home.current_result()
        if result is not None:
            page_url = result.final_url or result.url
        created = self.downloader.add_media(items, page_url)
        if not created:
            self._toast(tr("toast.already_downloading"), "info")
            return
        message = (
            tr("toast.started_many", n=len(created))
            if len(created) > 1
            else tr("toast.started")
        )
        self._toast(
            message,
            "success",
            tr("nav.queue"),
            lambda: self._navigate("queue"),
        )

    def _queue_video(
        self,
        info: VideoInfo,
        fmt: VideoFormat,
        audio_only: bool,
        page_url: str,
    ) -> None:
        job_id = self.downloader.add_video(info, fmt, audio_only, page_url)
        if job_id is None:
            self._toast(tr("toast.already_downloading"), "info")
            return
        self._toast(
            tr("toast.started"),
            "success",
            tr("nav.queue"),
            lambda: self._navigate("queue"),
        )

    def _on_job_added(self, job: DownloadJob) -> None:
        self._update_badges()

    def _on_job_finished(self, job: DownloadJob) -> None:
        self._update_badges()
        if job.status in {"done", "error"}:
            self.history.add_job(job)
        if job.status == "done":
            message = tr("queue.done_toast")
            self._toast(
                message,
                "success",
                tr("queue.open_file"),
                lambda path=job.file_path: self._open_file(path),
            )
            if self.settings.open_folder_when_done and job.file_path:
                reveal_in_explorer(job.file_path)
            self._notify_tray(message)
        elif job.status == "error":
            message = f"{tr('queue.error_toast')} · {job.error}" if job.error else tr(
                "queue.error_toast"
            )
            self._toast(message, "error")
            self._notify_tray(message)
        elif job.status == "cancelled":
            self._toast(tr("queue.cancelled_toast"), "info")

    def _notify_tray(self, message: str) -> None:
        if self._tray is not None and not self.isVisible():
            self._tray.showMessage(
                APP_NAME, message, QSystemTrayIcon.MessageIcon.Information, 4200
            )

    def _on_active_changed(self, count: int) -> None:
        self._update_badges()
        if self._tray is not None:
            self._tray.setToolTip(
                tr("tray.active", n=count) if count else tr("tray.tooltip")
            )

    def _update_badges(self) -> None:
        pending = sum(
            1 for job in self.downloader.jobs.values() if job.status in ACTIVE_STATUSES
        )
        self.sidebar.set_badges(pending, len(self.history.entries))

    # ---------------------------------------------------------------- previews
    def _show_preview(self, item: MediaItem) -> None:
        dialog = PreviewDialog(item, self._palette, self)
        dialog.download_requested.connect(lambda media: self._queue_media([media]))
        dialog.open_source_requested.connect(self._open_source)
        dialog.exec()

    def _show_video_page_preview(self, url: str) -> None:
        WebPreviewDialog(url, self._palette, self).exec()

    def _copy_url(self, url: str) -> None:
        if not url:
            return
        QGuiApplication.clipboard().setText(url)
        self._last_clipboard = url
        self._toast(tr("toast.copied_media"), "info")

    def _open_source(self, url: str) -> None:
        if not url:
            return
        if not QDesktopServices.openUrl(QUrl(url)):
            self._toast(tr("toast.open_failed"), "error")

    # ------------------------------------------------------------------ library
    def _open_history_file(self, entry: HistoryEntry) -> None:
        self._open_file(entry.path)

    def _reveal_history_file(self, entry: HistoryEntry) -> None:
        if not entry.path or not Path(entry.path).exists():
            self._toast(tr("history.missing"), "error")
            return
        if not reveal_in_explorer(entry.path):
            self._toast(tr("toast.open_failed"), "error")

    def _open_history_source(self, entry: HistoryEntry) -> None:
        self._open_source(entry.page_url or entry.source_url)

    def _remove_history(self, entry_id: str) -> None:
        self.history.remove(entry_id)
        self._toast(tr("history.removed"), "info")

    def _clear_history(self) -> None:
        if not ConfirmDialog.ask(
            self,
            self._palette,
            tr("history.clear_confirm.title"),
            tr("history.clear_confirm.desc"),
            confirm_text=tr("history.clear"),
            danger=True,
        ):
            return
        self.history.clear()
        self._toast(tr("history.cleared"), "success")

    def _open_file(self, path: str) -> None:
        if not path or not Path(path).exists():
            self._toast(tr("queue.file_missing"), "error")
            return
        if not open_path(path):
            self._toast(tr("toast.open_failed"), "error")

    def _open_queue_path(self, path: str) -> None:
        target = Path(path) if path else self.settings.download_path
        if target.exists() and target.is_file():
            self._open_file(str(target))
        else:
            self._open_folder(str(target))

    def _open_folder(self, path: str) -> None:
        target = Path(path) if path else self.settings.download_path
        if not target.exists():
            self._toast(tr("toast.folder_missing"), "error")
            return
        if not open_path(target):
            self._toast(tr("toast.open_failed"), "error")

    def _open_any_path(self, path: str) -> None:
        if not path:
            return
        target = Path(path)
        if not target.exists():
            self._toast(tr("toast.folder_missing"), "error")
            return
        if not open_path(target):
            self._toast(tr("toast.open_failed"), "error")

    # ---------------------------------------------------------------- settings
    def _on_settings_changed(self) -> None:
        self.settings.save()
        self.downloader.refresh_scheduling()
        self.library.set_download_dir(str(self.settings.download_path))
        self.home.set_smart_browser(self.settings.smart_browser)
        self.topbar.set_clipboard_enabled(self.settings.clipboard_watch)
        self._sync_clipboard_timer()

    def _reset_settings(self) -> None:
        if not ConfirmDialog.ask(
            self,
            self._palette,
            tr("settings.reset_confirm.title"),
            tr("settings.reset_confirm.desc"),
            confirm_text=tr("settings.reset"),
            danger=True,
        ):
            return
        width = self.settings.window_width
        height = self.settings.window_height
        maximized = self.settings.window_maximized
        defaults = Settings()
        for name in Settings.__dataclass_fields__:
            setattr(self.settings, name, getattr(defaults, name))
        self.settings.window_width = width
        self.settings.window_height = height
        self.settings.window_maximized = maximized
        self.settings.save()
        self.home.set_smart_browser(self.settings.smart_browser)
        self.topbar.set_clipboard_enabled(self.settings.clipboard_watch)
        self.library.set_download_dir(str(self.settings.download_path))
        self.downloader.refresh_scheduling()
        self._sync_clipboard_timer()
        QTimer.singleShot(0, self._apply_theme)
        QTimer.singleShot(0, self._apply_language)
        self._toast(tr("settings.reset_done"), "success")

    # -------------------------------------------------------------------- misc
    def _toast(
        self,
        message: str,
        level: str = "info",
        action_text: str = "",
        callback=None,
        duration: int = 4200,
    ) -> None:
        self.toast.show_toast(message, level, action_text, callback, duration)

    # ---------------------------------------------------------------- drag/drop
    @staticmethod
    def _mime_urls(mime) -> list[str]:
        urls = extract_urls(mime.text() or "")
        if urls:
            return urls
        if mime.hasUrls():
            for qurl in mime.urls():
                if qurl.isLocalFile():
                    continue
                normalized = normalize_url(qurl.toString())
                if normalized:
                    urls.append(normalized)
        return urls

    def dragEnterEvent(self, event) -> None:
        if self._mime_urls(event.mimeData()):
            self._drop_overlay.setGeometry(self._root.rect())
            self._drop_overlay.raise_()
            self._drop_overlay.show()
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if self._mime_urls(event.mimeData()):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self._drop_overlay.hide()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self._drop_overlay.hide()
        urls = self._mime_urls(event.mimeData())
        if not urls:
            self._toast(tr("toast.url_invalid"), "error")
            event.ignore()
            return
        event.acceptProposedAction()
        self._navigate("home")
        self.home.analyze_url(urls[0])
