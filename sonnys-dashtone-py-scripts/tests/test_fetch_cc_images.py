"""Tests for fetch_cc_images.py: downloads stay on Wikimedia and Creative Commons and
inside the output folder, whatever manifest.json says, and servers' requests to wait are
read safely. No network: downloads are faked.

    python -m unittest discover -s tests        (from sonnys-dashtone-py-scripts/)
"""
import argparse
import contextlib
import email.utils
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import fetch_cc_images as fcc  # noqa: E402


def entry(file, thumb="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/A.jpg/1920px-A.jpg",
          original="https://upload.wikimedia.org/wikipedia/commons/a/ab/A.jpg"):
    return {"title": "File:Not on Commons.jpg", "file": file, "license": "Public domain",
            "license_url": "", "author": "someone", "source_page": "https://commons.wikimedia.org/",
            "thumb_url": thumb, "original_url": original}


class CheckUrlTest(unittest.TestCase):
    def test_allows_wikimedia_and_creative_commons(self):
        for url in ("https://commons.wikimedia.org/w/api.php?action=query",
                    "https://upload.wikimedia.org/wikipedia/commons/a/ab/A.jpg",
                    "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/A.jpg/500px-A.jpg",
                    "https://creativecommons.org/licenses/by/2.0/legalcode"):
            fcc.check_url(url)

    def test_refuses_other_schemes_and_hosts(self):
        for url in ("file:///etc/passwd", "file:///C:/Windows/win.ini",
                    "http://upload.wikimedia.org/a.jpg", "ftp://upload.wikimedia.org/a.jpg",
                    "https://evil.example/upload.wikimedia.org/a.jpg",
                    "https://upload.wikimedia.org.evil.example/a.jpg",
                    "https://evil.example/?creativecommons.org"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                fcc.check_url(url)

    def test_repository_manifest_passes(self):
        cc = HERE.parent / "cc_images"
        manifest = json.loads((cc / "manifest.json").read_text("utf-8"))
        for d in manifest:
            self.assertTrue(fcc.SAFE_FILE.fullmatch(d["file"]), d["file"])
            for url in (d["thumb_url"], d["original_url"], d["source_page"]):
                fcc.check_url(url)
            if d.get("legal_text"):
                self.assertTrue(d["legal_text"].endswith(".txt"), d["legal_text"])
                self.assertTrue((cc / d["legal_text"]).is_file(), d["legal_text"])
        self.assertEqual(sorted(p.suffix for p in (cc / "licenses").iterdir()),
                         [".txt"] * len(list((cc / "licenses").iterdir())))


LEGALCODE_PAGE = """<html><head><script>var tracking = 1;</script></head><body>
<nav><a href="/donate">Donate</a></nav>
<div class="content"><div class="notice-top">Notice: this is an older license.</div>
<div id="legal-code-body"><div class="license">
<h3>Attribution 2.0 Generic</h3>
<p>THE WORK IS PROVIDED UNDER
   THE TERMS OF THIS LICENSE.</p>
<p><strong>1. Definitions</strong></p>
<ol type="a"><li><strong>"Work"</strong> means the work.</li>
<li>"You" means you, as in Section 4(b).<ul><li>a detail</li></ul></li></ol>
<script>tracker();</script>
<p>Creative Commons may be contacted at <a href="https://creativecommons.org/">https://creativecommons.org/</a>.</p>
</div></div>
<footer>Shop and newsletter</footer></div></body></html>"""


class LegalTextTest(unittest.TestCase):
    def test_takes_only_the_legal_code(self):
        self.assertEqual(fcc.legal_text_from_html(LEGALCODE_PAGE).split("\n\n"), [
            "Attribution 2.0 Generic",
            "THE WORK IS PROVIDED UNDER THE TERMS OF THIS LICENSE.",
            "1. Definitions",
            'a. "Work" means the work.',
            'b. "You" means you, as in Section 4(b).',
            "a detail",
            "Creative Commons may be contacted at https://creativecommons.org/.",
        ])

    def test_list_labels(self):
        self.assertEqual([fcc._list_label("a", n) for n in (1, 2, 26, 27)], ["a", "b", "z", "aa"])
        self.assertEqual([fcc._list_label("I", n) for n in (1, 4, 9, 14)], ["I", "IV", "IX", "XIV"])
        self.assertEqual(fcc._list_label("1", 12), "12")

    def test_html_only_license_is_saved_as_text(self):
        requested = []

        def urlopen(req, timeout):
            requested.append(req.full_url)
            if req.full_url.endswith(".txt"):
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", None, None)
            return io.BytesIO(LEGALCODE_PAGE.encode("utf-8"))

        d = {"license": "CC BY 2.0", "license_url": "https://creativecommons.org/licenses/by/2.0/"}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("urllib.request.urlopen", urlopen), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            out = Path(tmp)
            self.assertEqual(fcc.ensure_legal_text(out, d), "licenses/CC-BY-2.0.txt")
            text = (out / "licenses" / "CC-BY-2.0.txt").read_text("utf-8")
            files = sorted(p.name for p in (out / "licenses").iterdir())
        url = "https://creativecommons.org/licenses/by/2.0/legalcode"
        self.assertEqual(requested, [url + ".txt", url])
        self.assertEqual(files, ["CC-BY-2.0.txt"])
        self.assertTrue(text.startswith(f"CC BY 2.0 legal code, from {url}\n\nAttribution 2.0"))
        self.assertNotIn("Donate", text)


class SidecarTest(unittest.TestCase):
    def full_license_line(self, license, legal_text):
        d = dict(entry("low-10_A.jpg"), license=license, legal_text=legal_text)
        with tempfile.TemporaryDirectory() as tmp:
            fcc.write_sidecar(Path(tmp), d)
            text = (Path(tmp) / "low-10_A.jpg.LICENSE.txt").read_text("utf-8")
        return next(line for line in text.splitlines() if line.startswith("Full license:"))

    def test_full_license_line(self):
        for license, legal_text, shown in (
                ("CC BY 2.0", "licenses/CC-BY-2.0.txt", "licenses/CC-BY-2.0.txt"),
                ("CC BY 2.0", "", "not downloaded, see License URL"),
                ("Public domain", "", "n/a (public domain)")):
            with self.subTest(license=license, legal_text=legal_text):
                self.assertEqual(self.full_license_line(license, legal_text),
                                 f"Full license: {shown}")


class RetryAfterTest(unittest.TestCase):
    def test_seconds_and_dates(self):
        soon = email.utils.format_datetime(datetime.now(timezone.utc) + timedelta(seconds=40),
                                           usegmt=True)
        self.assertEqual(fcc.retry_after("120", 10), 120)
        self.assertTrue(30 <= fcc.retry_after(soon, 10) <= 40)

    def test_long_waits_stop_at_max(self):
        self.assertEqual(fcc.retry_after("99999", 10), fcc.MAX_WAIT)
        later = email.utils.format_datetime(datetime.now(timezone.utc) + timedelta(days=1),
                                            usegmt=True)
        self.assertEqual(fcc.retry_after(later, 10), fcc.MAX_WAIT)

    def test_missing_or_unreadable_gives_default(self):
        past = email.utils.format_datetime(datetime.now(timezone.utc) - timedelta(minutes=5),
                                           usegmt=True)
        for value in (None, "", "0", "-5", "soon", "nan", past):
            with self.subTest(value=value):
                self.assertEqual(fcc.retry_after(value, 10), 10)


class RestoreTest(unittest.TestCase):
    """cmd_restore on a temporary folder, with urlopen, sleep and the Commons lookup faked."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "deep" / "cc_images"
        self.out.mkdir(parents=True)
        self.requested = []

        def urlopen(req, timeout):
            self.requested.append(req.full_url)
            return io.BytesIO(b"image bytes")

        for patch in (mock.patch("urllib.request.urlopen", urlopen),
                      mock.patch.object(fcc.time, "sleep", lambda s: None),
                      mock.patch.object(fcc, "info", lambda titles: [])):
            patch.start()
            self.addCleanup(patch.stop)

    def restore(self, manifest):
        """Run restore; returns its exit code."""
        (self.out / "manifest.json").write_text(json.dumps(manifest), "utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                fcc.cmd_restore(argparse.Namespace(out=str(self.out)))
            except SystemExit as e:
                return e.code
        return 0

    def written(self):
        return sorted(str(p.relative_to(self.root)).replace(os.sep, "/")
                      for p in self.root.rglob("*") if p.is_file())

    def test_downloads_listed_image(self):
        self.assertEqual(self.restore([entry("low-10_A.jpg")]), 0)
        self.assertEqual(self.requested, [entry("x")["thumb_url"]])
        self.assertEqual((self.out / "low-10_A.jpg").read_bytes(), b"image bytes")

    def test_file_names_with_paths_are_skipped(self):
        names = ["../escape.jpg", "..\\escape.jpg", "../../escape.jpg", "sub/x.jpg",
                 "/tmp/abs.jpg", "C:\\abs.jpg", ".hidden.jpg", "..", ""]
        self.assertEqual(self.restore([entry(n) for n in names]), 1)
        self.assertEqual(self.requested, [])
        self.assertEqual(self.written(), ["deep/cc_images/manifest.json"])

    def test_recorded_urls_elsewhere_are_not_fetched(self):
        bad = entry("low-10_A.jpg", thumb="file:///etc/passwd",
                    original="https://evil.example/A.jpg")
        self.assertEqual(self.restore([bad]), 1)
        self.assertEqual(self.requested, [])
        self.assertFalse((self.out / "low-10_A.jpg").exists())


if __name__ == "__main__":
    unittest.main()
