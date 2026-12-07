"""Frameless media preview and themed confirmation dialogs."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage, QMouseEvent, QPainter, QPixmap, QWheelEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.models import MediaItem
from ..config import app_data_dir
from ..i18n import tr
from ..icons import icon, icon_pixmap
from ..theme import Palette, body_font, display_font
from .components import IconButton, ImageLoader, Pill, label, set_cursor


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class ImageCanvas(QWidget):
    """Zoomable, pannable image surface with a poster fallback for video."""

    zoom_changed = Signal(int)

    def __init__(self, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._palette = palette
        self._pixmap = QPixmap()
        self._scale = 1.0
        self._offset = QPointF(0, 0)
        self._fit = True
        self._loading = True
        self._failed = False
        self._is_video = False
        self._drag: QPointF | None = None
        self.setMinimumSize(360, 280)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        set_cursor(self)

    # ------------------------------------------------------------------ state
    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def set_video(self, is_video: bool) -> None:
        self._is_video = is_video
        self.update()

    def set_loading(self) -> None:
        self._loading = True
        self._failed = False
        self.update()

    def set_failed(self) -> None:
        self._loading = False
        self._failed = True
        self.update()

    def set_image(self, image: QImage) -> None:
        self._loading = False
        self._failed = image.isNull()
        self._pixmap = QPixmap.fromImage(image) if not image.isNull() else QPixmap()
        self.reset_view()
        self.update()

    def has_image(self) -> bool:
        return not self._pixmap.isNull()

    def clear(self) -> None:
        self._pixmap = QPixmap()
        self._loading = False
        self._failed = False
        self.update()

    # ------------------------------------------------------------------ zoom
    def fit_scale(self) -> float:
        if self._pixmap.isNull():
            return 1.0
        width = max(1, self.width() - 24)
        height = max(1, self.height() - 24)
        return min(width / self._pixmap.width(), height / self._pixmap.height(), 1.0)

    def reset_view(self) -> None:
        self._fit = True
        self._offset = QPointF(0, 0)
        self._scale = self.fit_scale()
        self._emit_zoom()

    def zoom_by(self, factor: float) -> None:
        if self._pixmap.isNull():
            return
        center = QPointF(self.width() / 2, self.height() / 2)
        self._zoom_at(center, factor)

    def actual_scale(self) -> float:
        return self._scale

    def _min_scale(self) -> float:
        return max(0.04, self.fit_scale() * 0.35)

    def _zoom_at(self, point: QPointF, factor: float) -> None:
        if self._pixmap.isNull():
            return
        rect = self._image_rect()
        new_scale = _clamp(self._scale * factor, self._min_scale(), 6.0)
        if abs(new_scale - self._scale) < 0.0001:
            return
        if rect.width() > 0 and rect.height() > 0:
            image_x = (point.x() - rect.x()) / max(0.001, rect.width())
            image_y = (point.y() - rect.y()) / max(0.001, rect.height())
        else:
            image_x = image_y = 0.5
        new_w = self._pixmap.width() * new_scale
        new_h = self._pixmap.height() * new_scale
        new_x = point.x() - image_x * new_w
        new_y = point.y() - image_y * new_h
        self._offset = QPointF(
            new_x - (self.width() - new_w) / 2,
            new_y - (self.height() - new_h) / 2,
        )
        self._scale = new_scale
        self._fit = False
        self._emit_zoom()
        self.update()

    def _emit_zoom(self) -> None:
        self.zoom_changed.emit(int(round(self._scale * 100)))

    def _image_rect(self) -> QRectF:
        if self._pixmap.isNull():
            return QRectF()
        width = self._pixmap.width() * self._scale
        height = self._pixmap.height() * self._scale
        return QRectF(
            (self.width() - width) / 2 + self._offset.x(),
            (self.height() - height) / 2 + self._offset.y(),
            width,
            height,
        )

    # ------------------------------------------------------------------ events
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._fit:
            self._scale = self.fit_scale()
            self._emit_zoom()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._pixmap.isNull():
            return
        event.accept()
        factor = 1.16 if event.angleDelta().y() > 0 else 1 / 1.16
        self._zoom_at(event.position(), factor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._pixmap.isNull():
            self._drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag is not None:
            delta = event.position() - self._drag
            self._drag = event.position()
            self._offset += delta
            self._fit = False
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag is not None:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset_view()
            self.update()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        palette = self._palette

        painter.fillRect(self.rect(), QColor(palette.bg_soft))

        if self._pixmap.isNull():
            if self._loading:
                self._paint_placeholder(
                    painter, "image", tr("preview.loading"), palette.text_muted
                )
            elif self._failed:
                self._paint_placeholder(
                    painter, "alert", tr("preview.failed"), palette.danger
                )
            else:
                icon_name = "video" if self._is_video else "image"
                self._paint_placeholder(painter, icon_name, "", palette.text_muted)
            painter.end()
            return

        target = self._image_rect()
        painter.drawPixmap(target, self._pixmap, QRectF(self._pixmap.rect()))
        if self._is_video:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(8, 11, 20, 160))
            center = target.center()
            painter.drawEllipse(center, 34, 34)
            pix = icon_pixmap("play", "#FFFFFF", 28)
            painter.drawPixmap(
                int(center.x() - 14), int(center.y() - 14), pix
            )
        painter.end()

    def _paint_placeholder(
        self, painter: QPainter, icon_name: str, text: str, color: str
    ) -> None:
        center = QPointF(self.width() / 2, self.height() / 2)
        pix = icon_pixmap(icon_name, color, 40)
        painter.drawPixmap(
            int(center.x() - 20), int(center.y() - 40), pix
        )
        if text:
            painter.setPen(QColor(self._palette.text_muted))
            painter.setFont(body_font(12, 500))
            painter.drawText(
                QRectF(0, center.y() + 8, self.width(), 28),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                text,
            )


class PreviewDialog(QDialog):
    """Modal, frameless image/video poster viewer."""

    download_requested = Signal(object)
    open_source_requested = Signal(str)

    def __init__(
        self,
        item: MediaItem,
        palette: Palette,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._item = item
        self._palette = palette
        self._closed_for_action = False
        self._image_url = item.url if item.is_image else ""
        self._media_player: QMediaPlayer | None = None
        self._audio_output: QAudioOutput | None = None
        self._video_widget: QVideoWidget | None = None
        self._canvas: ImageCanvas | None = None
        self._seeking = False
        self.setObjectName("PreviewDialog")
        self.setWindowTitle(tr("preview.title"))
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self._position_over_parent(parent)
        self._build_ui()
        self._retranslate()
        self._load_image()

    # ------------------------------------------------------------------ layout
    def _position_over_parent(self, parent: QWidget | None) -> None:
        window = parent.window() if parent is not None else None
        if window is not None:
            rect = window.frameGeometry()
            screen_rect = window.screen().availableGeometry() if window.screen() else None
        else:
            screen = QGuiApplication.primaryScreen()
            rect = screen.availableGeometry() if screen else None
            screen_rect = rect
        if rect is None or rect.width() < 640 or rect.height() < 480:
            screen = QGuiApplication.primaryScreen()
            rect = screen.availableGeometry() if screen else None
        if rect is not None:
            margin = 18
            available = rect.adjusted(margin, margin, -margin, -margin)
            if screen_rect is not None:
                available = available.intersected(screen_rect)
            self.setGeometry(available)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 28, 28, 28)
        outer.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)
        self._root = QFrame(self)
        self._root.setObjectName("PreviewRoot")
        self._root.setMaximumSize(1080, 760)
        self._root.setMinimumSize(620, 460)
        self._root.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        row.addWidget(self._root, 18)
        row.addStretch(1)
        outer.addLayout(row, 1)
        outer.addStretch(1)

        layout = QVBoxLayout(self._root)
        layout.setContentsMargins(20, 17, 20, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(11)
        icon_wrap = QFrame(self._root)
        icon_wrap.setObjectName("EmptyIconWrap")
        icon_wrap.setFixedSize(46, 46)
        icon_layout = QVBoxLayout(icon_wrap)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        self._header_icon = QLabel()
        self._header_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._header_icon.setPixmap(
            icon_pixmap(
                "video" if self._item.is_video else "image",
                self._palette.accent_glow,
                21,
            )
        )
        icon_layout.addWidget(self._header_icon)
        header.addWidget(icon_wrap)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        self._title = label(self._item.title or self._fallback_title(), "h2", parent=self._root)
        self._title.setFont(display_font(18, 700))
        self._title.setMaximumWidth(760)
        self._subtitle = label("", "small", parent=self._root)
        self._subtitle.setFont(body_font(10))
        titles.addWidget(self._title)
        titles.addWidget(self._subtitle)
        header.addLayout(titles, 1)

        self._kind = Pill(
            tr("result.video") if self._item.is_video else tr("result.image"),
            "accent",
            self._palette,
            self._root,
        )
        header.addWidget(self._kind)
        close_button = IconButton(
            "x",
            self._palette,
            "text_muted",
            size=15,
            button_size=34,
            tooltip=tr("preview.close"),
            parent=self._root,
            object_name="WindowButton",
        )
        close_button.clicked.connect(self.reject)
        self._close_button = close_button
        header.addWidget(close_button)
        layout.addLayout(header)

        stage = QFrame(self._root)
        stage.setObjectName("PreviewStage")
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(1, 1, 1, 1)
        if self._item.is_video:
            self._video_widget = QVideoWidget(stage)
            stage_layout.addWidget(self._video_widget)
            self._media_player = QMediaPlayer(self)
            self._audio_output = QAudioOutput(self)
            self._media_player.setAudioOutput(self._audio_output)
            self._media_player.setVideoOutput(self._video_widget)
            self._media_player.playbackStateChanged.connect(self._on_playback_state)
            self._media_player.positionChanged.connect(self._on_position_changed)
            self._media_player.durationChanged.connect(self._on_duration_changed)
            self._media_player.errorOccurred.connect(self._on_playback_error)
        else:
            self._canvas = ImageCanvas(self._palette, stage)
            self._canvas.zoom_changed.connect(self._on_zoom)
            stage_layout.addWidget(self._canvas)
        layout.addWidget(stage, 1)

        strip = QFrame(self._root)
        strip.setObjectName("PreviewStrip")
        strip_layout = QHBoxLayout(strip)
        strip_layout.setContentsMargins(13, 9, 13, 9)
        strip_layout.setSpacing(8)

        source_box = QVBoxLayout()
        source_box.setSpacing(1)
        self._source_label = label(tr("preview.source"), "eyebrow", parent=strip)
        self._source_label.setFont(body_font(9, 700))
        self._source_value = label("", "small", parent=strip)
        self._source_value.setFont(body_font(10))
        self._source_value.setMaximumWidth(470)
        source_box.addWidget(self._source_label)
        source_box.addWidget(self._source_value)
        strip_layout.addLayout(source_box, 1)

        self._zoom_out = IconButton(
            "minus",
            self._palette,
            "text_dim",
            size=14,
            button_size=30,
            tooltip=tr("preview.zoom_out"),
            parent=strip,
        )
        self._zoom_out.clicked.connect(lambda: self._canvas.zoom_by(1 / 1.2))
        self._zoom_label = label("100%", "small", parent=strip)
        self._zoom_label.setFont(body_font(10, 600))
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_label.setFixedWidth(48)
        self._zoom_in = IconButton(
            "plus",
            self._palette,
            "text_dim",
            size=14,
            button_size=30,
            tooltip=tr("preview.zoom_in"),
            parent=strip,
        )
        self._zoom_in.clicked.connect(lambda: self._canvas.zoom_by(1.2))
        self._reset_zoom = IconButton(
            "refresh",
            self._palette,
            "text_dim",
            size=14,
            button_size=30,
            tooltip=tr("preview.reset_zoom"),
            parent=strip,
        )
        self._reset_zoom.clicked.connect(self._reset_view)
        self._play_button: QPushButton | None = None
        self._position_slider: QSlider | None = None
        self._playback_time: QLabel | None = None
        if self._item.is_video:
            for control in (
                self._zoom_out,
                self._zoom_label,
                self._zoom_in,
                self._reset_zoom,
            ):
                control.hide()
            self._play_button = QPushButton(tr("preview.play"))
            self._play_button.setObjectName("SecondaryButton")
            self._play_button.setFixedHeight(36)
            self._play_button.clicked.connect(self._toggle_playback)
            self._position_slider = QSlider(Qt.Orientation.Horizontal)
            self._position_slider.setRange(0, 0)
            self._position_slider.setMinimumWidth(120)
            self._position_slider.sliderPressed.connect(self._start_seek)
            self._position_slider.sliderReleased.connect(self._finish_seek)
            self._playback_time = label("0:00 / 0:00", "small", parent=strip)
            strip_layout.addWidget(self._play_button)
            strip_layout.addWidget(self._position_slider, 1)
            strip_layout.addWidget(self._playback_time)
        strip_layout.addWidget(self._zoom_out)
        strip_layout.addWidget(self._zoom_label)
        strip_layout.addWidget(self._zoom_in)
        strip_layout.addWidget(self._reset_zoom)
        strip_layout.addSpacing(4)

        self._open_button = QPushButton(tr("preview.open_browser"))
        self._open_button.setObjectName("SecondaryButton")
        self._open_button.setFixedHeight(36)
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.setIcon(icon("external", self._palette.text_dim, 14))
        self._open_button.clicked.connect(self._open_source)
        strip_layout.addWidget(self._open_button)

        self._download_button = QPushButton(
            tr("preview.download_video")
            if self._item.is_video
            else tr("preview.download")
        )
        self._download_button.setObjectName("PrimaryButton")
        self._download_button.setFixedHeight(36)
        self._download_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._download_button.setIcon(icon("download", "#FFFFFF", 14))
        self._download_button.clicked.connect(self._download)
        strip_layout.addWidget(self._download_button)

        layout.addWidget(strip)

    # ------------------------------------------------------------------ data
    def _fallback_title(self) -> str:
        name = self._item.url.rsplit("/", 1)[-1].split("?")[0]
        return name or tr("preview.title")

    def _load_image(self) -> None:
        if self._item.is_video:
            if self._media_player is not None:
                self._media_player.setSource(QUrl(self._item.url))
                self._media_player.play()
            return
        if self._image_url:
            if self._canvas is None:
                return
            self._canvas.set_loading()
            ImageLoader.instance().full_ready.connect(self._on_full_ready)
            ImageLoader.instance().thumb_failed.connect(self._on_image_failed)
            ImageLoader.instance().load_full(
                self._image_url, self._item.page_url or self._item.url
            )
        else:
            self._canvas.set_failed()

    def _on_full_ready(self, url: str, image: QImage) -> None:
        if url != self._image_url:
            return
        if image.isNull():
            self._canvas.set_failed()
            return
        if self._canvas is None:
            return
        self._canvas.set_image(image)
        self._update_dimensions(image.width(), image.height())

    def _on_image_failed(self, url: str) -> None:
        if url == self._image_url and self._canvas is not None:
            self._canvas.set_failed()

    def _toggle_playback(self) -> None:
        if self._media_player is None:
            return
        if self._media_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._media_player.pause()
        else:
            self._media_player.play()

    def _on_playback_state(self, state: QMediaPlayer.PlaybackState) -> None:
        if self._play_button is not None:
            text = (
                tr("preview.pause")
                if state == QMediaPlayer.PlaybackState.PlayingState
                else tr("preview.play")
            )
            self._play_button.setText(text)

    def _on_playback_error(self, _error, _error_string: str) -> None:
        if self._playback_time is not None:
            self._playback_time.setText(tr("preview.video_error"))

    def _start_seek(self) -> None:
        self._seeking = True

    def _finish_seek(self) -> None:
        self._seeking = False
        if self._media_player is not None and self._position_slider is not None:
            self._media_player.setPosition(self._position_slider.value())

    def _on_duration_changed(self, duration: int) -> None:
        if self._position_slider is not None:
            self._position_slider.setRange(0, max(0, duration))
        self._update_playback_time()

    def _on_position_changed(self, position: int) -> None:
        if self._position_slider is not None and not self._seeking:
            self._position_slider.setValue(position)
        self._update_playback_time()

    def _update_playback_time(self) -> None:
        if (
            self._media_player is None
            or self._playback_time is None
        ):
            return
        position = max(0, self._media_player.position() // 1000)
        duration = max(0, self._media_player.duration() // 1000)
        self._playback_time.setText(
            f"{position // 60}:{position % 60:02d} / "
            f"{duration // 60}:{duration % 60:02d}"
        )

    def _update_dimensions(self, width: int, height: int) -> None:
        if width and height:
            bits = [tr("preview.dimensions", w=width, h=height)]
            if self._item.size:
                from ..core.utils import human_size

                bits.append(human_size(self._item.size))
            self._subtitle.setText("  ·  ".join(bits))

    def _on_zoom(self, percent: int) -> None:
        self._zoom_label.setText(f"{percent}%")

    def _reset_view(self) -> None:
        if self._canvas is not None:
            self._canvas.reset_view()
            self._canvas.update()

    def done(self, result: int) -> None:
        if self._media_player is not None:
            self._media_player.stop()
        super().done(result)

    # ------------------------------------------------------------------ actions
    def _download(self) -> None:
        self._closed_for_action = True
        self.download_requested.emit(self._item)
        self.accept()

    def _open_source(self) -> None:
        self._closed_for_action = True
        self.open_source_requested.emit(self._item.page_url or self._item.url)
        self.accept()

    # ------------------------------------------------------------------ language
    def _retranslate(self) -> None:
        source = self._item.page_url or self._item.url
        from ..core.utils import host_of

        site = host_of(source)
        meta = [site] if site else []
        if self._item.width and self._item.height:
            meta.append(tr("preview.dimensions", w=self._item.width, h=self._item.height))
        self._source_value.setText(source)
        self._source_value.setToolTip(source)
        host_text = "  ·  ".join(meta)
        if host_text:
            self._subtitle.setText(host_text)
        self._download_button.setText(
            tr("preview.download_video")
            if self._item.is_video
            else tr("preview.download")
        )
        self._open_button.setText(tr("preview.open_browser"))
        self._close_button.setToolTip(tr("preview.close"))
        self._zoom_in.setToolTip(tr("preview.zoom_in"))
        self._zoom_out.setToolTip(tr("preview.zoom_out"))
        self._reset_zoom.setToolTip(tr("preview.reset_zoom"))
        self._kind.setText(
            tr("result.video") if self._item.is_video else tr("result.image")
        )
        if self._play_button is not None and self._media_player is not None:
            self._on_playback_state(self._media_player.playbackState())
        self._source_label.setText(tr("preview.source"))
        if self._title.text() == "":
            self._title.setText(self._fallback_title())
        self._title.setToolTip(self._item.title or self._fallback_title())

    # ------------------------------------------------------------------ events
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(2, 5, 12, 128))
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            if not self._root.geometry().contains(point):
                self.reject()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._download()
            return
        super().keyPressEvent(event)


class WebPreviewDialog(QDialog):
    """Show a platform video page in an embedded browser."""

    def __init__(self, url: str, palette: Palette, parent: QWidget | None = None):
        super().__init__(parent)
        self._view = None
        self._profile = None
        self._address = None
        self._status = None
        self._back_button = None
        self._forward_button = None
        self.setObjectName("PreviewDialog")
        self.setWindowTitle(tr("preview.title"))
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1120, 760)
        if parent is not None:
            self.move(parent.window().frameGeometry().center() - self.rect().center())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 22, 22, 22)
        root = QFrame(self)
        root.setObjectName("PreviewRoot")
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = label(tr("preview.in_app"), "h2", parent=root)
        title.setFont(display_font(16, 700))
        header.addWidget(title, 1)
        close_button = IconButton(
            "x",
            palette,
            "text_muted",
            size=15,
            button_size=34,
            tooltip=tr("preview.close"),
            parent=root,
            object_name="WindowButton",
        )
        close_button.clicked.connect(self.reject)
        header.addWidget(close_button)
        layout.addLayout(header)
        hint = label(tr("preview.browser_hint"), "small", wrap=True, parent=root)
        layout.addWidget(hint)

        try:
            from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
            from PySide6.QtWebEngineWidgets import QWebEngineView
        except ImportError:
            message = label(tr("preview.failed"), "muted", parent=root)
            message.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(message, 1)
        else:
            profile_dir = app_data_dir() / "browser-profile"
            storage_dir = profile_dir / "storage"
            cache_dir = profile_dir / "cache"
            storage_dir.mkdir(parents=True, exist_ok=True)
            cache_dir.mkdir(parents=True, exist_ok=True)
            self._profile = QWebEngineProfile("bt2-browser", self)
            self._profile.setPersistentStoragePath(str(storage_dir))
            self._profile.setCachePath(str(cache_dir))
            self._profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
            )
            self._view = QWebEngineView(root)
            self._view.setPage(QWebEnginePage(self._profile, self._view))

            toolbar = QHBoxLayout()
            toolbar.setSpacing(6)
            self._back_button = QPushButton(tr("preview.back"), root)
            self._forward_button = QPushButton(tr("preview.forward"), root)
            reload_button = QPushButton(tr("preview.reload"), root)
            for button in (self._back_button, self._forward_button, reload_button):
                button.setObjectName("SecondaryButton")
                button.setFixedHeight(34)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                toolbar.addWidget(button)
            self._back_button.setEnabled(False)
            self._forward_button.setEnabled(False)
            self._back_button.clicked.connect(self._view.back)
            self._forward_button.clicked.connect(self._view.forward)
            reload_button.clicked.connect(self._view.reload)

            self._address = QLineEdit(url, root)
            self._address.setPlaceholderText(tr("preview.address"))
            self._address.setClearButtonEnabled(True)
            self._address.returnPressed.connect(self._navigate)
            toolbar.addWidget(self._address, 1)
            go_button = QPushButton(tr("preview.go"), root)
            go_button.setObjectName("PrimaryButton")
            go_button.setFixedHeight(34)
            go_button.setCursor(Qt.CursorShape.PointingHandCursor)
            go_button.clicked.connect(self._navigate)
            toolbar.addWidget(go_button)
            layout.addLayout(toolbar)

            self._status = label(tr("preview.loading_page"), "small", parent=root)
            layout.addWidget(self._status)
            self._view.urlChanged.connect(self._on_browser_url_changed)
            self._view.loadStarted.connect(
                lambda: self._status.setText(tr("preview.loading_page"))
            )
            self._view.loadFinished.connect(self._on_browser_load_finished)
            layout.addWidget(self._view, 1)
            self._view.setUrl(QUrl(url))

    def _navigate(self) -> None:
        if self._view is None or self._address is None or self._status is None:
            return
        url = QUrl.fromUserInput(self._address.text().strip())
        if not url.isValid() or url.scheme() not in {"http", "https"}:
            self._status.setText(tr("preview.http_only"))
            return
        self._view.setUrl(url)

    def _on_browser_url_changed(self, url: QUrl) -> None:
        if self._address is not None:
            self._address.setText(url.toString())
        if self._view is not None:
            history = self._view.history()
            if self._back_button is not None:
                self._back_button.setEnabled(history.canGoBack())
            if self._forward_button is not None:
                self._forward_button.setEnabled(history.canGoForward())

    def _on_browser_load_finished(self, loaded: bool) -> None:
        if self._status is not None:
            self._status.setText(
                tr("preview.page_loaded") if loaded else tr("preview.page_failed")
            )
        self._on_browser_url_changed(self._view.url())

    def done(self, result: int) -> None:
        if self._view is not None:
            self._view.stop()
        super().done(result)


class ConfirmDialog(QDialog):
    """Small themed confirmation window used for destructive actions."""

    def __init__(
        self,
        title: str,
        description: str,
        palette: Palette,
        *,
        confirm_text: str = "",
        cancel_text: str = "",
        danger: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._palette = palette
        self._confirmed = False
        self.setObjectName("ConfirmDialog")
        self.setWindowTitle(title)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setFixedWidth(476)
        self._build_ui(
            title,
            description,
            confirm_text or tr("dialog.confirm"),
            cancel_text or tr("dialog.cancel"),
            danger,
        )
        self.adjustSize()
        if parent is not None:
            self.move(
                parent.window().frameGeometry().center().x() - self.width() // 2,
                parent.window().frameGeometry().center().y() - self.height() // 2,
            )

    def _build_ui(
        self,
        title: str,
        description: str,
        confirm_text: str,
        cancel_text: str,
        danger: bool,
    ) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QFrame(self)
        root.setObjectName("ConfirmRoot")
        outer.addWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        icon_wrap = QFrame(root)
        icon_wrap.setObjectName("EmptyIconWrap")
        icon_wrap.setFixedSize(46, 46)
        icon_layout = QVBoxLayout(icon_wrap)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_label = QLabel()
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setPixmap(
            icon_pixmap(
                "alert" if danger else "info",
                self._palette.danger if danger else self._palette.accent_glow,
                21,
            )
        )
        icon_layout.addWidget(icon_label)
        top.addWidget(icon_wrap)
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        heading = label(title, "h2", wrap=True, parent=root)
        heading.setFont(display_font(18, 700))
        title_box.addWidget(heading)
        top.addLayout(title_box, 1)
        layout.addLayout(top)

        body = label(description, "body", wrap=True, parent=root)
        body.setFont(body_font(12))
        body.setContentsMargins(0, 2, 0, 6)
        layout.addWidget(body)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(cancel_text)
        cancel.setObjectName("SecondaryButton")
        cancel.setFixedHeight(38)
        cancel.setMinimumWidth(98)
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        confirm = QPushButton(confirm_text)
        confirm.setObjectName("DangerButton" if danger else "PrimaryButton")
        confirm.setFixedHeight(38)
        confirm.setMinimumWidth(112)
        confirm.setCursor(Qt.CursorShape.PointingHandCursor)
        confirm.setIcon(
            icon(
                "trash" if danger else "check",
                self._palette.danger if danger else "#FFFFFF",
                14,
            )
        )
        confirm.clicked.connect(self._accept)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)
        self._confirm_button = confirm
        self._cancel_button = cancel

    def _accept(self) -> None:
        self._confirmed = True
        self.accept()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(2, 5, 12, 128))
        painter.end()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._accept()
            return
        super().keyPressEvent(event)

    @classmethod
    def ask(
        cls,
        parent: QWidget | None,
        palette: Palette,
        title: str,
        description: str,
        *,
        confirm_text: str = "",
        cancel_text: str = "",
        danger: bool = False,
    ) -> bool:
        dialog = cls(
            title,
            description,
            palette,
            confirm_text=confirm_text,
            cancel_text=cancel_text,
            danger=danger,
            parent=parent,
        )
        dialog.exec()
        return dialog._confirmed
