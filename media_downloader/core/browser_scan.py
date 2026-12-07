"""Hidden Chromium scan for protected / JavaScript-rendered pages."""

from __future__ import annotations

import json
import os
from typing import Any

from PySide6.QtCore import QObject, QTimer, QUrl, Qt, Signal

from ..config import CACHE_DIR, Settings
from ..i18n import tr

_AVAILABLE: bool | None = None

_EXTRACT_JS = r"""
(function () {
  const abs = (value) => {
    if (!value) return '';
    try {
      if (value.startsWith('data:') || value.startsWith('blob:')) return '';
      return new URL(value, location.href).href;
    } catch (e) { return ''; }
  };
  const meta = (key) => {
    const el = document.querySelector('meta[property="' + key + '"], meta[name="' + key + '"]');
    return el ? (el.getAttribute('content') || '') : '';
  };
  const bestSrcset = (value) => {
    if (!value) return '';
    let best = '', bestScore = -1;
    value.split(',').forEach((part) => {
      const bits = part.trim().split(/\s+/);
      if (!bits[0]) return;
      let score = 1;
      if (bits[1]) {
        const n = parseFloat(bits[1]);
        if (!isNaN(n)) score = bits[1].endsWith('x') ? n * 1000 : n;
      }
      if (score > bestScore) { bestScore = score; best = bits[0]; }
    });
    return best;
  };
  const images = [];
  const seen = new Set();
  const addImage = (url, w, h, alt, source) => {
    url = abs(url);
    if (!url || seen.has(url)) return;
    if (w && h && (w < 60 || h < 60)) return;
    if (!w || !h) {
      if (/(logo|sprite|icon|avatar|favicon|pixel|spacer|loading|placeholder|transparent)/i.test(url)) return;
    }
    seen.add(url);
    images.push({url: url, w: w || 0, h: h || 0, alt: alt || '', source: source || 'dom'});
  };
  document.querySelectorAll('img').forEach((img) => {
    let url = img.currentSrc || img.src || '';
    if (!url) url = bestSrcset(img.getAttribute('srcset') || img.getAttribute('data-srcset') || '');
    if (!url) url = img.getAttribute('data-src') || img.getAttribute('data-lazy-src') || img.getAttribute('data-original') || '';
    const w = img.naturalWidth || parseInt(img.getAttribute('width') || '0', 10) || 0;
    const h = img.naturalHeight || parseInt(img.getAttribute('height') || '0', 10) || 0;
    addImage(url, w, h, img.alt || img.title || '', 'dom');
  });
  document.querySelectorAll('picture source').forEach((source) => {
    addImage(bestSrcset(source.getAttribute('srcset') || ''), 0, 0, '', 'picture');
  });
  document.querySelectorAll('[data-src], [data-lazy-src], [data-original], [data-zoom-image]').forEach((el) => {
    if (el.tagName === 'IMG') return;
    const raw = el.getAttribute('data-src') || el.getAttribute('data-lazy-src') || el.getAttribute('data-original') || el.getAttribute('data-zoom-image');
    if (raw && /\.(jpe?g|png|webp|avif|gif)(\?|$)/i.test(raw)) addImage(raw, 0, 0, '', 'lazy');
  });
  document.querySelectorAll('[style*="background-image"], [style*="background:"]').forEach((el) => {
    const style = el.getAttribute('style') || '';
    const m = style.match(/url\((['"]?)(.*?)\1\)/i);
    if (m && m[2]) addImage(m[2], 0, 0, '', 'css');
  });
  const ogImage = meta('og:image:secure_url') || meta('og:image') || meta('twitter:image');
  addImage(ogImage, 0, 0, '', 'og');
  const videos = [];
  const videoSeen = new Set();
  const addVideo = (url, poster, w, h, duration, title) => {
    url = abs(url);
    if (!url || videoSeen.has(url)) return;
    videoSeen.add(url);
    videos.push({url: url, poster: abs(poster), w: w || 0, h: h || 0, duration: duration || 0, title: title || ''});
  };
  document.querySelectorAll('video').forEach((video) => {
    const poster = video.poster || '';
    const w = video.videoWidth || parseInt(video.getAttribute('width') || '0', 10) || 0;
    const h = video.videoHeight || parseInt(video.getAttribute('height') || '0', 10) || 0;
    const duration = isFinite(video.duration) ? video.duration : 0;
    addVideo(video.currentSrc || video.src || '', poster, w, h, duration, video.title || '');
    video.querySelectorAll('source').forEach((source) => {
      addVideo(source.src || '', poster, w, h, duration, video.title || '');
    });
  });
  const ogVideo = meta('og:video:secure_url') || meta('og:video') || meta('og:video:url') || meta('twitter:player:stream');
  addVideo(ogVideo, ogImage, 0, 0, 0, '');
  const resources = performance.getEntriesByType('resource')
    .map((entry) => entry.name)
    .filter((name) => /\.(mp4|webm|mov|m3u8|mpd)(\?|$)/i.test(name))
    .slice(0, 40);
  const canonical = document.querySelector('link[rel="canonical"]');
  const favicon = document.querySelector('link[rel~="icon"]');
  return JSON.stringify({
    url: location.href,
    title: document.title || meta('og:title') || '',
    description: meta('og:description') || meta('description') || '',
    site: meta('og:site_name') || location.hostname,
    favicon: favicon ? favicon.href : '',
    canonical: canonical ? canonical.href : '',
    ogImage: ogImage,
    images: images.slice(0, 420),
    videos: videos.slice(0, 60),
    resources: resources,
    html: document.documentElement.outerHTML.slice(0, 1600000)
  });
})()
"""

_SCROLL_JS = r"""
new Promise((resolve) => {
  let y = 0;
  let steps = 0;
  const maxY = Math.min(document.body ? document.body.scrollHeight : 0, 14000);
  const step = () => {
    y += 700;
    steps += 1;
    window.scrollTo(0, y);
    if (y < maxY && steps < 40) {
      setTimeout(step, 110);
    } else {
      window.scrollTo(0, 0);
      setTimeout(resolve, 900);
    }
  };
  step();
})
"""


def browser_available() -> bool:
    global _AVAILABLE
    if _AVAILABLE is not None:
        return _AVAILABLE
    if os.environ.get("BT2_DISABLE_BROWSER") == "1":
        _AVAILABLE = False
        return False
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401

        _AVAILABLE = True
    except Exception:
        _AVAILABLE = False
    return _AVAILABLE


class BrowserScanner(QObject):
    """Loads a page in a hidden Chromium view and extracts rendered media."""

    finished = Signal(int, object, str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._token = 0
        self._done = False
        self._view = None
        self._profile = None
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self._on_timeout)

    def start(self, token: int, url: str, settings: Settings) -> None:
        from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self._token = token
        self._done = False
        self._url = url

        self._profile = QWebEngineProfile("bt2-scanner", self)
        self._profile.setHttpUserAgent(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        self._profile.setHttpAcceptLanguage("en-US,en;q=0.9,km;q=0.8")
        try:
            self._profile.setPersistentStoragePath(str(CACHE_DIR / "webprofile"))
            self._profile.setCachePath(str(CACHE_DIR / "webcache"))
        except Exception:
            pass
        if settings.proxy.strip():
            # Chromium proxy configuration is application-wide; the yt-dlp /
            # requests paths still respect the proxy. Keep rendering direct.
            pass

        page = QWebEnginePage(self._profile, self)
        settings_obj = page.settings()
        settings_obj.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings_obj.setAttribute(QWebEngineSettings.WebAttribute.AutoLoadImages, True)
        settings_obj.setAttribute(
            QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False
        )
        settings_obj.setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
        )

        view = QWebEngineView()
        view.setPage(page)
        view.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        view.resize(1360, 1000)
        view.loadFinished.connect(self._on_load_finished)
        page.loadStarted.connect(self._on_load_started)
        self._view = view
        self._page = page
        self._timeout.start(38_000)
        view.show()
        page.load(QUrl(url))

    def cancel(self) -> None:
        if self._done:
            return
        self._done = True
        self._timeout.stop()
        self._cleanup()

    def _on_load_started(self) -> None:
        pass

    def _on_load_finished(self, ok: bool) -> None:
        if self._done:
            return
        if not ok:
            self._finish(None, "load")
            return
        wait = 1600
        try:
            title = (self._page.title() or "").lower()
            if "just a moment" in title or "attention required" in title or "checking" in title:
                wait = 5500
        except Exception:
            pass
        QTimer.singleShot(wait, self._scroll_page)

    def _scroll_page(self) -> None:
        if self._done or self._page is None:
            return
        self._page.runJavaScript(_SCROLL_JS)
        QTimer.singleShot(2600, self._extract)

    def _extract(self) -> None:
        if self._done or self._page is None:
            return
        self._page.runJavaScript(_EXTRACT_JS, self._on_extracted)

    def _on_extracted(self, raw: Any) -> None:
        if self._done:
            return
        payload: dict[str, Any] | None = None
        if isinstance(raw, str) and raw.strip():
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = None
        elif isinstance(raw, dict):
            payload = raw
        if not payload:
            self._finish(None, "extract")
            return
        if not payload.get("images") and not payload.get("videos"):
            self._finish(None, "empty")
            return
        self._finish(payload, "")

    def _on_timeout(self) -> None:
        self._finish(None, "timeout")

    def _finish(self, payload: dict | None, error: str) -> None:
        if self._done:
            return
        self._done = True
        self._timeout.stop()
        self.finished.emit(self._token, payload, error)
        self._cleanup()

    def _cleanup(self) -> None:
        view, page = self._view, getattr(self, "_page", None)
        self._view = None
        self._page = None
        if view is not None:
            try:
                view.stop()
                view.setPage(None)
                view.deleteLater()
            except Exception:
                pass
        if page is not None:
            try:
                page.deleteLater()
            except Exception:
                pass
        if self._profile is not None:
            try:
                self._profile.deleteLater()
            except Exception:
                pass
            self._profile = None
