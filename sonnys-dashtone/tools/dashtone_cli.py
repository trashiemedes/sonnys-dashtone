"""Run the Sonny's Dashtone engine outside GIMP (development and testing only).

Uses Pillow for loading, resizing and smoothing; GIMP does those steps with GEGL.

  python tools/dashtone_cli.py input.jpg output.png [--detail 1400] [--row 5]
         [--smooth 3] [--min-edge -1] [--flat-cap 0.3] [--min-vert -1] [--seed 7]
         [--gamma 1.6] [--weight 1.33] [--scale 1.0] [--no-grain]
"""
import argparse
import os
import sys
import time

from PIL import Image, ImageFilter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "plug-in", "sonnys-dashtone"))
import dashtone_core as core  # noqa: E402

INK = (38, 42, 46)
PAPER = (218, 224, 226)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--detail", type=int, default=1400, help="analysis width in px")
    ap.add_argument("--row", type=int, default=5)
    ap.add_argument("--smooth", type=int, default=3)
    ap.add_argument("--min-edge", type=int, default=-1)
    ap.add_argument("--flat-cap", type=float, default=0.3)
    ap.add_argument("--min-vert", type=int, default=-1)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--gamma", type=float, default=1.6)
    ap.add_argument("--weight", type=float, default=1.33)
    ap.add_argument("--scale", type=float, default=1.0, help="output size / analysis size")
    ap.add_argument("--no-grain", action="store_true")
    a = ap.parse_args()

    t = {}
    t0 = time.perf_counter()
    im = Image.open(a.inp).convert("RGB")
    W = a.detail
    H = round(im.height * W / im.width)
    im = im.resize((W, H), Image.LANCZOS)
    for _ in range(a.smooth):
        im = im.filter(ImageFilter.MedianFilter(5))
    im = im.filter(ImageFilter.GaussianBlur(1.2))
    rgb = im.tobytes()
    t["load+smooth (Pillow)"] = time.perf_counter() - t0

    t0 = time.perf_counter()
    lum = core.luma(rgb)
    t["luma"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    dark = core.tone_map(lum, W, H, gamma=a.gamma, flat_cap=a.flat_cap)
    t["tone"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    edges = core.find_edges(rgb, W, H, min_edge=a.min_edge)
    t["edges"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    dashes = core.make_dashes(dark, edges, row=a.row, min_vert=a.min_vert, seed=a.seed)
    t["dashes"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    Wo, Ho = round(W * a.scale), round(H * a.scale)
    cov = core.render_coverage(dashes, (W, H), (Wo, Ho), weight=a.weight)
    t["render"] = time.perf_counter() - t0
    t0 = time.perf_counter()
    grain = None
    if not a.no_grain:
        tile = core.grain_tile(cell=2 * a.scale)
        grain = core.tile_grain(tile, 512, Wo, Ho)
    out = core.composite_rgb(cov, INK, PAPER, grain)
    Image.frombytes("RGB", (Wo, Ho), bytes(out)).save(a.out)
    t["composite+save"] = time.perf_counter() - t0
    print(f"{W}x{H} -> {Wo}x{Ho}, {len(dashes[0])} h + {len(dashes[1])} v dashes")
    print("  " + "  ".join(f"{k}: {v:.2f}s" for k, v in t.items()))


if __name__ == "__main__":
    main()
