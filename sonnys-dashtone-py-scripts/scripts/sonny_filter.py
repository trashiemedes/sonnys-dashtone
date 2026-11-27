"""Prototype "Sonny's dream" scanline-dash filter (v3).

Turns a photo into a drawing made only of short horizontal and vertical dashes:
  - horizontal dashes on implied scanlines do almost all the work
  - diagonals/curves become stair-steps of horizontal dashes
  - vertical dashes only for near-vertical edges and the darkest tones (crosshatch)
  - tone = density of marks, never darkness of a mark

v2 fixes (each can be switched off for A/B tests):
  - busy photos:    median smoothing removes fine texture before edge detection, and
                    only long edge chains anchored on a strong edge are kept
                    (--smooth 0 / --min-edge 0 to disable)
  - light subjects: edges come from colour differences as well as brightness, and
                    outlines are drawn with longer dashes and smaller gaps
  - dark photos:    large plain dark areas that touch the image border (night sky,
                    black stage) are drawn as sparse rows instead of dense crosshatch;
                    enclosed silhouettes keep their fill (--flat-cap 1 to disable)
v3:
  - small details:  vertical marks only for long vertical structures; short vertical
                    edges become stacked horizontal ticks, like the film's tiny figure
                    (--min-vert 0 to disable)

Earlier versions can be run with --algorithm, and give the same pixels as back then:
  v1  the first prototype: grayscale edges, a plain blur, every strong edge kept, no
      dark-background fix, shorter outline dashes (--smooth, --min-edge, --flat-cap and
      --min-vert have no effect)
  v2  v3 without the short-vertical ticks (the same as --min-vert 0)
  v3  the current version (default)

Usage: python sonny_filter.py input.jpg output.png [--width 1400] [--row 5] [--seed 7]
Requires only numpy + Pillow.
"""
import argparse
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

INK = (38, 42, 46)
PAPER = (218, 224, 226)


def load_rgb(path, width, trim=(0, 0, 0, 0)):
    """Load, optionally crop away a border (fractions left, top, right, bottom), resize."""
    im = Image.open(path).convert("RGB")
    l, t, r, b = trim
    if any(trim):
        W0, H0 = im.size
        im = im.crop((round(W0 * l), round(H0 * t), round(W0 * (1 - r)), round(H0 * (1 - b))))
    h = round(im.height * width / im.width)
    return im.resize((width, h), Image.LANCZOS)


def parse_trim(s):
    vals = [float(v) for v in s.split(",")]
    if len(vals) == 1:
        return tuple(vals * 4)
    if len(vals) == 4:
        return tuple(vals)
    raise argparse.ArgumentTypeError("--trim takes one value or four: left,top,right,bottom")


def positive_int(s):
    v = int(s)
    if v < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, not {v}")
    return v


def load_gray_v1(path, width, trim=(0, 0, 0, 0)):
    """v1 input: grayscale first, then resized and blurred (no median smoothing)."""
    im = Image.open(path).convert("L")
    l, t, r, b = trim
    if any(trim):
        W0, H0 = im.size
        im = im.crop((round(W0 * l), round(H0 * t), round(W0 * (1 - r)), round(H0 * (1 - b))))
    h = round(im.height * width / im.width)
    return im.resize((width, h), Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.6))


def simplify(im, passes):
    """Remove fine texture but keep object edges: repeated 5x5 median, then a light blur."""
    for _ in range(passes):
        im = im.filter(ImageFilter.MedianFilter(5))
    return im.filter(ImageFilter.GaussianBlur(1.2))


def sobel(a):
    p = np.pad(a, 1, mode="edge")
    gx = (p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])
    gy = (p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])
    return gx, gy


def color_gradient(rgb):
    """Edge strength and direction across all three colour channels (structure tensor).
    A white horse on green grass gets an outline even where brightness is similar."""
    jxx = jyy = jxy = 0.0
    for c in range(3):
        gx, gy = sobel(rgb[..., c])
        jxx = jxx + gx * gx
        jyy = jyy + gy * gy
        jxy = jxy + gx * gy
    lam = 0.5 * (jxx + jyy + np.sqrt((jxx - jyy) ** 2 + 4 * jxy ** 2))
    theta = 0.5 * np.arctan2(2 * jxy, jxx - jyy)  # dominant gradient direction
    mag = np.sqrt(lam / 3)
    return mag, np.cos(theta) * mag, np.sin(theta) * mag


def thin_edges(mag, gx, gy):
    """Crude non-max suppression: keep pixels that are local maxima across the edge."""
    p = np.pad(mag, 1, mode="edge")
    horiz_grad = np.abs(gx) >= np.abs(gy)  # gradient mostly horizontal -> compare left/right
    lr = (mag >= p[1:-1, :-2]) & (mag >= p[1:-1, 2:])
    ud = (mag >= p[:-2, 1:-1]) & (mag >= p[2:, 1:-1])
    return np.where(horiz_grad, lr, ud)


def components(mask):
    """8-connected components of a 2D bool mask, as lists of flat pixel indices."""
    H, W = mask.shape
    on = mask.ravel().tolist()
    seen = bytearray(H * W)
    comps = []
    for start in np.flatnonzero(mask).tolist():
        if seen[start]:
            continue
        seen[start] = 1
        stack, comp = [start], []
        while stack:
            p = stack.pop()
            comp.append(p)
            y, x = divmod(p, W)
            for yy in (y - 1, y, y + 1):
                if 0 <= yy < H:
                    base = yy * W
                    for xx in (x - 1, x, x + 1):
                        if 0 <= xx < W:
                            n = base + xx
                            if on[n] and not seen[n]:
                                seen[n] = 1
                                stack.append(n)
        comps.append(comp)
    return comps


def long_edges(thin, mag, min_len):
    """Hysteresis + length filter: keep thin-edge chains that are at least min_len pixels
    long and contain at least one strong pixel. Short texture fragments are dropped."""
    lo, hi = np.percentile(mag, [88, 96])
    cand = thin & (mag > lo)
    if min_len <= 0:
        return cand
    strong = (mag > hi).ravel()
    keep = np.zeros(cand.size, bool)
    for comp in components(cand):
        if len(comp) >= min_len and strong[comp].any():
            keep[comp] = True
    return keep.reshape(cand.shape)


def flat_dark_regions(lum, dark, cell, min_frac):
    """Soft 0-1 mask of large, plain, dark *background* areas (night sky, black stage).
    Only regions that touch the image border count: a silhouette surrounded by lighter
    surroundings (person against a sunset, cat on snow) keeps its full fill."""
    H, W = lum.shape
    gw, gh = max(1, W // cell), max(1, H // cell)

    def down(a):
        return np.asarray(Image.fromarray(a.astype(np.float32)).resize((gw, gh), Image.BOX))

    m, m2, d = down(lum), down(lum * lum), down(dark)
    std = np.sqrt(np.maximum(m2 - m * m, 0))  # brightness variation inside each cell
    flat = (std < 0.025) & (d > 0.45)
    # Cut thin necks first (legs, a tripod) so a silhouette standing on dark ground
    # is not merged with the ground and mistaken for background.
    core = morph(flat, 2, erode=True)
    sel = np.zeros(gw * gh, bool)
    for comp in components(core):
        if len(comp) < min_frac * gw * gh:
            continue
        ys, xs = np.divmod(np.asarray(comp), gw)
        if ys.min() == 0 or xs.min() == 0 or ys.max() == gh - 1 or xs.max() == gw - 1:
            sel[comp] = True
    big = (morph(sel.reshape(gh, gw), 2, erode=False) & flat).astype(np.float32)
    up = Image.fromarray(big).resize((W, H), Image.BILINEAR)
    return np.clip(np.asarray(up), 0, 1)


def morph(mask, r, erode):
    """Binary erosion/dilation with a (2r+1)^2 square. Erosion treats the outside as
    'on' so regions touching the border still touch it afterwards."""
    H, W = mask.shape
    p = np.pad(mask, r, mode="edge" if erode else "constant")
    out = np.ones_like(mask) if erode else np.zeros_like(mask)
    for dy in range(2 * r + 1):
        for dx in range(2 * r + 1):
            win = p[dy:dy + H, dx:dx + W]
            out = (out & win) if erode else (out | win)
    return out


def runs(mask1d):
    """Return (start, end) of contiguous True runs in a 1D bool array."""
    m = np.concatenate([[False], mask1d, [False]]).astype(np.int8)
    d = np.diff(m)
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def break_run(a, b, rng, lmin, lmax, gmin, gmax, overshoot):
    """Chop one run into dashes with irregular lengths and gaps, plus slight overshoot."""
    out = []
    x = a - rng.integers(0, overshoot + 1)
    end = b + rng.integers(0, overshoot + 1)
    while x < end:
        L = int(rng.integers(lmin, lmax + 1))
        x2 = min(x + L, end)
        if x2 - x >= 2:
            out.append((x, x2))
        x = x2 + int(rng.integers(gmin, gmax + 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--width", type=int, default=1400)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--row", type=positive_int, default=5, help="scanline spacing in px")
    ap.add_argument("--smooth", type=int, default=3, help="median passes before edges (0 = off)")
    ap.add_argument("--min-edge", type=int, default=-1,
                    help="shortest edge chain kept, px (-1 = 1.5%% of width, 0 = off)")
    ap.add_argument("--flat-cap", type=float, default=0.3,
                    help="max tone in large plain dark areas (1 = off)")
    ap.add_argument("--trim", type=parse_trim, default=(0, 0, 0, 0),
                    help="crop a border before filtering, as a fraction of the size: one value "
                         "for all sides or left,top,right,bottom (e.g. 0.05 or 0.03,0.06,0.04,0.1); "
                         "use it to remove mounts, sheet edges and book spines from scans")
    ap.add_argument("--min-vert", type=int, default=-1,
                    help="shortest vertical mark, px; shorter vertical edges become stacked "
                         "horizontal ticks (-1 = 5%% of the short side, 0 = off)")
    ap.add_argument("--algorithm", choices=["v1", "v2", "v3"], default="v3",
                    help="filter version: v1 = first prototype, v2 = v3 without short-vertical "
                         "ticks, v3 = current (default)")
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    v1 = args.algorithm == "v1"

    if v1:
        lum = np.asarray(load_gray_v1(args.inp, args.width, args.trim), dtype=np.float32) / 255.0
    else:
        rgb = np.asarray(simplify(load_rgb(args.inp, args.width, args.trim), args.smooth),
                         dtype=np.float32) / 255.0
        lum = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    H, W = lum.shape

    # 1. Tone: invert, then levels so highlights go to pure paper and shadows clip.
    lo, hi = np.percentile(1 - lum, [35, 99])
    dark = np.clip(((1 - lum) - lo) / max(hi - lo, 1e-3), 0, 1) ** 1.6  # gamma: keep mids light

    # 1b. Dark photos: large plain dark areas get sparse rows (like the film's sky),
    #     not a solid crosshatch block.
    if args.flat_cap < 1 and not v1:
        flat = flat_dark_regions(lum, dark, cell=max(4, W // 100), min_frac=0.04)
        dark = dark * (1 - flat) + np.minimum(dark, args.flat_cap) * flat

    # 2. Edges: colour-aware, thinned, then only long chains (drops busy texture).
    #    v1: brightness only, and every thinned edge in the strongest 10 % is kept.
    if v1:
        gx, gy = sobel(lum)
        mag = np.hypot(gx, gy)
        edge = thin_edges(mag, gx, gy) & (mag > np.percentile(mag, 90))
    else:
        mag, gx, gy = color_gradient(rgb)
        min_len = round(W * 0.015) if args.min_edge < 0 else args.min_edge
        edge = long_edges(thin_edges(mag, gx, gy), mag, min_len)
    # Gradient mostly horizontal => the edge itself runs vertically.
    vert_edge = edge & (np.abs(gx) > 2.5 * np.abs(gy))
    horiz_edge = edge & ~vert_edge
    # Dash length, gap and overshoot ranges for outlines and long vertical edges.
    # v2 lengthened them so outlines read even with no tone around them.
    outline = (4, 22, 1, 5, 3) if v1 else (6, 28, 0, 3, 3)
    vertical = (6, 30, 1, 6, 4) if v1 else (8, 34, 0, 4, 4)

    S = args.row
    dashes_h, dashes_v = [], []

    # 2b. Vertical marks are kept for long structures only (towers, walls, tree trunks).
    #     Short vertical edges -- a small figure's legs or body sides -- are drawn as a
    #     stack of short horizontal ticks instead, the way the film draws its man on the hill.
    #     v1 and v2 draw every vertical edge as a vertical mark.
    if args.algorithm in ("v1", "v2"):
        min_vert = 0
    else:
        min_vert = round(min(W, H) * 0.05) if args.min_vert < 0 else args.min_vert
    long_vert = np.zeros_like(vert_edge)
    short_vert = np.zeros_like(vert_edge)
    for x in range(S // 2, W, S):
        band = slice(max(0, x - S // 2), min(W, x + S // 2 + 1))
        col = vert_edge[:, band]
        for a, b in runs(col.any(axis=1)):
            target = long_vert if b - a >= min_vert else short_vert
            target[a:b, band] |= col[a:b]

    # 3. Horizontal pass: one scanline every S px. Row "tier" sets the tone threshold,
    #    so light areas only get every 3rd row and dark areas get every row.
    tiers = [0.15, 0.45, 0.75]
    for r, y in enumerate(range(S // 2, H, S)):
        yj = int(np.clip(y + rng.integers(-1, 2), 0, H - 1))
        band = slice(max(0, y - S // 2), min(H, y + S // 2 + 1))
        t = tiers[r % 3]
        tone_on = dark[yj] > t
        edge_on = horiz_edge[band].any(axis=0)
        for a, b in runs(tone_on):
            # darker -> longer dashes, smaller gaps, fewer dropped dashes
            k = float(dark[yj, a:b].mean())
            for x1, x2 in break_run(a, b, rng, int(8 + 30 * k), int(20 + 70 * k),
                                    int(10 - 6 * k), int(40 - 32 * k), 2):
                if rng.random() < 0.25 + 0.65 * k:  # dropout: flat areas stay airy
                    dashes_h.append((x1, x2, yj))
        # outlines: longer dashes, small gaps, so contours read even with no tone around them
        for a, b in runs(edge_on):
            dashes_h += [(x1, x2, yj) for x1, x2 in break_run(a, b, rng, *outline)]
        # short vertical edges: a small tick where the edge crosses this row (most rows)
        for a, b in runs(short_vert[band].any(axis=0)):
            if rng.random() < 0.7:
                dashes_h.append((a - int(rng.integers(1, 3)), b + int(rng.integers(1, 3)), yj))

    # 4. Vertical pass: long near-vertical edges and the deepest large shadows (crosshatch).
    for c, x in enumerate(range(S // 2, W, S)):
        xj = int(np.clip(x + rng.integers(-1, 2), 0, W - 1))
        band = slice(max(0, x - S // 2), min(W, x + S // 2 + 1))
        tone_on = dark[:, xj] > (0.85 if c % 2 == 0 else 2.0)  # every 2nd column, deepest shadow only
        edge_on = long_vert[:, band].any(axis=1)
        for a, b in runs(tone_on):
            if b - a >= min_vert:  # short dark patches are already covered by the row tone
                dashes_v += [(y1, y2, xj) for y1, y2 in break_run(a, b, rng, 10, 50, 3, 10, 4)]
        for a, b in runs(edge_on):
            dashes_v += [(y1, y2, xj) for y1, y2 in break_run(a, b, rng, *vertical)]
        # short vertical edges also get tiny vertical ticks, no overshoot (no "+" crossings)
        for a, b in runs(short_vert[:, band].any(axis=1)):
            dashes_v += [(y1, y2, xj) for y1, y2 in break_run(a, b, rng, 2, 5, 2, 5, 0)]

    # 5. Render at 3x, constant ink weight, then downsample for clean anti-aliasing.
    U = 3
    canvas = Image.new("L", (W * U, H * U), 0)
    d = ImageDraw.Draw(canvas)
    lw = 2 * U // 2 + 1
    for x1, x2, y in dashes_h:
        d.line([(x1 * U, y * U), (x2 * U, y * U)], fill=230, width=lw)
    for y1, y2, x in dashes_v:
        d.line([(x * U, y1 * U), (x * U, y2 * U)], fill=230, width=lw)
    ink = np.asarray(canvas.resize((W, H), Image.LANCZOS), dtype=np.float32) / 255.0

    # 6. Paper: cool off-white with fine grain; ink multiplied on top.
    grain = rng.normal(0, 1, (H // 2 + 1, W // 2 + 1)).astype(np.float32)
    grain = np.asarray(Image.fromarray(grain).resize((W, H), Image.BILINEAR))
    paper = np.array(PAPER, dtype=np.float32)[None, None, :] * (1 + 0.025 * grain[..., None])
    inkc = np.array(INK, dtype=np.float32)[None, None, :]
    out = paper * (1 - ink[..., None]) + inkc * ink[..., None]
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(args.out)
    print(f"{len(dashes_h)} horizontal + {len(dashes_v)} vertical dashes -> {args.out}")


if __name__ == "__main__":
    main()
