"""Guide images of a quest from the Escape from Tarkov wiki (escapefromtarkov.fandom.com).

The wiki page itself cannot be shown inside the planner (the site refuses scripts and does not allow framing), but its
MediaWiki API lists the images of a page (map, "Spot 1", ...). Those are looked up here and shown as a gallery. Only
public wiki data is requested, nothing from your logs. Answers are kept in memory for the run.

BREAKS ON WIKI CHANGES FIRST: the API address and the image naming (Banner/Icon files are skipped).
"""
import json
import re
from urllib.parse import quote, unquote, urlparse

from . import net

HOST = "escapefromtarkov.fandom.com"
API = f"https://{HOST}/api.php"
IMAGE_HOST_SUFFIX = ".wikia.nocookie.net"  # where the wiki stores its files
SKIP = re.compile(r"banner|icon|logo|_id_|trader_", re.I)
EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif")
THUMB_WIDTH = 900

_cache = {}


class WikiError(Exception):
    """A readable message for the user."""


def title_from_link(link):
    """Page title from a wiki address like https://escapefromtarkov.fandom.com/wiki/Discombobulate, else None."""
    parsed = urlparse(link or "")
    if parsed.scheme != "https" or parsed.hostname != HOST or not parsed.path.startswith("/wiki/"):
        return None
    return unquote(parsed.path[len("/wiki/"):]) or None


def _api(**params):
    query = "&".join(f"{key}={quote(str(value), safe='|')}" for key, value in {**params, "format": "json"}.items())
    try:
        body, _ = net.get(f"{API}?{query}", {"Accept": "application/json"}, timeout=20, retries=2)
        return json.loads(body.decode("utf-8"))
    except net.DownloadError as error:
        raise WikiError(str(error))
    except ValueError:
        raise WikiError("The wiki did not answer with the expected data.")


def _label(file_title):
    name = file_title.split(":", 1)[-1].rsplit(".", 1)[0].replace("_", " ")
    return name.strip()


def images(title):
    """[{"label", "url", "page"}] of the guide images of a wiki page. Raises WikiError."""
    if title in _cache:
        return _cache[title]
    parsed = _api(action="parse", page=title, prop="images", redirects=1)
    if "error" in parsed:
        raise WikiError("This quest has no page in the wiki.")
    names = [n for n in parsed.get("parse", {}).get("images", []) if n.lower().endswith(EXTENSIONS) and not SKIP.search(n)]
    result = []
    if names:
        files = "|".join("File:" + n for n in names[:40])
        info = _api(action="query", titles=files, prop="imageinfo", iiprop="url", iiurlwidth=THUMB_WIDTH)
        by_title = {}
        for page in info.get("query", {}).get("pages", {}).values():
            for item in page.get("imageinfo", []):
                by_title[page.get("title", "")] = item
        for name in names[:40]:
            item = by_title.get("File:" + name.replace("_", " "))
            if not item:
                continue
            url, full = item.get("thumburl") or item.get("url"), item.get("url") or item.get("thumburl")
            if all((urlparse(u or "").hostname or "").endswith(IMAGE_HOST_SUFFIX) and urlparse(u).scheme == "https" for u in (url, full)):
                result.append({"label": _label(name), "url": url, "full": full})
    _cache[title] = result
    return result
