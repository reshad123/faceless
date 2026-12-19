"""Picture finder: Wikimedia Commons (free-licence photos with the author's name, so the SOURCE box can be filled in automatically)
and a safe 'add from link' downloader. Only CC / public-domain files are offered."""
import html
import io
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import requests

_UA = {"User-Agent": "faceless-studio/1.0 (local video tool; contact: owner of this install)"}
API = "https://commons.wikimedia.org/w/api.php"
MAX_BYTES = 60 * 1024 * 1024
BAD_WORDS = ("map", "flag", "logo", "seal", "coat of arms", "locator", "diagram", "chart", "icon", "signature", "stamp")


def _get(params: dict) -> dict:
    r = requests.get(API, params=dict(params, format="json"), headers=_UA, timeout=25)
    r.raise_for_status()
    return r.json()


def _clean(s: str, n: int = 90) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = re.sub(r"\s+", " ", html.unescape(s)).strip(" ,;")
    return s[:n]


def _free(lic: str) -> bool:
    l = (lic or "").lower()
    return l.startswith("cc") or "public domain" in l or l.startswith("pd") or "cc0" in l


def _candidate(pg: dict) -> dict | None:
    ii = (pg.get("imageinfo") or [None])[0]
    if not ii:
        return None
    md = ii.get("extmetadata") or {}
    lic = _clean((md.get("LicenseShortName") or {}).get("value", ""), 40)
    title = pg.get("title", "")
    if ii.get("mime") not in ("image/jpeg", "image/png") or not _free(lic):
        return None
    if int(ii.get("width") or 0) < 1200 or any(w in title.lower() for w in BAD_WORDS):
        return None
    author = _clean((md.get("Artist") or {}).get("value", "")) or _clean((md.get("Credit") or {}).get("value", "")) or "Unknown author"
    cap = _clean((md.get("ImageDescription") or {}).get("value", ""), 160) or re.sub(r"^File:|\.\w+$", "", title)
    return {"title": title, "thumb": ii.get("thumburl") or ii.get("url"), "width": ii.get("width"), "height": ii.get("height"),
            "author": author, "license": lic, "page": ii.get("descriptionurl", ""), "caption": cap,
            "source": f"Wikimedia Commons · {lic}"}


def search(query: str, n: int = 24) -> list:
    d = _get({"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": query + " filetype:bitmap", "gsrlimit": 40,
              "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 480,
              "iiextmetadatafilter": "Artist|Credit|LicenseShortName|ImageDescription"})
    pages = sorted((d.get("query") or {}).get("pages", {}).values(), key=lambda x: x.get("index", 0))
    out = [c for c in (_candidate(pg) for pg in pages) if c]
    return out[:n]


def fetch_bytes(title: str) -> bytes:
    """The picture itself, at most 2880 px wide (Commons makes the scaled copy)."""
    d = _get({"action": "query", "titles": title, "prop": "imageinfo", "iiprop": "url|size", "iiurlwidth": 2880})
    pg = next(iter((d.get("query") or {}).get("pages", {}).values()), {})
    ii = (pg.get("imageinfo") or [None])[0]
    if not ii:
        raise ValueError("That picture is no longer on Wikimedia Commons.")
    url = ii["thumburl"] if int(ii.get("width") or 0) > 2880 and ii.get("thumburl") else ii["url"]
    return _download(url, allow_hosts=("upload.wikimedia.org",))


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def _download(url: str, allow_hosts=None) -> bytes:
    for _ in range(4):                                   # follow a few redirects, checking every hop
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("Only http(s) links can be used.")
        if allow_hosts is not None and u.hostname not in allow_hosts:
            raise ValueError("Unexpected host.")
        if allow_hosts is None and not _public_host(u.hostname):
            raise ValueError("That link does not point to a public website.")
        r = requests.get(url, headers=_UA, timeout=40, stream=True, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            url = requests.compat.urljoin(url, r.headers["Location"]); r.close(); continue
        r.raise_for_status()
        buf = io.BytesIO()
        for chunk in r.iter_content(1 << 16):
            buf.write(chunk)
            if buf.tell() > MAX_BYTES:
                raise ValueError("That image is over 60 MB.")
        return buf.getvalue()
    raise ValueError("Too many redirects.")


def fetch_url(url: str) -> bytes:
    return _download(url.strip())
