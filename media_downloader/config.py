"""Application paths, persisted settings and shared constants."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_NAME = "Media Downloader BT2"
APP_SLUG = "MediaDownloaderBT2"
APP_VERSION = "1.0.0"
AUTHOR = "BT2 Studio"
DEVELOPER_NAME = "Borey Phea"
DEVELOPER_PHONE = "+855 69563236"

IS_WINDOWS = os.name == "nt"


def resource_path(*parts: str) -> Path:
    """Return a bundled asset path, both in source and PyInstaller builds."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath(*parts)


def app_data_dir() -> Path:
    if IS_WINDOWS:
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = base / APP_SLUG
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_download_dir() -> Path:
    downloads = Path.home() / "Downloads"
    if not downloads.exists():
        downloads = Path.home()
    return downloads / APP_NAME


CACHE_DIR = app_data_dir() / "cache"
THUMB_CACHE_DIR = CACHE_DIR / "thumbnails"
LOG_DIR = app_data_dir() / "logs"
SETTINGS_FILE = app_data_dir() / "settings.json"
HISTORY_FILE = app_data_dir() / "history.json"
RECENT_FILE = app_data_dir() / "recent.json"

for _directory in (CACHE_DIR, THUMB_CACHE_DIR, LOG_DIR):
    _directory.mkdir(parents=True, exist_ok=True)


@dataclass
class Settings:
    language: str = "en"  # en | km
    theme: str = "dark"  # dark | light
    download_dir: str = field(default_factory=lambda: str(default_download_dir()))
    max_concurrent: int = 3
    clipboard_watch: bool = True
    minimize_to_tray: bool = False
    smart_browser: bool = True
    reader_fallback: bool = True
    filename_template: str = "%(title).100B [%(id)s].%(ext)s"
    audio_format: str = "mp3"
    image_min_width: int = 200
    cookies_browser: str = ""  # "" | chrome | edge | firefox | brave | opera
    proxy: str = ""
    embed_metadata: bool = True
    open_folder_when_done: bool = False
    window_width: int = 1340
    window_height: int = 880
    window_maximized: bool = False

    def __post_init__(self) -> None:
        self.language = self.language if self.language in {"en", "km"} else "en"
        self.theme = self.theme if self.theme in {"dark", "light"} else "dark"
        try:
            self.max_concurrent = max(1, min(int(self.max_concurrent or 3), 8))
        except (TypeError, ValueError):
            self.max_concurrent = 3
        try:
            self.image_min_width = max(80, min(int(self.image_min_width or 200), 2000))
        except (TypeError, ValueError):
            self.image_min_width = 200
        if not isinstance(self.download_dir, str) or not self.download_dir.strip():
            self.download_dir = str(default_download_dir())

    @property
    def download_path(self) -> Path:
        path = Path(os.path.expandvars(os.path.expanduser(self.download_dir)))
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            path = default_download_dir()
            path.mkdir(parents=True, exist_ok=True)
            self.download_dir = str(path)
        return path

    def save(self) -> None:
        try:
            SETTINGS_FILE.write_text(
                json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    @classmethod
    def load(cls) -> "Settings":
        if SETTINGS_FILE.exists():
            try:
                raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
                known = {f for f in cls.__dataclass_fields__}
                return cls(**{k: v for k, v in raw.items() if k in known})
            except (OSError, ValueError, TypeError):
                pass
        return cls()


def read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return fallback


def write_json(path: Path, payload) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass
