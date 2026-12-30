"""Bookmarklet "Planetenübersicht/Gebäude/Forschung/Wirtschaft senden": reads "Gebäude", "Forschung", "Wirtschaft" and
"Heimatwelt" in the open game tab and hands the texts to an iudb window (``pages_bookmarklet`` view), which files
them like pasted pages."""

from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.urls import reverse

SOURCE = Path(settings.BASE_DIR) / "core" / "static" / "iudb" / "js" / "pages-bookmarklet.js"


def pages_bookmarklet_href(request) -> str:
    """The bookmarklet as a javascript: link (lines with // comments dropped, one line), opening the iudb window
    of this site (https except on the developer's own machine)."""
    window_url = request.build_absolute_uri(reverse("pages_bookmarklet"))
    if window_url.startswith("http://") and not any(h in window_url for h in ("127.0.0.1", "localhost")):
        window_url = "https://" + window_url[len("http://") :]
    lines = SOURCE.read_text(encoding="utf-8").replace("__IUDB_URL__", window_url).splitlines()
    code = " ".join(line.strip() for line in lines if line.strip() and not line.strip().startswith("//"))
    return "javascript:" + quote(code, safe="():;,=+'*!~/[]{}<>&|?@$#.-_")
