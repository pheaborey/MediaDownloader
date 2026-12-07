"""Reusable, custom-painted UI building blocks."""

from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import (
    QEasingCurve,
    QByteArray,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Property,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QImageReader,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..config import THUMB_CACHE_DIR
from ..i18n import tr
from ..icons import icon, icon_pixmap
from ..theme import Palette, body_font, display_font
from ..core.models import DownloadJob, HistoryEntry, MediaItem
from ..core.utils import human_size, human_date

ROLE_ATTR = {
    "display": "text",
    "h1": "text",
    "h2": "text",
    "h3": "text",
    "body": "text_dim",
    "small": "text_muted",
    "muted": "text_muted",
    "eyebrow": "accent_glow",
    "metric": "text",
    "badge": "accent_glow",
    "accent": "accent_glow",
    "success": "success",
    "danger": "danger",
}


def label(
    text: str = "",
    role: str = "body",
    *,
    wrap: bool = False,
    parent: QWidget | None = None,
    selectable: bool = False,
) -> QLabel:
    widget = QLabel(text, parent)
    widget.setProperty("role", role)
    widget.setWordWrap(wrap)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if role in {"display", "h1"}:
        widget.setFont(display_font(42 if role == "display" else 28, 700))
    elif role == "h2":
        widget.setFont(display_font(20, 700))
    elif role == "h3":
        widget.setFont(display_font(15, 600))
    elif role == "metric":
        widget.setFont(display_font(20, 700))
    elif role == "eyebrow":
        widget.setFont(body_font(10, 700))
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    return widget


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_cursor(widget: QWidget, pointing: bool = True) -> None:
    widget.setCursor(
        Qt.CursorShape.PointingHandCursor if pointing else Qt.CursorShape.ArrowCursor
    )


def hline(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setProperty("line", "true")
    line.setFixedHeight(1)
    return line


def add_shadow(widget: QWidget, blur: int = 36, y: int = 10, alpha: int = 90) -> None:
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, y)
    effect.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(effect)


def clear_layout(layout: QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        child_layout = item.layout()
        if widget is not None:
            widget.deleteLater()
        elif child_layout is not None:
            clear_layout(child_layout)


class ImageLoader(QObject):
    """Async image downloader with memory and disk thumbnail caches."""

    thumb_ready = Signal(str, QImage)
    thumb_failed = Signal(str)
    full_ready = Signal(str, QImage)

    _instance: "ImageLoader | None" = None

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.manager = QNetworkAccessManager(self)
        self._memory: OrderedDict[str, QImage] = OrderedDict()
        self._full: OrderedDict[str, QImage] = OrderedDict()
        self._pending: set[str] = set()
        self._pending_full: set[str] = set()
        THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    @classmethod
    def instance(cls) -> "ImageLoader":
        if cls._instance is None:
            cls._instance = ImageLoader()
        return cls._instance

    def _disk_path(self, url: str) -> Path:
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()
        return THUMB_CACHE_DIR / f"{digest}.img"

    def _request(self, url: str, referer: str = "") -> QNetworkRequest:
        request = QNetworkRequest(url)
        request.setRawHeader(b"User-Agent", b"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
        request.setRawHeader(b"Accept", b"image/jpeg,image/png,image/gif,image/webp,image/apng,*/*;q=0.5")
        if not referer and "alicdn.com" in url.lower():
            referer = "https://www.alibaba.com/"
        if referer:
            source = urlsplit(referer)
            host = source.hostname or ""
            if source.scheme.lower() in {"http", "https"} and host:
                netloc = f"[{host}]" if ":" in host else host
                try:
                    port = source.port
                except ValueError:
                    port = None
                if port is not None:
                    netloc += f":{port}"
                origin = f"{source.scheme.lower()}://{netloc}/"
                request.setRawHeader(b"Referer", origin.encode("utf-8"))
        try:
            request.setAttribute(
                QNetworkRequest.Attribute.RedirectPolicyAttribute,
                QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
            )
        except Exception:
            pass
        return request

    def load_thumb(self, url: str, referer: str = "") -> None:
        if not url:
            return
        if url in self._memory:
            self._memory.move_to_end(url)
            self.thumb_ready.emit(url, self._memory[url])
            return
        path = self._disk_path(url)
        if path.exists():
            image = QImage(str(path))
            if not image.isNull():
                self._remember(url, image)
                self.thumb_ready.emit(url, image)
                return
        if url in self._pending:
            return
        self._pending.add(url)
        reply = self.manager.get(self._request(url, referer))
        reply.finished.connect(lambda u=url, r=reply: self._on_thumb_finished(u, r))

    def _on_thumb_finished(self, url: str, reply) -> None:
        self._pending.discard(url)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.thumb_failed.emit(url)
                return
            data = bytes(reply.readAll())
            if len(data) > 16_000_000:
                self.thumb_failed.emit(url)
                return
            image = self._decode(data)
            if image.isNull():
                self.thumb_failed.emit(url)
                return
            try:
                self._disk_path(url).write_bytes(data)
            except OSError:
                pass
            if image.width() > 720:
                image = image.scaled(
                    720,
                    720,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            self._remember(url, image)
            self.thumb_ready.emit(url, image)
        finally:
            reply.deleteLater()

    def load_full(self, url: str, referer: str = "") -> None:
        if not url:
            return
        if url in self._full:
            self._full.move_to_end(url)
            self.full_ready.emit(url, self._full[url])
            return
        if url in self._pending_full:
            return
        self._pending_full.add(url)
        reply = self.manager.get(self._request(url, referer))
        reply.finished.connect(lambda u=url, r=reply: self._on_full_finished(u, r))

    def _on_full_finished(self, url: str, reply) -> None:
        self._pending_full.discard(url)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.thumb_failed.emit(url)
                return
            data = bytes(reply.readAll())
            image = self._decode(data)
            if image.isNull():
                self.thumb_failed.emit(url)
                return
            self._full[url] = image
            while len(self._full) > 12:
                self._full.popitem(last=False)
            self.full_ready.emit(url, image)
        finally:
            reply.deleteLater()

    @staticmethod
    def _decode(data: bytes) -> QImage:
        buffer = QByteArray(data)
        from PySide6.QtCore import QBuffer

        qbuffer = QBuffer(buffer)
        qbuffer.open(QBuffer.OpenModeFlag.ReadOnly)
        reader = QImageReader(qbuffer)
        reader.setAutoTransform(True)
        image = reader.read()
        return image

    def _remember(self, url: str, image: QImage) -> None:
        self._memory[url] = image
        self._memory.move_to_end(url)
        while len(self._memory) > 220:
            self._memory.popitem(last=False)


class Thumbnail(QWidget):
    """Rounded, aspect-filled remote image with a graceful placeholder."""

    clicked = Signal()

    def __init__(
        self,
        url: str = "",
        *,
        radius: int = 12,
        placeholder: str = "image",
        referer: str = "",
        clickable: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._url = ""
        self._image = QImage()
        self._radius = radius
        self._placeholder = placeholder
        self._referer = referer
        self._clickable = clickable
        self._palette: Palette | None = None
        self.setMinimumSize(40, 40)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        ImageLoader.instance().thumb_ready.connect(self._on_loaded)
        ImageLoader.instance().thumb_failed.connect(self._on_failed)
        if url:
            self.set_url(url)

    def set_url(self, url: str, referer: str | None = None) -> None:
        if referer is not None:
            self._referer = referer
        if url == self._url:
            return
        self._url = url or ""
        self._image = QImage()
        if url:
            ImageLoader.instance().load_thumb(url, self._referer)
        self.update()

    def set_placeholder_icon(self, name: str) -> None:
        self._placeholder = name
        self.update()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def _on_loaded(self, url: str, image: QImage) -> None:
        if url == self._url:
            self._image = image
            self.update()

    def _on_failed(self, url: str) -> None:
        if url == self._url:
            self._image = QImage()
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)
        p = self._palette
        base = QColor(p.card_alt if p else "#141C31")
        painter.fillRect(rect, base)

        if not self._image.isNull():
            image_rect = QRectF(self._image.rect())
            target = rect
            source_ratio = image_rect.width() / max(1.0, image_rect.height())
            target_ratio = target.width() / max(1.0, target.height())
            if source_ratio > target_ratio:
                new_w = target.height() * source_ratio
                source = QRectF(
                    (image_rect.width() - image_rect.height() * target_ratio) / 2,
                    0,
                    image_rect.height() * target_ratio,
                    image_rect.height(),
                )
            else:
                source = QRectF(
                    0,
                    (image_rect.height() - image_rect.width() / target_ratio) / 2,
                    image_rect.width(),
                    image_rect.width() / target_ratio,
                )
            painter.drawImage(target, self._image, source)
            # Soft top/bottom scrim keeps overlay controls readable.
            gradient = QLinearGradient(0, 0, 0, rect.height())
            gradient.setColorAt(0, QColor(0, 0, 0, 45))
            gradient.setColorAt(0.28, QColor(0, 0, 0, 0))
            gradient.setColorAt(1, QColor(0, 0, 0, 60))
            painter.fillPath(path, gradient)
        else:
            radius = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.7)
            accent = QColor(p.accent if p else "#7C5CFF")
            accent.setAlpha(22)
            radius.setColorAt(0, accent)
            radius.setColorAt(1, QColor(0, 0, 0, 0))
            painter.fillPath(path, radius)
            color = QColor(p.text_muted if p else "#6C7793")
            color.setAlpha(170)
            pix = icon_pixmap(self._placeholder, color.name(), 26)
            painter.drawPixmap(
                int((rect.width() - 26) / 2),
                int((rect.height() - 26) / 2),
                pix,
            )
        painter.end()

    def mouseReleaseEvent(self, event) -> None:
        if self._clickable and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class IconButton(QPushButton):
    def __init__(
        self,
        icon_name: str,
        palette: Palette,
        role: str = "text_dim",
        *,
        size: int = 18,
        button_size: int = 36,
        tooltip: str = "",
        parent: QWidget | None = None,
        object_name: str = "IconButton",
    ):
        super().__init__(parent)
        self.icon_name = icon_name
        self.icon_role = role
        self.icon_size = size
        self._palette = palette
        self.setObjectName(object_name)
        self.setFixedSize(button_size, button_size)
        self.setIconSize(QSize(size, size))
        self.setIcon(icon(icon_name, getattr(palette, role)))
        set_cursor(self)
        if tooltip:
            self.setToolTip(tooltip)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.setIcon(icon(self.icon_name, getattr(palette, self.icon_role)))

    def set_icon_name(self, name: str) -> None:
        self.icon_name = name
        self.setIcon(icon(name, getattr(self._palette, self.icon_role)))


class NavButton(QPushButton):
    def __init__(
        self,
        text: str,
        icon_name: str,
        palette: Palette,
        parent: QWidget | None = None,
    ):
        super().__init__(text, parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setFixedHeight(43)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.icon_name = icon_name
        self._palette = palette
        self._badge = 0
        self.toggled.connect(lambda _: self.update())

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def set_badge(self, count: int) -> None:
        if count != self._badge:
            self._badge = max(0, int(count))
            self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = self._palette
        color = p.accent_glow if self.isChecked() else p.text_muted
        pix = icon_pixmap(self.icon_name, color, 19)
        painter.drawPixmap(15, int((self.height() - 19) / 2), pix)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.accent))
            painter.drawRoundedRect(QRectF(0, 13, 3, 17), 1.5, 1.5)
        if self._badge:
            text = "9+" if self._badge > 9 else str(self._badge)
            font = body_font(9, 700)
            painter.setFont(font)
            metrics = QFontMetrics(font)
            width = max(18, metrics.horizontalAdvance(text) + 8)
            rect = QRectF(self.width() - width - 11, (self.height() - 17) / 2, width, 17)
            painter.setBrush(QColor(p.accent))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 8.5, 8.5)
            painter.setPen(QColor("#FFFFFF"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.end()


class Switch(QAbstractButton):
    def __init__(self, palette: Palette, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._palette = palette
        self._position = 1.0 if checked else 0.0
        self._animation = QPropertyAnimation(self, b"position", self)
        self._animation.setDuration(150)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def get_position(self) -> float:
        return self._position

    def set_position(self, value: float) -> None:
        self._position = value
        self.update()

    position = Property(float, get_position, set_position)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        p = self._palette
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        if self.isChecked():
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0, QColor(p.accent))
            gradient.setColorAt(1, QColor(p.accent_2))
            painter.setBrush(gradient)
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            painter.setBrush(QColor(p.border))
            painter.setPen(QPen(QColor(p.border_strong), 1))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        knob_size = 18.0
        knob_x = 3.0 + self._position * (self.width() - knob_size - 6)
        knob = QRectF(knob_x, 3, knob_size, knob_size)
        painter.setBrush(QColor("#FFFFFF"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(knob)
        painter.end()


class Select(QComboBox):
    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setMinimumHeight(38)
        self.setMaxVisibleItems(14)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(10)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pix = icon_pixmap("chevron-down", self._palette.text_muted, 14)
        painter.drawPixmap(self.width() - 24, int((self.height() - 14) / 2), pix)
        painter.end()


class SegmentedControl(QFrame):
    changed = Signal(str)

    def __init__(
        self,
        options: list[tuple[str, str]],
        current: str,
        palette: Palette,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._palette = palette
        self.setProperty("card", "flat")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        for value, text in options:
            button = QPushButton(text)
            button.setObjectName("SegmentButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedHeight(28)
            self._group.addButton(button)
            self._layout.addWidget(button)
            self._buttons[value] = button
            button.clicked.connect(lambda _=False, v=value: self._select(v))
        self.set_value(current)

    def set_value(self, value: str) -> None:
        button = self._buttons.get(value)
        if button:
            button.setChecked(True)

    def set_option_text(self, value: str, text: str) -> None:
        button = self._buttons.get(value)
        if button:
            button.setText(text)

    def value(self) -> str:
        for value, button in self._buttons.items():
            if button.isChecked():
                return value
        return ""

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette

    def _select(self, value: str) -> None:
        self.changed.emit(value)


class SearchField(QLineEdit):
    def __init__(self, palette: Palette, placeholder: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setObjectName("SearchInput")
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self._action = self.addAction(icon("search", palette.text_muted, 16), QLineEdit.ActionPosition.LeadingPosition)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._action.setIcon(icon("search", palette.text_muted, 16))


class Pill(QLabel):
    TONES = {"accent", "success", "warning", "danger", "neutral"}

    def __init__(self, text: str = "", tone: str = "accent", palette: Palette | None = None, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._tone = tone if tone in self.TONES else "accent"
        self._palette = palette
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_palette(palette) if palette else None

    def set_tone(self, tone: str) -> None:
        self._tone = tone if tone in self.TONES else "accent"
        if self._palette:
            self.set_palette(self._palette)

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        self.setVisible(bool(text))

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        tones = {
            "accent": (palette.accent_soft, palette.accent_glow),
            "success": (palette.success_soft, palette.success),
            "warning": (palette.warning_soft, palette.warning),
            "danger": (palette.danger_soft, palette.danger),
            "neutral": (palette.card_alt, palette.text_dim),
        }
        background, foreground = tones[self._tone]
        self.setStyleSheet(
            f"background: {background}; color: {foreground}; border-radius: 9px; "
            f"padding: 3px 9px; font-size: 10px; font-weight: 600;"
        )


class Spinner(QWidget):
    def __init__(self, palette: Palette, size: int = 42, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.setFixedSize(size, size)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _tick(self) -> None:
        self._angle = (self._angle + 5) % 360
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(4, 4, self.width() - 8, self.height() - 8)
        painter.setPen(QPen(QColor(self._palette.border), 3.2))
        painter.drawEllipse(rect)
        pen = QPen(QColor(self._palette.accent), 3.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, int(-self._angle * 16), int(100 * 16))
        pen2 = QPen(QColor(self._palette.accent_2), 3.2)
        pen2.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen2)
        painter.drawArc(rect, int((-self._angle + 110) * 16), int(42 * 16))
        painter.end()


class EmptyState(QWidget):
    action = Signal()

    def __init__(
        self,
        icon_name: str,
        title: str,
        description: str,
        palette: Palette,
        action_text: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._palette = palette
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 40, 20, 40)
        layout.setSpacing(10)
        layout.addStretch(1)

        icon_wrap = QFrame()
        icon_wrap.setObjectName("EmptyIconWrap")
        icon_wrap.setFixedSize(66, 66)
        icon_layout = QVBoxLayout(icon_wrap)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        self._icon = QLabel()
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon.setPixmap(icon_pixmap(icon_name, palette.accent_glow, 28))
        icon_layout.addWidget(self._icon)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(icon_wrap)
        row.addStretch(1)
        layout.addLayout(row)

        self._title = label(title, "h2", parent=self)
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setFont(display_font(20, 700))
        self._desc = label(description, "body", wrap=True, parent=self)
        self._desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._desc.setMaximumWidth(430)
        self._desc.setFont(body_font(13))
        row2 = QHBoxLayout()
        row2.addStretch(1)
        row2.addWidget(self._desc)
        row2.addStretch(1)
        layout.addWidget(self._title)
        layout.addLayout(row2)

        self._action = QPushButton(action_text)
        self._action.setObjectName("SecondaryButton")
        self._action.setFixedHeight(38)
        self._action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action.setVisible(bool(action_text))
        self._action.clicked.connect(self.action.emit)
        action_row = QHBoxLayout()
        action_row.addStretch(1)
        action_row.addWidget(self._action)
        action_row.addStretch(1)
        layout.addSpacing(4)
        layout.addLayout(action_row)
        layout.addStretch(1)
        self._icon_name = icon_name

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._icon.setPixmap(icon_pixmap(self._icon_name, palette.accent_glow, 28))

    def set_texts(self, title: str, description: str, action_text: str = "") -> None:
        self._title.setText(title)
        self._desc.setText(description)
        self._action.setText(action_text)
        self._action.setVisible(bool(action_text))


class Toast(QFrame):
    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("Toast")
        self._palette = palette
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide_animated)
        self._effect = QGraphicsDropShadowEffect(self)
        self._effect.setBlurRadius(32)
        self._effect.setOffset(0, 10)
        self._effect.setColor(QColor(0, 0, 0, 110))
        self.setGraphicsEffect(self._effect)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(14, 11, 12, 11)
        self._layout.setSpacing(10)
        self._icon = QLabel()
        self._icon.setFixedSize(20, 20)
        self._text = label("", "body", parent=self)
        self._text.setFont(body_font(12, 500))
        self._action = QPushButton()
        self._action.setObjectName("LinkButton")
        self._action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._layout.addWidget(self._icon)
        self._layout.addWidget(self._text, 1)
        self._layout.addWidget(self._action)
        self._opacity = None
        self._animation = QPropertyAnimation(self, b"windowOpacity", self)
        self._animation.setDuration(180)
        self.hide()
        self._callback = None

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.setStyleSheet(
            f"QFrame#Toast {{ background: {palette.card_alt}; border: 1px solid {palette.border_strong}; "
            f"border-radius: 12px; }}"
        )

    def show_toast(
        self,
        message: str,
        level: str = "info",
        action_text: str = "",
        callback=None,
        duration: int = 4200,
    ) -> None:
        palette = self._palette
        role = {"success": "check-circle", "error": "alert", "info": "info"}.get(level, "info")
        color = {
            "success": palette.success,
            "error": palette.danger,
            "info": palette.accent_glow,
        }.get(level, palette.accent_glow)
        self._icon.setPixmap(icon_pixmap(role, color, 20))
        self._text.setText(message)
        self._callback = callback
        self._action.setVisible(bool(action_text))
        self._action.setText(action_text)
        try:
            self._action.clicked.disconnect()
        except RuntimeError:
            pass
        if action_text:
            self._action.clicked.connect(self._run_action)
        self.setStyleSheet(
            f"QFrame#Toast {{ background: {palette.card_alt}; border: 1px solid {palette.border_strong}; "
            f"border-radius: 12px; }}"
        )
        self.adjustSize()
        self.setFixedWidth(max(300, min(460, self._text.sizeHint().width() + 130)))
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        self._timer.start(duration)

    def _run_action(self) -> None:
        if self._callback:
            self._callback()
        self.hide_animated()

    def hide_animated(self) -> None:
        self._timer.stop()
        self.hide()

    def _place(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        margin = 24
        self.move(
            parent.width() - self.width() - margin,
            parent.height() - self.height() - margin,
        )


class FlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None, margin: int = 0, spacing: int = 14):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.setContentsMargins(margin, margin, margin, margin)
        self.setSpacing(spacing)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRectF(0, 0, width, 0), True)

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(QRectF(rect), False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRectF, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0
        spacing = self.spacing()
        for item in self._items:
            widget = item.widget()
            if widget is not None and not widget.isVisible():
                continue
            item_size = item.sizeHint()
            next_x = x + item_size.width() + spacing
            if next_x - spacing > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + spacing
                next_x = x + item_size.width() + spacing
                line_height = 0
            if not test_only:
                item.setGeometry(
                    QRectF(x, y, item_size.width(), item_size.height()).toRect()
                )
            x = next_x
            line_height = max(line_height, item_size.height())
        return int(y + line_height - rect.y() + margins.bottom())


class MediaCard(QFrame):
    toggled = Signal(object, bool)
    preview_requested = Signal(object)
    download_requested = Signal(object)

    def __init__(
        self,
        item: MediaItem,
        palette: Palette,
        selected: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.item = item
        self._palette = palette
        self._selected = selected
        self.setObjectName("MediaCard")
        self.setProperty("selected", "true" if selected else "false")
        self.setFixedSize(196, 232)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(item.title or item.url)
        self.setMouseTracking(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(7)
        self._thumb = Thumbnail(
            item.thumbnail or item.url,
            radius=10,
            placeholder="video" if item.kind == "video" else "image",
            referer=item.page_url,
            clickable=True,
            parent=self,
        )
        self._thumb.clicked.connect(lambda: self.preview_requested.emit(self.item))
        self._thumb.setFixedHeight(132)
        self._thumb.set_palette(palette)
        layout.addWidget(self._thumb)

        meta = QHBoxLayout()
        meta.setContentsMargins(2, 0, 2, 0)
        meta.setSpacing(5)
        dims = item.label or (tr("media.video") if item.kind == "video" else tr("media.image"))
        self._dims = label(dims, "small", parent=self)
        self._dims.setFont(body_font(10, 500))
        self._size = label(
            human_size(item.size) if item.size else (item.ext.upper() if item.ext else ""),
            "small",
            parent=self,
        )
        self._size.setFont(body_font(10))
        self._size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        meta.addWidget(self._dims, 1)
        meta.addWidget(self._size)
        layout.addLayout(meta)

        title = item.title or (
            tr("media.video") if item.kind == "video" else tr("media.image")
        )
        self._title = label(title, "body", parent=self)
        self._title.setFont(body_font(11, 500))
        self._title.setFixedHeight(17)
        metrics = QFontMetrics(self._title.font())
        self._title.setText(
            metrics.elidedText(title, Qt.TextElideMode.ElideRight, 174)
        )
        layout.addWidget(self._title)

        self._check = QPushButton(self)
        self._check.setCursor(Qt.CursorShape.PointingHandCursor)
        self._check.setFixedSize(27, 27)
        self._check.move(16, 16)
        self._check.raise_()
        self._check.clicked.connect(self.toggle)
        self._refresh_check()

        self._kind = QLabel(
            tr("media.video") if item.kind == "video" else tr("media.image"), self
        )
        self._kind.setStyleSheet(
            "background: rgba(6, 10, 20, 170); color: #FFFFFF; border-radius: 8px; "
            "padding: 3px 8px; font-size: 9px; font-weight: 700;"
        )
        self._kind.adjustSize()
        self._kind.move(196 - self._kind.width() - 16, 17)
        self._kind.raise_()

        if item.kind == "video":
            self._play = QLabel(self)
            self._play.setFixedSize(42, 42)
            self._play.setStyleSheet(
                "background: rgba(8, 11, 20, 150); border: 1px solid rgba(255,255,255,70); "
                "border-radius: 21px;"
            )
            self._play.setPixmap(icon_pixmap("play", "#FFFFFF", 18))
            self._play.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._play.move(int((196 - 42) / 2), 9 + int((132 - 42) / 2))
            self._play.raise_()

        self._preview_btn = QPushButton(self)
        self._preview_btn.setFixedSize(30, 30)
        self._preview_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._preview_btn.setIcon(icon("eye", "#FFFFFF", 16))
        self._preview_btn.setStyleSheet(
            "QPushButton { background: rgba(6, 10, 20, 165); border: 1px solid rgba(255,255,255,50); "
            "border-radius: 9px; } QPushButton:hover { background: rgba(124, 92, 255, 210); }"
        )
        self._preview_btn.move(196 - 30 - 15, 9 + 132 - 30 - 8)
        self._preview_btn.raise_()
        self._preview_btn.hide()
        self._preview_btn.clicked.connect(lambda: self.preview_requested.emit(self.item))

    def toggle(self) -> None:
        self.set_selected(not self._selected)
        self.toggled.emit(self.item, self._selected)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self.setProperty("selected", "true" if selected else "false")
        repolish(self)
        self._refresh_check()

    def _refresh_check(self) -> None:
        p = self._palette
        if self._selected:
            self._check.setIcon(icon("check", "#FFFFFF", 15))
            self._check.setStyleSheet(
                f"QPushButton {{ background: {p.accent}; border: 1px solid {p.accent_glow}; "
                "border-radius: 8px; }"
            )
        else:
            self._check.setIcon(icon("plus", p.text_dim, 14))
            self._check.setStyleSheet(
                f"QPushButton {{ background: {p.card_alt}; border: 1px solid {p.border_strong}; "
                f"border-radius: 8px; }} QPushButton:hover {{ background: {p.accent_soft}; "
                f"border-color: {p.accent}; }}"
            )

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._thumb.set_palette(palette)
        self._refresh_check()

    def enterEvent(self, event) -> None:
        self._preview_btn.show()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._preview_btn.hide()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.preview_requested.emit(self.item)
        super().mouseReleaseEvent(event)


class StreamRow(QFrame):
    download_requested = Signal(object)
    preview_requested = Signal(object)

    def __init__(self, item: MediaItem, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.item = item
        self._palette = palette
        self.setObjectName("StreamRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 10, 12, 10)
        layout.setSpacing(12)
        thumb = Thumbnail(
            item.thumbnail or item.url,
            radius=9,
            placeholder="video",
            referer=item.page_url,
            clickable=True,
            parent=self,
        )
        thumb.clicked.connect(lambda: self.preview_requested.emit(self.item))
        thumb.setFixedSize(116, 66)
        thumb.set_palette(palette)
        layout.addWidget(thumb)

        middle = QVBoxLayout()
        middle.setSpacing(3)
        title = label(item.title or tr("result.video_direct"), "h3", parent=self)
        title.setFont(display_font(13, 600))
        title.setMaximumWidth(540)
        metrics = QFontMetrics(title.font())
        title.setText(metrics.elidedText(title.text(), Qt.TextElideMode.ElideRight, 520))
        sub = label(
            f"{item.ext.upper() or 'VIDEO'} · {tr('result.direct_hint')}", "small", parent=self
        )
        sub.setFont(body_font(10))
        middle.addWidget(title)
        middle.addWidget(sub)
        layout.addLayout(middle, 1)

        quality = Pill(
            f"{item.width}×{item.height}" if item.width and item.height else "STREAM",
            "accent",
            palette,
            self,
        )
        layout.addWidget(quality)

        preview = QPushButton(tr("preview.in_app"))
        preview.setObjectName("SecondaryButton")
        preview.setFixedHeight(34)
        preview.setCursor(Qt.CursorShape.PointingHandCursor)
        preview.setIcon(icon("eye", palette.accent_glow, 15))
        preview.clicked.connect(lambda: self.preview_requested.emit(self.item))
        layout.addWidget(preview)

        download = QPushButton(tr("media.download"))
        download.setObjectName("SecondaryButton")
        download.setFixedHeight(34)
        download.setCursor(Qt.CursorShape.PointingHandCursor)
        download.setIcon(icon("download", palette.accent_glow, 15))
        download.clicked.connect(lambda: self.download_requested.emit(self.item))
        layout.addWidget(download)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette


class JobRow(QFrame):
    cancel_requested = Signal(str)
    open_requested = Signal(object)
    retry_requested = Signal(object)

    def __init__(self, job: DownloadJob, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.job_id = job.id
        self.setObjectName("JobRow")
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(13)
        self._thumb = Thumbnail(
            job.thumbnail or "",
            radius=9,
            placeholder="video" if job.kind == "video" else "image",
            referer=job.page_url,
            parent=self,
        )
        self._thumb.setFixedSize(108, 64)
        self._thumb.set_palette(palette)
        self._layout.addWidget(self._thumb)

        body = QVBoxLayout()
        body.setSpacing(4)
        top = QHBoxLayout()
        self._title = label(job.title, "h3", parent=self)
        self._title.setFont(display_font(13, 600))
        self._title.setMinimumWidth(180)
        self._state = Pill("", "neutral", palette, self)
        top.addWidget(self._title, 1)
        top.addWidget(self._state)
        body.addLayout(top)

        self._sub = label("", "small", parent=self)
        self._sub.setFont(body_font(10))
        body.addWidget(self._sub)
        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.setRange(0, 1000)
        self._progress.setValue(0)
        self._progress.setFixedHeight(6)
        body.addWidget(self._progress)
        bottom = QHBoxLayout()
        self._details = label("", "small", parent=self)
        self._details.setFont(body_font(10))
        self._percent = label("0%", "small", parent=self)
        self._percent.setFont(display_font(11, 600))
        bottom.addWidget(self._details, 1)
        bottom.addWidget(self._percent)
        body.addLayout(bottom)
        self._layout.addLayout(body, 1)

        actions = QVBoxLayout()
        actions.setSpacing(6)
        self._cancel = IconButton("x", palette, "text_muted", size=15, button_size=30, tooltip=tr("queue.cancel"), parent=self)
        self._cancel.clicked.connect(lambda: self.cancel_requested.emit(self.job_id))
        self._open = IconButton("folder", palette, "text_muted", size=15, button_size=30, tooltip=tr("queue.open_folder"), parent=self)
        self._open.clicked.connect(lambda: self.open_requested.emit(job))
        self._retry = IconButton("refresh", palette, "text_muted", size=15, button_size=30, tooltip=tr("queue.retry"), parent=self)
        self._retry.clicked.connect(lambda: self.retry_requested.emit(job))
        actions.addWidget(self._cancel)
        actions.addWidget(self._open)
        actions.addWidget(self._retry)
        self._layout.addLayout(actions)
        self.update_job(job)

    def update_job(self, job: DownloadJob) -> None:
        p = self._palette
        self._thumb.set_url(job.thumbnail or "", job.page_url)
        self._title.setText(
            QFontMetrics(self._title.font()).elidedText(
                job.title, Qt.TextElideMode.ElideRight, 420
            )
        )
        status_key = f"queue.status.{job.status}"
        self._state.setText(tr(status_key))
        tone = {
            "done": "success",
            "error": "danger",
            "cancelled": "neutral",
            "queued": "neutral",
            "processing": "accent",
        }.get(job.status, "accent")
        self._state.set_tone(tone)
        if job.quality:
            quality = job.quality
        else:
            quality = tr("media.video") if job.kind == "video" else tr("media.image")
        sub = quality
        if job.status in {"downloading", "processing"}:
            speed = job.speed_text
            if speed:
                sub = f"{quality} · {speed}/s"
                if job.eta_text:
                    sub += f" · {job.eta_text}"
        elif job.status == "done" and job.file_path:
            sub = f"{quality} · {Path(job.file_path).name}"
        elif job.status == "error" and job.error:
            sub = job.error
        elif job.status == "queued":
            sub = f"{quality} · {tr('queue.waiting')}"
        self._sub.setText(
            QFontMetrics(self._sub.font()).elidedText(sub, Qt.TextElideMode.ElideRight, 560)
        )
        self._progress.setValue(int(max(0, min(100, job.progress)) * 10))
        if job.status == "done":
            self._percent.setText("100%")
        elif job.status == "error":
            self._percent.setText("—")
        else:
            self._percent.setText(f"{job.progress:.0f}%")
        self._details.setText(
            f"{human_size(job.downloaded)} / {human_size(job.total)}"
            if job.total
            else human_size(job.total)
        )
        self._cancel.setVisible(job.status in {"queued", "downloading", "processing"})
        self._retry.setVisible(job.status in {"error", "cancelled", "interrupted"})
        self._open.setVisible(job.status == "done" and bool(job.file_path))
        self._progress.setVisible(job.status not in {"error", "cancelled", "interrupted"})
        if job.status == "done":
            self._progress.setValue(1000)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._thumb.set_palette(palette)
        self._state.set_palette(palette)
        self._cancel.set_palette(palette)
        self._open.set_palette(palette)
        self._retry.set_palette(palette)


class HistoryRow(QFrame):
    open_requested = Signal(object)
    folder_requested = Signal(object)
    remove_requested = Signal(str)
    source_requested = Signal(object)

    def __init__(self, entry: HistoryEntry, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self.entry = entry
        self._palette = palette
        self.setObjectName("HistoryRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(13)
        self._thumb = Thumbnail(
            entry.thumbnail or "",
            radius=9,
            placeholder="video" if entry.kind == "video" else "image",
            referer=entry.page_url,
            parent=self,
        )
        self._thumb.setFixedSize(104, 62)
        self._thumb.set_palette(palette)
        layout.addWidget(self._thumb)

        body = QVBoxLayout()
        body.setSpacing(3)
        top = QHBoxLayout()
        title = label(entry.title, "h3", parent=self)
        title.setFont(display_font(13, 600))
        title.setText(
            QFontMetrics(title.font()).elidedText(entry.title, Qt.TextElideMode.ElideRight, 500)
        )
        self._status = Pill(
            tr(f"queue.status.{entry.status}"),
            "success" if entry.status == "done" else "danger",
            palette,
            self,
        )
        top.addWidget(title, 1)
        top.addWidget(self._status)
        body.addLayout(top)
        date = human_date(entry.created_at, "%b %d, %Y · %H:%M")
        pieces = [entry.host or "media", date]
        if entry.quality:
            pieces.append(entry.quality)
        if entry.size:
            pieces.append(human_size(entry.size))
        sub = label(" · ".join(pieces), "small", parent=self)
        sub.setFont(body_font(10))
        body.addWidget(sub)
        path_label = label(entry.path or entry.page_url, "small", parent=self)
        path_label.setFont(body_font(9))
        path_label.setText(
            QFontMetrics(path_label.font()).elidedText(
                entry.path or entry.page_url, Qt.TextElideMode.ElideMiddle, 520
            )
        )
        body.addWidget(path_label)
        layout.addLayout(body, 1)

        actions = QHBoxLayout()
        actions.setSpacing(4)
        open_btn = IconButton("play", palette, "text_muted", size=15, button_size=32, tooltip=tr("history.open"), parent=self)
        folder_btn = IconButton("folder", palette, "text_muted", size=15, button_size=32, tooltip=tr("history.folder"), parent=self)
        source_btn = IconButton("external", palette, "text_muted", size=15, button_size=32, tooltip=tr("history.redownload"), parent=self)
        remove_btn = IconButton("trash", palette, "text_muted", size=15, button_size=32, tooltip=tr("history.remove"), parent=self)
        open_btn.clicked.connect(lambda: self.open_requested.emit(entry))
        folder_btn.clicked.connect(lambda: self.folder_requested.emit(entry))
        source_btn.clicked.connect(lambda: self.source_requested.emit(entry))
        remove_btn.clicked.connect(lambda: self.remove_requested.emit(entry.id))
        actions.addWidget(open_btn)
        actions.addWidget(folder_btn)
        actions.addWidget(source_btn)
        actions.addWidget(remove_btn)
        layout.addLayout(actions)
        self._buttons = [open_btn, folder_btn, source_btn, remove_btn]
        if entry.status == "error":
            open_btn.setEnabled(False)
            folder_btn.setEnabled(False)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._thumb.set_palette(palette)
        self._status.set_palette(palette)
        for button in self._buttons:
            button.set_palette(palette)


class StatTile(QFrame):
    """Compact metric tile used on the queue and library pages."""

    def __init__(
        self,
        icon_name: str,
        caption: str,
        value: str,
        palette: Palette,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._palette = palette
        self._icon_name = icon_name
        self.setObjectName("StatTile")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 10, 14, 10)
        layout.setSpacing(10)
        self._icon = QLabel()
        self._icon.setFixedSize(18, 18)
        self._icon.setPixmap(icon_pixmap(icon_name, palette.accent_glow, 18))
        layout.addWidget(self._icon)
        text = QVBoxLayout()
        text.setSpacing(0)
        self._value = label(value, "metric", parent=self)
        self._value.setFont(display_font(18, 700))
        self._caption = label(caption, "small", parent=self)
        self._caption.setFont(body_font(9, 600))
        text.addWidget(self._value)
        text.addWidget(self._caption)
        layout.addLayout(text, 1)

    def set_value(self, value: str) -> None:
        self._value.setText(value)

    def set_caption(self, caption: str) -> None:
        self._caption.setText(caption)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._icon.setPixmap(icon_pixmap(self._icon_name, palette.accent_glow, 18))


class SettingRow(QWidget):
    def __init__(self, title: str, description: str, control: QWidget, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setSpacing(18)
        text = QVBoxLayout()
        text.setSpacing(2)
        self._title = label(title, "h3", parent=self)
        self._desc = label(description, "small", wrap=True, parent=self)
        self._title.setFont(display_font(13, 600))
        self._desc.setFont(body_font(11))
        text.addWidget(self._title)
        text.addWidget(self._desc)
        layout.addLayout(text, 1)
        layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette


class FilterChip(QPushButton):
    def __init__(self, text: str, palette: Palette, checked: bool = False, parent: QWidget | None = None):
        super().__init__(text, parent)
        self._palette = palette
        self.setObjectName("Chip")
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(27)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette


class GradientOrb(QWidget):
    """Quiet decorative gradient used in the hero and header cards."""

    def __init__(self, palette: Palette, size: int = 220, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self.setFixedSize(size, size)

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        p = self._palette
        glow = QRadialGradient(rect.center(), rect.width() / 2)
        c1 = QColor(p.accent)
        c1.setAlpha(50 if p.name == "dark" else 28)
        c2 = QColor(p.accent_2)
        c2.setAlpha(30 if p.name == "dark" else 18)
        glow.setColorAt(0, c1)
        glow.setColorAt(0.55, c2)
        glow.setColorAt(1, QColor(0, 0, 0, 0))
        painter.fillRect(rect, glow)
        pen = QPen(QColor(p.accent))
        pen.setWidthF(1.0)
        c = QColor(p.accent)
        c.setAlpha(60)
        pen.setColor(c)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        center = rect.center()
        for factor in (0.28, 0.45, 0.62):
            radius = rect.width() * factor
            painter.drawEllipse(center, radius, radius)
        painter.end()
