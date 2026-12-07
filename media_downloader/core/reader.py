"""Last-resort page reader for sites that block direct requests.

Some storefronts (Alibaba among them) answer both plain ``requests`` calls and
the embedded Chromium renderer with a CAPTCHA.  For those pages we can ask a
public reader service to render the page server-side and return HTML.  The
results are parsed here, with dedicated handling for Alibaba product pages so
that the real gallery and product video are surfaced instead of page chrome.

The feature is optional and can be disabled in Settings.
"""

from __future__ import annotations

import html as html_module
import re

import requests
from bs4 import BeautifulSoup

from ..config import Settings
from .models import AnalysisResult, MediaItem
from .parser import _append_image, _append_video, looks_blocked, parse_html
from .utils import UA, clean_text, host_of

READER_ENDPOINT = "https://r.jina.ai/"
_READER_TIMEOUT = 55
_MAX_HTML = 2_400_000

_ALIBABA_TITLE_SUFFIX = re.compile(r"\s*[-|]\s*Buy\b.*$", re.IGNORECASE)
_IMAGE_TRANSFORM = re.compile(
    r"(\.(?:jpe?g|png|webp|avif|gif))_\d+x\d+[^/]*$", re.IGNORECASE
)
_VIDEO_QUALITY = re.compile(r"-(h264|h265)-(hd|sd|ld)\.mp4", re.IGNORECASE)
_QUALITY_LABELS = {"hd": "HD", "sd": "SD", "ld": "Low"}


def is_alibaba(url: str) -> bool:
    host = host_of(url)
    return host == "alibaba.com" or host.endswith(".alibaba.com")


def fetch_reader_html(url: str, settings: Settings) -> str:
    """Return rendered HTML for ``url`` or an empty string on failure."""
    proxies = (
        {"http": settings.proxy, "https": settings.proxy}
        if settings.proxy.strip()
        else None
    )
    try:
        response = requests.get(
            READER_ENDPOINT + url,
            timeout=_READER_TIMEOUT,
            allow_redirects=True,
            proxies=proxies,
            headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml",
                "X-Return-Format": "html",
                "X-Timeout": "40",
            },
        )
    except requests.RequestException:
        return ""
    if response.status_code >= 400:
        return ""
    text = response.text or ""
    if len(text) > _MAX_HTML:
        text = text[:_MAX_HTML]
    lowered = text[:3000].lower()
    if "<html" not in lowered and "<!doctype" not in lowered:
        # Jina can return markdown when HTML rendering is unavailable.  Keep
        # image/link text in that response: the parsers can extract media URLs
        # from it while it remains less destructive than returning no result.
        if not re.search(r"https?://", text, re.IGNORECASE):
            return ""
        if re.search(
            r"(just a moment|captcha|access denied|unusual traffic)",
            text,
            re.IGNORECASE,
        ):
            return ""
    return text


def analyze_reader(
    url: str, settings: Settings, stage=None
) -> AnalysisResult | None:
    """Render ``url`` through the reader and parse its media."""
    stage = stage or (lambda key: None)
    stage("home.loading.reader")
    html = fetch_reader_html(url, settings)
    if not html or looks_blocked(html):
        return None
    if is_alibaba(url):
        result = parse_alibaba_reader(html, url)
    else:
        try:
            result = parse_html(html, url)
        except Exception:
            return None
        result.protected = False
        result.used_browser = True
        result.note = "reader"
    if result is None or (not result.media and not result.video):
        return None
    if not result.title:
        result.title = host_of(url)
    return result


def parse_alibaba_reader(html: str, page_url: str) -> AnalysisResult:
    """Extract the product gallery and product video from Alibaba markup."""
    soup = BeautifulSoup(html or "", "lxml")
    title = _alibaba_title(soup)
    if not title:
        match = re.search(
            r"^Title:\s*(.+)$|^#\s*(.+)$|<title[^>]*>([^<]+)",
            html or "",
            re.IGNORECASE | re.MULTILINE,
        )
        if match:
            title = next((value for value in match.groups() if value), "")
        title = _ALIBABA_TITLE_SUFFIX.sub("", title)
    if not title:
        slug = page_url.rstrip("/").rsplit("/", 1)[-1]
        slug = slug.split("_", 1)[0]
        slug = re.sub(r"[-]+", " ", slug)
        title = clean_text(slug, 180).title()
    description = _meta(soup, "og:description") or _meta(soup, "description")
    site = _meta(soup, "og:site_name") or "Alibaba.com"

    result = AnalysisResult(
        url=page_url,
        final_url=page_url,
        title=clean_text(title, 180),
        description=clean_text(description, 600),
        site=clean_text(site, 80),
        used_browser=True,
        note="reader",
    )

    media: list[MediaItem] = []
    image_seen: set[str] = set()
    video_seen: set[str] = set()

    gallery = _alibaba_gallery_urls(soup)
    for match in re.finditer(r"!\[[^\]]*\]\(([^)\s]+)\)", html or "", re.IGNORECASE):
        raw = html_module.unescape(match.group(1)).replace("\\/", "/")
        if "alicdn.com" in raw.lower():
            lowered = raw.lower()
            if any(
                hint in lowered
                for hint in (
                    "/icon/",
                    "/flag/",
                    "logo",
                    "avatar",
                    "_100x100.",
                    "_80x80.",
                    "_96x96.",
                )
            ):
                continue
            gallery.append(raw)
    if len(gallery) < 30:
        # Jina/Alibaba responses often omit recognizable gallery DOM classes
        # and keep the real assets in scripts or escaped markup instead.
        normalized_html = (html or "").replace("\\/", "/")
        plain_urls = re.findall(
            r"""https?://[^\s"'<>]+""",
            normalized_html,
            re.IGNORECASE,
        )
        for raw in plain_urls:
            raw = raw.replace("\\/", "/").replace("\\u0026", "&")
            raw = raw.rstrip("),];")
            if "alicdn.com" not in raw.lower():
                continue
            if not re.search(r"\.(?:jpe?g|png|webp|avif)(?:[?_.]|$)", raw, re.IGNORECASE):
                continue
            lowered = raw.lower()
            if any(
                hint in lowered
                for hint in (
                    "/flag/",
                    "/icon/",
                    "logo",
                    "avatar",
                    "_100x100.",
                    "_80x80.",
                    "_96x96.",
                )
            ):
                continue
            if re.search(r"[?.__-](?:60|80|96|100|297)[xX][0-9]+", raw, re.IGNORECASE):
                continue
            gallery.append(raw)
    for position, raw in enumerate(gallery):
        url = _full_size_image(raw)
        if not url:
            continue
        _append_image(
            media,
            image_seen,
            url,
            page_url,
            "alibaba-gallery",
            title=f"{result.title} · {position + 1}" if result.title else "",
        )

    for raw, poster in _alibaba_video_urls(html, soup):
        url = _absolute_media(raw)
        if not url:
            continue
        quality = _video_quality(url)
        label = f"{quality} · {result.title}" if quality and result.title else result.title
        _append_video(
            media,
            video_seen,
            url,
            page_url,
            "alibaba-video",
            title=label,
            poster=_absolute_media(poster),
        )

    if not gallery:
        og_image = _meta(soup, "og:image")
        if og_image:
            _append_image(
                media, image_seen, og_image, page_url, "reader:og", result.title
            )

    result.media = media
    if media:
        result.thumbnail = media[0].thumbnail or media[0].url
    fallback_poster = result.thumbnail or next(
        (item.url for item in media if item.kind == "image"), ""
    )
    for item in media:
        if item.kind == "video" and not item.thumbnail:
            item.thumbnail = fallback_poster
    result.protected = False
    return result


# --------------------------------------------------------------------- helpers
def _meta(soup: BeautifulSoup, key: str) -> str:
    el = soup.find("meta", attrs={"property": key}) or soup.find(
        "meta", attrs={"name": key}
    )
    return (el.get("content") or "").strip() if el else ""


def _alibaba_title(soup: BeautifulSoup) -> str:
    title = ""
    if soup.title:
        title = soup.title.get_text(" ", strip=True)
    if not title:
        title = _meta(soup, "og:title")
    title = _ALIBABA_TITLE_SUFFIX.sub("", title)
    title = re.sub(r"\s+", " ", title).strip()
    return title


def _alibaba_gallery_urls(soup: BeautifulSoup) -> list[str]:
    urls: list[str] = []
    for element in soup.select('[data-testid="main-image-thumbnail"]'):
        style = html_module.unescape(element.get("style") or "")
        match = re.search(r"url\((['\"]?)(.*?)\1\)", style, re.IGNORECASE)
        if match and match.group(2):
            urls.append(match.group(2))
    if not urls:
        for img in soup.select(
            "img.current-main-image, .main-image-tc-image-magnifier img, "
            ".detail-gallery img, .main-image img"
        ):
            src = img.get("src") or img.get("data-src") or ""
            if src:
                urls.append(src)
    # Deduplicate while preserving gallery order.
    unique: list[str] = []
    seen: set[str] = set()
    for raw in urls:
        key = _full_size_image(raw)
        if key and key not in seen:
            seen.add(key)
            unique.append(raw)
    return unique


def _alibaba_video_urls(html: str, soup: BeautifulSoup) -> list[tuple[str, str]]:
    """Return ``(video_url, poster_url)`` pairs, preferring H.264 streams."""
    found: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(raw: str, poster: str) -> None:
        url = _absolute_media(raw)
        if not url or url in seen:
            return
        # H.265 streams duplicate the quality ladder and need extra codecs.
        if _VIDEO_QUALITY.search(url) and "-h265-" in url.lower():
            return
        if not re.search(r"\.(?:mp4|m3u8|webm|mov)(?:[?#]|$)", url, re.IGNORECASE):
            return
        seen.add(url)
        found.append((url, poster))

    for video in soup.find_all("video"):
        poster = video.get("poster") or ""
        source = video.get("src") or video.get("data-src") or ""
        add(source, poster)
        for child in video.find_all("source"):
            add(child.get("src") or "", poster)

    for match in re.finditer(
        r'"videoUrl"\s*:\s*"([^"]+)"', html or "", re.IGNORECASE
    ):
        add(match.group(1).replace("\\/", "/"), "")

    return found


def _full_size_image(raw: str) -> str:
    url = _absolute_media(raw)
    if not url:
        return ""
    # Alibaba thumbnails look like ``name.jpg_80x80.jpg``; the original asset
    # is the part before the size suffix.
    return _IMAGE_TRANSFORM.sub(r"\1", url)


def _absolute_media(raw: str) -> str:
    url = html_module.unescape((raw or "").strip())
    if not url:
        return ""
    if url.startswith("//"):
        url = "https:" + url
    elif url.startswith("/"):
        url = "https://www.alibaba.com" + url
    if not url.lower().startswith(("http://", "https://")):
        return ""
    return url


def _video_quality(url: str) -> str:
    match = _VIDEO_QUALITY.search(url)
    if match:
        return _QUALITY_LABELS.get(match.group(2).lower(), "")
    return ""
