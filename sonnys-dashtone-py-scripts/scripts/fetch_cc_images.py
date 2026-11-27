"""Search and download freely licensed images from Wikimedia Commons.

Only keeps files whose license allows reuse AND modification:
CC0, CC BY x.x, CC BY-SA x.x, and Public domain. (Commons itself bans NC/ND,
but the filter is applied anyway.) Every download is recorded in
<out>/manifest.json and <out>/CREDITS.md with author, license and source link.
Each image also gets <image>.LICENSE.txt (attribution + license summary), and the
full legal code of every license used is saved once in <out>/licenses/.

  python scripts/fetch_cc_images.py search "suspension bridge" --limit 12 --thumbs some/dir
  python scripts/fetch_cc_images.py get "File:Example.jpg" "File:Other.jpg" --out cc_images
  python scripts/fetch_cc_images.py restore --out cc_images

"restore" downloads every image listed in <out>/manifest.json that is missing, under
its recorded filename. The repository only keeps the list, so this rebuilds the test
set after cloning.
"""
import argparse
import email.utils
import html
import html.parser
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API = "https://commons.wikimedia.org/w/api.php"
UA = "cc-image-fetch/0.1 (python urllib; small personal batch)"
ALLOWED = re.compile(r"^(cc0( 1\.0)?|cc by(-sa)? \d(\.\d)?|public domain|pd)$", re.I)
META = "LicenseShortName|LicenseUrl|Artist|Credit|ImageDescription|ObjectName"
FULL_WIDTH = 1920   # Commons serves standard thumbnail widths; 1920 is plenty for the filter
THUMB_WIDTH = 500
# Downloads come only from these hosts, over https. "restore" takes URLs from
# manifest.json, which is repository data that anyone could propose changes to.
ALLOWED_HOSTS = {"commons.wikimedia.org", "upload.wikimedia.org", "thumb.wikimedia.org",
                 "creativecommons.org"}
SAFE_FILE = re.compile(r"[\w\-][\w.\-]*")   # a plain file name, as safe_name() makes them
MAX_WAIT = 300      # longest pause a server can ask for before a retry, in seconds


def check_url(url):
    """Raise ValueError unless url is https on one of ALLOWED_HOSTS."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"refusing to download {url!r}: only https from "
                         + ", ".join(sorted(ALLOWED_HOSTS)))


def retry_after(value, default):
    """Seconds to wait from a Retry-After header, which holds seconds or an HTTP date.
    A missing, zero or unreadable value gives default; waits stop at MAX_WAIT."""
    if not value:
        return default
    try:
        wait = float(value)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(value)
            wait = (when - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError):     # unreadable, or a date without time zone
            return default
    return min(wait, MAX_WAIT) if wait > 0 else default


def _open(url, timeout, tries):
    """GET with backoff; honors Retry-After on 429/503."""
    check_url(url)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or i == tries - 1:
                raise
            wait = retry_after(e.headers.get("Retry-After"), min(10 * 2 ** i, 120))
            print(f"  HTTP {e.code}, waiting {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError) as e:
            if i == tries - 1:
                raise
            print(f"  {e}, retrying", file=sys.stderr)
            time.sleep(5 * (i + 1))


def api(params):
    params = {"action": "query", "format": "json", "formatversion": "2", **params}
    return json.loads(_open(API + "?" + urllib.parse.urlencode(params), 30, 6))


def fetch(url, dest, tries=5):
    try:
        dest.write_bytes(_open(url, 60, tries))
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  failed: {e}", file=sys.stderr)
        return False


def clean(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def describe(page):
    ii = page["imageinfo"][0]
    m = ii.get("extmetadata", {})
    g = lambda k: clean(m.get(k, {}).get("value", ""))  # noqa: E731
    return {
        "title": page["title"],
        "license": g("LicenseShortName"),
        "license_url": g("LicenseUrl"),
        "author": g("Artist") or g("Credit"),
        "description": g("ImageDescription")[:200],
        "width": ii.get("width"),
        "height": ii.get("height"),
        "mime": ii.get("mime"),
        "source_page": ii.get("descriptionurl"),
        "original_url": ii.get("url"),
        "thumb_url": ii.get("thumburl"),
    }


def info(titles=None, search=None, limit=12, width=FULL_WIDTH):
    p = {"prop": "imageinfo", "iiprop": "url|size|mime|extmetadata",
         "iiextmetadatafilter": META, "iiurlwidth": str(width)}
    if search:
        p.update({"generator": "search", "gsrsearch": search, "gsrnamespace": "6",
                  "gsrlimit": str(limit)})
        pages = api(p).get("query", {}).get("pages", [])
        return [describe(pg) for pg in pages if pg.get("imageinfo")]
    # Title lookups: small batches, because the API truncates extmetadata on big requests.
    out = []
    for i in range(0, len(titles), 3):
        batch = titles[i:i + 3]
        pages = api({**p, "titles": "|".join(batch)}).get("query", {}).get("pages", [])
        got = [describe(pg) for pg in pages if pg.get("imageinfo")]
        missing = set(batch) - {d["title"] for d in got}
        for t in missing:
            print(f"  not found / no image info: {t}", file=sys.stderr)
        out += got
        time.sleep(1.0)
    return out


def usable(d):
    return bool(ALLOWED.match(d["license"])) and d["mime"] in ("image/jpeg", "image/png")


def cmd_search(a):
    q = f"{a.query} filetype:bitmap filew:>1400"
    res = [d for d in info(search=q, limit=a.limit, width=THUMB_WIDTH) if usable(d)]
    if a.thumbs:
        out = Path(a.thumbs)
        out.mkdir(parents=True, exist_ok=True)
    for i, d in enumerate(res):
        print(f"[{i}] {d['title']} | {d['license']} | {d['width']}x{d['height']} | {d['author'][:60]}")
        if a.thumbs:
            fetch(d["thumb_url"], out / f"{a.tag}_{i:02d}.jpg")
            time.sleep(0.3)
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2), encoding="utf-8")


def safe_name(title):
    name = re.sub(r"[^\w.\-]+", "_", re.sub(r"^File:", "", title))
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, "jpg"
    return f"{stem[:110]}.{ext.lower()}"  # shorten long titles but keep the extension


def measure_contrast(path):
    """RMS contrast (std of luminance, 0-1), 5-95 percentile tone range, mean brightness."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(path).convert("L"), dtype=np.float32) / 255.0
    p5, p95 = np.percentile(a, [5, 95])
    rms = float(a.std())
    r2 = round(rms, 2)  # tier from the same rounded value that goes in the filename
    tier = "low" if r2 < 0.19 else ("mid" if r2 <= 0.26 else "high")
    return {"contrast_rms": round(rms, 3), "tone_range": round(float(p95 - p5), 3),
            "mean_brightness": round(float(a.mean()), 3), "tier": tier}


def license_slug(name):
    return re.sub(r"[^\w.]+", "-", name.strip()).strip("-").upper() or "UNKNOWN"


def legalcode_urls(license_url):
    """Plain-text legal code first, HTML legal code as fallback."""
    if "creativecommons.org" not in (license_url or ""):
        return []
    base = re.sub(r"^http:", "https:", license_url.strip())
    base = re.sub(r"/(deed(\.[\w-]+)?|legalcode(\.[\w-]+)?)$", "", base.rstrip("/"))
    return [(base + "/legalcode.txt", ".txt"), (base + "/legalcode", ".html")]


def _list_label(kind, n):
    """Label of item n (from 1) of an <ol type=kind>: 1, a, A, i or I."""
    if kind in ("a", "A"):
        s = ""
        while n:
            n, r = divmod(n - 1, 26)
            s = chr(ord("a") + r) + s
    elif kind in ("i", "I"):
        s = ""
        for value, numeral in ((10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
            while n >= value:
                s, n = s + numeral, n - value
    else:
        return str(n)
    return s.upper() if kind.isupper() else s


class _LegalCode(html.parser.HTMLParser):
    """Collects the text of <div id="legal-code-body"> on a creativecommons.org legal
    code page. Blocks (paragraphs, headings, list items) are separated by BREAK; line
    breaks in the page source are only spaces."""
    BREAK = "\x00"
    BLOCKS = {"p", "div", "li", "ol", "ul", "dl", "dt", "dd", "br", "tr", "blockquote",
              "section", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0      # <div> nesting inside the legal text; 0 = outside it
        self.skip = 0       # inside <script> or <style>
        self.lists = []     # open lists: [type, items so far] for <ol>, None for <ul>
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if not self.depth:
            if tag == "div" and dict(attrs).get("id") == "legal-code-body":
                self.depth = 1
            return
        if tag == "div":
            self.depth += 1
        if tag in ("script", "style"):
            self.skip += 1
        if tag in self.BLOCKS:
            self.parts.append(self.BREAK)
        # Item letters and numbers of <ol> lists exist only when a browser draws the
        # page, but the license refers to them ("Section 4(b)"), so write them out.
        if tag == "ol":
            a = dict(attrs)
            start = a.get("start") or "1"
            self.lists.append([a.get("type") or "1", int(start) - 1 if start.isdigit() else 0])
        elif tag == "ul":
            self.lists.append(None)
        elif tag == "li" and self.lists and self.lists[-1]:
            self.lists[-1][1] += 1
            self.parts.append(_list_label(*self.lists[-1]) + ". ")

    def handle_startendtag(self, tag, attrs):
        if self.depth and tag in self.BLOCKS:
            self.parts.append(self.BREAK)

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        if tag in ("ol", "ul") and self.lists:
            self.lists.pop()
        if tag in self.BLOCKS:
            self.parts.append(self.BREAK)
        if tag == "div":
            self.depth -= 1

    def handle_data(self, data):
        if self.depth and not self.skip:
            self.parts.append(data)


def legal_text_from_html(page):
    """The legal code of a creativecommons.org legal code page as plain text, without
    the website around it; '' if the page has no legal code section."""
    parser = _LegalCode()
    parser.feed(page)
    blocks = (" ".join(b.split()) for b in "".join(parser.parts).split(_LegalCode.BREAK))
    return "\n\n".join(b for b in blocks if b)


def is_public_domain(license):
    return license.lower() in ("public domain", "pd")


def ensure_legal_text(out, d):
    """Download the full license text once per license, as plain text; return its
    relative path or ''. Older licenses only have an HTML page: their legal code is
    taken out of it, without the website around it."""
    if is_public_domain(d["license"]):
        return ""
    lic_dir = out / "licenses"
    lic_dir.mkdir(exist_ok=True)
    dest = lic_dir / (license_slug(d["license"]) + ".txt")
    if dest.exists():
        return f"licenses/{dest.name}"
    for url, kind in legalcode_urls(d["license_url"]):
        try:
            data = _open(url, 60, 2)
        except Exception as e:  # noqa: BLE001
            print(f"  failed: {e}", file=sys.stderr)
            continue
        if kind == ".txt":
            head = data[:400].lower()
            if b"<html" in head or b"<!doctype" in head:
                continue  # server answered with an HTML page instead of text
        else:
            text = legal_text_from_html(data.decode("utf-8", "replace"))
            if not text:
                continue
            data = f"{d['license']} legal code, from {url}\n\n{text}\n".encode("utf-8")
        dest.write_bytes(data)
        print(f"  license text: {dest.name}")
        return f"licenses/{dest.name}"
    print(f"  WARNING: could not download legal code for {d['license']}", file=sys.stderr)
    return ""


def write_sidecar(out, d):
    name = re.sub(r"^File:", "", d["title"])
    full = d.get("legal_text") or ("n/a (public domain)" if is_public_domain(d["license"])
                                   else "not downloaded, see License URL")
    lines = [
        f"Image:        {d['file']}",
        f"Title:        {name}",
        f"Author:       {d['author'] or 'unknown'}",
        f"License:      {d['license']}",
        f"License URL:  {d['license_url'] or '-'}",
        f"Source:       {d['source_page']}",
        f"Full license: {full}",
        "",
        "Attribution line to use:",
        f'  "{name}" by {d["author"] or "unknown"}, {d["license"]}, via Wikimedia Commons'
        f" ({d['source_page']})",
        "",
    ]
    if "SA" in d["license"].upper():
        lines.append("Share-alike: anything you make from this image (e.g. a filtered version)")
        lines.append(f"must be released under {d['license']} or a compatible license, with this attribution.")
    elif d["license"].upper().startswith("CC BY"):
        lines.append("Attribution required wherever this image or a modified version is used;")
        lines.append("state that it was modified.")
    else:
        lines.append("No attribution legally required, but crediting the author is good practice.")
    (out / (d["file"] + ".LICENSE.txt")).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_credits(out, manifest):
    lines = ["# Image credits", "",
             "All images come from Wikimedia Commons under licenses that allow reuse and modification.",
             "CC BY / CC BY-SA require attribution (author, license, link) wherever you use the image",
             "or anything made from it; CC BY-SA also requires derivatives to carry the same license.",
             "CC0 / Public domain need no attribution, but it is listed anyway.", "",
             "The repository keeps only this list (and manifest.json); download the images with",
             "`python scripts/fetch_cc_images.py restore`.", "",
             "Each image has a `<file>.LICENSE.txt` next to it; full license texts are in `licenses/`.", "",
             "Filenames start with a contrast tier and RMS contrast x100 (e.g. `low-12_...`).",
             "RMS = standard deviation of luminance (0-1): low < 0.19 <= mid <= 0.26 < high.",
             "Range = 5th-95th percentile tone spread; Mean = average brightness (low = dark image).", "",
             "| File | RMS | Range | Mean | Author | License | Full text | Source |",
             "|---|---|---|---|---|---|---|---|"]
    for d in sorted(manifest, key=lambda d: d.get("contrast_rms", 0)):
        lic = f"[{d['license']}]({d['license_url']})" if d["license_url"] else d["license"]
        author = d["author"].replace("|", "/") or "unknown"
        legal = f"[{Path(d['legal_text']).name}]({d['legal_text']})" if d.get("legal_text") else "-"
        lines.append(f"| {d['file']} | {d.get('contrast_rms', '')} | {d.get('tone_range', '')} | "
                     f"{d.get('mean_brightness', '')} | {author} | {lic} | {legal} | "
                     f"[Commons page]({d['source_page']}) |")
    (out / "CREDITS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_get(a):
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mpath = out / "manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else []
    have = {d["title"] for d in manifest}
    titles = [t.strip() for t in a.titles if t.strip()]  # drop stray \r from Windows pipes
    for d in info(titles=titles):
        if d["title"] in have:
            print(f"skip (already have): {d['title']}")
            continue
        if not usable(d):
            print(f"REJECTED license '{d['license']}': {d['title']}")
            continue
        fname = safe_name(d["title"])
        url = d["thumb_url"] or d["original_url"]
        print(f"get {fname} ({d['license']})")
        tmp = out / ("_download_" + fname)
        if fetch(url, tmp) or fetch(d["original_url"], tmp):
            d.update(measure_contrast(tmp))
            # e.g. low-12_Foggy_forest.jpg -> files sort by contrast tier, then by RMS;
            # an optional label marks a group, e.g. low-12_pencil_Old_bridge.jpg
            label = f"{a.label}_" if a.label else ""
            fname = f"{d['tier']}-{round(d['contrast_rms'] * 100):02d}_{label}{fname}"
            if a.label:
                d["label"] = a.label
            tmp.replace(out / fname)
            d["file"] = fname
            d["legal_text"] = ensure_legal_text(out, d)
            write_sidecar(out, d)
            manifest.append(d)
            # save progress after every image so an interrupted run can resume
            mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        time.sleep(1.5)
    mpath.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    write_credits(out, manifest)
    print(f"{len(manifest)} images in {out}")


def cmd_restore(a):
    """Download the images of <out>/manifest.json that are missing, with their
    .LICENSE.txt and license texts, keeping the recorded filenames."""
    out = Path(a.out)
    mpath = out / "manifest.json"
    if not mpath.exists():
        sys.exit(f"{mpath} not found")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    # Write only to plain file names inside <out>, never to paths such as "../x".
    unsafe = [d.get("file") for d in manifest if not SAFE_FILE.fullmatch(str(d.get("file")))]
    for name in unsafe:
        print(f"skipped, not a plain file name: {name!r}", file=sys.stderr)
    manifest = [d for d in manifest if SAFE_FILE.fullmatch(str(d.get("file")))]
    missing = [d for d in manifest if not (out / d["file"]).exists()]
    print(f"{len(manifest) - len(missing)} of {len(manifest)} images present, "
          f"{len(missing)} to download")
    if not missing:
        if unsafe:
            sys.exit(1)
        return
    # ask Commons for current download links; fall back to the recorded ones
    fresh = {d["title"]: d for d in info(titles=[d["title"] for d in missing])}
    failed = 0
    for d in missing:
        cur = fresh.get(d["title"], {})
        urls = dict.fromkeys(u for u in (cur.get("thumb_url"), d.get("thumb_url"),
                                         cur.get("original_url"), d.get("original_url")) if u)
        print(f"get {d['file']}")
        if not any(fetch(u, out / d["file"]) for u in urls):
            failed += 1
            continue
        d["legal_text"] = ensure_legal_text(out, d)
        if not (out / (d["file"] + ".LICENSE.txt")).exists():
            write_sidecar(out, d)
        time.sleep(1.5)
    print(f"{len(missing) - failed} of {len(missing)} downloaded to {out}")
    if failed or unsafe:
        sys.exit(1)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=12)
    s.add_argument("--thumbs", help="folder to save preview thumbnails")
    s.add_argument("--tag", default="q")
    s.add_argument("--json")
    s.set_defaults(fn=cmd_search)
    g = sub.add_parser("get")
    g.add_argument("titles", nargs="+")
    g.add_argument("--out", default="cc_images")
    g.add_argument("--label", help="tag put in the filename after the contrast tier, e.g. pencil")
    g.set_defaults(fn=cmd_get)
    r = sub.add_parser("restore", help="download the missing images listed in manifest.json")
    r.add_argument("--out", default="cc_images")
    r.set_defaults(fn=cmd_restore)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
