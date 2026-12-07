"""The downloader workspace: hero, URL detection, video options and galleries."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QRadialGradient,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..core.models import AnalysisResult, MediaItem, VideoFormat, VideoInfo
from ..core.utils import (
    extract_urls,
    format_count,
    host_of,
    human_duration,
    human_size,
    normalize_url,
)
from ..i18n import tr
from ..icons import icon, icon_pixmap
from ..theme import Palette, body_font, display_font
from .components import (
    EmptyState,
    FilterChip,
    FlowLayout,
    GradientOrb,
    IconButton,
    MediaCard,
    Pill,
    SearchField,
    SegmentedControl,
    Select,
    Spinner,
    StreamRow,
    Switch,
    Thumbnail,
    clear_layout,
    label,
    repolish,
    set_cursor,
)


class HeroArt(QWidget):
    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setFixedSize(238, 164)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def paintEvent(self, event) -> None:
        p = self._palette
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 22, 22)
        base = QColor(p.card)
        base.setAlpha(210 if p.name == "dark" else 235)
        painter.fillPath(path, base)
        painter.setClipPath(path)

        glow = QRadialGradient(rect.center(), rect.width() * 0.62)
        c1 = QColor(p.accent)
        c1.setAlpha(80 if p.name == "dark" else 46)
        c2 = QColor(p.accent_2)
        c2.setAlpha(50 if p.name == "dark" else 30)
        glow.setColorAt(0, c1)
        glow.setColorAt(0.55, c2)
        glow.setColorAt(1, QColor(0, 0, 0, 0))
        painter.fillRect(rect, glow)

        border = QColor(p.border_strong)
        border.setAlpha(150)
        painter.setPen(border)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 22, 22)

        center = QPointF(rect.center().x(), rect.center().y() - 4)
        for radius, alpha in ((64, 46), (49, 64), (34, 84)):
            pen = QColor(p.accent_2 if radius < 50 else p.accent)
            pen.setAlpha(alpha)
            painter.setPen(pen)
            painter.drawEllipse(center, radius, radius)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(p.accent))
        painter.drawEllipse(center, 23, 23)
        gradient = QLinearGradient(center.x() - 23, center.y() - 23, center.x() + 23, center.y() + 23)
        gradient.setColorAt(0, QColor(p.accent_glow))
        gradient.setColorAt(1, QColor(p.accent_2))
        painter.setBrush(gradient)
        painter.drawEllipse(center, 21, 21)
        painter.setBrush(QColor("#FFFFFF"))
        play = QPainterPath()
        play.moveTo(center.x() - 4, center.y() - 8)
        play.lineTo(center.x() + 8, center.y())
        play.lineTo(center.x() - 4, center.y() + 8)
        play.closeSubpath()
        painter.drawPath(play)

        painter.setPen(QColor(p.text_dim))
        painter.setFont(body_font(9, 600))
        painter.drawText(
            QRectF(rect.x(), rect.bottom() - 32, rect.width(), 16),
            Qt.AlignmentFlag.AlignCenter,
            "VIDEO  ·  IMAGES  ·  AUDIO",
        )
        painter.end()


class FeatureCard(QFrame):
    def __init__(self, icon_name: str, title: str, description: str, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setProperty("card", "true")
        self.setMinimumHeight(144)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 15, 16, 15)
        layout.setSpacing(5)
        icon_wrap = QFrame()
        icon_wrap.setObjectName("StatTile")
        icon_wrap.setFixedSize(36, 36)
        icon_layout = QVBoxLayout(icon_wrap)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(icon_pixmap(icon_name, palette.accent_glow, 18))
        icon_layout.addWidget(icon_label)
        title_label = label(title, "h3", parent=self)
        title_label.setFont(display_font(14, 600))
        desc = label(description, "small", wrap=True, parent=self)
        desc.setFont(body_font(10))
        desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(icon_wrap)
        layout.addSpacing(4)
        layout.addWidget(title_label)
        layout.addWidget(desc, 1)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette


class GalleryPanel(QWidget):
    selection_changed = Signal()
    preview_requested = Signal(object)
    download_requested = Signal(object)

    PAGE_SIZE = 30

    def __init__(
        self,
        items: list[MediaItem],
        selected_ids: set[str],
        palette: Palette,
        min_width: int,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._palette = palette
        self._items = list(items)
        self._selected_ids = selected_ids
        self._min_width = min_width
        self._visible = self.PAGE_SIZE
        self._filter = 0
        self._sort = 0
        self._cards: list[MediaCard] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self._count = label("", "small", parent=self)
        self._count.setFont(body_font(11, 500))
        toolbar.addWidget(self._count)
        toolbar.addStretch(1)
        self._filter_select = Select(palette, self)
        self._filter_select.setFixedHeight(34)
        for label_text, value in (
            (tr("result.filter_all"), 0),
            (tr("result.filter_400"), 400),
            (tr("result.filter_800"), 800),
            (tr("result.filter_1200"), 1200),
        ):
            self._filter_select.addItem(label_text, value)
        self._filter_select.currentIndexChanged.connect(self._on_filter)
        toolbar.addWidget(self._filter_select)
        self._sort_select = Select(palette, self)
        self._sort_select.setFixedHeight(34)
        for label_text, value in (
            (tr("result.sort_default"), 0),
            (tr("result.sort_size"), 1),
            (tr("result.sort_res"), 2),
        ):
            self._sort_select.addItem(label_text, value)
        self._sort_select.currentIndexChanged.connect(self._on_sort)
        toolbar.addWidget(self._sort_select)
        self._select_all = QPushButton(tr("result.select_all"))
        self._select_all.setObjectName("SecondaryButton")
        self._select_all.setFixedHeight(34)
        self._select_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self._select_all.setIcon(icon("check", palette.accent_glow, 14))
        self._select_all.clicked.connect(self.select_all)
        toolbar.addWidget(self._select_all)
        layout.addLayout(toolbar)

        self._flow_host = QWidget(self)
        self._flow_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._flow = FlowLayout(self._flow_host, margin=0, spacing=14)
        layout.addWidget(self._flow_host)

        self._empty = label(tr("result.no_images"), "muted", parent=self)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setMinimumHeight(100)
        layout.addWidget(self._empty)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self._more = QPushButton()
        self._more.setObjectName("SecondaryButton")
        self._more.setFixedHeight(36)
        self._more.setCursor(Qt.CursorShape.PointingHandCursor)
        self._more.setIcon(icon("chevron-down", palette.accent_glow, 14))
        self._more.clicked.connect(self._show_more)
        footer.addWidget(self._more)
        footer.addStretch(1)
        layout.addLayout(footer)

        self._rebuild()

    def _filtered(self) -> list[MediaItem]:
        items = self._items
        if self._filter:
            items = [
                item
                for item in items
                if item.width and item.height and min(item.width, item.height) >= self._filter
            ]
        if self._sort == 1:
            items = sorted(items, key=lambda item: (item.size or 0, item.width * item.height), reverse=True)
        elif self._sort == 2:
            items = sorted(items, key=lambda item: item.width * item.height, reverse=True)
        return items

    def _on_filter(self, index: int) -> None:
        self._filter = int(self._filter_select.itemData(index) or 0)
        self._visible = self.PAGE_SIZE
        self._rebuild()

    def _on_sort(self, index: int) -> None:
        self._sort = int(self._sort_select.itemData(index) or 0)
        self._visible = self.PAGE_SIZE
        self._rebuild()

    def _rebuild(self) -> None:
        clear_layout(self._flow)
        self._cards.clear()
        items = self._filtered()
        shown = items[: self._visible]
        for item in shown:
            card = MediaCard(item, self._palette, item.id in self._selected_ids, self._flow_host)
            card.toggled.connect(self._on_toggled)
            card.preview_requested.connect(self.preview_requested)
            card.download_requested.connect(self.download_requested)
            self._flow.addWidget(card)
            self._cards.append(card)
        self._count.setText(tr("result.items_count", n=len(items)))
        self._empty.setVisible(not items)
        remaining = max(0, len(items) - len(shown))
        self._more.setVisible(remaining > 0)
        self._more.setText(tr("result.show_more", n=min(remaining, self.PAGE_SIZE)))
        self._flow.activate()
        self._flow_host.updateGeometry()
        self.updateGeometry()

    def _show_more(self) -> None:
        self._visible += self.PAGE_SIZE
        self._rebuild()

    def _on_toggled(self, item: MediaItem, selected: bool) -> None:
        if selected:
            self._selected_ids.add(item.id)
        else:
            self._selected_ids.discard(item.id)
        item.selected = selected
        for card in self._cards:
            if card.item.id == item.id:
                card.set_selected(selected)
        self.selection_changed.emit()

    def select_all(self) -> None:
        items = self._filtered()
        all_selected = all(item.id in self._selected_ids for item in items) if items else False
        for item in items:
            if all_selected:
                self._selected_ids.discard(item.id)
                item.selected = False
            else:
                self._selected_ids.add(item.id)
                item.selected = True
        for card in self._cards:
            card.set_selected(card.item.id in self._selected_ids)
        self.selection_changed.emit()

    def sync_selection(self) -> None:
        for card in self._cards:
            card.set_selected(card.item.id in self._selected_ids)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._filter_select.set_palette(palette)
        self._sort_select.set_palette(palette)
        for card in self._cards:
            card.set_palette(palette)


class HomePage(QWidget):
    analyze_requested = Signal(str, bool)
    retry_deep_requested = Signal(str)
    media_download_requested = Signal(object)
    video_download_requested = Signal(object, object, bool, str)
    open_source_requested = Signal(str)
    preview_requested = Signal(object)
    video_page_preview_requested = Signal(str)
    copy_requested = Signal(str)
    notify = Signal(str, str)
    smart_browser_changed = Signal(bool)
    recent_clear_requested = Signal()

    def __init__(self, settings: Settings, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.settings = settings
        self._palette = palette
        self._result: AnalysisResult | None = None
        self._selected_ids: set[str] = set()
        self._galleries: list[GalleryPanel] = []
        self._loading_stage = "home.loading.hint"
        self._error_url = ""
        self._error_title = ""
        self._error_hint = ""
        self._last_url = ""
        self._tab_buttons: dict[str, QPushButton] = {}
        self._tab_group: QButtonGroup | None = None
        self._setup_ui()
        self._apply_static_texts()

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
        page.setSpacing(18)

        content = QWidget()
        content.setMaximumWidth(1140)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(18)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(content, 20)
        row.addStretch(1)
        page.addLayout(row)

        # Hero
        hero = QHBoxLayout()
        hero.setSpacing(18)
        hero_text = QVBoxLayout()
        hero_text.setSpacing(7)
        self._badge = label(tr("home.badge"), "badge", parent=self)
        self._badge.setFont(body_font(9, 700))
        self._badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._hero_title = label(tr("home.title"), "display", parent=self)
        self._hero_title.setFont(display_font(37, 700))
        self._hero_title.setMinimumHeight(96)
        self._hero_sub = label(tr("home.subtitle"), "body", wrap=True, parent=self)
        self._hero_sub.setFont(body_font(12))
        self._hero_sub.setMaximumWidth(690)
        hero_text.addWidget(self._badge, 0, Qt.AlignmentFlag.AlignLeft)
        hero_text.addWidget(self._hero_title)
        hero_text.addWidget(self._hero_sub)
        hero.addLayout(hero_text, 1)
        self._hero_art = HeroArt(self._palette, self)
        hero.addWidget(self._hero_art, 0, Qt.AlignmentFlag.AlignVCenter)
        content_layout.addLayout(hero)

        # URL card
        self._url_card = QFrame()
        self._url_card.setObjectName("UrlCard")
        self._url_card.setProperty("focused", "false")
        url_layout = QVBoxLayout(self._url_card)
        url_layout.setContentsMargins(17, 13, 17, 12)
        url_layout.setSpacing(7)
        top_label = QHBoxLayout()
        self._url_label = label(tr("home.url.label"), "eyebrow", parent=self._url_card)
        self._url_label.setFont(body_font(9, 700))
        top_label.addWidget(self._url_label)
        top_label.addStretch(1)
        self._secure = label(tr("home.secure"), "small", parent=self._url_card)
        self._secure.setFont(body_font(9))
        top_label.addWidget(self._secure)
        url_layout.addLayout(top_label)

        input_row = QHBoxLayout()
        input_row.setSpacing(9)
        link_icon = QLabel()
        link_icon.setFixedSize(24, 24)
        link_icon.setPixmap(icon_pixmap("link", self._palette.accent_glow, 19))
        self._link_icon = link_icon
        input_row.addWidget(link_icon)
        self._url_input = QLineEdit()
        self._url_input.setObjectName("UrlInput")
        self._url_input.setMinimumHeight(38)
        self._url_input.setPlaceholderText(tr("home.url.placeholder"))
        self._url_input.setFont(body_font(14))
        self._url_input.returnPressed.connect(self._analyze_clicked)
        self._url_input.textChanged.connect(self._on_url_changed)
        self._url_input.installEventFilter(self)
        input_row.addWidget(self._url_input, 1)
        self._paste = QPushButton(tr("home.paste"))
        self._paste.setObjectName("SecondaryButton")
        self._paste.setFixedHeight(40)
        self._paste.setMinimumWidth(86)
        self._paste.setCursor(Qt.CursorShape.PointingHandCursor)
        self._paste.setIcon(icon("paste", self._palette.text_dim, 15))
        self._paste.clicked.connect(self._paste_clicked)
        input_row.addWidget(self._paste)
        self._analyze_button = QPushButton(tr("home.analyze"))
        self._analyze_button.setObjectName("PrimaryButton")
        self._analyze_button.setFixedHeight(40)
        self._analyze_button.setMinimumWidth(132)
        self._analyze_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._analyze_button.setIcon(icon("arrow-right", "#FFFFFF", 15))
        self._analyze_button.clicked.connect(self._analyze_clicked)
        input_row.addWidget(self._analyze_button)
        url_layout.addLayout(input_row)

        lower = QHBoxLayout()
        lower.setSpacing(10)
        self._hint = label(tr("home.helper"), "small", parent=self._url_card)
        self._hint.setFont(body_font(10))
        lower.addWidget(self._hint, 1)
        self._deep_label = label(tr("home.deep"), "small", parent=self._url_card)
        self._deep_label.setFont(body_font(10, 500))
        self._deep_switch = Switch(self._palette, self.settings.smart_browser, self._url_card)
        self._deep_switch.setToolTip(tr("home.deep_tip"))
        self._deep_switch.toggled.connect(self._on_deep_toggled)
        lower.addWidget(self._deep_label)
        lower.addWidget(self._deep_switch)
        url_layout.addLayout(lower)
        content_layout.addWidget(self._url_card)

        # Recent links
        self._recent_wrap = QWidget()
        recent_layout = QVBoxLayout(self._recent_wrap)
        recent_layout.setContentsMargins(0, 0, 0, 0)
        recent_layout.setSpacing(7)
        recent_top = QHBoxLayout()
        self._recent_title = label(tr("home.recent"), "small", parent=self._recent_wrap)
        self._recent_title.setFont(body_font(10, 600))
        recent_top.addWidget(self._recent_title)
        recent_top.addStretch(1)
        self._recent_clear = QPushButton(tr("home.clear_recent"))
        self._recent_clear.setObjectName("LinkButton")
        self._recent_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._recent_clear.clicked.connect(self.recent_clear_requested.emit)
        recent_top.addWidget(self._recent_clear)
        recent_layout.addLayout(recent_top)
        self._recent_row = QHBoxLayout()
        self._recent_row.setSpacing(7)
        self._recent_row.addStretch(1)
        recent_layout.addLayout(self._recent_row)
        content_layout.addWidget(self._recent_wrap)
        self._recent_wrap.hide()

        # Stack
        self._stack = QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        content_layout.addWidget(self._stack, 1)
        self._empty_page = self._build_empty_page()
        self._loading_page = self._build_loading_page()
        self._result_page = QWidget()
        self._result_layout = QVBoxLayout(self._result_page)
        self._result_layout.setContentsMargins(0, 0, 0, 0)
        self._result_layout.setSpacing(14)
        self._error_page = self._build_error_page()
        self._stack.addWidget(self._empty_page)
        self._stack.addWidget(self._loading_page)
        self._stack.addWidget(self._result_page)
        self._stack.addWidget(self._error_page)
        self._stack.setCurrentWidget(self._empty_page)
        page.addStretch(1)

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self._feature_cards: list[FeatureCard] = []
        for icon_name, title_key, desc_key in (
            ("video", "home.feature1.title", "home.feature1.desc"),
            ("image", "home.feature2.title", "home.feature2.desc"),
            ("queue", "home.feature3.title", "home.feature3.desc"),
        ):
            card = FeatureCard(icon_name, tr(title_key), tr(desc_key), self._palette, page)
            cards.addWidget(card, 1)
            self._feature_cards.append(card)
        layout.addLayout(cards)
        self._shortcut_hint = label(tr("home.shortcut_hint"), "small", parent=page)
        self._shortcut_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._shortcut_hint.setFont(body_font(10))
        layout.addWidget(self._shortcut_hint)
        return page

    def _build_loading_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 16, 0, 16)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        card = QFrame()
        card.setProperty("card", "true")
        card.setMaximumWidth(620)
        card.setMinimumWidth(460)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 30, 28, 30)
        card_layout.setSpacing(11)
        self._spinner = Spinner(self._palette, 44, card)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._spinner)
        row.addStretch(1)
        self._loading_title = label(tr("home.loading.title"), "h2", parent=card)
        self._loading_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_title.setFont(display_font(20, 700))
        self._loading_hint = label(tr("home.loading.hint"), "body", parent=card)
        self._loading_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._loading_hint.setWordWrap(True)
        self._loading_hint.setFont(body_font(11))
        self._busy = QProgressBar()
        self._busy.setTextVisible(False)
        self._busy.setRange(0, 0)
        self._busy.setFixedHeight(5)
        self._busy.setMaximumWidth(320)
        busy_row = QHBoxLayout()
        busy_row.addStretch(1)
        busy_row.addWidget(self._busy, 1)
        busy_row.addStretch(1)
        card_layout.addLayout(row)
        card_layout.addWidget(self._loading_title)
        card_layout.addWidget(self._loading_hint)
        card_layout.addSpacing(4)
        card_layout.addLayout(busy_row)
        layout.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    def _build_error_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        card = QFrame()
        card.setProperty("card", "true")
        card.setMaximumWidth(640)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(30, 30, 30, 30)
        card_layout.setSpacing(10)
        icon_wrap = QFrame()
        icon_wrap.setObjectName("EmptyIconWrap")
        icon_wrap.setFixedSize(62, 62)
        icon_layout = QVBoxLayout(icon_wrap)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        self._error_icon = QLabel()
        self._error_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error_icon.setPixmap(icon_pixmap("alert", self._palette.danger, 26))
        icon_layout.addWidget(self._error_icon)
        icon_row = QHBoxLayout()
        icon_row.addStretch(1)
        icon_row.addWidget(icon_wrap)
        icon_row.addStretch(1)
        self._error_title_label = label(tr("home.error.title"), "h2", parent=card)
        self._error_title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error_title_label.setWordWrap(True)
        self._error_title_label.setFont(display_font(20, 700))
        self._error_hint_label = label(tr("home.error.hint"), "body", wrap=True, parent=card)
        self._error_hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error_hint_label.setFont(body_font(11))
        buttons = QHBoxLayout()
        self._retry_button = QPushButton(tr("home.retry"))
        self._retry_button.setObjectName("SecondaryButton")
        self._retry_button.setFixedHeight(38)
        self._retry_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._retry_button.setIcon(icon("refresh", self._palette.accent_glow, 15))
        self._retry_button.clicked.connect(self._retry)
        self._open_app_browser_button = QPushButton(tr("preview.open_app_browser"))
        self._open_app_browser_button.setObjectName("SecondaryButton")
        self._open_app_browser_button.setFixedHeight(38)
        self._open_app_browser_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_app_browser_button.setIcon(icon("play", self._palette.accent_glow, 14))
        self._open_app_browser_button.clicked.connect(self._open_error_in_app_browser)
        self._deep_button = QPushButton(tr("home.deep_enable"))
        self._deep_button.setObjectName("PrimaryButton")
        self._deep_button.setFixedHeight(38)
        self._deep_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._deep_button.setIcon(icon("sparkles", "#FFFFFF", 15))
        self._deep_button.clicked.connect(self._retry_deep)
        buttons.addStretch(1)
        buttons.addWidget(self._retry_button)
        buttons.addWidget(self._open_app_browser_button)
        buttons.addWidget(self._deep_button)
        buttons.addStretch(1)
        card_layout.addLayout(icon_row)
        card_layout.addWidget(self._error_title_label)
        card_layout.addWidget(self._error_hint_label)
        card_layout.addSpacing(4)
        card_layout.addLayout(buttons)
        layout.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    # ---------------------------------------------------------------- language
    def _apply_static_texts(self) -> None:
        self._badge.setText(tr("home.badge"))
        self._hero_title.setText(tr("home.title"))
        self._hero_sub.setText(tr("home.subtitle"))
        self._url_label.setText(tr("home.url.label"))
        self._secure.setText(tr("home.secure"))
        self._url_input.setPlaceholderText(tr("home.url.placeholder"))
        self._paste.setText(tr("home.paste"))
        if not self._is_analyzing():
            self._analyze_button.setText(tr("home.analyze"))
        self._deep_label.setText(tr("home.deep"))
        self._deep_switch.setToolTip(tr("home.deep_tip"))
        self._recent_title.setText(tr("home.recent"))
        self._recent_clear.setText(tr("home.clear_recent"))
        self._loading_title.setText(tr("home.loading.title"))
        self._loading_hint.setText(tr(self._loading_stage))
        self._error_title_label.setText(self._error_title or tr("home.error.title"))
        self._error_hint_label.setText(self._error_hint or tr("home.error.hint"))
        self._retry_button.setText(tr("home.retry"))
        self._open_app_browser_button.setText(tr("preview.open_app_browser"))
        self._deep_button.setText(tr("home.deep_enable"))
        self._shortcut_hint.setText(tr("home.shortcut_hint"))
        for card, keys in zip(
            self._feature_cards,
            (
                ("home.feature1.title", "home.feature1.desc"),
                ("home.feature2.title", "home.feature2.desc"),
                ("home.feature3.title", "home.feature3.desc"),
            ),
        ):
            labels = card.findChildren(QLabel)
            for widget in labels:
                if widget.property("role") == "h3":
                    widget.setText(tr(keys[0]))
                elif widget.wordWrap():
                    widget.setText(tr(keys[1]))
        self._refresh_recent()
        if self._result is not None and self._stack.currentWidget() is self._result_page:
            self._rebuild_result()

    def retranslate(self) -> None:
        self._apply_static_texts()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._hero_art.set_palette(palette)
        self._link_icon.setPixmap(icon_pixmap("link", palette.accent_glow, 19))
        self._deep_switch.set_palette(palette)
        self._spinner.set_palette(palette)
        self._paste.setIcon(icon("paste", palette.text_dim, 15))
        self._analyze_button.setIcon(icon("arrow-right", "#FFFFFF", 15))
        self._retry_button.setIcon(icon("refresh", palette.accent_glow, 15))
        self._open_app_browser_button.setIcon(icon("play", palette.accent_glow, 14))
        self._deep_button.setIcon(icon("sparkles", "#FFFFFF", 15))
        self._error_icon.setPixmap(icon_pixmap("alert", palette.danger, 26))
        for card in self._feature_cards:
            card.set_palette(palette)
        if self._result is not None and self._stack.currentWidget() is self._result_page:
            self._rebuild_result()

    def set_smart_browser(self, enabled: bool) -> None:
        if self._deep_switch.isChecked() != enabled:
            self._deep_switch.blockSignals(True)
            self._deep_switch.setChecked(enabled)
            self._deep_switch.set_position(1.0 if enabled else 0.0)
            self._deep_switch.blockSignals(False)

    def set_recent(self, urls: list[str]) -> None:
        self._recent_urls = list(urls)
        self._refresh_recent()

    def _refresh_recent(self) -> None:
        urls = getattr(self, "_recent_urls", [])
        clear_layout(self._recent_row)
        if not urls:
            self._recent_wrap.hide()
            self._recent_row.addStretch(1)
            return
        self._recent_wrap.show()
        for url in urls[:4]:
            host = host_of(url)
            chip = QPushButton(host or url)
            chip.setObjectName("Chip")
            chip.setFixedHeight(26)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(url)
            chip.setIcon(icon("history", self._palette.text_muted, 13))
            chip.clicked.connect(lambda _=False, u=url: self._use_recent(u))
            self._recent_row.addWidget(chip)
        self._recent_row.addStretch(1)

    def _use_recent(self, url: str) -> None:
        self._url_input.setText(url)
        self._url_input.setFocus()
        self._set_hint(tr("home.dropped"), "small")

    # ------------------------------------------------------------------- input
    def eventFilter(self, obj, event) -> bool:
        if obj is self._url_input and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self._url_card.setProperty(
                "focused", "true" if event.type() == QEvent.Type.FocusIn else "false"
            )
            repolish(self._url_card)
        return super().eventFilter(obj, event)

    def _on_url_changed(self, _text: str) -> None:
        if self._hint.property("role") == "danger":
            self._set_hint(tr("home.helper"), "small")

    def _set_hint(self, text: str, role: str = "small", color=None) -> None:
        self._hint.setText(text)
        self._hint.setProperty("role", role)
        self._hint.setStyleSheet(f"color: {color};" if color else "")
        repolish(self._hint)

    def _paste_clicked(self) -> None:
        text = QGuiApplication.clipboard().text() or ""
        urls = extract_urls(text)
        if not urls:
            candidate = normalize_url(text.strip())
            if candidate:
                urls = [candidate]
        if not urls:
            self._set_hint(tr("home.paste_empty"), "danger", self._palette.danger)
            self.notify.emit(tr("home.paste_empty"), "info")
            return
        self._url_input.setText(urls[0])
        self._url_input.setFocus()
        self._set_hint(tr("home.paste_ready"), "small", self._palette.success)

    def _analyze_clicked(self) -> None:
        raw = self._url_input.text().strip()
        urls = extract_urls(raw)
        url = urls[0] if urls else normalize_url(raw)
        if not url:
            self._set_hint(tr("home.invalid_url"), "danger", self._palette.danger)
            self.notify.emit(tr("toast.url_invalid"), "error")
            return
        self._url_input.setText(url)
        self._last_url = url
        self._set_hint(tr("home.helper"), "small")
        self.show_loading()
        self.analyze_requested.emit(url, self._deep_switch.isChecked())

    def _open_error_in_app_browser(self) -> None:
        url = self._error_url or self._url_input.text().strip()
        if url:
            self.video_page_preview_requested.emit(url)

    def _on_deep_toggled(self, enabled: bool) -> None:
        self.smart_browser_changed.emit(enabled)

    def focus_url(self) -> None:
        self._url_input.setFocus()
        self._url_input.selectAll()

    def set_url(self, url: str) -> None:
        self._url_input.setText(url)
        self.focus_url()

    def analyze_url(self, url: str) -> None:
        """Fill the box and start an analysis, used by clipboard and command line."""
        self._url_input.setText(url)
        self._url_input.setFocus()
        self._analyze_clicked()

    def current_url(self) -> str:
        return self._url_input.text().strip()

    def reset(self) -> None:
        self._result = None
        self._selected_ids.clear()
        self._stack.setCurrentWidget(self._empty_page)
        self._scroll.verticalScrollBar().setValue(0)
        self._url_input.selectAll()
        self._url_input.setFocus()

    def _is_analyzing(self) -> bool:
        return self._stack.currentWidget() is self._loading_page

    # ------------------------------------------------------------------ states
    def show_loading(self, stage: str = "home.loading.hint") -> None:
        self._loading_stage = stage
        self._loading_hint.setText(tr(stage))
        self._stack.setCurrentWidget(self._loading_page)
        self._result_page.setUpdatesEnabled(False)
        self._spinner.start()
        self._analyze_button.setEnabled(False)
        self._analyze_button.setText(tr("home.analyzing"))
        self._scroll.verticalScrollBar().setValue(0)

    def set_loading_stage(self, stage: str) -> None:
        self._loading_stage = stage
        self._loading_hint.setText(tr(stage))

    def show_error(
        self,
        title: str,
        hint: str = "",
        url: str = "",
        *,
        allow_deep: bool = True,
    ) -> None:
        self._result_page.setUpdatesEnabled(True)
        self._error_url = url or self._url_input.text().strip()
        self._error_title = title
        self._error_hint = hint
        self._open_app_browser_button.setVisible(bool(self._error_url))
        self._error_title_label.setText(title)
        self._error_hint_label.setText(hint)
        self._deep_button.setVisible(allow_deep and not self._deep_switch.isChecked())
        self._stack.setCurrentWidget(self._error_page)
        self._spinner.stop()
        self._analyze_button.setEnabled(True)
        self._analyze_button.setText(tr("home.analyze"))
        self._scroll.verticalScrollBar().setValue(0)

    def _retry(self) -> None:
        url = self._error_url or self._url_input.text().strip()
        if not url:
            self.reset()
            return
        self._url_input.setText(url)
        self.show_loading()
        self.analyze_requested.emit(url, self._deep_switch.isChecked())

    def _retry_deep(self) -> None:
        url = self._error_url or self._url_input.text().strip()
        self.set_smart_browser(True)
        self.smart_browser_changed.emit(True)
        if not url:
            self.reset()
            return
        self._url_input.setText(url)
        self.show_loading("home.loading.browser")
        self.retry_deep_requested.emit(url)

    def show_result(self, result: AnalysisResult) -> None:
        self._result_page.setUpdatesEnabled(True)
        if not result.media and result.video is None:
            protected = result.protected
            self.show_error(
                tr("home.protected.title") if protected else tr("home.no_media"),
                tr("home.protected.hint") if protected else tr("home.no_media_hint"),
                result.url,
                allow_deep=not self._deep_switch.isChecked(),
            )
            return
        self._result = result
        self._selected_ids.clear()
        self._stack.setCurrentWidget(self._result_page)
        self._spinner.stop()
        self._analyze_button.setEnabled(True)
        self._analyze_button.setText(tr("home.analyze"))
        self._rebuild_result()
        self._scroll.verticalScrollBar().setValue(0)

    # ------------------------------------------------------------------ result
    def _rebuild_result(self) -> None:
        if self._result is None:
            return
        result = self._result
        clear_layout(self._result_layout)
        self._galleries.clear()
        self._tab_buttons.clear()

        header_card = QFrame()
        header_card.setProperty("card", "true")
        header_layout = QHBoxLayout(header_card)
        header_layout.setContentsMargins(16, 14, 16, 14)
        header_layout.setSpacing(13)
        initial = (result.site or result.host or "M")[:1].upper()
        site_tile = QLabel(initial)
        site_tile.setFixedSize(46, 46)
        site_tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        site_tile.setFont(display_font(18, 700))
        site_tile.setStyleSheet(
            f"background: {self._palette.accent_soft}; color: {self._palette.accent_glow}; "
            "border-radius: 14px;"
        )
        header_layout.addWidget(site_tile)
        middle = QVBoxLayout()
        middle.setSpacing(3)
        title = label(result.title or result.host, "h2", parent=header_card)
        title.setFont(display_font(17, 700))
        title.setMaximumWidth(680)
        title.setText(
            QFontMetrics(title.font()).elidedText(
                result.title or result.host, Qt.TextElideMode.ElideRight, 680
            )
        )
        middle.addWidget(title)
        meta_row = QHBoxLayout()
        meta_row.setSpacing(6)
        host_pill = Pill(result.host or "web", "neutral", self._palette, header_card)
        meta_row.addWidget(host_pill)
        kind_key = {
            "video": "result.video_page",
            "mixed": "result.mixed",
            "web": "result.webpage",
        }.get(result.kind, "result.webpage")
        meta_row.addWidget(Pill(tr(kind_key), "accent", self._palette, header_card))
        if result.used_browser:
            meta_row.addWidget(Pill(tr("result.browser"), "success", self._palette, header_card))
        count_bits = []
        if result.image_count:
            count_bits.append(tr("result.images_found", n=result.image_count))
        if result.video_count or result.video:
            video_total = result.video_count + (1 if result.video else 0)
            count_bits.append(tr("result.videos_found", n=video_total))
        if count_bits:
            meta_row.addWidget(label("  ·  ".join(count_bits), "small", parent=header_card))
        meta_row.addStretch(1)
        middle.addLayout(meta_row)
        header_layout.addLayout(middle, 1)

        self._open_source_button = QPushButton(tr("result.open_link"))
        self._open_source_button.setObjectName("GhostButton")
        self._open_source_button.setFixedHeight(34)
        self._open_source_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_source_button.setIcon(icon("external", self._palette.text_dim, 14))
        self._open_source_button.clicked.connect(
            lambda: self.open_source_requested.emit(result.final_url or result.url)
        )
        header_layout.addWidget(self._open_source_button)
        if result.video is None and not result.videos:
            app_browser = QPushButton(tr("preview.open_app_browser"))
            app_browser.setObjectName("SecondaryButton")
            app_browser.setFixedHeight(34)
            app_browser.setCursor(Qt.CursorShape.PointingHandCursor)
            app_browser.setIcon(icon("play", self._palette.accent_glow, 14))
            app_browser.clicked.connect(
                lambda: self.video_page_preview_requested.emit(
                    result.final_url or result.url
                )
            )
            header_layout.addWidget(app_browser)
        new_scan = QPushButton(tr("result.new"))
        new_scan.setObjectName("SecondaryButton")
        new_scan.setFixedHeight(34)
        new_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        new_scan.setIcon(icon("refresh", self._palette.accent_glow, 14))
        new_scan.clicked.connect(self.reset)
        header_layout.addWidget(new_scan)
        self._result_layout.addWidget(header_card)

        # Tabs
        video_count = len(result.videos) + (1 if result.video else 0)
        image_count = len(result.images)
        all_items = result.videos + result.images
        tabs = []
        if video_count:
            tabs.append(("video", tr("result.video"), video_count))
        if image_count:
            tabs.append(("images", tr("result.images"), image_count))
        if result.videos and result.images:
            tabs.append(("all", tr("result.all"), len(all_items)))
        if not tabs:
            tabs = [("video", tr("result.video"), 0)]

        tab_bar = QHBoxLayout()
        tab_bar.setSpacing(4)
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        default_tab = tabs[0][0]
        for key, text, count in tabs:
            button = QPushButton(f"{text}  {count}")
            button.setObjectName("TabButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(34)
            button.clicked.connect(lambda _=False, k=key: self._show_tab(k))
            self._tab_group.addButton(button)
            tab_bar.addWidget(button)
            self._tab_buttons[key] = button
            if key == default_tab:
                button.setChecked(True)
        tab_bar.addStretch(1)
        tab_wrap = QWidget()
        tab_wrap.setLayout(tab_bar)
        tab_bar.setContentsMargins(0, 0, 0, 0)
        tab_wrap.setStyleSheet("background: transparent;")
        self._result_layout.addWidget(tab_wrap)

        self._tab_stack = QStackedWidget()
        self._tab_stack.setStyleSheet("background: transparent;")
        self._tab_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._result_layout.addWidget(self._tab_stack)

        if video_count:
            video_page = self._build_video_tab(result)
            self._tab_stack.addWidget(video_page)
        if image_count:
            image_page = self._build_gallery_tab(result.images, "images")
            self._tab_stack.addWidget(image_page)
        if result.videos and result.images:
            all_page = self._build_gallery_tab(all_items, "all")
            self._tab_stack.addWidget(all_page)
        if self._tab_stack.count() == 0:
            empty = EmptyState(
                "image",
                tr("home.no_media"),
                tr("home.no_media_hint"),
                self._palette,
                parent=self,
            )
            self._tab_stack.addWidget(empty)
        self._current_tab = default_tab
        self._tab_stack.setCurrentIndex(0)

        # Selection bar
        self._selection_bar = QFrame()
        self._selection_bar.setObjectName("SelectionBar")
        sel_layout = QHBoxLayout(self._selection_bar)
        sel_layout.setContentsMargins(13, 8, 10, 8)
        sel_layout.setSpacing(8)
        sel_icon = QLabel()
        sel_icon.setPixmap(icon_pixmap("check-circle", self._palette.accent_glow, 17))
        sel_layout.addWidget(sel_icon)
        self._selection_label = label("", "body", parent=self._selection_bar)
        self._selection_label.setFont(body_font(11, 500))
        sel_layout.addWidget(self._selection_label)
        self._selection_size = label("", "small", parent=self._selection_bar)
        sel_layout.addWidget(self._selection_size)
        sel_layout.addStretch(1)
        clear_btn = QPushButton(tr("result.clear_selection"))
        clear_btn.setObjectName("GhostButton")
        clear_btn.setFixedHeight(30)
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_selection)
        sel_layout.addWidget(clear_btn)
        self._download_selected_button = QPushButton(tr("result.download_selected"))
        self._download_selected_button.setObjectName("PrimaryButton")
        self._download_selected_button.setFixedHeight(34)
        self._download_selected_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._download_selected_button.setIcon(icon("download", "#FFFFFF", 15))
        self._download_selected_button.clicked.connect(self._download_selected)
        sel_layout.addWidget(self._download_selected_button)
        self._result_layout.addWidget(self._selection_bar)
        self._selection_bar.hide()
        self._update_selection()

    def _build_video_tab(self, result: AnalysisResult) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        if result.video is not None:
            layout.addWidget(self._build_video_hero(result))
        if result.videos:
            if result.video is not None:
                section = label(tr("result.other_media"), "h3", parent=page)
                section.setFont(display_font(13, 600))
                layout.addWidget(section)
            else:
                section = label(tr("result.direct_section"), "h3", parent=page)
                section.setFont(display_font(13, 600))
                layout.addWidget(section)
            for item in result.videos[:12]:
                row = StreamRow(item, self._palette, page)
                row.download_requested.connect(lambda it: self.media_download_requested.emit([it]))
                row.preview_requested.connect(self.preview_requested)
                layout.addWidget(row)
        if result.video is None and not result.videos:
            layout.addWidget(
                EmptyState(
                    "video",
                    tr("result.no_videos"),
                    tr("result.direct_hint"),
                    self._palette,
                    parent=page,
                )
            )
        layout.addStretch(1)
        return page

    def _build_video_hero(self, result: AnalysisResult) -> QWidget:
        info = result.video
        assert info is not None
        card = QFrame()
        card.setObjectName("VideoHero")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(12, 12, 14, 12)
        layout.setSpacing(16)

        thumb_wrap = QWidget(card)
        thumb_wrap.setFixedSize(310, 178)
        thumb = Thumbnail(
            info.thumbnail or result.thumbnail,
            radius=13,
            placeholder="video",
            referer=info.webpage_url or result.url,
            parent=thumb_wrap,
        )
        thumb.setGeometry(0, 0, 310, 178)
        thumb.set_palette(self._palette)
        play = QLabel(thumb_wrap)
        play.setFixedSize(54, 54)
        play.setAlignment(Qt.AlignmentFlag.AlignCenter)
        play.setPixmap(icon_pixmap("play", "#FFFFFF", 22))
        play.setStyleSheet(
            "background: rgba(8, 11, 20, 160); border: 1px solid rgba(255,255,255,80); "
            "border-radius: 27px;"
        )
        play.move(int((310 - 54) / 2), int((178 - 54) / 2))
        play.setCursor(Qt.CursorShape.PointingHandCursor)
        video_page_url = info.webpage_url or result.url
        play.mousePressEvent = lambda event: self.video_page_preview_requested.emit(video_page_url)  # type: ignore[method-assign]
        thumb_wrap.setCursor(Qt.CursorShape.PointingHandCursor)
        thumb_wrap.mousePressEvent = lambda event: self.video_page_preview_requested.emit(video_page_url)  # type: ignore[method-assign]
        layout.addWidget(thumb_wrap)

        right = QVBoxLayout()
        right.setSpacing(7)
        top = QHBoxLayout()
        top.setSpacing(5)
        if info.duration:
            top.addWidget(Pill(human_duration(info.duration), "accent", self._palette, card))
        if info.playlist_count:
            top.addWidget(
                Pill(
                    tr("result.playlist", count=info.playlist_count),
                    "warning",
                    self._palette,
                    card,
                )
            )
        if info.is_live:
            top.addWidget(Pill("LIVE", "danger", self._palette, card))
        top.addStretch(1)
        preview_page = QPushButton(tr("preview.in_app"))
        preview_page.setObjectName("SecondaryButton")
        preview_page.setFixedHeight(34)
        preview_page.setCursor(Qt.CursorShape.PointingHandCursor)
        preview_page.setIcon(icon("play", self._palette.accent_glow, 14))
        preview_page.clicked.connect(
            lambda: self.video_page_preview_requested.emit(video_page_url)
        )
        top.addWidget(preview_page)
        right.addLayout(top)

        self._video_title_label = label(info.title, "h3", parent=card)
        self._video_title_label.setFont(display_font(16, 600))
        self._video_title_label.setWordWrap(True)
        self._video_title_label.setMaximumWidth(640)
        right.addWidget(self._video_title_label)

        meta_bits = []
        if info.uploader:
            meta_bits.append(tr("result.by", uploader=info.uploader))
        if info.view_count:
            meta_bits.append(tr("result.views", count=format_count(info.view_count)))
        if info.upload_date:
            meta_bits.append(info.upload_date)
        if info.extractor:
            meta_bits.append(info.extractor)
        meta = label("  ·  ".join(meta_bits), "small", parent=card)
        meta.setFont(body_font(10))
        right.addWidget(meta)

        if info.description:
            desc = label(info.description, "body", wrap=True, parent=card)
            desc.setFont(body_font(10))
            desc.setMaximumHeight(38)
            right.addWidget(desc)

        right.addStretch(1)
        quality_row = QHBoxLayout()
        quality_row.setSpacing(8)
        quality_label = label(tr("result.quality"), "small", parent=card)
        quality_label.setFont(body_font(10, 600))
        quality_row.addWidget(quality_label)
        self._quality_select = Select(self._palette, card)
        self._quality_select.setFixedWidth(230)
        for index, fmt in enumerate(info.formats or [VideoFormat("Best available", "best")]):
            text = fmt.label
            self._quality_select.addItem(text, index)
        self._quality_select.currentIndexChanged.connect(self._update_quality_note)
        quality_row.addWidget(self._quality_select)

        self._audio_switch = Switch(self._palette, False, card)
        self._audio_switch.toggled.connect(self._on_audio_toggled)
        audio_label = label(tr("result.audio_only"), "small", parent=card)
        audio_label.setFont(body_font(10))
        quality_row.addWidget(self._audio_switch)
        quality_row.addWidget(audio_label)
        quality_row.addStretch(1)

        self._video_size_note = label("", "small", parent=card)
        quality_row.addWidget(self._video_size_note)
        self._download_video_button = QPushButton(tr("result.download_video"))
        self._download_video_button.setObjectName("VideoDownloadButton")
        self._download_video_button.setFixedHeight(40)
        self._download_video_button.setMinimumWidth(168)
        self._download_video_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._download_video_button.setIcon(icon("download", "#FFFFFF", 15))
        self._download_video_button.clicked.connect(self._download_video_clicked)
        quality_row.addWidget(self._download_video_button)
        right.addLayout(quality_row)
        layout.addLayout(right, 1)
        self._current_video_info = info
        self._current_video_page = result.final_url or result.url
        self._update_quality_note()
        return card

    def _selected_format(self) -> VideoFormat:
        info = getattr(self, "_current_video_info", None)
        if not info:
            return VideoFormat("Best available", "best")
        formats = info.formats or [VideoFormat("Best available", "best")]
        index = max(0, min(self._quality_select.currentIndex(), len(formats) - 1))
        return formats[index]

    def _update_quality_note(self) -> None:
        fmt = self._selected_format()
        if self._audio_switch.isChecked():
            self._video_size_note.setText(
                tr("result.audio_hint", format=self.settings.audio_format.upper())
            )
        elif fmt.filesize:
            self._video_size_note.setText(tr("result.estimated", size=human_size(fmt.filesize)))
        elif fmt.detail:
            self._video_size_note.setText(fmt.detail)
        else:
            self._video_size_note.setText("")

    def _on_audio_toggled(self, enabled: bool) -> None:
        self._quality_select.setEnabled(not enabled)
        self._download_video_button.setText(
            tr("result.download_audio") if enabled else tr("result.download_video")
        )
        self._update_quality_note()

    def _download_video_clicked(self) -> None:
        info = getattr(self, "_current_video_info", None)
        if info is None:
            return
        self.video_download_requested.emit(
            info,
            self._selected_format(),
            self._audio_switch.isChecked(),
            self._current_video_page,
        )

    def _build_gallery_tab(self, items: list[MediaItem], key: str) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        gallery = GalleryPanel(
            items,
            self._selected_ids,
            self._palette,
            self.settings.image_min_width,
            page,
        )
        gallery.selection_changed.connect(self._on_gallery_selection)
        gallery.preview_requested.connect(self.preview_requested)
        gallery.download_requested.connect(lambda item: self.media_download_requested.emit([item]))
        self._galleries.append(gallery)
        layout.addWidget(gallery)
        return page

    def _show_tab(self, key: str) -> None:
        self._current_tab = key
        order = list(self._tab_buttons.keys())
        if key in order:
            self._tab_stack.setCurrentIndex(order.index(key))
        for name, button in self._tab_buttons.items():
            button.setChecked(name == key)

    def _on_gallery_selection(self) -> None:
        for gallery in self._galleries:
            gallery.sync_selection()
        self._update_selection()

    def _clear_selection(self) -> None:
        self._selected_ids.clear()
        for gallery in self._galleries:
            gallery.sync_selection()
        if self._result:
            for item in self._result.media:
                item.selected = False
        self._update_selection()

    def _update_selection(self) -> None:
        if not hasattr(self, "_selection_bar") or self._result is None:
            return
        selected = [item for item in self._result.media if item.id in self._selected_ids]
        count = len(selected)
        self._selection_bar.setVisible(bool(count))
        self._selection_label.setText(tr("result.selected", count=count))
        size = sum(item.size or 0 for item in selected)
        self._selection_size.setText(
            tr("result.estimated", size=human_size(size)) if size else ""
        )
        self._download_selected_button.setEnabled(bool(count))

    def _download_selected(self) -> None:
        if self._result is None:
            return
        selected = [item for item in self._result.media if item.id in self._selected_ids]
        if selected:
            self.media_download_requested.emit(selected)

    def current_result(self) -> AnalysisResult | None:
        return self._result
