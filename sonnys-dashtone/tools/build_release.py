"""Build the release zip: dist/sonnys-dashtone-<version>.zip

The zip holds one folder, sonnys-dashtone/, ready to be unzipped into GIMP's
plug-ins folder. The main script is stored as executable (needed on Linux and
macOS). Also writes dist/RELEASE_NOTES.md from the matching section of the
repository's CHANGELOG.md.

  python tools/build_release.py [--check-tag v1.0.0]     (from the sonnys-dashtone/ folder)
"""
import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent      # sonnys-dashtone/
REPO = ROOT.parent                                 # repository root, holds CHANGELOG.md
PLUGIN = ROOT / "plug-in" / "sonnys-dashtone"
NAME = "sonnys-dashtone"


def version():
    m = re.search(r'^VERSION = "([0-9.]+)"', (PLUGIN / f"{NAME}.py").read_text("utf-8"), re.M)
    if not m:
        sys.exit("VERSION not found in the plug-in")
    return m.group(1)


def release_notes(ver):
    text = (REPO / "CHANGELOG.md").read_text("utf-8")
    m = re.search(rf"^## \[?{re.escape(ver)}\]?.*?$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        sys.exit(f"CHANGELOG.md has no section for {ver}")
    return m.group(1).strip() + "\n"


def add(zf, path, arcname, executable=False):
    info = zipfile.ZipInfo(arcname, date_time=(2026, 1, 1, 0, 0, 0))
    info.create_system = 3                      # Unix, so the mode below is honoured
    info.external_attr = (0o100755 if executable else 0o100644) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    data = path.read_bytes().replace(b"\r\n", b"\n")   # LF endings for the shebang
    zf.writestr(info, data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-tag", help="fail unless this tag matches the plug-in VERSION")
    a = ap.parse_args()
    ver = version()
    if a.check_tag and a.check_tag.removeprefix("v") != ver:
        sys.exit(f"tag {a.check_tag} does not match plug-in VERSION {ver}")
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"{NAME}-{ver}.zip"
    with zipfile.ZipFile(out, "w") as zf:
        add(zf, PLUGIN / f"{NAME}.py", f"{NAME}/{NAME}.py", executable=True)
        add(zf, PLUGIN / "dashtone_core.py", f"{NAME}/dashtone_core.py")
        add(zf, ROOT / "LICENSE", f"{NAME}/LICENSE")
    (dist / "RELEASE_NOTES.md").write_text(release_notes(ver), "utf-8")
    print(out)


if __name__ == "__main__":
    main()
