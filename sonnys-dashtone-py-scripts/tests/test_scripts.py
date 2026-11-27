"""Tests for the command-line scripts' input handling (needs numpy and Pillow).

    python -m unittest discover -s tests        (from sonnys-dashtone-py-scripts/)
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import compare_sheets  # noqa: E402


class OriginalsTest(unittest.TestCase):
    def test_finds_images_in_any_letter_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            names = ["a.JPG", "b.jpeg", "c.png", "d.Png", "e.jpg", "notes.txt", "f.JPEG.txt"]
            for name in names:
                (folder / name).write_bytes(b"")
            (folder / "sub.jpg").mkdir()
            found = [Path(p).name for p in compare_sheets.originals(folder)]
        self.assertEqual(found, ["a.JPG", "b.jpeg", "c.png", "d.Png", "e.jpg"])


class SonnyFilterOptionsTest(unittest.TestCase):
    def run_filter(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "sonny_filter.py"), *args],
                              capture_output=True, text=True)

    def test_row_must_be_positive(self):
        for row in ("0", "-3"):
            with self.subTest(row=row):
                r = self.run_filter("in.jpg", "out.png", "--row", row)
                self.assertEqual(r.returncode, 2)             # argparse usage error
                self.assertIn("--row: must be 1 or more", r.stderr)


if __name__ == "__main__":
    unittest.main()
