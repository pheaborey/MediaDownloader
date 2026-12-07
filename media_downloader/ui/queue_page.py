"""Live download queue with filtering, stats and per-job controls."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..core.downloader import DownloadManager
from ..core.models import DownloadJob
from ..i18n import tr
from ..icons import icon
from ..theme import Palette, body_font, display_font
from .components import (
    EmptyState,
    JobRow,
    SegmentedControl,
    StatTile,
    clear_layout,
    label,
    set_cursor,
)

ACTIVE_STATUSES = {"queued", "downloading", "processing"}
FINISHED_STATUSES = {"done", "error", "cancelled", "interrupted"}


class QueuePage(QWidget):
    """Shows every transfer and keeps itself in sync with the engine."""

    open_downloader = Signal()
    open_folder = Signal(str)

    def __init__(
        self,
        manager: DownloadManager,
        palette: Palette,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.manager = manager
        self._palette = palette
        self._rows: dict[str, JobRow] = {}
        self._filter = "all"
        self._setup_ui()
        manager.job_added.connect(self._on_job_added)
        manager.job_updated.connect(self._on_job_updated)
        manager.job_removed.connect(self._on_job_removed)
        self.refresh()

    # ------------------------------------------------------------------ layout
    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("PageScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        root.addWidget(self._scroll)

        canvas = QWidget()
        canvas.setObjectName("PageCanvas")
        self._scroll.setWidget(canvas)
        page = QVBoxLayout(canvas)
        page.setContentsMargins(30, 22, 30, 26)
        page.setSpacing(16)

        content = QWidget()
        content.setMaximumWidth(1140)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(content, 20)
        row.addStretch(1)
        page.addLayout(row)

        # Overview strip
        overview = QFrame()
        overview.setProperty("card", "true")
        overview_layout = QHBoxLayout(overview)
        overview_layout.setContentsMargins(16, 14, 16, 14)
        overview_layout.setSpacing(14)
        summary = QVBoxLayout()
        summary.setSpacing(2)
        self._headline = label(tr("queue.no_active"), "h2", parent=overview)
        self._headline.setFont(display_font(20, 700))
        self._subline = label("", "small", parent=overview)
        self._subline.setFont(body_font(10))
        summary.addWidget(self._headline)
        summary.addWidget(self._subline)
        overview_layout.addLayout(summary, 1)
        self._tiles: dict[str, StatTile] = {}
        for key, icon_name in (
            ("active", "download-cloud"),
            ("queued", "clock"),
            ("done", "check-circle"),
            ("failed", "alert"),
        ):
            tile = StatTile(icon_name, tr(f"queue.stats.{key}"), "0", self._palette, overview)
            self._tiles[key] = tile
            overview_layout.addWidget(tile)
        layout.addWidget(overview)

        # Toolbar
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self._segmented = SegmentedControl(
            [
                ("all", tr("queue.filter.all")),
                ("active", tr("queue.filter.active")),
                ("done", tr("queue.filter.done")),
            ],
            self._filter,
            self._palette,
            self,
        )
        self._segmented.changed.connect(self._set_filter)
        toolbar.addWidget(self._segmented)
        toolbar.addStretch(1)
        self._open_button = QPushButton(tr("queue.open_downloads"))
        self._open_button.setObjectName("SecondaryButton")
        self._open_button.setFixedHeight(36)
        self._open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_button.setIcon(icon("folder", self._palette.accent_glow, 15))
        self._open_button.clicked.connect(
            lambda: self.open_folder.emit(str(self.manager.settings.download_path))
        )
        toolbar.addWidget(self._open_button)
        self._cancel_all_button = QPushButton(tr("queue.cancel_all"))
        self._cancel_all_button.setObjectName("GhostButton")
        self._cancel_all_button.setFixedHeight(36)
        self._cancel_all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_all_button.setIcon(icon("stop", self._palette.danger, 14))
        self._cancel_all_button.clicked.connect(self.manager.cancel_all)
        toolbar.addWidget(self._cancel_all_button)
        self._clear_button = QPushButton(tr("queue.clear_done"))
        self._clear_button.setObjectName("GhostButton")
        self._clear_button.setFixedHeight(36)
        self._clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_button.setIcon(icon("broom", self._palette.text_dim, 14))
        self._clear_button.clicked.connect(self._clear_finished)
        toolbar.addWidget(self._clear_button)
        layout.addLayout(toolbar)

        # Job list
        self._list_host = QWidget()
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(10)
        layout.addWidget(self._list_host)

        self._empty = EmptyState(
            "queue",
            tr("queue.empty.title"),
            tr("queue.empty.desc"),
            self._palette,
            tr("queue.empty.cta"),
            self,
        )
        self._empty.action.connect(self.open_downloader.emit)
        layout.addWidget(self._empty)
        page.addStretch(1)

    # ------------------------------------------------------------------ helpers
    def _matches(self, job: DownloadJob) -> bool:
        if self._filter == "active":
            return job.status in ACTIVE_STATUSES
        if self._filter == "done":
            return job.status in FINISHED_STATUSES
        return True

    def _ordered(self) -> list[DownloadJob]:
        jobs = [job for job in self.manager.jobs.values() if self._matches(job)]
        jobs.sort(
            key=lambda job: (
                0 if job.status in ACTIVE_STATUSES else 1,
                -job.created_at,
            )
        )
        return jobs

    def _set_filter(self, value: str) -> None:
        self._filter = value
        self.refresh()

    def _clear_finished(self) -> None:
        self.manager.clear_finished()

    def _make_row(self, job: DownloadJob) -> JobRow:
        row = JobRow(job, self._palette, self._list_host)
        row.cancel_requested.connect(self.manager.cancel)
        row.open_requested.connect(
            lambda item: self.open_folder.emit(item.file_path or str(self.manager.settings.download_path))
        )
        row.retry_requested.connect(self._retry)
        return row

    def _retry(self, job: DownloadJob) -> None:
        self.manager.retry(job)

    # ------------------------------------------------------------------ events
    def _on_job_added(self, job: DownloadJob) -> None:
        if not self._matches(job):
            self._update_stats()
            return
        row = self._make_row(job)
        self._rows[job.id] = row
        self._list_layout.insertWidget(0, row)
        self._update_visibility()
        self._update_stats()

    def _on_job_updated(self, job: DownloadJob) -> None:
        row = self._rows.get(job.id)
        if row is None:
            if self._matches(job):
                self._on_job_added(job)
            return
        row.update_job(job)
        if not self._matches(job):
            self._remove_row(job.id)
        self._update_stats()

    def _on_job_removed(self, job_id: str) -> None:
        self._remove_row(job_id)
        self._update_stats()

    def _remove_row(self, job_id: str) -> None:
        row = self._rows.pop(job_id, None)
        if row is not None:
            row.setParent(None)
            row.deleteLater()
        self._update_visibility()

    def _update_visibility(self) -> None:
        has_rows = bool(self._rows)
        self._list_host.setVisible(has_rows)
        self._empty.setVisible(not has_rows)
        self._clear_button.setEnabled(bool(self.manager.jobs))

    def _update_stats(self) -> None:
        jobs = list(self.manager.jobs.values())
        active = [job for job in jobs if job.status in ACTIVE_STATUSES]
        queued = [job for job in jobs if job.status == "queued"]
        done = [job for job in jobs if job.status == "done"]
        failed = [job for job in jobs if job.status in {"error", "interrupted"}]
        speed = sum(job.speed for job in active if job.speed)
        self._tiles["active"].set_value(str(len(active)))
        self._tiles["queued"].set_value(str(len(queued)))
        self._tiles["done"].set_value(str(len(done)))
        self._tiles["failed"].set_value(str(len(failed)))
        self._cancel_all_button.setEnabled(bool(active))
        if active:
            from ..core.utils import human_size

            self._headline.setText(tr("queue.active", n=len(active)))
            detail = human_size(speed) + "/s" if speed else tr("queue.starting")
            self._subline.setText(
                f"{detail} · {tr('queue.remaining', n=max(0, len(active) - 1))}"
            )
        else:
            self._headline.setText(tr("queue.no_active"))
            self._subline.setText(tr("queue.idle"))

    # ------------------------------------------------------------------ public
    def refresh(self) -> None:
        clear_layout(self._list_layout)
        self._rows.clear()
        for job in self._ordered():
            row = self._make_row(job)
            self._rows[job.id] = row
            self._list_layout.addWidget(row)
        self._list_layout.addStretch(1)
        self._update_visibility()
        self._update_stats()

    def retranslate(self) -> None:
        self._segmented.set_option_text("all", tr("queue.filter.all"))
        self._segmented.set_option_text("active", tr("queue.filter.active"))
        self._segmented.set_option_text("done", tr("queue.filter.done"))
        self._open_button.setText(tr("queue.open_downloads"))
        self._cancel_all_button.setText(tr("queue.cancel_all"))
        self._clear_button.setText(tr("queue.clear_done"))
        for key, tile in self._tiles.items():
            tile.set_caption(tr(f"queue.stats.{key}"))
        self._empty.set_texts(
            tr("queue.empty.title"), tr("queue.empty.desc"), tr("queue.empty.cta")
        )
        self.refresh()

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._segmented.set_palette(palette)
        self._open_button.setIcon(icon("folder", palette.accent_glow, 15))
        self._cancel_all_button.setIcon(icon("stop", palette.danger, 14))
        self._clear_button.setIcon(icon("broom", palette.text_dim, 14))
        for tile in self._tiles.values():
            tile.set_palette(palette)
        self._empty.set_palette(palette)
        for row in self._rows.values():
            row.set_palette(palette)
        self.refresh()
