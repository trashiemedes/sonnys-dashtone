"""Run sonny_filter.py over a whole folder of images.

  python scripts/batch_filter.py cc_images cc_images_filtered/v3 --settings scripts/v3_settings.json
  python scripts/batch_filter.py cc_images cc_images_filtered/test --only Brooklyn cat -- --min-vert 0

Every image in the input folder (.jpg, .jpeg, .png) becomes <stem>.png in the output
folder, which is the name compare_sheets.py looks for.

Options come from a settings file: "args" apply to every image, then "rules" add
options per image, each rule with filename substrings to match. Every matching rule
applies, in order; when two set the same option, the later one wins. Options after
"--" are added for every image last, so they override the settings file (useful for
A/B tests).
"""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FILTER = Path(__file__).resolve().parent / "sonny_filter.py"
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def load_settings(path):
    """(options for every image, per-image rules) from a settings file."""
    if not path:
        return [], []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    common, rules = data.get("args", []), data.get("rules", [])
    if not isinstance(common, list):
        raise SystemExit(f"{path}: 'args' must be a list")
    for r in rules:
        if not r.get("match") or not isinstance(r.get("args"), list):
            raise SystemExit(f"{path}: every rule needs a non-empty 'match' list and an 'args' list")
    return common, rules


def matches(stem, patterns):
    s = stem.lower()
    return any(p.lower() in s for p in patterns)


def run(job):
    src, dst, args = job
    r = subprocess.run(
        [sys.executable, str(FILTER), str(src), str(dst), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return job, r


def main():
    argv, extra = sys.argv[1:], []
    if "--" in argv:
        i = argv.index("--")
        argv, extra = argv[:i], argv[i + 1:]

    ap = argparse.ArgumentParser(
        description="Run sonny_filter.py over a folder of images.",
        epilog="Options after -- are passed to sonny_filter.py for every image.")
    ap.add_argument("inp", help="folder of source images")
    ap.add_argument("out", help="folder for the filtered PNGs (created if missing)")
    ap.add_argument("--settings", help="JSON settings file, e.g. scripts/v3_settings.json")
    ap.add_argument("--only", nargs="*", help="substrings; process matching filenames only")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 1, help="images processed in parallel")
    ap.add_argument("--dry-run", action="store_true", help="print each image's options without running")
    a = ap.parse_args(argv)

    common, rules = load_settings(a.settings)
    every = sorted(p for p in Path(a.inp).iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
    images = [p for p in every if matches(p.stem, a.only)] if a.only else every
    if not images:
        raise SystemExit(f"no images to process in {a.inp}")

    # A rule that matches nothing usually means an image was renamed or removed.
    for r in rules:
        if not any(matches(p.stem, r["match"]) for p in every):
            print(f"warning: rule {r['match']} matches no image in {a.inp}", file=sys.stderr)

    out = Path(a.out)
    jobs = []
    for p in images:
        args = common + [x for r in rules if matches(p.stem, r["match"]) for x in r["args"]] + extra
        jobs.append((p, out / (p.stem + ".png"), args))

    if a.dry_run:
        for src, _, args in jobs:
            print(f"{src.name}  {' '.join(args)}".rstrip())
        return

    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        for (src, _, args), r in pool.map(run, jobs):
            if r.returncode == 0:
                print(f"ok    {src.name}  {' '.join(args)}".rstrip())
            else:
                failed += 1
                print(f"FAIL  {src.name}\n{r.stderr.strip()}", file=sys.stderr)
    print(f"{len(jobs) - failed} of {len(jobs)} images written to {out}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
