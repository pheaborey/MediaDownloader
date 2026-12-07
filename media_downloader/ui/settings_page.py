"""Preferences: language, appearance, downloads, engine and about."""

from __future__ import annotations

import shutil

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import (
    APP_NAME,
    APP_VERSION,
    AUTHOR,
    DEVELOPER_NAME,
    DEVELOPER_PHONE,
    app_data_dir,
)
from ..core.browser_scan import browser_available
from ..i18n import tr
from ..icons import icon
from ..theme import Palette, body_font, display_font
from .components import (
    Pill,
    Select,
    SettingRow,
    SegmentedControl,
    Switch,
    clear_layout,
    hline,
    label,
)


class SettingsPage(QWidget):
    changed = Signal()
    language_changed = Signal(str)
    theme_changed = Signal(str)
    reset_requested = Signal()
    open_path = Signal(str)
    toast = Signal(str, str)

    def __init__(self, settings, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self._palette = palette
        self._loading = True
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(0)
        self._build_ui()
        self._loading = False

    # ------------------------------------------------------------------ layout
    def _build_ui(self) -> None:
        clear_layout(self._outer)
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("PageScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._outer.addWidget(self._scroll)

        canvas = QWidget()
        canvas.setObjectName("PageCanvas")
        self._scroll.setWidget(canvas)
        page = QVBoxLayout(canvas)
        page.setContentsMargins(30, 22, 30, 26)
        page.setSpacing(14)

        content = QWidget()
        content.setMaximumWidth(1040)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(content, 20)
        row.addStretch(1)
        page.addLayout(row)

        general, general_layout = self._card(
            tr("settings.group.general"), tr("settings.group.general.desc")
        )
        general_layout.addWidget(
            SettingRow(
                tr("settings.language"),
                tr("settings.language.desc"),
                self._language_control(),
                self._palette,
                general,
            )
        )
        general_layout.addWidget(hline(general))
        general_layout.addWidget(
            SettingRow(
                tr("settings.theme"),
                tr("settings.theme.desc"),
                self._theme_control(),
                self._palette,
                general,
            )
        )
        general_layout.addWidget(hline(general))
        general_layout.addWidget(
            SettingRow(
                tr("settings.clipboard"),
                tr("settings.clipboard.desc"),
                self._switch(
                    self.settings.clipboard_watch,
                    lambda value: self._set("clipboard_watch", value),
                ),
                self._palette,
                general,
            )
        )
        general_layout.addWidget(hline(general))
        general_layout.addWidget(
            SettingRow(
                tr("settings.tray"),
                tr("settings.tray.desc"),
                self._switch(
                    self.settings.minimize_to_tray,
                    lambda value: self._set("minimize_to_tray", value),
                ),
                self._palette,
                general,
            )
        )
        layout.addWidget(general)

        downloads, downloads_layout = self._card(
            tr("settings.group.downloads"), tr("settings.folder.desc")
        )
        downloads_layout.addWidget(
            SettingRow(
                tr("settings.folder"),
                tr("settings.folder.desc"),
                self._folder_control(downloads),
                self._palette,
                downloads,
            )
        )
        downloads_layout.addWidget(hline(downloads))
        downloads_layout.addWidget(
            SettingRow(
                tr("settings.concurrent"),
                tr("settings.concurrent.desc"),
                self._spin(self.settings.max_concurrent, 1, 8, lambda v: self._set("max_concurrent", v)),
                self._palette,
                downloads,
            )
        )
        downloads_layout.addWidget(hline(downloads))
        downloads_layout.addWidget(
            SettingRow(
                tr("settings.filename"),
                tr("settings.filename.desc"),
                self._line(
                    self.settings.filename_template,
                    lambda value: self._set("filename_template", value),
                    width=310,
                ),
                self._palette,
                downloads,
            )
        )
        downloads_layout.addWidget(hline(downloads))
        downloads_layout.addWidget(
            SettingRow(
                tr("settings.audio"),
                tr("settings.audio.desc"),
                self._select(
                    [("MP3", "mp3"), ("M4A", "m4a"), ("WAV", "wav"), ("FLAC", "flac"), ("OPUS", "opus")],
                    self.settings.audio_format,
                    lambda value: self._set("audio_format", value),
                ),
                self._palette,
                downloads,
            )
        )
        downloads_layout.addWidget(hline(downloads))
        downloads_layout.addWidget(
            SettingRow(
                tr("settings.min_image"),
                tr("settings.min_image.desc"),
                self._spin(
                    self.settings.image_min_width,
                    80,
                    2000,
                    lambda v: self._set("image_min_width", v),
                    step=50,
                    suffix=" " + tr("settings.px"),
                ),
                self._palette,
                downloads,
            )
        )
        downloads_layout.addWidget(hline(downloads))
        downloads_layout.addWidget(
            SettingRow(
                tr("settings.embed"),
                tr("settings.embed.desc"),
                self._switch(
                    self.settings.embed_metadata,
                    lambda value: self._set("embed_metadata", value),
                ),
                self._palette,
                downloads,
            )
        )
        downloads_layout.addWidget(hline(downloads))
        folder_actions = QHBoxLayout()
        folder_actions.setContentsMargins(0, 8, 0, 8)
        folder_actions.addStretch(1)
        open_downloads = QPushButton(tr("settings.open_downloads"))
        open_downloads.setObjectName("SecondaryButton")
        open_downloads.setFixedHeight(36)
        open_downloads.setCursor(Qt.CursorShape.PointingHandCursor)
        open_downloads.setIcon(icon("folder", self._palette.accent_glow, 15))
        open_downloads.clicked.connect(
            lambda: self.open_path.emit(str(self.settings.download_path))
        )
        folder_actions.addWidget(open_downloads)
        downloads_layout.addLayout(folder_actions)
        layout.addWidget(downloads)

        engine, engine_layout = self._card(
            tr("settings.group.engine"), tr("settings.engine_note")
        )
        engine_layout.addWidget(
            SettingRow(
                tr("settings.deep_scan"),
                tr("settings.deep_scan.desc"),
                self._switch(
                    self.settings.smart_browser,
                    lambda value: self._set("smart_browser", value),
                ),
                self._palette,
                engine,
            )
        )
        engine_layout.addWidget(hline(engine))
        engine_layout.addWidget(
            SettingRow(
                tr("settings.reader"),
                tr("settings.reader.desc"),
                self._switch(
                    self.settings.reader_fallback,
                    lambda value: self._set("reader_fallback", value),
                ),
                self._palette,
                engine,
            )
        )
        engine_layout.addWidget(hline(engine))
        engine_layout.addWidget(
            SettingRow(
                tr("settings.cookies"),
                tr("settings.cookies.desc"),
                self._select(
                    [
                        (tr("settings.cookies.none"), ""),
                        ("Chrome", "chrome"),
                        ("Edge", "edge"),
                        ("Firefox", "firefox"),
                        ("Brave", "brave"),
                        ("Opera", "opera"),
                    ],
                    self.settings.cookies_browser,
                    lambda value: self._set("cookies_browser", value),
                    width=220,
                ),
                self._palette,
                engine,
            )
        )
        engine_layout.addWidget(hline(engine))
        engine_layout.addWidget(
            SettingRow(
                tr("settings.proxy"),
                tr("settings.proxy.desc"),
                self._line(
                    self.settings.proxy,
                    lambda value: self._set("proxy", value.strip()),
                    width=300,
                    placeholder="http://127.0.0.1:7890",
                ),
                self._palette,
                engine,
            )
        )
        engine_layout.addWidget(hline(engine))
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 12, 0, 4)
        tools.setSpacing(8)
        tools.addWidget(label(tr("settings.tools"), "small", parent=engine))
        tools.addWidget(self._tool_pill("yt-dlp", self._ytdlp_version()))
        tools.addWidget(self._tool_pill("FFmpeg", "found" if shutil.which("ffmpeg") else ""))
        tools.addWidget(
            self._tool_pill(
                tr("settings.browser"), "found" if browser_available() else ""
            )
        )
        tools.addStretch(1)
        reset = QPushButton(tr("settings.reset"))
        reset.setObjectName("DangerButton")
        reset.setFixedHeight(34)
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.setIcon(icon("refresh", self._palette.danger, 14))
        reset.clicked.connect(self.reset_requested.emit)
        tools.addWidget(reset)
        engine_layout.addLayout(tools)
        layout.addWidget(engine)

        about, about_layout = self._card(tr("settings.about"), tr("settings.about.desc"))
        about_layout.addWidget(
            SettingRow(
                f"{APP_NAME} · {tr('settings.version', v=APP_VERSION)}",
                tr("app.author", author=AUTHOR),
                self._data_button(about),
                self._palette,
                about,
            )
        )
        about_layout.addWidget(hline(about))
        developer_contact = QLabel(
            f"{DEVELOPER_NAME} · {DEVELOPER_PHONE}", about
        )
        developer_contact.setFont(body_font(11))
        developer_contact.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        about_layout.addWidget(
            SettingRow(
                tr("settings.developer_contact"),
                tr("settings.developer_contact.desc"),
                developer_contact,
                self._palette,
                about,
            )
        )
        about_layout.addWidget(hline(about))
        about_layout.addWidget(
            SettingRow(
                tr("settings.shortcuts"),
                tr("settings.shortcuts.desc"),
                QLabel("Ctrl + Enter", about),
                self._palette,
                about,
            )
        )
        about_layout.addWidget(hline(about))
        about_layout.addWidget(
            SettingRow(
                tr("settings.data_path"),
                str(app_data_dir()),
                self._open_data_button(about),
                self._palette,
                about,
            )
        )
        about_layout.addWidget(hline(about))
        credit = label(tr("settings.engine_note"), "small", wrap=True, parent=about)
        credit.setFont(body_font(10))
        credit.setContentsMargins(0, 10, 0, 8)
        about_layout.addWidget(credit)
        layout.addWidget(about)

        page.addStretch(1)
        self._loading = False

    def _card(self, title: str, description: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setProperty("card", "true")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 12)
        layout.setSpacing(0)
        heading = label(title, "h3", parent=card)
        heading.setFont(display_font(15, 600))
        sub = label(description, "small", wrap=True, parent=card)
        sub.setFont(body_font(10))
        layout.addWidget(heading)
        layout.addWidget(sub)
        layout.addSpacing(8)
        return card, layout

    # ------------------------------------------------------------------ controls
    def _switch(self, value: bool, callback) -> Switch:
        control = Switch(self._palette, value)
        control.toggled.connect(callback)
        return control

    def _spin(self, value: int, low: int, high: int, callback, step: int = 1, suffix: str = "") -> QSpinBox:
        control = QSpinBox()
        control.setRange(low, high)
        control.setSingleStep(step)
        control.setValue(int(value))
        if suffix:
            control.setSuffix(suffix)
        control.setFixedWidth(108)
        control.valueChanged.connect(callback)
        return control

    def _line(self, value: str, callback, *, width: int = 260, placeholder: str = "") -> QLineEdit:
        control = QLineEdit(value)
        control.setFixedWidth(width)
        control.setPlaceholderText(placeholder)
        control.editingFinished.connect(lambda: callback(control.text().strip()))
        return control

    def _select(self, options: list[tuple[str, str]], current: str, callback, *, width: int = 180) -> Select:
        control = Select(self._palette)
        control.setFixedWidth(width)
        for text, value in options:
            control.addItem(text, value)
        index = control.findData(current)
        control.setCurrentIndex(index if index >= 0 else 0)
        control.currentIndexChanged.connect(
            lambda index: callback(control.itemData(index) or "")
        )
        return control

    def _language_control(self) -> SegmentedControl:
        control = SegmentedControl(
            [("en", "English"), ("km", "ភាសាខ្មែរ")],
            self.settings.language,
            self._palette,
        )
        control.changed.connect(self._on_language)
        return control

    def _theme_control(self) -> SegmentedControl:
        control = SegmentedControl(
            [
                ("dark", tr("settings.theme.dark")),
                ("light", tr("settings.theme.light")),
            ],
            self.settings.theme,
            self._palette,
        )
        control.changed.connect(self._on_theme)
        return control

    def _folder_control(self, parent: QWidget) -> QWidget:
        wrap = QWidget(parent)
        layout = QHBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self._folder_edit = QLineEdit(self.settings.download_dir)
        self._folder_edit.setMinimumWidth(280)
        self._folder_edit.editingFinished.connect(self._on_folder_typed)
        layout.addWidget(self._folder_edit)
        browse = QPushButton(tr("settings.browse"))
        browse.setObjectName("SecondaryButton")
        browse.setFixedHeight(36)
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.setIcon(icon("folder", self._palette.accent_glow, 14))
        browse.clicked.connect(self._browse)
        layout.addWidget(browse)
        return wrap

    def _tool_pill(self, name: str, extra: str) -> Pill:
        found = bool(extra)
        text = f"{name}: {tr('settings.detected')}" if found else f"{name}: {tr('settings.missing')}"
        pill = Pill(text, "success" if found else "neutral", self._palette)
        pill.setToolTip(extra if found else "")
        return pill

    def _data_button(self, parent: QWidget) -> QPushButton:
        button = QPushButton(tr("settings.open_data"))
        button.setObjectName("SecondaryButton")
        button.setFixedHeight(34)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIcon(icon("external", self._palette.accent_glow, 14))
        button.clicked.connect(lambda: self.open_path.emit(str(app_data_dir())))
        return button

    def _open_data_button(self, parent: QWidget) -> QPushButton:
        button = QPushButton(tr("settings.open"))
        button.setObjectName("SecondaryButton")
        button.setFixedHeight(34)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self.open_path.emit(str(app_data_dir())))
        return button

    # ------------------------------------------------------------------ actions
    def _ytdlp_version(self) -> str:
        try:
            import yt_dlp

            return getattr(getattr(yt_dlp, "version", None), "__version__", "found") or "found"
        except Exception:
            return ""

    def _on_language(self, value: str) -> None:
        if self._loading:
            return
        self.settings.language = value
        self.language_changed.emit(value)
        self.changed.emit()

    def _on_theme(self, value: str) -> None:
        if self._loading:
            return
        self.settings.theme = value
        self.theme_changed.emit(value)
        self.changed.emit()

    def _set(self, key: str, value) -> None:
        if self._loading or getattr(self.settings, key, None) == value:
            return
        setattr(self.settings, key, value)
        self.changed.emit()

    def _on_folder_typed(self) -> None:
        value = self._folder_edit.text().strip()
        if not value or value == self.settings.download_dir:
            return
        self.settings.download_dir = value
        self.changed.emit()

    def _browse(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            tr("dialog.browse_title"),
            str(self.settings.download_path),
        )
        if not chosen:
            return
        self._folder_edit.setText(chosen)
        self.settings.download_dir = chosen
        self.changed.emit()

    def reload(self) -> None:
        self._loading = True
        self._build_ui()
        self._loading = False

    def retranslate(self) -> None:
        self.reload()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.reload()
