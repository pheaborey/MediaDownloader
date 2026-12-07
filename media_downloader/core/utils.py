"""Small utilities: URLs, filenames, human formats and shell actions."""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
import unicodedata
import ipaddress
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urljoin, urlparse, urlunparse

import requests

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp", "gif", "avif", "bmp", "tiff", "svg"}
VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "mkv", "m4v", "avi", "flv", "m3u8", "mpd", "ts"}
AUDIO_EXTENSIONS = {"mp3", "m4a", "aac", "ogg", "opus", "wav", "flac"}

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_IMG_TAG_RE = re.compile(r"<img[^>]+>", re.IGNORECASE)
_VIDEO_URL_RE = re.compile(
    r"https?://[^\s\"'<>\\]+?\.(?:mp4|webm|mov|m3u8|mpd)(?:\?[^\s\"'<>\\]*)?",
    re.IGNORECASE,
)
_BAD_IMAGE_HINTS = {
    "logo",
    "sprite",
    "icon",
    "avatar",
    "favicon",
    "pixel",
    "tracking",
    "transparent",
    "spacer",
    "loading",
    "placeholder",
    "1x1",
    "blank",
}


def host_of(url: str) -> str:
    try:
        host = urlparse(url).netloc.lower()
        return host[4:] if host.startswith("www.") else host
    except ValueError:
        return ""


def normalize_url(raw: str) -> str | None:
    """Return a normalized http(s) URL or None."""
    if not raw:
        return None
    value = raw.strip().strip("<>\"'").strip()
    if not value:
        return None
    if value.startswith("//"):
        value = "https:" + value
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = "https://" + value
    try:
        parsed = urlparse(value)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    hostname = parsed.hostname or ""
    is_ip = False
    try:
        ipaddress.ip_address(hostname)
        is_ip = True
    except ValueError:
        is_ip = False
    if "." not in hostname and hostname.lower() not in {"localhost"} and not is_ip:
        return None
    # Strip surrounding punctuation copied from chat / markdown.
    cleaned = urlunparse(parsed._replace(fragment=""))
    return cleaned


def extract_urls(text: str) -> list[str]:
    out: list[str] = []
    for match in _URL_RE.findall(text or ""):
        url = normalize_url(match.rstrip(".,;:)]}"))
        if url and url not in out:
            out.append(url)
    return out


def human_size(size: int | float, decimals: int = 1) -> str:
    try:
        size = float(size or 0)
    except (TypeError, ValueError):
        return "—"
    if size <= 0:
        return "—"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = min(int(math.log(size, 1024)), len(units) - 1)
    value = size / (1024**index)
    if index == 0:
        return f"{int(value)} B"
    if value >= 100:
        return f"{value:.0f} {units[index]}"
    return f"{value:.{decimals}f} {units[index]}"


def human_duration(seconds: float | int | None) -> str:
    try:
        seconds = int(seconds or 0)
    except (TypeError, ValueError):
        return ""
    if seconds <= 0:
        return ""
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def human_date(ts: float, fmt: str = "%b %d, %Y") -> str:
    try:
        return datetime.fromtimestamp(ts).strftime(fmt)
    except (OSError, ValueError, TypeError):
        return ""


def format_count(value: int | None) -> str:
    try:
        n = int(value or 0)
    except (TypeError, ValueError):
        return ""
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def guess_ext(url: str, mime: str = "") -> str:
    mime_map = {
        "image/jpeg": "jpg",
        "image/png": "png",
        "image/webp": "webp",
        "image/gif": "gif",
        "image/avif": "avif",
        "image/svg+xml": "svg",
        "video/mp4": "mp4",
        "video/webm": "webm",
        "video/quicktime": "mov",
        "application/vnd.apple.mpegurl": "m3u8",
        "application/x-mpegURL": "m3u8",
        "audio/mpeg": "mp3",
        "audio/mp4": "m4a",
        "audio/aac": "aac",
        "audio/ogg": "ogg",
    }
    if mime:
        clean = mime.split(";")[0].strip().lower()
        if clean in mime_map:
            return mime_map[clean]
    try:
        path = unquote(urlparse(url).path)
        ext = Path(path).suffix.lstrip(".").lower()
        if ext and len(ext) <= 5 and ext.isalnum():
            if ext == "jpeg":
                return "jpg"
            return ext
    except ValueError:
        pass
    return ""


def is_image_url(url: str) -> bool:
    return guess_ext(url) in IMAGE_EXTENSIONS


def is_video_url(url: str) -> bool:
    return guess_ext(url) in VIDEO_EXTENSIONS


def parse_srcset(srcset: str) -> list[tuple[str, float]]:
    """Return [(url, width_or_density)] from a srcset attribute."""
    results: list[tuple[str, float]] = []
    if not srcset:
        return results
    for part in srcset.split(","):
        chunks = part.strip().split()
        if not chunks:
            continue
        url = chunks[0]
        score = 1.0
        if len(chunks) > 1:
            descriptor = chunks[1].lower()
            try:
                if descriptor.endswith("w"):
                    score = float(descriptor[:-1])
                elif descriptor.endswith("x"):
                    score = float(descriptor[:-1]) * 1000
            except ValueError:
                score = 1.0
        results.append((url, score))
    return results


def best_srcset_url(srcset: str) -> str:
    candidates = parse_srcset(srcset)
    if not candidates:
        return ""
    return max(candidates, key=lambda item: item[1])[0]


def dimensions_from_url(url: str) -> tuple[int, int]:
    """Guess raster dimensions from common CDN naming patterns."""
    path = unquote(urlparse(url).path)
    patterns = (
        r"(?:-|_)(\d{2,5})[xX](\d{2,5})(?:[.\-_])",
        r"(?:-|_)(?:tps|w|h)-?(\d{2,5})-(\d{2,5})(?:[.\-_])",
        r"[?&](?:w|width)=(\d{2,5})[&].*?(?:h|height)=(\d{2,5})",
    )
    for pattern in patterns:
        match = re.search(pattern, path + "?" + (urlparse(url).query or ""))
        if match:
            width, height = int(match.group(1)), int(match.group(2))
            if 20 <= width <= 12000 and 20 <= height <= 12000:
                return width, height
    return 0, 0


def is_tiny_image(url: str, width: int = 0, height: int = 0) -> bool:
    if width and height and (width < 40 or height < 40):
        return True
    w, h = dimensions_from_url(url)
    if w and h and (w < 40 or h < 40):
        return True
    lowered = url.lower()
    return any(hint in lowered for hint in _BAD_IMAGE_HINTS)


def absolute_url(base: str, candidate: str) -> str:
    if not candidate:
        return ""
    value = candidate.strip()
    if value.startswith("data:") or value.startswith("blob:"):
        return ""
    if value.startswith("//"):
        return "https:" + value
    try:
        return urljoin(base, value)
    except ValueError:
        return ""


def clean_text(value: str, limit: int = 0) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def sanitize_filename(name: str, fallback: str = "media", max_length: int = 140) -> str:
    name = unicodedata.normalize("NFC", name or "")
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = fallback
    reserved = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if name.split(".")[0].upper() in reserved:
        name = "_" + name
    if len(name) > max_length:
        stem = Path(name).stem[: max_length - 16].rstrip()
        suffix = Path(name).suffix[:10]
        name = stem + suffix
    return name


def unique_path(directory: Path, filename: str) -> Path:
    filename = sanitize_filename(filename)
    path = directory / filename
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(2, 10_000):
        candidate = directory / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    return directory / f"{stem}-{os.getpid()}{suffix}"


def filename_for_media(item: "MediaItem", index: int = 0) -> str:
    title = item.title or f"media-{index + 1}"
    ext = item.ext or guess_ext(item.url) or ("jpg" if item.kind == "image" else "mp4")
    return sanitize_filename(f"{title}.{ext}")


def open_path(path: str | Path) -> bool:
    try:
        target = str(path)
        if sys.platform == "win32":
            os.startfile(target)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", target])
        else:
            subprocess.Popen(["xdg-open", target])
        return True
    except (OSError, AttributeError):
        return False


def reveal_in_explorer(path: str | Path) -> bool:
    try:
        target = Path(path)
        if target.exists() and sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(target)])
            return True
        if target.is_dir():
            return open_path(target)
        if target.parent.exists():
            return open_path(target.parent)
    except OSError:
        pass
    return False


def parse_retry_after(value: str | None) -> float:
    try:
        return max(0.0, float(value or 0))
    except ValueError:
        return 0.0


def headers_for(url: str, referer: str = "") -> dict[str, str]:
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,km;q=0.8",
        "Cache-Control": "no-cache",
    }
    if referer:
        headers["Referer"] = referer
    return headers


def request_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(headers_for(""))
    return session


def looks_like_html(content_type: str = "", body: bytes | str = b"") -> bool:
    if "html" in (content_type or "").lower():
        return True
    prefix = body[:512] if isinstance(body, bytes) else body[:512].encode("utf-8", "ignore")
    lowered = prefix.lower()
    return b"<html" in lowered or b"<!doctype html" in lowered
