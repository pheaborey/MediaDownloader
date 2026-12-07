"""Crisp, theme-aware line icons rendered from inline SVG."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .config import resource_path

_PATHS: dict[str, str] = {
    "home": '<path d="M4 10.6 12 4l8 6.6V20a1 1 0 0 1-1 1h-4.6v-6.2H9.6V21H5a1 1 0 0 1-1-1z"/>',
    "history": '<circle cx="12" cy="12" r="8.2"/><path d="M12 7.6V12l3.1 1.9"/>',
    "queue": '<path d="M4 6.5h9M4 12h7M4 17.5h5"/><path d="M16.5 9.5v8.2M13.4 14.7l3.1 3.1 3.1-3.1"/>',
    "settings": '<path d="M4 7h8M17 7h3M15 5v4M4 17h3M12 17h8M9 15v4"/>',
    "link": '<path d="M9.5 14.5 14.5 9.5"/><path d="M11 6.4l1.2-1.2a4.3 4.3 0 0 1 6.1 6.1l-1.2 1.2"/><path d="M13 17.6l-1.2 1.2a4.3 4.3 0 0 1-6.1-6.1l1.2-1.2"/>',
    "paste": '<rect x="5" y="4.5" width="14" height="16" rx="2.6"/><path d="M9 4.5V3.6A1.6 1.6 0 0 1 10.6 2h2.8A1.6 1.6 0 0 1 15 3.6v.9"/><path d="M8.5 10h7M8.5 14h7M8.5 18h4"/>',
    "sparkles": '<path d="M12 3.2l1.6 4.7 4.7 1.6-4.7 1.6L12 15.8l-1.6-4.7L5.7 9.5l4.7-1.6z"/><path d="M19 15.2l.8 2.1 2.1.8-2.1.8-.8 2.1-.8-2.1-2.1-.8 2.1-.8z"/><path d="M5 15.2l.6 1.6 1.6.6-1.6.6L5 19.6l-.6-1.6-1.6-.6 1.6-.6z"/>',
    "arrow-right": '<path d="M4 12h15"/><path d="m14 6.8 5.2 5.2-5.2 5.2"/>',
    "arrow-down": '<path d="M12 4v15"/><path d="m6.8 13.8 5.2 5.2 5.2-5.2"/>',
    "download": '<path d="M12 3.5v10.8"/><path d="m7.7 10.2 4.3 4.3 4.3-4.3"/><path d="M4.5 16.2v3.1a1.2 1.2 0 0 0 1.2 1.2h12.6a1.2 1.2 0 0 0 1.2-1.2v-3.1"/>',
    "download-cloud": '<path d="M7.2 17.5H6a3.6 3.6 0 0 1-.5-7.2 5.4 5.4 0 0 1 10.5-1.2 3.9 3.9 0 0 1 .4 7.7h-1.3"/><path d="M12 11.5v9"/><path d="m8.8 17.5 3.2 3.2 3.2-3.2"/>',
    "image": '<rect x="3.4" y="4.4" width="17.2" height="15.2" rx="2.4"/><circle cx="8.6" cy="9.4" r="1.5"/><path d="m4.5 17.5 4.8-4.6a1.5 1.5 0 0 1 2 0l2.4 2.3 2-1.9a1.5 1.5 0 0 1 2 0l3.4 3.2"/>',
    "video": '<rect x="3.4" y="5.4" width="17.2" height="13.2" rx="3"/><path d="m10.4 9.1 4.5 2.9-4.5 2.9z"/>',
    "folder": '<path d="M3.6 7.4a2 2 0 0 1 2-2h4l2 2.2h6.8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5.6a2 2 0 0 1-2-2z"/>',
    "trash": '<path d="M4 7h16M9.5 3.8h5M6.5 7l.8 13a1.4 1.4 0 0 0 1.4 1.3h6.6a1.4 1.4 0 0 0 1.4-1.3l.8-13"/><path d="M10 11v6M14 11v6"/>',
    "play": '<path d="M8.2 5.7v12.6a.8.8 0 0 0 1.2.7l9.7-6.3a.8.8 0 0 0 0-1.4L9.4 5a.8.8 0 0 0-1.2.7z"/>',
    "pause": '<path d="M8 5v14M16 5v14"/>',
    "x": '<path d="M5.5 5.5l13 13M18.5 5.5l-13 13"/>',
    "check": '<path d="m4.5 12.5 5 5 10-11"/>',
    "check-circle": '<circle cx="12" cy="12" r="8.6"/><path d="m8.2 12.2 2.6 2.6 5.2-5.7"/>',
    "chevron-down": '<path d="m6.5 9.5 5.5 5.5 5.5-5.5"/>',
    "chevron-up": '<path d="m6.5 14.5 5.5-5.5 5.5 5.5"/>',
    "chevron-right": '<path d="m9.5 6.5 5.5 5.5-5.5 5.5"/>',
    "chevron-left": '<path d="M14.5 6.5 9 12l5.5 5.5"/>',
    "search": '<circle cx="10.8" cy="10.8" r="6.4"/><path d="m15.5 15.5 4.3 4.3"/>',
    "globe": '<circle cx="12" cy="12" r="8.4"/><path d="M3.8 12h16.4M12 3.6c2.2 2.3 3.3 5.2 3.3 8.4s-1.1 6.1-3.3 8.4c-2.2-2.3-3.3-5.2-3.3-8.4S9.8 5.9 12 3.6z"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.8v2M12 19.2v2M4.5 4.5l1.4 1.4M18.1 18.1l1.4 1.4M2.8 12h2M19.2 12h2M4.5 19.5l1.4-1.4M18.1 5.9l1.4-1.4"/>',
    "moon": '<path d="M20 14.4A8.3 8.3 0 0 1 9.6 4a8.5 8.5 0 1 0 10.4 10.4z"/>',
    "copy": '<rect x="8.4" y="8.4" width="11.2" height="11.2" rx="2.2"/><path d="M15.6 8.4V6.2A2.2 2.2 0 0 0 13.4 4H6.2A2.2 2.2 0 0 0 4 6.2v7.2a2.2 2.2 0 0 0 2.2 2.2h2.2"/>',
    "external": '<path d="M13.5 4.5h6v6"/><path d="m19.5 4.5-8.7 8.7"/><path d="M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/>',
    "refresh": '<path d="M20 11a8 8 0 1 0-2.3 6.2"/><path d="M20 5v6h-6"/>',
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5.2" y="5.2" width="13.6" height="13.6" rx="1.5"/>',
    "restore": '<rect x="4.8" y="7.4" width="11.6" height="11.6" rx="1.4"/><path d="M8.4 7.4V5.8a1 1 0 0 1 1-1H18a1.2 1.2 0 0 1 1.2 1.2v8.6a1 1 0 0 1-1 1h-1.8"/>',
    "clock": '<circle cx="12" cy="12" r="8.3"/><path d="M12 7.4V12l3 1.8"/>',
    "file": '<path d="M6 3.6h7.2L19 9.4v11H6z"/><path d="M13 3.8v5.8h5.8"/>',
    "shield": '<path d="M12 3.5 19 6v5.7c0 4.3-2.8 7.5-7 8.8-4.2-1.3-7-4.5-7-8.8V6z"/><path d="m9 12 2 2 4-4.3"/>',
    "wifi": '<path d="M4 9.2a12 12 0 0 1 16 0"/><path d="M6.7 12.4a8.2 8.2 0 0 1 10.6 0"/><path d="M9.4 15.6a4.2 4.2 0 0 1 5.2 0"/><circle cx="12" cy="19" r=".8" fill="currentColor"/>',
    "music": '<path d="M9 18.2V6.4l9-1.7v11.6"/><circle cx="6.7" cy="18.2" r="2.4"/><circle cx="15.7" cy="16.3" r="2.4"/>',
    "eye": '<path d="M2.8 12S6.3 6.2 12 6.2 21.2 12 21.2 12 17.7 17.8 12 17.8 2.8 12 2.8 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "alert": '<path d="M12 3.4 21 20H3z"/><path d="M12 9.2v4.7M12 17.2v.1"/>',
    "plus": '<path d="M12 4v16M4 12h16"/>',
    "minus": '<path d="M4 12h16"/>',
    "filter": '<path d="M3.5 5.5h17l-6.6 7.7v6l-3.8 1.8v-7.8z"/>',
    "sort": '<path d="M7 4.5v15M4 16.5l3 3 3-3"/><path d="M17 19.5v-15M14 7.5l3-3 3 3"/>',
    "grid": '<rect x="4" y="4" width="6.4" height="6.4" rx="1.4"/><rect x="13.6" y="4" width="6.4" height="6.4" rx="1.4"/><rect x="4" y="13.6" width="6.4" height="6.4" rx="1.4"/><rect x="13.6" y="13.6" width="6.4" height="6.4" rx="1.4"/>',
    "list": '<path d="M8.5 6.5h11M8.5 12h11M8.5 17.5h11"/><circle cx="4.5" cy="6.5" r=".9" fill="currentColor"/><circle cx="4.5" cy="12" r=".9" fill="currentColor"/><circle cx="4.5" cy="17.5" r=".9" fill="currentColor"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "broom": '<path d="m14 4 6 6-3 3-6-6z"/><path d="M11 7 4 14l3 3 7-7"/><path d="M7 17c-1.2 1.2-1.7 2.7-1.7 4.3 1.6 0 3.1-.5 4.3-1.7"/>',
    "lock": '<rect x="4.8" y="10.2" width="14.4" height="10" rx="2.3"/><path d="M8 10.2V7.8a4 4 0 0 1 8 0v2.4"/>',
    "zap": '<path d="M13.2 2.8 5 13.4h5.2l-.6 7.8 8.2-10.6h-5.2z"/>',
    "monitor": '<rect x="3.4" y="4.5" width="17.2" height="12" rx="2.2"/><path d="M8.5 20h7M12 16.5V20"/>',
    "info": '<circle cx="12" cy="12" r="8.6"/><path d="M12 10.8v5.4M12 7.8v.1"/>',
    "dots": '<circle cx="5" cy="12" r="1.2" fill="currentColor"/><circle cx="12" cy="12" r="1.2" fill="currentColor"/><circle cx="19" cy="12" r="1.2" fill="currentColor"/>',
    "database": '<ellipse cx="12" cy="5.6" rx="7.6" ry="3"/><path d="M4.4 5.6v12.8c0 1.7 3.4 3 7.6 3s7.6-1.3 7.6-3V5.6"/><path d="M4.4 12c0 1.7 3.4 3 7.6 3s7.6-1.3 7.6-3"/>',
    "edit": '<path d="M4 20h4.2L19.5 8.7a2.4 2.4 0 0 0-3.4-3.4L4.8 16.6z"/><path d="m14.8 6.8 2.6 2.6"/>',
    "minus-circle": '<circle cx="12" cy="12" r="8.6"/><path d="M8 12h8"/>',
    "cloud": '<path d="M7.2 18.5H6a3.8 3.8 0 0 1-.6-7.6A5.8 5.8 0 0 1 16.6 9a4.2 4.2 0 0 1 .4 8.4h-1.4"/>',
}


@lru_cache(maxsize=600)
def icon_pixmap(name: str, color: str, size: int = 20, dpr: float = 2.0) -> QPixmap:
    path = _PATHS.get(name, _PATHS["info"])
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" '
        f'stroke-linejoin="round">{path}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    px_size = max(8, int(size))
    pixmap = QPixmap(int(px_size * dpr), int(px_size * dpr))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, px_size * dpr, px_size * dpr))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def icon(name: str, color: str, size: int = 20) -> QIcon:
    return QIcon(icon_pixmap(name, color, size))


def logo_icon() -> QIcon:
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pix = logo_pixmap(size)
        result.addPixmap(pix)
    return result


@lru_cache(maxsize=8)
def logo_pixmap(size: int, dpr: float = 2.0) -> QPixmap:
    path = resource_path("assets", "logo.svg")
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if path.exists():
        renderer = QSvgRenderer(str(path))
        renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pix.setDevicePixelRatio(dpr)
    return pix
