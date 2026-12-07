"""Data structures shared by detection, downloads and the interface."""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class MediaItem:
    kind: str  # "image" | "video"
    url: str
    page_url: str = ""
    title: str = ""
    thumbnail: str = ""
    width: int = 0
    height: int = 0
    duration: float = 0.0
    size: int = 0
    ext: str = ""
    source: str = ""  # og:image, json-ld, dom, browser, direct, ...
    note: str = ""
    mime: str = ""
    id: str = field(default_factory=_new_id)
    selected: bool = False

    @property
    def label(self) -> str:
        if self.width and self.height:
            return f"{self.width} × {self.height}"
        return ""

    @property
    def is_image(self) -> bool:
        return self.kind == "image"

    @property
    def is_video(self) -> bool:
        return self.kind == "video"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "MediaItem":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})


@dataclass
class VideoFormat:
    label: str
    selector: str
    ext: str = "mp4"
    height: int = 0
    fps: float = 0
    filesize: int = 0
    note: str = ""
    format_id: str = ""

    @property
    def detail(self) -> str:
        bits: list[str] = []
        if self.height:
            bits.append(f"{self.height}p")
        if self.fps and self.fps > 30:
            bits.append(f"{int(self.fps)} fps")
        if self.filesize:
            from .utils import human_size

            bits.append(human_size(self.filesize))
        return " · ".join(bits)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VideoInfo:
    title: str
    uploader: str = ""
    duration: float = 0.0
    thumbnail: str = ""
    description: str = ""
    webpage_url: str = ""
    view_count: int = 0
    upload_date: str = ""
    extractor: str = ""
    formats: list[VideoFormat] = field(default_factory=list)
    audio_label: str = "Audio only"
    playlist_count: int = 0
    is_live: bool = False

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["formats"] = [f.to_dict() for f in self.formats]
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "VideoInfo":
        known = {f for f in cls.__dataclass_fields__}
        payload = {k: v for k, v in raw.items() if k in known}
        payload["formats"] = [
            VideoFormat(**{k: v for k, v in f.items() if k in VideoFormat.__dataclass_fields__})
            for f in raw.get("formats", [])
        ]
        return cls(**payload)


@dataclass
class AnalysisResult:
    url: str
    final_url: str = ""
    title: str = ""
    description: str = ""
    site: str = ""
    favicon: str = ""
    thumbnail: str = ""
    media: list[MediaItem] = field(default_factory=list)
    video: Optional[VideoInfo] = None
    used_browser: bool = False
    protected: bool = False
    scanned_at: float = field(default_factory=time.time)
    note: str = ""

    @property
    def images(self) -> list[MediaItem]:
        return [m for m in self.media if m.kind == "image"]

    @property
    def videos(self) -> list[MediaItem]:
        return [m for m in self.media if m.kind == "video"]

    @property
    def image_count(self) -> int:
        return sum(1 for m in self.media if m.kind == "image")

    @property
    def video_count(self) -> int:
        return sum(1 for m in self.media if m.kind == "video")

    @property
    def has_video(self) -> bool:
        return self.video is not None or bool(self.videos)

    @property
    def kind(self) -> str:
        if self.video is not None:
            return "mixed" if self.image_count else "video"
        if self.videos and self.images:
            return "mixed"
        if self.videos:
            return "video"
        return "web"

    @property
    def host(self) -> str:
        from .utils import host_of

        return host_of(self.final_url or self.url)

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "final_url": self.final_url,
            "title": self.title,
            "description": self.description,
            "site": self.site,
            "favicon": self.favicon,
            "thumbnail": self.thumbnail,
            "media": [m.to_dict() for m in self.media],
            "video": self.video.to_dict() if self.video else None,
            "used_browser": self.used_browser,
            "protected": self.protected,
            "scanned_at": self.scanned_at,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AnalysisResult":
        known = {f for f in cls.__dataclass_fields__ if f != "media"}
        payload = {k: v for k, v in raw.items() if k in known}
        if raw.get("video"):
            payload["video"] = VideoInfo.from_dict(raw["video"])
        result = cls(**payload)
        result.media = [MediaItem.from_dict(m) for m in raw.get("media", [])]
        return result


@dataclass
class DownloadJob:
    id: str
    title: str
    kind: str  # video | image
    source_url: str
    page_url: str = ""
    thumbnail: str = ""
    quality: str = ""
    mode: str = "direct"  # direct | ytdlp
    status: str = "queued"  # queued | downloading | processing | done | error | cancelled | interrupted
    progress: float = 0.0
    speed: float = 0.0
    eta: int = 0
    downloaded: int = 0
    total: int = 0
    file_path: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    quality_selector: str = ""
    audio_only: bool = False
    ext_hint: str = ""

    @property
    def speed_text(self) -> str:
        from .utils import human_size

        return f"{human_size(self.speed)}" if self.speed else ""

    @property
    def eta_text(self) -> str:
        if not self.eta:
            return ""
        minutes, seconds = divmod(int(self.eta), 60)
        if minutes >= 60:
            hours, minutes = divmod(minutes, 60)
            return f"{hours}h {minutes}m"
        return f"{minutes}:{seconds:02d}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HistoryEntry:
    id: str
    title: str
    kind: str
    path: str
    page_url: str
    source_url: str
    thumbnail: str
    status: str
    size: int
    created_at: float
    quality: str = ""
    host: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "HistoryEntry":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})
