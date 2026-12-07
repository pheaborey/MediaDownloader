"""Concurrent download engine for direct media and yt-dlp streams."""

from __future__ import annotations

import copy
import os
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable

import requests
from PySide6.QtCore import QObject, Signal, Slot

from ..config import Settings
from ..i18n import tr
from .models import DownloadJob, MediaItem, VideoFormat, VideoInfo
from .utils import (
    UA,
    clean_text,
    filename_for_media,
    guess_ext,
    headers_for,
    human_size,
    sanitize_filename,
    unique_path,
)


class DownloadCancelled(Exception):
    pass


class DownloadManager(QObject):
    job_added = Signal(object)
    job_updated = Signal(object)
    job_finished = Signal(object)
    job_removed = Signal(str)
    active_changed = Signal(int)
    message = Signal(str, str)  # text, level

    _worker_update = Signal(object)
    _worker_done = Signal(str)

    def __init__(self, settings: Settings, parent: QObject | None = None):
        super().__init__(parent)
        self.settings = settings
        self.jobs: dict[str, DownloadJob] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._active: set[str] = set()
        self._lock = threading.Lock()
        self._worker_update.connect(self._on_worker_update)
        self._worker_done.connect(self._on_worker_done)

    @property
    def active_count(self) -> int:
        return len(
            [
                job
                for job in self.jobs.values()
                if job.status in {"queued", "downloading", "processing"}
            ]
        )

    @property
    def running_count(self) -> int:
        return len(self._active)

    def active_jobs(self) -> list[DownloadJob]:
        return [
            job
            for job in self.jobs.values()
            if job.status in {"queued", "downloading", "processing"}
        ]

    def has_duplicate(self, source_url: str, quality: str = "") -> bool:
        return any(
            job.source_url == source_url
            and job.quality == quality
            and job.status in {"queued", "downloading", "processing"}
            for job in self.jobs.values()
        )

    def add_media(self, items: list[MediaItem], page_url: str = "") -> list[str]:
        created: list[str] = []
        for item in items:
            if self.has_duplicate(item.url):
                continue
            title = item.title or item.url.rsplit("/", 1)[-1] or "media"
            job = DownloadJob(
                id=self._new_id(),
                title=clean_text(title, 140),
                kind=item.kind,
                source_url=item.url,
                page_url=item.page_url or page_url,
                thumbnail=item.thumbnail or (item.url if item.kind == "image" else ""),
                quality=item.label or "",
                mode="direct",
                ext_hint=item.ext or guess_ext(item.url),
                total=item.size,
            )
            self._enqueue(job)
            created.append(job.id)
        return created

    def add_video(
        self,
        info: VideoInfo,
        fmt: VideoFormat,
        audio_only: bool = False,
        page_url: str = "",
    ) -> str | None:
        quality = "audio" if audio_only else fmt.selector
        if self.has_duplicate(page_url or info.webpage_url, quality):
            return None
        label = f"Audio · {self.settings.audio_format.upper()}" if audio_only else fmt.label
        job = DownloadJob(
            id=self._new_id(),
            title=clean_text(info.title, 140) or "video",
            kind="video",
            source_url=page_url or info.webpage_url,
            page_url=page_url or info.webpage_url,
            thumbnail=info.thumbnail,
            quality=label,
            mode="ytdlp",
            quality_selector=fmt.selector,
            audio_only=audio_only,
            ext_hint=self.settings.audio_format if audio_only else fmt.ext,
            total=fmt.filesize,
        )
        self._enqueue(job)
        return job.id

    def retry(self, job: DownloadJob) -> str:
        clone = copy.copy(job)
        clone.id = self._new_id()
        clone.status = "queued"
        clone.progress = 0
        clone.speed = 0
        clone.eta = 0
        clone.downloaded = 0
        clone.file_path = ""
        clone.error = ""
        clone.created_at = time.time()
        clone.finished_at = 0
        self._enqueue(clone)
        return clone.id

    def remove(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job or job.status in {"downloading", "processing"}:
            return
        self.jobs.pop(job_id, None)
        self.job_removed.emit(job_id)
        self.active_changed.emit(self.active_count)

    def clear_finished(self) -> None:
        for job_id, job in list(self.jobs.items()):
            if job.status in {"done", "error", "cancelled", "interrupted"}:
                self.jobs.pop(job_id, None)
                self.job_removed.emit(job_id)
        self.active_changed.emit(self.active_count)

    def cancel(self, job_id: str) -> None:
        job = self.jobs.get(job_id)
        if not job:
            return
        if job.status == "queued":
            job.status = "cancelled"
            job.finished_at = time.time()
            self._publish(job)
            self.job_finished.emit(replace(job))
            self.active_changed.emit(self.active_count)
            return
        event = self._cancel_events.get(job_id)
        if event is not None:
            event.set()

    def cancel_all(self) -> None:
        for job in self.active_jobs():
            self.cancel(job.id)

    def refresh_scheduling(self) -> None:
        """Apply a changed concurrency limit to anything already waiting."""
        self._pump()

    def shutdown(self) -> None:
        for event in self._cancel_events.values():
            event.set()

    def _enqueue(self, job: DownloadJob) -> None:
        self.jobs[job.id] = job
        self.job_added.emit(replace(job))
        self._pump()
        self.active_changed.emit(self.active_count)

    def _pump(self) -> None:
        slots = max(1, int(self.settings.max_concurrent)) - len(self._active)
        if slots <= 0:
            return
        queued = sorted(
            (
                job
                for job in self.jobs.values()
                if job.status == "queued" and job.id not in self._active
            ),
            key=lambda item: item.created_at,
        )
        for job in queued[:slots]:
            event = threading.Event()
            self._cancel_events[job.id] = event
            self._active.add(job.id)
            job.status = "downloading"
            job.error = ""
            self._publish(job)
            thread = threading.Thread(
                target=self._run_job, args=(job.id, event), daemon=True
            )
            thread.start()
        self.active_changed.emit(self.active_count)

    def _run_job(self, job_id: str, event: threading.Event) -> None:
        job = self.jobs.get(job_id)
        if job is None:
            self._worker_done.emit(job_id)
            return
        try:
            if event.is_set():
                raise DownloadCancelled()
            if job.mode == "ytdlp":
                self._download_ytdlp(job, event)
            else:
                self._download_direct(job, event)
            if event.is_set():
                raise DownloadCancelled()
            job.status = "done"
            job.progress = 100.0
            job.finished_at = time.time()
            if job.file_path and Path(job.file_path).exists():
                job.total = Path(job.file_path).stat().st_size
            self._publish(job)
        except DownloadCancelled:
            job.status = "cancelled"
            job.error = ""
            job.speed = 0
            job.eta = 0
            job.finished_at = time.time()
            self._publish(job)
        except Exception as exc:  # surface a useful message, never crash
            job.status = "error"
            job.error = self._friendly_error(str(exc))
            job.speed = 0
            job.eta = 0
            job.finished_at = time.time()
            self._publish(job)
        finally:
            self._worker_done.emit(job_id)

    # ------------------------------------------------------------------ direct
    def _download_direct(self, job: DownloadJob, event: threading.Event) -> None:
        url = job.source_url
        ext = job.ext_hint or guess_ext(url) or ("jpg" if job.kind == "image" else "mp4")
        if ext in {"m3u8", "mpd"}:
            self._download_stream_with_ytdlp(job, event)
            return
        if job.kind == "image" and ext in {"html", "htm", "php"}:
            ext = "jpg"
        title = job.title or "media"
        filename = sanitize_filename(f"{title}.{ext}")
        target = unique_path(self.settings.download_path, filename)
        temp = target.with_name(target.name + ".part")
        headers = headers_for(url, job.page_url)
        proxies = (
            {"http": self.settings.proxy, "https": self.settings.proxy}
            if self.settings.proxy.strip()
            else None
        )
        downloaded = 0
        total = 0
        last_publish = 0.0
        window_start = time.monotonic()
        window_bytes = 0
        try:
            with requests.get(
                url,
                headers=headers,
                timeout=(15, 60),
                stream=True,
                allow_redirects=True,
                proxies=proxies,
            ) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "text/html" in content_type and job.kind == "image":
                    raise RuntimeError("The image link returned a web page instead of an image.")
                total = int(response.headers.get("content-length") or 0)
                job.total = total
                with open(temp, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=128 * 1024):
                        if event.is_set():
                            raise DownloadCancelled()
                        if not chunk:
                            continue
                        handle.write(chunk)
                        downloaded += len(chunk)
                        now = time.monotonic()
                        window_bytes += len(chunk)
                        if now - last_publish >= 0.22:
                            elapsed = max(0.001, now - window_start)
                            speed = window_bytes / elapsed
                            job.speed = speed
                            job.downloaded = downloaded
                            job.total = total or 0
                            job.progress = (
                                min(99.0, downloaded / total * 100.0) if total else 0.0
                            )
                            job.eta = (
                                int((total - downloaded) / speed)
                                if total and speed > 0
                                else 0
                            )
                            self._publish(job)
                            last_publish = now
                            window_start = now
                            window_bytes = 0
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.unlink()
            temp.replace(target)
        except Exception:
            try:
                if temp.exists():
                    temp.unlink()
            except OSError:
                pass
            raise
        job.file_path = str(target)
        job.total = target.stat().st_size
        job.downloaded = job.total
        job.progress = 100.0
        job.speed = 0
        job.eta = 0
        self._publish(job)

    def _download_stream_with_ytdlp(
        self, job: DownloadJob, event: threading.Event
    ) -> None:
        job.quality_selector = "best"
        job.mode = "ytdlp"
        self._download_ytdlp(job, event)

    # ------------------------------------------------------------------ yt-dlp
    def _download_ytdlp(self, job: DownloadJob, event: threading.Event) -> None:
        import yt_dlp

        start_time = time.time()
        last_publish = [0.0]

        def progress_hook(data: dict) -> None:
            if event.is_set():
                raise DownloadCancelled()
            status = data.get("status")
            now = time.monotonic()
            if status == "downloading":
                downloaded = int(data.get("downloaded_bytes") or 0)
                total = int(
                    data.get("total_bytes")
                    or data.get("total_bytes_estimate")
                    or job.total
                    or 0
                )
                job.downloaded = downloaded
                job.total = total
                if total:
                    job.progress = min(99.0, downloaded / total * 100.0)
                speed = float(data.get("speed") or 0)
                job.speed = speed
                job.eta = int(data.get("eta") or 0)
                if now - last_publish[0] > 0.22:
                    last_publish[0] = now
                    self._publish(job)
            elif status == "finished":
                job.status = "processing"
                job.progress = 99.0
                job.speed = 0
                job.eta = 0
                self._publish(job)

        def postprocessor_hook(data: dict) -> None:
            if event.is_set():
                raise DownloadCancelled()
            if data.get("status") == "started":
                job.status = "processing"
                self._publish(job)

        output_dir = self.settings.download_path
        template = (self.settings.filename_template or "").strip()
        if not template or "%(" not in template:
            template = "%(title).100B [%(id)s].%(ext)s"
        outtmpl = str(output_dir / template)
        options: dict = {
            "format": job.quality_selector or "best",
            "outtmpl": outtmpl,
            "paths": {"home": str(output_dir), "temp": str(output_dir)},
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": 30,
            "concurrent_fragment_downloads": 4,
            "continuedl": True,
            "overwrites": False,
            "restrictfilenames": False,
            "windowsfilenames": True,
            "http_headers": {
                "User-Agent": UA,
                "Accept-Language": "en-US,en;q=0.9",
            },
        }
        if job.page_url:
            options["http_headers"]["Referer"] = job.page_url
        if self.settings.proxy.strip():
            options["proxy"] = self.settings.proxy.strip()
        if self.settings.cookies_browser:
            options["cookiesfrombrowser"] = (self.settings.cookies_browser,)
        if job.audio_only:
            options["format"] = "bestaudio/best"
            options["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": self.settings.audio_format or "mp3",
                    "preferredquality": "0",
                }
            ]
        else:
            options["merge_output_format"] = "mp4"
            if self.settings.embed_metadata:
                options["writethumbnail"] = True
                options["postprocessors"] = [
                    {"key": "FFmpegMetadata", "add_metadata": True},
                    {"key": "EmbedThumbnail", "already_have_thumbnail": False},
                ]
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(job.source_url, download=True)
                if isinstance(info, dict):
                    prepared = ""
                    try:
                        prepared = ydl.prepare_filename(info)
                    except Exception:
                        prepared = ""
                    job.file_path = self._resolve_output_path(
                        Path(prepared) if prepared else output_dir,
                        output_dir,
                        start_time,
                    )
        except DownloadCancelled:
            raise
        except Exception as exc:
            if event.is_set():
                raise DownloadCancelled() from exc
            raise

        if not job.file_path:
            job.file_path = self._resolve_output_path(
                None, output_dir, start_time
            )

    def _resolve_output_path(
        self, prepared: Path | None, output_dir: Path, since: float
    ) -> str:
        if prepared and prepared.exists():
            return str(prepared)
        considered: list[Path] = []
        try:
            for path in output_dir.iterdir():
                if not path.is_file() or path.suffix.lower() in {".part", ".ytdl", ".temp"}:
                    continue
                try:
                    if path.stat().st_mtime >= since - 4:
                        considered.append(path)
                except OSError:
                    continue
        except OSError:
            return str(prepared) if prepared else ""
        if not considered:
            return str(prepared) if prepared else ""
        considered.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return str(considered[0])

    # ------------------------------------------------------------------- misc
    def _publish(self, job: DownloadJob) -> None:
        self._worker_update.emit(replace(job))

    @Slot(object)
    def _on_worker_update(self, job: DownloadJob) -> None:
        if job.id not in self.jobs:
            return
        current = self.jobs[job.id]
        # Do not allow a late update to overwrite a cancellation.
        if current.status == "cancelled" and job.status not in {"cancelled"}:
            return
        self.jobs[job.id] = job
        self.job_updated.emit(replace(job))

    @Slot(str)
    def _on_worker_done(self, job_id: str) -> None:
        self._active.discard(job_id)
        self._cancel_events.pop(job_id, None)
        job = self.jobs.get(job_id)
        if job is not None:
            self.job_finished.emit(replace(job))
        self._pump()
        self.active_changed.emit(self.active_count)

    @staticmethod
    def _new_id() -> str:
        import uuid

        return uuid.uuid4().hex[:12]

    @staticmethod
    def _friendly_error(message: str) -> str:
        lowered = (message or "").lower()
        if "ffmpeg" in lowered:
            return tr("error.ffmpeg")
        if "403" in lowered or "forbidden" in lowered:
            return tr("error.permission")
        if "timed out" in lowered or "connection" in lowered or "network" in lowered:
            return tr("error.network")
        if "unsupported url" in lowered:
            return tr("error.unsupported")
        if "sign in" in lowered or "login" in lowered or "cookies" in lowered:
            return tr("error.protected")
        text = re.sub(r"\s+", " ", message or "").strip()
        return text[:260] if text else tr("error.generic")
