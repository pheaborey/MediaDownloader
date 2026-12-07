"""URL analysis orchestration: fast HTML scan, yt-dlp metadata and browser fallback."""

from __future__ import annotations

import re
import threading
from typing import Callable
from urllib.parse import urlparse

import requests
from PySide6.QtCore import QObject, Signal, Slot

from ..config import Settings
from ..i18n import tr
from .browser_scan import BrowserScanner, browser_available
from .models import AnalysisResult, MediaItem
from .parser import build_video_info, looks_blocked, merge_browser_payload, parse_html
from .reader import analyze_reader
from .utils import (
    UA,
    absolute_url,
    clean_text,
    guess_ext,
    headers_for,
    host_of,
    normalize_url,
)

VIDEO_HOSTS = {
    "youtube.com",
    "youtu.be",
    "m.youtube.com",
    "music.youtube.com",
    "tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "facebook.com",
    "fb.watch",
    "m.facebook.com",
    "instagram.com",
    "instagr.am",
    "twitter.com",
    "x.com",
    "vimeo.com",
    "player.vimeo.com",
    "dailymotion.com",
    "dai.ly",
    "twitch.tv",
    "clips.twitch.tv",
    "bilibili.com",
    "b23.tv",
    "soundcloud.com",
    "reddit.com",
    "v.redd.it",
    "linkedin.com",
    "snapchat.com",
    "rumble.com",
    "odysee.com",
    "kick.com",
    "streamable.com",
    "douyin.com",
    "v.douyin.com",
    "kuaishou.com",
    "weibo.com",
    "nicovideo.jp",
    "ok.ru",
    "vk.com",
    "bitchute.com",
    "brighteon.com",
    "gab.com",
    "threads.net",
    "tumblr.com",
    "ted.com",
    "imdb.com",
    "coursera.org",
    "skillshare.com",
    "music.apple.com",
    "podcasts.apple.com",
    "spotify.com",
    "open.spotify.com",
}


class AnalyzeError(Exception):
    def __init__(self, message: str, code: str = "error.generic"):
        super().__init__(message)
        self.code = code


def is_known_video_host(url: str) -> bool:
    host = host_of(url)
    return any(host == item or host.endswith("." + item) for item in VIDEO_HOSTS)


def analyze_static(
    url: str, settings: Settings, stage: Callable[[str], None] | None = None
) -> AnalysisResult:
    """Blocking analysis, safe to call from a worker thread."""
    stage = stage or (lambda key: None)
    normalized = normalize_url(url)
    if not normalized:
        raise AnalyzeError(tr("toast.url_invalid"), "toast.url_invalid")

    direct = _try_direct_media(normalized, settings)
    if direct is not None:
        return direct

    known_video = is_known_video_host(normalized)

    if known_video:
        stage("home.loading.ytdlp")
        result = _analyze_video_platform(normalized, settings)
        if result is not None:
            return result

    stage("home.loading.images")
    try:
        response = _fetch_page(normalized, settings)
    except requests.RequestException:
        if known_video:
            raise AnalyzeError(tr("error.network"), "error.network")
        return AnalysisResult(
            url=normalized,
            final_url=normalized,
            title=host_of(normalized),
            site=host_of(normalized),
            protected=True,
            note="network",
        )

    content_type = response.headers.get("content-type", "")
    if content_type and not any(
        token in content_type.lower() for token in ("html", "xml", "text/plain")
    ):
        direct = _direct_from_response(response, normalized)
        if direct is not None:
            return direct

    html = response.text or ""
    result = parse_html(html, response.url or normalized)
    result.final_url = response.url or normalized
    result.url = normalized

    embedded = _find_embedded_video(html)
    if embedded and not result.video:
        stage("home.loading.ytdlp")
        video_result = _analyze_video_platform(embedded, settings, page_url=normalized)
        if video_result and video_result.video:
            video_result.media.extend(result.media)
            video_result.description = video_result.description or result.description
            result = video_result

    if looks_blocked(html, response.status_code, result.image_count):
        result.protected = True
        result.media = []
        if settings.reader_fallback:
            # The built-in renderer is served the same CAPTCHA for some sites,
            # so ask the reader service to render the page before falling back
            # to a hidden Chromium scan.
            reader_result = analyze_reader(normalized, settings, stage=stage)
            if reader_result is not None:
                return reader_result
    return result


def _try_direct_media(url: str, settings: Settings) -> AnalysisResult | None:
    ext = guess_ext(url)
    if ext not in {
        "jpg",
        "jpeg",
        "png",
        "webp",
        "gif",
        "avif",
        "mp4",
        "webm",
        "mov",
        "m3u8",
        "mpd",
    }:
        return None
    try:
        proxies = (
            {"http": settings.proxy, "https": settings.proxy}
            if settings.proxy.strip()
            else None
        )
        response = requests.get(
            url,
            headers=headers_for(url),
            timeout=15,
            stream=True,
            allow_redirects=True,
            proxies=proxies,
        )
        final_url = response.url or url
        content_length = int(response.headers.get("content-length") or 0)
        content_type = (
            response.headers.get("content-type", "").split(";")[0].strip().lower()
        )
        response.close()
    except requests.RequestException:
        return None
    allowed = (
        content_type.startswith("image/")
        or content_type.startswith("video/")
        or content_type
        in {
            "application/vnd.apple.mpegurl",
            "application/x-mpegurl",
            "application/dash+xml",
        }
    )
    if not allowed and ext not in {"mp4", "webm", "m3u8"}:
        return None
    kind = (
        "image"
        if content_type.startswith("image/")
        or ext in {"jpg", "jpeg", "png", "webp", "gif", "avif"}
        else "video"
    )
    file_ext = guess_ext(url, content_type) or ("jpg" if kind == "image" else "mp4")
    item = MediaItem(
        kind=kind,
        url=final_url,
        page_url=url,
        title=clean_text(url.rsplit("/", 1)[-1] or host_of(url), 120),
        thumbnail=final_url if kind == "image" else "",
        ext=file_ext,
        source="direct",
        mime=content_type,
        size=content_length,
    )
    return AnalysisResult(
        url=url,
        final_url=final_url,
        title=item.title or host_of(url),
        site=host_of(final_url),
        thumbnail=final_url if kind == "image" else "",
        media=[item],
        note="direct",
    )


def _direct_from_response(
    response: requests.Response, url: str
) -> AnalysisResult | None:
    content_type = (
        response.headers.get("content-type", "").split(";")[0].strip().lower()
    )
    if not (
        content_type.startswith("image/")
        or content_type.startswith("video/")
        or content_type.startswith("audio/")
    ):
        return None
    final_url = response.url or url
    ext = guess_ext(final_url, content_type) or "bin"
    kind = "image" if content_type.startswith("image/") else "video"
    title = clean_text(final_url.rsplit("/", 1)[-1], 120) or host_of(final_url)
    item = MediaItem(
        kind=kind,
        url=final_url,
        page_url=final_url,
        title=title,
        thumbnail=final_url if kind == "image" else "",
        ext=ext,
        source="direct",
        mime=content_type,
        size=int(response.headers.get("content-length") or 0),
    )
    return AnalysisResult(
        url=url,
        final_url=final_url,
        title=title,
        site=host_of(final_url),
        media=[item],
        thumbnail=url if kind == "image" else "",
        note="direct",
    )


def _fetch_page(url: str, settings: Settings) -> requests.Response:
    proxies = (
        {"http": settings.proxy, "https": settings.proxy}
        if settings.proxy.strip()
        else None
    )
    response = requests.get(
        url,
        timeout=22,
        allow_redirects=True,
        proxies=proxies,
        headers={
            **headers_for(url),
            "Accept-Encoding": "gzip, deflate, br",
        },
    )
    if response.status_code >= 400 and response.status_code not in {401, 403, 429}:
        raise requests.HTTPError(f"HTTP {response.status_code}")
    if len(response.content) > 12_000_000:
        response._content = response.content[:12_000_000]
    return response


def _find_embedded_video(html: str) -> str:
    for match in re.finditer(
        r"""<iframe[^>]+src=["']([^"']+)["']""", html or "", re.IGNORECASE
    ):
        src = match.group(1)
        if any(
            marker in src
            for marker in (
                "youtube.com/embed",
                "player.vimeo.com",
                "dailymotion.com/embed",
                "bilibili.com/player",
                "facebook.com/plugins/video",
            )
        ):
            return absolute_url("https://example.com", src)
    return ""


def _analyze_video_platform(
    url: str, settings: Settings, page_url: str = ""
) -> AnalysisResult | None:
    try:
        import yt_dlp
    except ImportError:
        return None
    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 24,
        "retries": 2,
        "fragment_retries": 2,
        "extract_flat": False,
        "cachedir": False,
        "http_headers": {
            "User-Agent": UA,
            "Accept-Language": "en-US,en;q=0.9",
        },
    }
    if settings.proxy.strip():
        options["proxy"] = settings.proxy.strip()
    if settings.cookies_browser:
        options["cookiesfrombrowser"] = (settings.cookies_browser,)
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            raw = ydl.extract_info(url, download=False)
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    info = build_video_info(raw, page_url or url)
    if not info.title:
        return None
    result = AnalysisResult(
        url=page_url or url,
        final_url=page_url or url,
        title=info.title,
        description=info.description,
        site=info.extractor or host_of(url),
        thumbnail=info.thumbnail,
        video=info,
        note="video-platform",
    )
    if info.thumbnail:
        result.media.append(
            MediaItem(
                kind="image",
                url=info.thumbnail,
                page_url=page_url or url,
                title=f"Cover · {info.title}"[:140],
                thumbnail=info.thumbnail,
                ext=guess_ext(info.thumbnail) or "jpg",
                source="thumbnail",
            )
        )
    return result


class Analyzer(QObject):
    """Non-blocking analysis controller used by the main window."""

    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str, str)
    _static_ready = Signal(int, object, str)
    _browser_ready = Signal(int, object, str)

    def __init__(self, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self._token = 0
        self._scanner: BrowserScanner | None = None
        self._last_url = ""
        self._force_browser = False
        self._pending_result: AnalysisResult | None = None
        self._static_ready.connect(self._on_static_ready)
        self._browser_ready.connect(self._on_browser_ready)

    def analyze(
        self, url: str, force_browser: bool | None = None
    ) -> None:
        normalized = normalize_url(url)
        if not normalized:
            self.failed.emit(tr("toast.url_invalid"), "toast.url_invalid")
            return
        self.cancel()
        self._token += 1
        token = self._token
        self._last_url = normalized
        self._force_browser = (
            self.settings.smart_browser if force_browser is None else bool(force_browser)
        )
        self._pending_result = None
        self.progress.emit("home.loading.hint")
        thread = threading.Thread(
            target=self._run_static,
            args=(token, normalized),
            daemon=True,
        )
        thread.start()

    def cancel(self) -> None:
        self._token += 1
        if self._scanner is not None:
            self._scanner.cancel()
            self._scanner = None

    def _run_static(self, token: int, url: str) -> None:
        try:
            result = analyze_static(url, self.settings, stage=self.progress.emit)
            self._static_ready.emit(token, result, "")
        except AnalyzeError as exc:
            self._static_ready.emit(token, None, exc.code)
        except Exception as exc:  # defensive: never lose a worker error
            self._static_ready.emit(token, None, str(exc) or "error.generic")

    @Slot(int, object, str)
    def _on_static_ready(
        self, token: int, result: AnalysisResult | None, error: str
    ) -> None:
        if token != self._token:
            return
        self._pending_result = result
        force = self._force_browser
        needs_browser = bool(
            self.settings.smart_browser
            and browser_available()
            and (result is None or result.video is None)
            and (
                force
                or result is None
                or result.protected
                or not result.media
            )
        )
        if needs_browser:
            self._start_browser(token)
            return
        if result is None:
            self.failed.emit(error or tr("home.error.title"), "home.error.title")
            return
        self._pending_result = None
        self.finished.emit(result)

    def _start_browser(self, token: int) -> None:
        self.progress.emit("home.loading.browser")
        try:
            self._scanner = BrowserScanner(self)
            self._scanner.finished.connect(self._browser_ready)
            self._scanner.start(token, self._last_url, self.settings)
        except Exception:
            pending = self._pending_result
            self._scanner = None
            if pending is None:
                self.failed.emit(tr("home.error.hint"), "home.error.title")
            else:
                self.finished.emit(pending)
            self._pending_result = None

    @Slot(int, object, str)
    def _on_browser_ready(
        self, token: int, payload: dict | None, error: str
    ) -> None:
        if token != self._token:
            return
        self._scanner = None
        pending = self._pending_result
        self._pending_result = None
        if payload and looks_blocked(
            payload.get("html") or "", 200, len(payload.get("images") or [])
        ):
            # A challenge page can still contain a few icons; never let it
            # replace a real result from the reader service.
            payload = None
        if payload:
            if pending is None:
                pending = AnalysisResult(
                    url=self._last_url, final_url=self._last_url
                )
            pending = merge_browser_payload(pending, payload)
            raw_html = payload.get("html") or ""
            if raw_html:
                try:
                    extra = parse_html(
                        raw_html, payload.get("url") or self._last_url
                    )
                    if extra.title and not pending.title:
                        pending.title = extra.title
                    if extra.description and not pending.description:
                        pending.description = extra.description
                    if extra.thumbnail and not pending.thumbnail:
                        pending.thumbnail = extra.thumbnail
                    if extra.favicon and not pending.favicon:
                        pending.favicon = extra.favicon
                    seen = {(m.kind, m.url) for m in pending.media}
                    for item in extra.media:
                        if (item.kind, item.url) not in seen:
                            seen.add((item.kind, item.url))
                            pending.media.append(item)
                except Exception:
                    pass
        if pending is not None and (pending.media or pending.video):
            if not pending.title:
                pending.title = host_of(pending.final_url or pending.url)
            self.finished.emit(pending)
        elif pending is not None:
            pending.protected = True
            if error:
                pending.note = error
            self.finished.emit(pending)
        else:
            self.failed.emit(error or tr("home.error.title"), "home.error.title")

    def cleanup(self) -> None:
        self.cancel()
