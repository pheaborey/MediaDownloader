"""Persistent library and recent-link stores."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ..config import HISTORY_FILE, RECENT_FILE, read_json, write_json
from .models import DownloadJob, HistoryEntry
from .utils import host_of


class HistoryStore(QObject):
    changed = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        raw = read_json(HISTORY_FILE, [])
        self.entries: list[HistoryEntry] = []
        if isinstance(raw, list):
            for item in raw:
                try:
                    self.entries.append(HistoryEntry.from_dict(item))
                except Exception:
                    continue
        self.entries.sort(key=lambda entry: entry.created_at, reverse=True)

    def add_job(self, job: DownloadJob) -> None:
        if job.status not in {"done", "error"}:
            return
        existing = next((entry for entry in self.entries if entry.id == job.id), None)
        entry = HistoryEntry(
            id=job.id,
            title=job.title,
            kind=job.kind,
            path=job.file_path,
            page_url=job.page_url or job.source_url,
            source_url=job.source_url,
            thumbnail=job.thumbnail,
            status=job.status,
            size=job.total,
            created_at=job.finished_at or time.time(),
            quality=job.quality,
            host=host_of(job.page_url or job.source_url),
        )
        if existing is not None:
            self.entries.remove(existing)
        self.entries.insert(0, entry)
        self.entries = self.entries[:300]
        self._save()
        self.changed.emit()

    def remove(self, entry_id: str) -> None:
        remaining = [entry for entry in self.entries if entry.id != entry_id]
        if len(remaining) != len(self.entries):
            self.entries = remaining
            self._save()
            self.changed.emit()

    def clear(self) -> None:
        self.entries = []
        self._save()
        self.changed.emit()

    def find(self, entry_id: str) -> HistoryEntry | None:
        return next((entry for entry in self.entries if entry.id == entry_id), None)

    def total_size(self) -> int:
        return sum(entry.size for entry in self.entries if entry.status == "done")

    def _save(self) -> None:
        write_json(HISTORY_FILE, [entry.to_dict() for entry in self.entries])


class RecentStore(QObject):
    changed = Signal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        raw = read_json(RECENT_FILE, [])
        self.urls: list[str] = [url for url in raw if isinstance(url, str)] if isinstance(raw, list) else []
        self.urls = self.urls[:10]

    def add(self, url: str) -> None:
        if not url:
            return
        self.urls = [url] + [item for item in self.urls if item != url]
        self.urls = self.urls[:10]
        write_json(RECENT_FILE, self.urls)
        self.changed.emit()

    def clear(self) -> None:
        self.urls = []
        write_json(RECENT_FILE, [])
        self.changed.emit()
