"""Left navigation rail."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import APP_VERSION
from ..i18n import current_language, tr
from ..icons import icon, icon_pixmap, logo_pixmap
from ..theme import Palette, body_font, display_font
from .components import IconButton, NavButton, label, set_cursor


class Sidebar(QFrame):
    navigate = Signal(str)
    language_toggle = Signal()
    theme_toggle = Signal()

    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setObjectName("Sidebar")
        self.setFixedWidth(238)
        self._buttons: dict[str, NavButton] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 18, 16, 16)
        layout.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(4, 0, 0, 0)
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(39, 39)
        logo.setPixmap(logo_pixmap(39))
        logo.setScaledContents(True)
        brand.addWidget(logo)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(1)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        self._brand = label("Media Downloader", "h3", parent=self)
        self._brand.setFont(display_font(14, 700))
        badge = QLabel("BT2", self)
        badge.setStyleSheet(
            f"background: {palette.accent_soft}; color: {palette.accent_glow}; "
            "border-radius: 6px; padding: 2px 5px; font-size: 8px; font-weight: 700;"
        )
        self._badge = badge
        title_row.addWidget(self._brand)
        title_row.addWidget(badge)
        title_row.addStretch(1)
        self._tagline = label(tr("app.tagline"), "small", parent=self)
        self._tagline.setFont(body_font(9))
        brand_text.addLayout(title_row)
        brand_text.addWidget(self._tagline)
        brand.addLayout(brand_text, 1)
        layout.addLayout(brand)
        layout.addSpacing(22)

        self._section = label(tr("nav.workspace"), "eyebrow", parent=self)
        self._section.setFont(body_font(9, 700))
        layout.addWidget(self._section)
        layout.addSpacing(6)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for key, icon_name in (
            ("home", "home"),
            ("library", "history"),
            ("queue", "queue"),
            ("settings", "settings"),
        ):
            button = NavButton(tr(f"nav.{key}"), icon_name, palette, self)
            button.clicked.connect(lambda _=False, k=key: self._activate(k))
            self._group.addButton(button)
            layout.addWidget(button)
            self._buttons[key] = button
        self._buttons["home"].setChecked(True)

        layout.addStretch(1)

        tip = QFrame(self)
        tip.setProperty("card", "soft")
        tip_layout = QVBoxLayout(tip)
        tip_layout.setContentsMargins(12, 12, 12, 12)
        tip_layout.setSpacing(6)
        tip_icon = QLabel()
        tip_icon.setPixmap(icon_pixmap("shield", palette.accent_glow, 18))
        self._tip_icon = tip_icon
        tip_title = label(tr("nav.tip.title"), "h3", wrap=True, parent=tip)
        tip_title.setFont(display_font(11, 600))
        tip_body = label(tr("nav.tip.body"), "small", wrap=True, parent=tip)
        tip_body.setFont(body_font(10))
        self._tip_title = tip_title
        self._tip_body = tip_body
        tip_layout.addWidget(tip_icon)
        tip_layout.addWidget(tip_title)
        tip_layout.addWidget(tip_body)
        layout.addWidget(tip)
        layout.addSpacing(10)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self._language = QPushButton()
        self._language.setObjectName("SecondaryButton")
        self._language.setFixedHeight(34)
        self._language.setCursor(Qt.CursorShape.PointingHandCursor)
        self._language.setIcon(icon("globe", palette.accent_glow, 15))
        self._language.clicked.connect(self.language_toggle.emit)
        bottom.addWidget(self._language, 1)
        self._theme = IconButton(
            "moon" if palette.name == "dark" else "sun",
            palette,
            "text_dim",
            size=17,
            button_size=34,
            tooltip=tr("nav.toggle_theme"),
            parent=self,
            object_name="SecondaryButton",
        )
        self._theme.clicked.connect(self.theme_toggle.emit)
        bottom.addWidget(self._theme)
        layout.addLayout(bottom)
        layout.addSpacing(6)
        self._version = label(tr("app.version", version=APP_VERSION), "small", parent=self)
        self._version.setFont(body_font(9))
        self._version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._version)
        self._refresh_language()
        self.set_palette(palette)

    def _activate(self, key: str) -> None:
        self.navigate.emit(key)

    def set_active(self, key: str) -> None:
        button = self._buttons.get(key)
        if button and not button.isChecked():
            button.setChecked(True)

    def set_badges(self, queue: int = 0, library: int = 0) -> None:
        self._buttons["queue"].set_badge(queue)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        for button in self._buttons.values():
            button.set_palette(palette)
        self._theme.set_palette(palette)
        self._theme.set_icon_name("moon" if palette.name == "dark" else "sun")
        self._language.setIcon(icon("globe", palette.accent_glow, 15))
        self._tip_icon.setPixmap(icon_pixmap("shield", palette.accent_glow, 18))
        self._badge.setStyleSheet(
            f"background: {palette.accent_soft}; color: {palette.accent_glow}; "
            "border-radius: 6px; padding: 2px 5px; font-size: 8px; font-weight: 700;"
        )

    def set_theme(self, palette: Palette) -> None:
        self.set_palette(palette)

    def retranslate(self) -> None:
        self._tagline.setText(tr("app.tagline"))
        self._section.setText(tr("nav.workspace"))
        for key, button in self._buttons.items():
            button.setText(tr(f"nav.{key}"))
        self._tip_title.setText(tr("nav.tip.title"))
        self._tip_body.setText(tr("nav.tip.body"))
        self._theme.setToolTip(tr("nav.toggle_theme"))
        self._version.setText(tr("app.version", version=APP_VERSION))
        self._refresh_language()

    def _refresh_language(self) -> None:
        self._language.setText(tr("nav.language"))
        self._language.setToolTip("English / ភាសាខ្មែរ")
