"""Tests for tools/build_release.py. Standard library only:

    python -m unittest discover -s tests
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import build_release  # noqa: E402


class CheckTagTest(unittest.TestCase):
    def check_tag(self, tag):
        """Run the tag check; returns the error message, or None if the tag matches."""
        argv = ["build_release.py", "--check-tag", tag]
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(build_release.zipfile, "ZipFile") as zip_file:
            try:
                build_release.main()
            except SystemExit as e:
                self.assertFalse(zip_file.called, "no zip is built for a wrong tag")
                return str(e.code)
        return None

    def test_tag_must_be_v_plus_version(self):
        ver = build_release.version()
        self.assertIn("does not match", self.check_tag("vv" + ver))
        self.assertIn("does not match", self.check_tag("v" + ver + ".1"))
        self.assertIn("does not match", self.check_tag("v0.0.0"))


if __name__ == "__main__":
    unittest.main()
