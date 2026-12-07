import os
import sys
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication

from media_downloader.config import Settings
from media_downloader.i18n import set_language, tr
from media_downloader.theme import build_qss, get_palette, load_fonts
from media_downloader.core.analyzer import Analyzer
from media_downloader.core.downloader import DownloadManager
from media_downloader.core.models import MediaItem
from media_downloader.core.store import HistoryStore, RecentStore
from media_downloader.ui.home import HomePage
from media_downloader.ui.library_page import LibraryPage
from media_downloader.ui.preview import ConfirmDialog, PreviewDialog
from media_downloader.ui.queue_page import QueuePage
from media_downloader.ui.settings_page import SettingsPage
from media_downloader.ui.sidebar import Sidebar
from media_downloader.ui.topbar import TopBar

app = QApplication(sys.argv)
load_fonts()
settings = Settings()
palette = get_palette(settings.theme)
app.setStyleSheet(build_qss(palette))

widgets = []
try:
    widgets.append(Sidebar(palette))
    widgets.append(TopBar(palette))
    home = HomePage(settings, palette)
    widgets.append(home)
    manager = DownloadManager(settings)
    widgets.append(QueuePage(manager, palette))
    history = HistoryStore()
    library = LibraryPage(history, palette)
    library.set_download_dir(str(settings.download_path))
    widgets.append(library)
    widgets.append(SettingsPage(settings, palette))
    widgets.append(Analyzer(settings))

    for widget in widgets:
        if hasattr(widget, "retranslate"):
            widget.retranslate()
        if hasattr(widget, "set_palette"):
            widget.set_palette(palette)

    item = MediaItem(
        kind="image",
        url="https://example.com/image.jpg",
        page_url="https://example.com",
        title="Example image",
        thumbnail="https://example.com/image.jpg",
        width=800,
        height=600,
        ext="jpg",
    )
    dialog = PreviewDialog(item, palette)
    dialog.close()
    confirm = ConfirmDialog("Test", "Description", palette)
    confirm.close()

    for lang in ("km", "en"):
        set_language(lang)
        for widget in widgets:
            if hasattr(widget, "retranslate"):
                widget.retranslate()
    print("SMOKE OK; tr:", tr("app.name"))
except Exception:
    traceback.print_exc()
    sys.exit(1)
