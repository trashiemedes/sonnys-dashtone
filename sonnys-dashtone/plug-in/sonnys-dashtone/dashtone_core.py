# Sonny's Dashtone - drawing engine
# Copyright (C) 2026 trashiemedes
#
# This program is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
# PARTICULAR PURPOSE. See the GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along with this
# program. If not, see <https://www.gnu.org/licenses/>.
"""Turn an image into a drawing made only of short horizontal and vertical dashes.

Pure Python, standard library only, so it runs on the Python that ships with GIMP
(no numpy, no Pillow). Speed comes from C-level helpers: bytes.translate for
lookup tables, regular expressions for finding runs, big-integer OR for combining
masks and map() with operator functions for arithmetic.

The engine works at a fixed "analysis" resolution. Dashes are kept as segments in
analysis coordinates and can be drawn at any output size, or for any part of the
image (used by the live preview).

Pipeline - each stage depends only on the settings listed, so a caller can cache
the result and recompute only what a changed setting affects:

    tone_map(lum, gamma, flat_cap)             -> darkness map
    find_edges(rgb, min_edge)                  -> horizontal / vertical edge masks
    make_dashes(tone, edges, row, min_vert, seed) -> list of dashes
    render_coverage(dashes, region, scale, weight) -> ink coverage raster

All rasters are bytes objects, one byte per pixel, row by row.
"""

import math
import random
import re
import sys
from array import array
from collections import Counter
from operator import add

INK_ALPHA = 230          # ink strength of a single dash (0-255): slightly see-through
TIERS = (0.15, 0.45, 0.75)  # darkness needed for every 3rd / 2nd-of-3 / every row
CROSSHATCH_DARK = 0.85   # darkness that adds vertical crosshatching
LEVELS = (35, 99)        # brightness percentiles mapped to paper white / full ink
EDGE_PCT = (88, 96)      # gradient percentiles: candidate edges / strong edges
VERT_RATIO = 2.5         # edge counts as vertical when |gx| > 2.5 |gy|

_RUN = re.compile(rb"\x01+")
_ONE = re.compile(rb"\x01")


# --------------------------------------------------------------------------- helpers

def runs(mask):
    """(start, end) pairs of runs of 1-bytes in a 0/1 bytes object."""
    return [m.span() for m in _RUN.finditer(mask)]


def _gt_table(threshold):
    """translate() table that maps byte values above `threshold` (0-255) to 1."""
    return bytes(1 if v > threshold else 0 for v in range(256))


def _or_all(chunks, n):
    """Bytewise OR of equally long 0/1 byte strings, done as one big-integer OR."""
    acc = 0
    for c in chunks:
        acc |= int.from_bytes(c, "little")
    return acc.to_bytes(n, "little")


def _percentile_from_hist(hist, total, pct):
    """Smallest value whose cumulative count reaches pct % of total."""
    target = pct / 100.0 * total
    cum = 0
    for v, c in enumerate(hist):
        cum += c
        if cum >= target:
            return v
    return len(hist) - 1


def luma(rgb):
    """Rec. 601 luma (0-255) from packed RGB bytes, as bytes."""
    r, g, b = rgb[0::3], rgb[1::3], rgb[2::3]
    lr = [77 * v for v in range(256)]
    lg = [150 * v for v in range(256)]
    lb = [29 * v + 128 for v in range(256)]
    s = map(add, map(add, map(lr.__getitem__, r), map(lg.__getitem__, g)),
            map(lb.__getitem__, b))
    return bytes(v >> 8 for v in s)


# --------------------------------------------------------------------------- tone

def tone_map(lum, W, H, gamma=1.6, flat_cap=0.3):
    """Darkness map (0-255) from luma.

    Levels: the brighter 65 % of pixels become paper, the top 1 % darkest are full
    ink. The gamma curve keeps mid-tones light. With flat_cap < 1, large plain dark
    areas that touch the image border (night sky, black stage) are capped to that
    darkness so they become sparse rows instead of a solid crosshatch block.
    """
    hist = Counter(lum)
    inv = [hist.get(255 - v, 0) for v in range(256)]   # histogram of 255 - luma
    lo = _percentile_from_hist(inv, len(lum), LEVELS[0])
    hi = _percentile_from_hist(inv, len(lum), LEVELS[1])
    span = max(hi - lo, 1)
    lut = bytes(round(255 * min(max((255 - v - lo) / span, 0.0), 1.0) ** gamma)
                for v in range(256))
    dark = bytearray(lum.translate(lut))
    if flat_cap < 1:
        _cap_flat_dark(dark, lum, W, H, round(flat_cap * 255))
    return bytes(dark)


def _cap_flat_dark(dark, lum, W, H, cap):
    cell = max(4, W // 100)
    gw, gh = max(1, W // cell), max(1, H // cell)
    xs = [i * W // gw for i in range(gw + 1)]
    ys = [j * H // gh for j in range(gh + 1)]
    sq = [v * v for v in range(256)]
    flat = [[0] * gw for _ in range(gh)]
    for j in range(gh):
        s1 = [0] * gw
        s2 = [0] * gw
        sd = [0] * gw
        for y in range(ys[j], ys[j + 1]):
            o = y * W
            for i in range(gw):
                seg = lum[o + xs[i]:o + xs[i + 1]]
                s1[i] += sum(seg)
                s2[i] += sum(map(sq.__getitem__, seg))
                sd[i] += sum(dark[o + xs[i]:o + xs[i + 1]])
        for i in range(gw):
            n = (ys[j + 1] - ys[j]) * (xs[i + 1] - xs[i])
            mean = s1[i] / n
            var = s2[i] / n - mean * mean
            # brightness spread below 0.025 and mean darkness above 0.45
            flat[j][i] = 1 if var < (0.025 * 255) ** 2 and sd[i] / n > 0.45 * 255 else 0

    def clamp(v, hi):
        return 0 if v < 0 else (hi if v > hi else v)

    # erode (cuts thin necks such as legs or a tripod), outside counts as "same"
    core = [[1 if all(flat[clamp(j + dj, gh - 1)][clamp(i + di, gw - 1)]
                      for dj in range(-2, 3) for di in range(-2, 3)) else 0
             for i in range(gw)] for j in range(gh)]
    keep = [[0] * gw for _ in range(gh)]
    seen = [[False] * gw for _ in range(gh)]
    for j0 in range(gh):
        for i0 in range(gw):
            if not core[j0][i0] or seen[j0][i0]:
                continue
            stack, comp = [(j0, i0)], []
            seen[j0][i0] = True
            while stack:
                j, i = stack.pop()
                comp.append((j, i))
                for dj in (-1, 0, 1):
                    for di in (-1, 0, 1):
                        jj, ii = j + dj, i + di
                        if 0 <= jj < gh and 0 <= ii < gw and core[jj][ii] and not seen[jj][ii]:
                            seen[jj][ii] = True
                            stack.append((jj, ii))
            touches = any(j == 0 or i == 0 or j == gh - 1 or i == gw - 1 for j, i in comp)
            if touches and len(comp) >= 0.04 * gw * gh:
                for j, i in comp:
                    keep[j][i] = 1
    if not any(map(any, keep)):
        return
    # dilate back, but only over flat cells
    grid = [[1.0 if flat[j][i] and any(keep[jj][ii]
                                       for jj in range(max(0, j - 2), min(gh, j + 3))
                                       for ii in range(max(0, i - 2), min(gw, i + 3))) else 0.0
             for i in range(gw)] for j in range(gh)]

    full = bytes(min(d, cap) for d in range(256))
    lut_cache = {}

    def lut_for(v):
        q = round(v * 32)
        if q not in lut_cache:
            w = q / 32
            lut_cache[q] = bytes(round(d - w * max(0, d - cap)) for d in range(256))
        return lut_cache[q]

    # bilinear upsampling of the cell grid, like an image resize
    fx = [((x + 0.5) * gw / W - 0.5) for x in range(W)]
    i0s = [min(max(int(math.floor(f)), 0), gw - 1) for f in fx]
    wxs = [0.0 if f < 0 or f > gw - 1 else f - math.floor(f) for f in fx]
    spans = []                       # x ranges sharing the same left cell
    start = 0
    for x in range(1, W + 1):
        if x == W or i0s[x] != i0s[start]:
            spans.append((start, x, i0s[start]))
            start = x
    for y in range(H):
        fy = (y + 0.5) * gh / H - 0.5
        j0 = min(max(int(math.floor(fy)), 0), gh - 1)
        j1 = min(j0 + 1, gh - 1)
        wy = 0.0 if fy < 0 or fy > gh - 1 else fy - math.floor(fy)
        rowv = [grid[j0][i] * (1 - wy) + grid[j1][i] * wy for i in range(gw)]
        o = y * W
        for a, b, i in spans:
            va, vb = rowv[i], rowv[min(i + 1, gw - 1)]
            if va == 0 and vb == 0:
                continue
            if va == vb:
                dark[o + a:o + b] = dark[o + a:o + b].translate(full if va == 1 else lut_for(va))
            else:
                for x in range(a, b):
                    v = va + (vb - va) * wxs[x]
                    if v > 0:
                        dark[o + x] = lut_for(v)[dark[o + x]]


# --------------------------------------------------------------------------- edges

class Edges:
    """Edge masks at analysis resolution: horizontal-ish and vertical edges."""

    def __init__(self, W, H, horiz, vert):
        self.W, self.H, self.horiz, self.vert = W, H, horiz, vert


_SQ = [(v - 1024) * (v - 1024) for v in range(2048)]   # square of a biased gradient


def _sobel_rows(chans, W, H, ys=None, step=1):
    """Yield (M, gradients) per row.

    M is the edge strength squared: the sum over channels of gx^2 + gy^2 (exact
    integer Sobel, edge-padded borders). `gradients` holds, per channel, the gx and
    gy rows as arrays biased by +1024, for computing edge direction where needed.
    ys: the rows to compute, in increasing order (default: all rows).
    step: keep every step-th pixel of each row (for sampling).

    Speed trick: a whole padded row is packed into one big integer with 16-bit
    lanes, so the Sobel sums are a few big-integer shifts and adds per row (C speed).
    Biases keep every lane positive, so no lane ever borrows from its neighbour.
    """
    n = W + 2                                    # padded lanes: edge pixel, row, edge pixel
    full = (1 << (16 * n)) - 1
    b256 = int.from_bytes(b"\x00\x01" * n, "little")    # 256 in every lane
    nbytes = 2 * n + 2
    swap = sys.byteorder != "little"

    packed = {}
    hdiffs = {}

    def pack(ci, y):
        y = 0 if y < 0 else (H - 1 if y >= H else y)
        key = (ci, y)
        if key not in packed:
            row = chans[ci][y * W:(y + 1) * W]
            buf = bytearray(2 * n)
            buf[0::2] = row[:1] + row + row[-1:]
            packed[key] = int.from_bytes(buf, "little")
        return packed[key]

    def hdiff(ci, y):                            # p[x+1] - p[x-1] + 256 per lane
        y = 0 if y < 0 else (H - 1 if y >= H else y)
        key = (ci, y)
        if key not in hdiffs:
            p = pack(ci, y)
            hdiffs[key] = (p >> 16) + b256 - ((p << 16) & full)
        return hdiffs[key]

    def lanes(v):                                # lanes 1..W as an array of ints
        a = array("H")
        a.frombytes(v.to_bytes(nbytes, "little")[2:2 + 2 * W])
        if swap:
            a.byteswap()
        return a

    for y in (range(H) if ys is None else ys):
        for cache in (packed, hdiffs):           # row y needs rows y-1 .. y+1 only
            for key in [k for k in cache if k[1] < y - 1]:
                del cache[key]
        m = None
        grads = []
        for ci in range(len(chans)):
            gx = hdiff(ci, y - 1) + (hdiff(ci, y) << 1) + hdiff(ci, y + 1)  # bias 1024
            vd = pack(ci, y + 1) + b256 - pack(ci, y - 1)                   # bias 256
            gy = ((vd << 16) & full) + (vd << 1) + (vd >> 16)               # bias 1024
            ax, ay = lanes(gx), lanes(gy)
            if step > 1:
                ax, ay = ax[::step], ay[::step]
            grads.append((ax, ay))
            s = map(add, map(_SQ.__getitem__, ax), map(_SQ.__getitem__, ay))
            m = list(s) if m is None else list(map(add, m, s))
        yield m, grads


def find_edges(rgb, W, H, min_edge=-1, channels=3):
    """Colour-aware edges: thin, keep long chains anchored on a strong edge, split
    into vertical edges (|gx| > 2.5 |gy|) and the rest.

    rgb: packed 8-bit pixels with `channels` channels (3 = RGB, 1 = gray).
    min_edge: shortest edge chain kept in pixels (-1 = 1.5 % of the width).
    """
    chans = [rgb[c::channels] for c in range(channels)]

    # thresholds from a sample of the edge strength: every 2nd row, every 5th pixel
    sample = sorted(v for m, _ in _sobel_rows(chans, W, H, range(0, H, 2), 5) for v in m)
    lo = sample[min(len(sample) - 1, int(len(sample) * EDGE_PCT[0] / 100))]
    hi = sample[min(len(sample) - 1, int(len(sample) * EDGE_PCT[1] / 100))]
    del sample

    # non-maximum suppression on candidates only; codes: 1 weak, 2 strong, +4 vertical.
    # Rows come one ahead of the row being thinned, so only three are held at a time
    # (keeping all of them took about 50 bytes per pixel).
    code = bytearray(W * H)
    # vertical edge: |gx| > r |gy| along the dominant direction theta (r = VERT_RATIO).
    # With cos 2theta = A / sqrt(A^2 + 4 B^2) that works out to A > (r - 1/r) |B|.
    k_vert = VERT_RATIO - 1.0 / VERT_RATIO
    last = W - 1
    rows = _sobel_rows(chans, W, H)
    m, grads = next(rows)
    up = m
    for y in range(H):
        dn, next_grads = next(rows) if y < H - 1 else (m, None)
        o = y * W
        for x in [x for x, v in enumerate(m) if v > lo]:
            v = m[x]
            # colour structure tensor: A = sum gx^2 - sum gy^2, B = sum gx*gy
            a = b = 0
            for ax, ay in grads:
                gx, gy = ax[x] - 1024, ay[x] - 1024
                a += gx * gx - gy * gy
                b += gx * gy
            if a >= 0:                 # gradient mostly horizontal: compare left/right
                if v < m[x - 1 if x else 0] or v < m[x + 1 if x < last else last]:
                    continue
            elif v < up[x] or v < dn[x]:
                continue
            c = 2 if v > hi else 1
            if a > k_vert * abs(b):        # also implies a > 0
                c |= 4
            code[o + x] = c
        up, m, grads = m, dn, next_grads

    # connected chains (8-neighbour); keep long ones that contain a strong pixel
    min_len = round(W * 0.015) if min_edge < 0 else min_edge
    horiz = bytearray(W * H)
    vert = bytearray(W * H)
    seen = bytearray(W * H)
    for mt in re.finditer(rb"[\x01-\x07]", code):
        start = mt.start()
        if seen[start]:
            continue
        seen[start] = 1
        stack, comp, strong = [start], [], False
        while stack:
            p = stack.pop()
            comp.append(p)
            if code[p] & 2:
                strong = True
            y, x = divmod(p, W)
            for q in (p - W - 1, p - W, p - W + 1, p - 1, p + 1, p + W - 1, p + W, p + W + 1):
                if 0 <= q < W * H and code[q] and not seen[q] and abs(q % W - x) <= 1:
                    seen[q] = 1
                    stack.append(q)
        if strong and len(comp) >= min_len:
            for p in comp:
                if code[p] & 4:
                    vert[p] = 1
                else:
                    horiz[p] = 1
    return Edges(W, H, bytes(horiz), bytes(vert))


# --------------------------------------------------------------------------- dashes

def _break_run(a, b, rnd, lmin, lmax, gmin, gmax, overshoot):
    """Chop one run into dashes with irregular lengths and gaps, plus overshoot."""
    out = []
    randint = rnd.randint
    x = a - randint(0, overshoot)
    end = b + randint(0, overshoot)
    while x < end:
        x2 = min(x + randint(lmin, lmax), end)
        if x2 - x >= 2:
            out.append((x, x2))
        x = x2 + randint(gmin, gmax)
    return out


def _split_vertical(vert, W, H, S, min_vert):
    """Long vertical edges keep vertical marks; short ones (a small figure's legs or
    body sides) are drawn as stacked horizontal ticks instead."""
    long_v = bytearray(W * H)
    short_v = bytearray(W * H)
    for x in range(S // 2, W, S):
        cols = range(max(0, x - S // 2), min(W, x + S // 2 + 1))
        colbytes = {xx: vert[xx::W] for xx in cols}
        band = _or_all(colbytes.values(), H)
        for a, b in runs(band):
            target = long_v if b - a >= min_vert else short_v
            for xx in cols:
                seg = colbytes[xx][a:b]
                for m in _ONE.finditer(seg):
                    target[(a + m.start()) * W + xx] = 1
    return bytes(long_v), bytes(short_v)


def make_dashes(dark, edges, row=5, min_vert=-1, seed=7):
    """Generate dashes. Returns (horizontal, vertical) lists in analysis pixels:
    horizontal dashes are (x1, x2, y), vertical dashes are (y1, y2, x)."""
    W, H = edges.W, edges.H
    S = max(2, int(row))
    rnd = random.Random(seed)
    randint, rand = rnd.randint, rnd.random
    if min_vert < 0:
        min_vert = round(min(W, H) * 0.05)
    long_v, short_v = _split_vertical(edges.vert, W, H, S, min_vert)
    horiz = edges.horiz
    dh, dv = [], []

    # horizontal pass: one scanline every S px; the row's tier sets its tone threshold
    tier_tables = [_gt_table(t * 255) for t in TIERS]
    for r, y in enumerate(range(S // 2, H, S)):
        yj = min(max(y + randint(-1, 1), 0), H - 1)
        y0, y1 = max(0, y - S // 2), min(H, y + S // 2 + 1)
        drow = dark[yj * W:(yj + 1) * W]
        for a, b in runs(drow.translate(tier_tables[r % 3])):
            k = sum(drow[a:b]) / ((b - a) * 255)   # darker -> longer, denser dashes
            for x1, x2 in _break_run(a, b, rnd, int(8 + 30 * k), int(20 + 70 * k),
                                     int(10 - 6 * k), int(40 - 32 * k), 2):
                if rand() < 0.25 + 0.65 * k:      # dropout keeps flat areas airy
                    dh.append((x1, x2, yj))
        band = _or_all((horiz[yy * W:(yy + 1) * W] for yy in range(y0, y1)), W)
        for a, b in runs(band):                    # outlines
            dh.extend((x1, x2, yj) for x1, x2 in _break_run(a, b, rnd, 6, 28, 0, 3, 3))
        band = _or_all((short_v[yy * W:(yy + 1) * W] for yy in range(y0, y1)), W)
        for a, b in runs(band):                    # short vertical edges -> small ticks
            if rand() < 0.7:
                dh.append((a - randint(1, 2), b + randint(1, 2), yj))

    # vertical pass: long vertical edges and crosshatching in the darkest large areas
    hatch = _gt_table(CROSSHATCH_DARK * 255)
    for c, x in enumerate(range(S // 2, W, S)):
        xj = min(max(x + randint(-1, 1), 0), W - 1)
        cols = range(max(0, x - S // 2), min(W, x + S // 2 + 1))
        if c % 2 == 0:
            for a, b in runs(dark[xj::W].translate(hatch)):
                if b - a >= min_vert:
                    dv.extend((y1, y2, xj) for y1, y2 in _break_run(a, b, rnd, 10, 50, 3, 10, 4))
        for a, b in runs(_or_all((long_v[xx::W] for xx in cols), H)):
            dv.extend((y1, y2, xj) for y1, y2 in _break_run(a, b, rnd, 8, 34, 0, 4, 4))
        for a, b in runs(_or_all((short_v[xx::W] for xx in cols), H)):
            dv.extend((y1, y2, xj) for y1, y2 in _break_run(a, b, rnd, 2, 5, 2, 5, 0))
    return dh, dv


# --------------------------------------------------------------------------- render

def render_coverage(dashes, src_size, out_size, region=None, weight=1.33):
    """Ink coverage (0-255 bytes, row by row) for `region` of the output image.

    dashes:   (horizontal, vertical) from make_dashes, in analysis pixels
    src_size: (W, H) analysis size; out_size: (Wo, Ho) full output size
    region:   (x, y, w, h) part of the output to draw; None = everything
    weight:   line thickness in analysis pixels (scaled with the output)
    """
    dh, dv = dashes
    W, H = src_size
    Wo, Ho = out_size
    rx, ry, rw, rh = region if region else (0, 0, Wo, Ho)
    fx, fy = Wo / W, Ho / H
    t = max(0.6, weight * (fx + fy) / 2)
    cov = bytearray(rw * rh)
    partial, full = [], []          # partial-coverage strokes first, full ones on top

    def strokes(lo, hi):
        """Integer pixel spans with coverage for the interval [lo, hi)."""
        out = []
        p = math.floor(lo)
        while p < hi:
            c = min(p + 1, hi) - max(p, lo)
            if c > 0.02:
                out.append((p, round(INK_ALPHA * min(c, 1.0))))
            p += 1
        return out

    for x1, x2, y in dh:
        yc = (y + 0.5) * fy - ry
        if yc + t < 0 or yc - t > rh:
            continue
        a = max(0, round(x1 * fx) - rx)
        b = min(rw, round(x2 * fx) - rx)
        if b <= a:
            continue
        for p, v in strokes(yc - t / 2, yc + t / 2):
            if 0 <= p < rh:
                (full if v >= INK_ALPHA else partial).append((0, p, a, b, v))
    for y1, y2, x in dv:
        xc = (x + 0.5) * fx - rx
        if xc + t < 0 or xc - t > rw:
            continue
        a = max(0, round(y1 * fy) - ry)
        b = min(rh, round(y2 * fy) - ry)
        if b <= a:
            continue
        for p, v in strokes(xc - t / 2, xc + t / 2):
            if 0 <= p < rw:
                (full if v >= INK_ALPHA else partial).append((1, p, a, b, v))
    partial.sort(key=lambda s: s[4])
    for kind, p, a, b, v in partial + full:
        if kind == 0:                                  # horizontal: one row segment
            cov[p * rw + a:p * rw + b] = bytes((v,)) * (b - a)
        else:                                          # vertical: strided column segment
            cov[a * rw + p:b * rw + p:rw] = bytes((v,)) * (b - a)
    return cov


def composite_rgb(cov, ink, paper, grain=None):
    """Blend ink over paper (sRGB values) from coverage; returns packed RGB bytes.
    grain: optional bytes (same size as cov) of paper brightness offsets around 128."""
    out = bytearray(len(cov) * 3)
    for c in range(3):
        lut = bytes(round(paper[c] + (ink[c] - paper[c]) * a / 255) for a in range(256))
        out[c::3] = cov.translate(lut)
    if grain is not None:
        # paper grain only shows through the paper, i.e. where there is little ink
        for c in range(3):
            ch = out[c::3]
            out[c::3] = bytes(min(255, max(0, v + ((g - 128) * (255 - a) >> 8)))
                              for v, g, a in zip(ch, grain, cov))
    return out


def composite_over(cov, ink, base, bpp):
    """Ink over existing pixels (e.g. the original image in the preview).
    base: packed 8-bit pixels with bpp channels (1 gray, 2 gray+alpha, 3 RGB,
    4 RGBA); ink: one value per colour channel. Returns packed pixels like base."""
    colour = bpp if bpp in (1, 3) else bpp - 1
    out = bytearray(base)
    for c in range(colour):
        ic = ink[c]
        out[c::bpp] = bytes(b + ((ic - b) * a + 127) // 255 for b, a in zip(base[c::bpp], cov))
    if colour != bpp:                                  # alpha grows where ink is drawn
        out[colour::bpp] = bytes(al + ((255 - al) * a + 127) // 255
                                 for al, a in zip(base[colour::bpp], cov))
    return out


def grain_tile(size=512, amount=0.025, paper_level=220, seed=1, cell=2.0):
    """Fine paper grain as offsets around 128 (bytes, size x size). Gaussian noise,
    one sample every `cell` pixels, smoothly interpolated; the tile wraps around
    seamlessly so it can cover large images by repetition. Use cell = 2 x the
    output/analysis scale so the grain keeps its look at any output size."""
    rnd = random.Random(seed)
    n = max(4, round(size / max(cell, 1.0)))
    base = [[rnd.gauss(0, 1) for _ in range(n)] for _ in range(n)]
    amp = amount * paper_level
    out = bytearray(size * size)
    xs = [x * n / size for x in range(size)]
    i0s = [int(v) for v in xs]
    wxs = [v - int(v) for v in xs]
    i1s = [(i + 1) % n for i in i0s]
    for y in range(size):
        by = y * n / size
        j0, wy = int(by), by - int(by)
        r0, r1 = base[j0], base[(j0 + 1) % n]
        row = [(r0[i0] + (r0[i1] - r0[i0]) * wx) * (1 - wy) + (r1[i0] + (r1[i1] - r1[i0]) * wx) * wy
               for i0, i1, wx in zip(i0s, i1s, wxs)]
        out[y * size:(y + 1) * size] = bytes(min(255, max(0, round(128 + g * amp))) for g in row)
    return bytes(out)


def tile_grain(tile, size, w, h, x0=0, y0=0):
    """Grain bytes for a w x h area starting at (x0, y0) of an endless tiling."""
    rows = []
    for y in range(y0, y0 + h):
        tr = tile[(y % size) * size:(y % size + 1) * size]
        shift = x0 % size
        reps = (shift + w) // size + 2
        rows.append((tr * reps)[shift:shift + w])
    return b"".join(rows)
