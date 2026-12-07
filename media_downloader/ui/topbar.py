"""Window title bar with page context and window controls."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..icons import icon
from ..theme import Palette, body_font, display_font
from .components import IconButton, add_shadow, label, set_cursor


class TopBar(QFrame):
    clipboard_toggled = Signal(bool)
    theme_toggle = Signal()
    minimize_requested = Signal()
    maximize_requested = Signal()
    close_requested = Signal()

    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setObjectName("TopBar")
        self.setFixedHeight(72)
        self._clipboard = True

        layout = QHBoxLayout(self)
        layout.setContentsMargins(28, 10, 16, 8)
        layout.setSpacing(8)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        self._title = label("Media Downloader", "h2", parent=self)
        self._title.setFont(display_font(18, 700))
        self._subtitle = label("Paste once. Get every format.", "small", parent=self)
        self._subtitle.setFont(body_font(10))
        titles.addWidget(self._title)
        titles.addWidget(self._subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)

        self._clipboard_button = QPushButton()
        self._clipboard_button.setObjectName("Chip")
        self._clipboard_button.setCheckable(True)
        self._clipboard_button.setFixedHeight(29)
        self._clipboard_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clipboard_button.toggled.connect(self._on_clipboard)
        layout.addWidget(self._clipboard_button)

        self._theme_button = IconButton(
            "moon" if palette.name == "dark" else "sun",
            palette,
            "text_dim",
            size=17,
            button_size=32,
            tooltip=tr("nav.toggle_theme"),
            parent=self,
        )
        self._theme_button.clicked.connect(self.theme_toggle.emit)
        layout.addWidget(self._theme_button)

        divider = QFrame()
        divider.setFixedSize(1, 22)
        divider.setStyleSheet(f"background: {palette.border}; border: none;")
        self._divider = divider
        layout.addSpacing(4)
        layout.addWidget(divider)
        layout.addSpacing(2)

        self._min = IconButton(
            "minimize", palette, "text_muted", size=15, button_size=31,
            tooltip=tr("top.window.min"), parent=self, object_name="WindowButton"
        )
        self._max = IconButton(
            "maximize", palette, "text_muted", size=14, button_size=31,
            tooltip=tr("top.window.max"), parent=self, object_name="WindowButton"
        )
        self._close = IconButton(
            "x", palette, "text_muted", size=15, button_size=31,
            tooltip=tr("top.window.close"), parent=self, object_name="CloseButton"
        )
        self._min.clicked.connect(self.minimize_requested.emit)
        self._max.clicked.connect(self.maximize_requested.emit)
        self._close.clicked.connect(self.close_requested.emit)
        layout.addWidget(self._min)
        layout.addWidget(self._max)
        layout.addWidget(self._close)

        self._page_title_key = "top.home.title"
        self._page_subtitle_key = "top.home.subtitle"
        self.set_clipboard_enabled(True)
        self._refresh_texts()

    def set_page(self, title: str, subtitle: str) -> None:
        self._page_title_key = ""
        self._page_subtitle_key = ""
        self._title.setText(title)
        self._subtitle.setText(subtitle)

    def set_page_keys(self, title_key: str, subtitle_key: str) -> None:
        self._page_title_key = title_key
        self._page_subtitle_key = subtitle_key
        self._title.setText(tr(title_key))
        self._subtitle.setText(tr(subtitle_key))

    def set_clipboard_enabled(self, enabled: bool) -> None:
        self._clipboard = enabled
        self._clipboard_button.blockSignals(True)
        self._clipboard_button.setChecked(enabled)
        self._clipboard_button.blockSignals(False)
        self._clipboard_button.setIcon(
            icon("link", self._palette.accent_glow if enabled else self._palette.text_muted, 14)
        )
        self._clipboard_button.setToolTip(
            tr("nav.clipboard_on") if enabled else tr("nav.clipboard_off")
        )
        self._refresh_clipboard_text()

    def _on_clipboard(self, enabled: bool) -> None:
        self.set_clipboard_enabled(enabled)
        self.clipboard_toggled.emit(enabled)

    def _refresh_clipboard_text(self) -> None:
        self._clipboard_button.setText(
            tr("top.clipboard_on") if self._clipboard else tr("top.clipboard")
        )

    def set_maximized(self, maximized: bool) -> None:
        self._max.set_icon_name("restore" if maximized else "maximize")
        self._max.setToolTip(
            tr("top.window.restore") if maximized else tr("top.window.max")
        )

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._clipboard_button.setIcon(
            icon("link", palette.accent_glow if self._clipboard else palette.text_muted, 14)
        )
        self._theme_button.set_palette(palette)
        self._theme_button.set_icon_name("moon" if palette.name == "dark" else "sun")
        for button in (self._min, self._max, self._close):
            button.set_palette(palette)
        self._divider.setStyleSheet(f"background: {palette.border}; border: none;")

    def retranslate(self) -> None:
        if self._page_title_key:
            self._title.setText(tr(self._page_title_key))
            self._subtitle.setText(tr(self._page_subtitle_key))
        self._theme_button.setToolTip(tr("nav.toggle_theme"))
        self._min.setToolTip(tr("top.window.min"))
        self._max.setToolTip(
            tr("top.window.restore") if self._max.icon_name == "restore" else tr("top.window.max")
        )
        self._close.setToolTip(tr("top.window.close"))
        self.set_clipboard_enabled(self._clipboard)
        self._refresh_clipboard_text()

    def _refresh_texts(self) -> None:
        self._refresh_clipboard_text()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximize_requested.emit()
            return
        super().mouseDoubleClickEvent(event)
