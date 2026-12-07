"""Searchable download library with date groups and quick actions."""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.models import HistoryEntry
from ..core.store import HistoryStore
from ..core.utils import human_size
from ..i18n import tr
from ..icons import icon
from ..theme import Palette, body_font, display_font
from .components import (
    EmptyState,
    HistoryRow,
    SearchField,
    SegmentedControl,
    StatTile,
    clear_layout,
    label,
)


class LibraryPage(QWidget):
    open_requested = Signal(object)
    folder_requested = Signal(object)
    source_requested = Signal(object)
    remove_requested = Signal(str)
    clear_requested = Signal()
    open_folder = Signal(str)

    def __init__(
        self,
        store: HistoryStore,
        palette: Palette,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.store = store
        self._palette = palette
        self._filter = "all"
        self._query = ""
        self._rows: list[HistoryRow] = []
        self._setup_ui()
        store.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ layout
    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("PageScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self._scroll)

        canvas = QWidget()
        canvas.setObjectName("PageCanvas")
        self._scroll.setWidget(canvas)
        page = QVBoxLayout(canvas)
        page.setContentsMargins(30, 22, 30, 26)
        page.setSpacing(16)

        content = QWidget()
        content.setMaximumWidth(1140)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(content, 20)
        row.addStretch(1)
        page.addLayout(row)

        # Stats
        stats = QHBoxLayout()
        stats.setSpacing(10)
        self._tiles: dict[str, StatTile] = {}
        for key, icon_name in (
            ("files", "database"),
            ("size", "folder"),
            ("today", "clock"),
        ):
            tile = StatTile(icon_name, tr(f"history.stats.{key}"), "0", self._palette, self)
            self._tiles[key] = tile
            stats.addWidget(tile, 1)
        layout.addLayout(stats)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self._search = SearchField(self._palette, tr("history.search"), self)
        self._search.setFixedWidth(340)
        self._search.textChanged.connect(self._on_search)
        toolbar.addWidget(self._search)
        self._segmented = SegmentedControl(
            [
                ("all", tr("history.filter.all")),
                ("video", tr("history.filter.video")),
                ("image", tr("history.filter.image")),
            ],
            self._filter,
            self._palette,
            self,
        )
        self._segmented.changed.connect(self._set_filter)
        toolbar.addWidget(self._segmented)
        toolbar.addStretch(1)
        self._folder_button = QPushButton(tr("history.open_downloads"))
        self._folder_button.setObjectName("SecondaryButton")
        self._folder_button.setFixedHeight(36)
        self._folder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._folder_button.setIcon(icon("folder", self._palette.accent_glow, 15))
        self._folder_button.clicked.connect(self.open_downloads)
        toolbar.addWidget(self._folder_button)
        self._clear_button = QPushButton(tr("history.clear"))
        self._clear_button.setObjectName("DangerButton")
        self._clear_button.setFixedHeight(36)
        self._clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_button.setIcon(icon("trash", self._palette.danger, 14))
        self._clear_button.clicked.connect(self.clear_requested.emit)
        toolbar.addWidget(self._clear_button)
        layout.addLayout(toolbar)

        self._list_host = QWidget()
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(9)
        layout.addWidget(self._list_host)
        page.addStretch(1)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(170)
        self._search_timer.timeout.connect(self._apply_search)

    # ------------------------------------------------------------------ helpers
    def _filtered(self) -> list[HistoryEntry]:
        query = self._query.strip().lower()
        items = list(self.store.entries)
        if self._filter == "video":
            items = [entry for entry in items if entry.kind == "video"]
        elif self._filter == "image":
            items = [entry for entry in items if entry.kind == "image"]
        if query:
            items = [
                entry
                for entry in items
                if query
                in " ".join(
                    (
                        entry.title,
                        entry.host,
                        entry.path,
                        entry.page_url,
                        entry.quality,
                    )
                ).lower()
            ]
        return items

    def _on_search(self, text: str) -> None:
        self._query = text
        self._search_timer.start()

    def _apply_search(self) -> None:
        self.refresh()

    def _set_filter(self, value: str) -> None:
        self._filter = value
        self.refresh()

    def _section_for(self, timestamp: float) -> str:
        try:
            day = datetime.fromtimestamp(timestamp).date()
        except (OSError, ValueError, TypeError):
            return "history.older"
        today = date.today()
        if day == today:
            return "history.today"
        if (today - day).days == 1:
            return "history.yesterday"
        return "history.older"

    def _make_row(self, entry: HistoryEntry) -> HistoryRow:
        row = HistoryRow(entry, self._palette, self._list_host)
        row.open_requested.connect(self.open_requested)
        row.folder_requested.connect(self.folder_requested)
        row.source_requested.connect(self.source_requested)
        row.remove_requested.connect(self.remove_requested)
        return row

    # ------------------------------------------------------------------ public
    def refresh(self) -> None:
        clear_layout(self._list_layout)
        self._rows.clear()
        entries = self._filtered()
        self._tiles["files"].set_value(str(sum(1 for e in self.store.entries if e.status == "done")))
        self._tiles["size"].set_value(human_size(self.store.total_size()))
        today = date.today()
        today_count = 0
        for entry in self.store.entries:
            try:
                if datetime.fromtimestamp(entry.created_at).date() == today:
                    today_count += 1
            except (OSError, ValueError, TypeError):
                continue
        self._tiles["today"].set_value(str(today_count))

        if not entries:
            if self._query:
                title = tr("history.no_results")
                description = tr("history.search_empty", query=self._query)
            elif self._filter != "all":
                title = tr("history.empty_filter")
                description = tr("history.empty.desc")
            else:
                title = tr("history.empty.title")
                description = tr("history.empty.desc")
            empty = EmptyState("history", title, description, self._palette, parent=self._list_host)
            self._list_layout.addWidget(empty)
        else:
            section = ""
            for entry in entries:
                key = self._section_for(entry.created_at)
                if key != section:
                    section = key
                    heading = label(tr(key), "eyebrow", parent=self._list_host)
                    heading.setFont(body_font(9, 700))
                    self._list_layout.addWidget(heading)
                row = self._make_row(entry)
                self._rows.append(row)
                self._list_layout.addWidget(row)
        self._list_layout.addStretch(1)
        self._clear_button.setEnabled(bool(self.store.entries))
        self._list_host.updateGeometry()

    def retranslate(self) -> None:
        self._search.setPlaceholderText(tr("history.search"))
        self._segmented.set_option_text("all", tr("history.filter.all"))
        self._segmented.set_option_text("video", tr("history.filter.video"))
        self._segmented.set_option_text("image", tr("history.filter.image"))
        self._folder_button.setText(tr("history.open_downloads"))
        self._clear_button.setText(tr("history.clear"))
        for key, tile in self._tiles.items():
            tile.set_caption(tr(f"history.stats.{key}"))
        self.refresh()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._search.set_palette(palette)
        self._segmented.set_palette(palette)
        self._folder_button.setIcon(icon("folder", palette.accent_glow, 15))
        self._clear_button.setIcon(icon("trash", palette.danger, 14))
        for tile in self._tiles.values():
            tile.set_palette(palette)
        for row in self._rows:
            row.set_palette(palette)
        self.refresh()

    def set_download_dir(self, path: str) -> None:
        """Provided by the main window so the folder button knows the destination."""
        self._download_dir = path

    def open_downloads(self) -> None:
        self.open_folder.emit(getattr(self, "_download_dir", ""))
