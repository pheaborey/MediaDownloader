"""HTML / browser payload parsing for page media detection."""

from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from .models import AnalysisResult, MediaItem, VideoFormat, VideoInfo
from .utils import (
    absolute_url,
    best_srcset_url,
    clean_text,
    dimensions_from_url,
    guess_ext,
    host_of,
    is_image_url,
    is_tiny_image,
    is_video_url,
)

_VIDEO_EXT_RE = re.compile(r"\.(?:mp4|webm|mov|m3u8|mpd)(?:[?#]|$)", re.IGNORECASE)
_IMAGE_IN_SCRIPT_RE = re.compile(
    r"""https?://[^\s"'<>\\]+?\.(?:jpg|jpeg|png|webp|avif)(?:\?[^\s"'<>\\]*)?""",
    re.IGNORECASE,
)
_VIDEO_IN_SCRIPT_RE = re.compile(
    r"""https?://[^\s"'<>\\]+?\.(?:mp4|webm|mov|m3u8|mpd)(?:\?[^\s"'<>\\]*)?""",
    re.IGNORECASE,
)
_BLOCK_MARKERS = (
    "punish",
    "captcha",
    "cf-challenge",
    "cf_chl_opt",
    "just a moment",
    "unusual traffic",
    "verify you are human",
    "robot check",
    "access denied",
    "security check",
    "checking your browser",
)


def looks_blocked(html: str, status: int = 200, image_count: int = 0) -> bool:
    if status in {401, 403, 429, 503}:
        return True
    lowered = (html or "")[:300_000].lower()
    score = sum(1 for marker in _BLOCK_MARKERS if marker in lowered)
    if score >= 2 and image_count < 4:
        return True
    title = ""
    match = re.search(r"<title[^>]*>(.*?)</title>", html or "", re.IGNORECASE | re.DOTALL)
    if match:
        title = clean_text(match.group(1)).lower()
    if title in {"just a moment...", "attention required! | cloudflare", "access denied"}:
        return True
    return False


def _meta_map(soup: BeautifulSoup) -> dict[str, str]:
    values: dict[str, str] = {}
    for meta in soup.find_all("meta"):
        key = (
            meta.get("property")
            or meta.get("name")
            or meta.get("itemprop")
            or meta.get("http-equiv")
            or ""
        ).strip().lower()
        content = (meta.get("content") or "").strip()
        if key and content and key not in values:
            values[key] = content
    return values


def _parse_json_ld(soup: BeautifulSoup) -> list[dict]:
    nodes: list[dict] = []
    for script in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        raw = script.string or script.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except (ValueError, TypeError):
            continue
        stack = [payload]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                nodes.append(node)
                for value in node.values():
                    if isinstance(value, (dict, list)):
                        stack.append(value)
            elif isinstance(node, list):
                stack.extend(node)
    return nodes


def _json_images(node: dict) -> list[str]:
    images: list[str] = []
    for key in ("image", "thumbnailUrl", "contentUrl", "url"):
        value = node.get(key)
        if isinstance(value, str) and is_image_url(value):
            images.append(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, str) and is_image_url(item):
                    images.append(item)
                elif isinstance(item, dict) and isinstance(item.get("url"), str):
                    images.append(item["url"])
    return images


def _srcsets(img) -> str:
    for attr in ("srcset", "data-srcset", "data-lazy-srcset"):
        value = img.get(attr)
        if value:
            return value
    return ""


def _first_url(img, page_url: str) -> str:
    attr_names = (
        "data-original",
        "data-lazy-src",
        "data-src",
        "data-lazy",
        "data-url",
        "data-highres",
        "data-image",
        "data-zoom-image",
        "src",
    )
    srcset = _srcsets(img)
    if srcset:
        candidate = best_srcset_url(srcset)
        if candidate:
            return absolute_url(page_url, candidate)
    for attr in attr_names:
        candidate = img.get(attr)
        if isinstance(candidate, str) and candidate.strip():
            url = absolute_url(page_url, candidate)
            if url:
                return url
    return ""


def _append_image(
    media: list[MediaItem],
    seen: set[str],
    url: str,
    page_url: str,
    source: str,
    title: str = "",
    width: int = 0,
    height: int = 0,
) -> None:
    if not url or not url.lower().startswith(("http://", "https://")):
        return
    if url in seen:
        return
    ext = guess_ext(url)
    if ext and ext not in {"jpg", "jpeg", "png", "webp", "gif", "avif", "bmp", "svg"}:
        return
    if is_tiny_image(url, width, height):
        return
    if not width or not height:
        width, height = dimensions_from_url(url)
    seen.add(url)
    media.append(
        MediaItem(
            kind="image",
            url=url,
            page_url=page_url,
            title=clean_text(title, 120) if title else "",
            thumbnail=url,
            width=width,
            height=height,
            ext=ext or "jpg",
            source=source,
        )
    )


def _append_video(
    media: list[MediaItem],
    seen: set[str],
    url: str,
    page_url: str,
    source: str,
    title: str = "",
    poster: str = "",
    width: int = 0,
    height: int = 0,
    duration: float = 0.0,
) -> None:
    if not url:
        return
    if url.startswith("//"):
        url = "https:" + url
    if not url.lower().startswith(("http://", "https://")):
        return
    # Deduplicate signed variants of the same stream.
    parsed = urlparse(url)
    key = f"{parsed.netloc.lower()}{parsed.path}"
    if key in seen:
        return
    seen.add(key)
    ext = guess_ext(url)
    if ext not in {"mp4", "webm", "mov", "m3u8", "mpd", "mkv", "m4v", "ts"}:
        ext = "m3u8" if ".m3u8" in url.lower() else "mp4"
    media.append(
        MediaItem(
            kind="video",
            url=url,
            page_url=page_url,
            title=clean_text(title, 140) if title else "",
            thumbnail=poster or "",
            width=width,
            height=height,
            duration=duration,
            ext=ext,
            source=source,
            mime="application/vnd.apple.mpegurl" if ext == "m3u8" else f"video/{ext}",
        )
    )


def parse_html(
    html: str,
    page_url: str,
    *,
    title_hint: str = "",
    max_media: int = 350,
) -> AnalysisResult:
    soup = BeautifulSoup(html or "", "lxml")
    meta = _meta_map(soup)
    nodes = _parse_json_ld(soup)

    title = (
        meta.get("og:title")
        or meta.get("twitter:title")
        or title_hint
        or (soup.title.get_text(strip=True) if soup.title else "")
    )
    description = (
        meta.get("og:description")
        or meta.get("twitter:description")
        or meta.get("description")
        or ""
    )
    site = meta.get("og:site_name") or meta.get("application-name") or host_of(page_url)
    favicon = ""
    for rel in ("icon", "shortcut icon", "apple-touch-icon"):
        link = soup.find("link", rel=lambda value, rel=rel: value and rel in " ".join(value).lower())
        if link and link.get("href"):
            favicon = absolute_url(page_url, link.get("href"))
            break
    og_image = (
        meta.get("og:image:secure_url")
        or meta.get("og:image")
        or meta.get("twitter:image")
        or meta.get("twitter:image:src")
        or ""
    )
    og_image = absolute_url(page_url, og_image)
    result = AnalysisResult(
        url=page_url,
        final_url=page_url,
        title=clean_text(title, 180),
        description=clean_text(description, 600),
        site=clean_text(site, 80),
        favicon=favicon,
        thumbnail=og_image,
    )

    media: list[MediaItem] = []
    image_seen: set[str] = set()
    video_seen: set[str] = set()

    if og_image:
        _append_image(media, image_seen, og_image, page_url, "og:image", result.title)
    for key in ("twitter:image", "twitter:image:src", "image", "thumbnailUrl"):
        value = meta.get(key)
        if value:
            _append_image(media, image_seen, absolute_url(page_url, value), page_url, key)

    # Images: normal, lazy-loaded, responsive and CSS backgrounds.
    for img in soup.find_all("img"):
        url = _first_url(img, page_url)
        if not url:
            continue
        width = _int(img.get("width"))
        height = _int(img.get("height"))
        _append_image(
            media,
            image_seen,
            url,
            page_url,
            "dom",
            title=img.get("alt") or "",
            width=width,
            height=height,
        )
        if len(media) >= max_media:
            break

    for source in soup.find_all("source"):
        srcset = source.get("srcset") or source.get("data-srcset") or ""
        if srcset and (source.get("type") or "").startswith("image"):
            url = absolute_url(page_url, best_srcset_url(srcset))
            _append_image(media, image_seen, url, page_url, "source")

    for tag in soup.find_all(style=re.compile(r"background-image", re.I)):
        match = re.search(r"url\((['\"]?)(.*?)\1\)", tag.get("style", ""), re.IGNORECASE)
        if match:
            _append_image(
                media, image_seen, absolute_url(page_url, match.group(2)), page_url, "css"
            )

    # JSON-LD product / article / video images.
    for node in nodes:
        node_type = str(node.get("@type", "")).lower()
        for raw_url in _json_images(node):
            url = absolute_url(page_url, raw_url)
            _append_image(media, image_seen, url, page_url, f"json-ld:{node_type or 'image'}")
        if "videoobject" in node_type:
            content = node.get("contentUrl") or node.get("embedUrl") or ""
            if isinstance(content, str):
                _append_video(
                    media,
                    video_seen,
                    absolute_url(page_url, content),
                    page_url,
                    "json-ld:video",
                    title=node.get("name") or result.title,
                    poster=absolute_url(page_url, node.get("thumbnailUrl") or ""),
                    duration=_duration(node.get("duration")),
                )

    # HTML5 video and sources.
    for video in soup.find_all("video"):
        poster = absolute_url(page_url, video.get("poster") or "")
        title = video.get("title") or result.title
        width = _int(video.get("width"))
        height = _int(video.get("height"))
        for attr in ("src", "data-src"):
            value = video.get(attr)
            if value:
                _append_video(
                    media,
                    video_seen,
                    absolute_url(page_url, value),
                    page_url,
                    "video",
                    title,
                    poster,
                    width,
                    height,
                )
        for child in video.find_all("source"):
            value = child.get("src") or child.get("data-src")
            if value:
                _append_video(
                    media,
                    video_seen,
                    absolute_url(page_url, value),
                    page_url,
                    "video:source",
                    title,
                    poster,
                    width,
                    height,
                )

    for key in (
        "og:video:secure_url",
        "og:video",
        "og:video:url",
        "twitter:player:stream",
        "video:url",
    ):
        value = meta.get(key)
        if value:
            _append_video(
                media,
                video_seen,
                absolute_url(page_url, value),
                page_url,
                key,
                title=result.title,
                poster=og_image,
            )

    # Media URLs embedded in scripts / JSON blobs.
    if len([m for m in media if m.kind == "image"]) < 12:
        for match in _IMAGE_IN_SCRIPT_RE.findall(html[:2_500_000]):
            url = absolute_url(page_url, match.replace("\\/", "/"))
            _append_image(media, image_seen, url, page_url, "script")
            if len(media) >= max_media:
                break

    for match in _VIDEO_IN_SCRIPT_RE.findall(html[:3_000_000]):
        url = absolute_url(page_url, match.replace("\\/", "/"))
        _append_video(media, video_seen, url, page_url, "script", title=result.title, poster=og_image)
        if len([m for m in media if m.kind == "video"]) >= 30:
            break

    result.media = media[:max_media]
    fallback_poster = result.thumbnail or next(
        (item.url for item in result.media if item.kind == "image"), ""
    )
    for item in result.media:
        if item.kind == "video" and not item.thumbnail:
            item.thumbnail = fallback_poster
    return result


def merge_browser_payload(result: AnalysisResult, payload: dict) -> AnalysisResult:
    """Merge a JavaScript extraction payload from the embedded browser."""
    page_url = payload.get("url") or result.final_url or result.url
    result.final_url = page_url
    result.used_browser = True
    if payload.get("title"):
        result.title = clean_text(payload["title"], 180)
    if payload.get("description"):
        result.description = clean_text(payload["description"], 600)
    if payload.get("site"):
        result.site = clean_text(payload["site"], 80)
    if payload.get("favicon"):
        result.favicon = absolute_url(page_url, payload["favicon"])
    if payload.get("ogImage"):
        result.thumbnail = absolute_url(page_url, payload["ogImage"])

    image_seen = {m.url for m in result.media if m.kind == "image"}
    video_seen = {
        f"{urlparse(m.url).netloc.lower()}{urlparse(m.url).path}"
        for m in result.media
        if m.kind == "video"
    }
    media = list(result.media)

    for item in payload.get("images", []):
        url = (
            item.get("url")
            if isinstance(item, dict)
            else str(item)
        )
        if not url:
            continue
        url = absolute_url(page_url, url)
        width = _int(item.get("w")) if isinstance(item, dict) else 0
        height = _int(item.get("h")) if isinstance(item, dict) else 0
        title = item.get("alt", "") if isinstance(item, dict) else ""
        _append_image(media, image_seen, url, page_url, "browser", title, width, height)

    for item in payload.get("videos", []):
        if isinstance(item, str):
            item = {"url": item}
        url = absolute_url(page_url, item.get("url") or "")
        poster = absolute_url(page_url, item.get("poster") or "")
        _append_video(
            media,
            video_seen,
            url,
            page_url,
            "browser",
            title=item.get("title") or result.title,
            poster=poster or result.thumbnail,
            width=_int(item.get("w")),
            height=_int(item.get("h")),
            duration=_duration(item.get("duration")),
        )

    for url in payload.get("resources", []):
        url = absolute_url(page_url, url)
        if is_image_url(url):
            _append_image(media, image_seen, url, page_url, "network")
        elif is_video_url(url):
            _append_video(
                media,
                video_seen,
                url,
                page_url,
                "network",
                title=result.title,
                poster=result.thumbnail,
            )

    result.media = media
    if not result.thumbnail:
        result.thumbnail = next(
            (m.thumbnail or m.url for m in result.media if m.kind == "image"),
            "",
        )
    for item in result.media:
        if item.kind == "video" and not item.thumbnail:
            item.thumbnail = result.thumbnail
    result.protected = False
    return result


def build_video_info(raw: dict, page_url: str) -> VideoInfo:
    """Convert a yt-dlp info dict into the app's VideoInfo."""
    formats_raw = raw.get("formats") or []
    heights: dict[int, dict] = {}
    audio_filesize = 0
    audio_ext = "m4a"
    for fmt in formats_raw:
        if not isinstance(fmt, dict):
            continue
        vcodec = fmt.get("vcodec") or "none"
        acodec = fmt.get("acodec") or "none"
        if vcodec == "none" and acodec != "none":
            size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
            if size and size > audio_filesize:
                audio_filesize = int(size)
                audio_ext = fmt.get("ext") or "m4a"
            continue
        if vcodec == "none":
            continue
        height = int(fmt.get("height") or 0)
        if not height:
            continue
        current = heights.get(height)
        score = (fmt.get("tbr") or 0, fmt.get("filesize") or 0)
        if current is None or score > (
            current.get("tbr") or 0,
            current.get("filesize") or 0,
        ):
            heights[height] = fmt

    quality_names = {
        4320: "8K",
        2160: "4K",
        1440: "QHD",
        1080: "Full HD",
        720: "HD",
        480: "SD",
        360: "Low",
        240: "Very low",
    }
    formats: list[VideoFormat] = []
    max_height = max(heights) if heights else 0
    for height in sorted(heights, reverse=True)[:9]:
        fmt = heights[height]
        size = int(fmt.get("filesize") or fmt.get("filesize_approx") or 0)
        if not size and fmt.get("tbr"):
            duration = float(raw.get("duration") or 0)
            if duration:
                size = int(float(fmt["tbr"]) * 1000 / 8 * duration + audio_filesize)
        label = f"{quality_names.get(height, '')} {height}p".strip()
        selector = (
            f"bestvideo[height<={height}]+bestaudio/"
            f"best[height<={height}]/best"
        )
        formats.append(
            VideoFormat(
                label=label,
                selector=selector,
                ext=fmt.get("ext") or "mp4",
                height=height,
                fps=float(fmt.get("fps") or 0),
                filesize=size,
                note=fmt.get("format_note") or "",
                format_id=str(fmt.get("format_id") or ""),
            )
        )

    best_size = 0
    if formats:
        best_size = formats[0].filesize
    formats.insert(
        0,
        VideoFormat(
            label="Best available",
            selector="bestvideo+bestaudio/best",
            ext="mp4",
            height=max_height,
            filesize=best_size,
            note="",
            format_id="best",
        ),
    )

    upload_date = str(raw.get("upload_date") or "")
    if len(upload_date) == 8:
        upload_date = f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"

    playlist_count = 0
    if raw.get("_type") == "playlist":
        entries = [e for e in (raw.get("entries") or []) if e]
        playlist_count = int(raw.get("playlist_count") or len(entries) or 0)
        if entries and not raw.get("title"):
            raw["title"] = entries[0].get("title") or "Playlist"
        if entries:
            first = entries[0]
            if not raw.get("thumbnail"):
                raw["thumbnail"] = first.get("thumbnail")
            if not raw.get("duration"):
                raw["duration"] = first.get("duration")
            if not raw.get("uploader"):
                raw["uploader"] = first.get("uploader") or first.get("channel")

    return VideoInfo(
        title=clean_text(raw.get("title") or "Untitled video", 200),
        uploader=clean_text(raw.get("uploader") or raw.get("channel") or "", 100),
        duration=float(raw.get("duration") or 0),
        thumbnail=raw.get("thumbnail") or "",
        description=clean_text(raw.get("description") or "", 800),
        webpage_url=raw.get("webpage_url") or page_url,
        view_count=int(raw.get("view_count") or 0),
        upload_date=upload_date,
        extractor=raw.get("extractor_key") or raw.get("extractor") or "",
        formats=formats,
        audio_label=f"Audio only ({audio_ext.upper()})",
        playlist_count=playlist_count,
        is_live=bool(raw.get("is_live")),
    )


def _int(value) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _duration(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return 0.0
    match = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?$", value)
    if match:
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        seconds = float(match.group(3) or 0)
        return hours * 3600 + minutes * 60 + seconds
    try:
        return float(value)
    except ValueError:
        return 0.0
