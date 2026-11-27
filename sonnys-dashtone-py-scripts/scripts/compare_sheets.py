"""Build side-by-side comparison sheets: original | version A | version B | ...

  python scripts/compare_sheets.py --orig cc_images \
      --versions cc_images_filtered/v1 cc_images_filtered/v2 \
      --out cc_images_filtered/compare_v1_v2 --rows 4 [--only Rome horse ...]

Output images are matched to originals by file stem (output is <stem>.png).
"""
import argparse
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def originals(folder):
    """The images in folder (.jpg, .jpeg, .png in any letter case), sorted by path."""
    return sorted(str(p) for p in Path(folder).iterdir()
                  if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--orig", required=True)
    ap.add_argument("--versions", nargs="+", required=True)
    ap.add_argument("--out", required=True, help="output file prefix")
    ap.add_argument("--rows", type=int, default=4, help="images per sheet")
    ap.add_argument("--only", nargs="*", help="substrings; keep matching filenames only")
    ap.add_argument("--cell", type=int, default=620, help="max cell width px")
    a = ap.parse_args()

    try:
        font = ImageFont.truetype("arial.ttf", 22)
    except OSError:
        font = ImageFont.load_default()

    items = []
    for o in originals(a.orig):
        stem = Path(o).stem
        if a.only and not any(s.lower() in stem.lower() for s in a.only):
            continue
        outs = [os.path.join(v, stem + ".png") for v in a.versions]
        if all(os.path.exists(p) for p in outs):
            items.append((stem, [o] + outs))

    cols = 1 + len(a.versions)
    heads = ["original"] + [os.path.basename(os.path.normpath(v)) for v in a.versions]
    CW, PAD, LBL = a.cell, 12, 30
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    for s in range(0, len(items), a.rows):
        chunk = items[s:s + a.rows]
        # row height follows each image's aspect ratio
        heights = []
        for _, paths in chunk:
            w, h = Image.open(paths[0]).size
            heights.append(min(round(CW * h / w), int(CW * 1.1)))
        W = cols * (CW + PAD) + PAD
        H = LBL + sum(h + LBL + PAD for h in heights) + PAD
        sheet = Image.new("RGB", (W, H), (250, 250, 250))
        d = ImageDraw.Draw(sheet)
        for c, head in enumerate(heads):
            d.text((PAD + c * (CW + PAD), 6), head, fill=(90, 90, 90), font=font)
        y = LBL
        for (stem, paths), rh in zip(chunk, heights):
            for c, p in enumerate(paths):
                t = Image.open(p).convert("RGB")
                t.thumbnail((CW, rh), Image.LANCZOS)
                sheet.paste(t, (PAD + c * (CW + PAD) + (CW - t.width) // 2, y + (rh - t.height) // 2))
            d.text((PAD, y + rh + 4), stem[:80], fill=(20, 20, 20), font=font)
            y += rh + LBL + PAD
        name = f"{a.out}_{s // a.rows + 1}.png"
        sheet.save(name)
        print("saved", name, len(chunk))


if __name__ == "__main__":
    main()
