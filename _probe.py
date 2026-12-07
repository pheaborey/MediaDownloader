import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from media_downloader.config import Settings
from media_downloader.core.analyzer import analyze_static

url = "https://www.alibaba.com/product-detail/M650-Portable-Vintage-Retro-Classic-Wireless_1601567350017.html?spm=a2756.order-detail-ta-ta-b.0.0.2d9ef19cVKeVXk"
settings = Settings(reader_fallback=True, smart_browser=True)

started = time.time()
result = analyze_static(url, settings, stage=lambda key: print("stage:", key))
print("elapsed %.1fs" % (time.time() - started))
print("title:", result.title[:100])
print("protected:", result.protected, "note:", result.note, "browser:", result.used_browser)
print("images:", result.image_count, "videos:", result.video_count, "video_info:", bool(result.video))
for item in result.media[:10]:
    print(f"  [{item.kind}] {item.title[:60]!r} {item.url[:110]}")
