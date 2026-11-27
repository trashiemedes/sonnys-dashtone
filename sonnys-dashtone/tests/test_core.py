"""Tests for the drawing engine. Standard library only:

    python -m unittest discover -s tests
"""
import math
import os
import random
import sys
import tracemalloc
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "plug-in", "sonnys-dashtone"))
import dashtone_core as core  # noqa: E402


def synthetic(W=240, H=160):
    """Light background, a dark tower, a small dark figure and a soft gradient."""
    px = bytearray()
    for y in range(H):
        for x in range(W):
            v = 225 - x // 6                                  # soft gradient
            if 40 <= x < 60 and 20 <= y < 150:                # tall tower
                v = 40
            if 150 <= x < 158 and 110 <= y < 130:             # small figure
                v = 30
            if (x - 190) ** 2 + (y - 50) ** 2 < 400:          # disc
                v = 90
            px += bytes((v, v, max(0, v - 10)))
    return W, H, bytes(px)


def tilted_band(deg, W=120, H=120, half=12, ss=4):
    """A dark band leaning `deg` degrees away from vertical, anti-aliased (ss x ss
    samples per pixel) so its edges have the smooth gradients of real images."""
    t = math.tan(math.radians(deg))
    px = bytearray()
    for y in range(H):
        for x in range(W):
            n = 0
            for sy in range(ss):
                yy = y + (sy + 0.5) / ss
                xc = W / 2 + (yy - H / 2) * t
                n += sum(abs(x + (sx + 0.5) / ss - xc) < half for sx in range(ss))
            v = round(220 - 180 * n / (ss * ss))
            px += bytes((v, v, v))
    return W, H, bytes(px)


class SobelTest(unittest.TestCase):
    def test_packed_sobel_is_exact(self):
        W, H = 23, 11
        rnd = random.Random(5)
        rgb = bytes(rnd.randrange(256) for _ in range(W * H * 3))
        chans = [rgb[c::3] for c in range(3)]

        def p(c, x, y):
            x = min(max(x, 0), W - 1)
            y = min(max(y, 0), H - 1)
            return chans[c][y * W + x]

        for y, (m, grads) in enumerate(core._sobel_rows(chans, W, H)):
            for x in range(W):
                ref = 0
                for c in range(3):
                    gx = (p(c, x + 1, y - 1) - p(c, x - 1, y - 1)) + 2 * (p(c, x + 1, y) - p(c, x - 1, y)) \
                        + (p(c, x + 1, y + 1) - p(c, x - 1, y + 1))
                    gy = (p(c, x - 1, y + 1) - p(c, x - 1, y - 1)) + 2 * (p(c, x, y + 1) - p(c, x, y - 1)) \
                        + (p(c, x + 1, y + 1) - p(c, x + 1, y - 1))
                    ref += gx * gx + gy * gy
                    self.assertEqual(grads[c][0][x] - 1024, gx)
                    self.assertEqual(grads[c][1][x] - 1024, gy)
                self.assertEqual(m[x], ref)

    def test_sampled_rows_match_full_rows(self):
        """find_edges takes its thresholds from every 2nd row and every 5th pixel."""
        W, H = 23, 11
        rnd = random.Random(6)
        chans = [bytes(rnd.randrange(256) for _ in range(W * H)) for _ in range(3)]
        full = [m for m, _ in core._sobel_rows(chans, W, H)]
        part = [m for m, _ in core._sobel_rows(chans, W, H, range(0, H, 2), 5)]
        self.assertEqual(part, [m[::5] for m in full[::2]])


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.W, cls.H, cls.rgb = synthetic()
        cls.lum = core.luma(cls.rgb)
        cls.dark = core.tone_map(cls.lum, cls.W, cls.H)
        cls.edges = core.find_edges(cls.rgb, cls.W, cls.H)

    def test_tone_map_is_monotonic(self):
        lum = bytes(range(256)) * 4
        dark = core.tone_map(lum, 256, 4, flat_cap=1.0)
        self.assertTrue(all(dark[i] >= dark[i + 1] for i in range(255)))
        self.assertEqual(dark[255], 0)

    def test_leaning_edges_split_at_vert_ratio(self):
        """Edges up to atan(1 / VERT_RATIO), about 22 degrees, from vertical are vertical
        edges, as in the standalone script; edges that lean more are not."""
        for deg, vertical in ((0, True), (15, True), (19, True), (30, False)):
            with self.subTest(deg=deg):
                W, H, rgb = tilted_band(deg)
                edges = core.find_edges(rgb, W, H, min_edge=0)
                v, h = sum(edges.vert), sum(edges.horiz)
                if vertical:
                    self.assertGreater(v, 4 * h, f"{v} vertical vs {h} other edge pixels")
                else:
                    self.assertGreater(h, 4 * v, f"{v} vertical vs {h} other edge pixels")

    def test_find_edges_memory(self):
        """Edge detection holds a few rows at a time, not the whole image: high Detail
        settings (up to 6000 px wide) must fit in memory."""
        tracemalloc.start()
        try:
            core.find_edges(self.rgb, self.W, self.H)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertLess(peak / (self.W * self.H), 20, "bytes per analysis pixel")

    def test_tower_gets_vertical_edges_and_lines(self):
        self.assertTrue(any(self.edges.vert))
        # tower is 130 px tall, figure 20 px: only the tower is a "long" vertical
        dh, dv = core.make_dashes(self.dark, self.edges, row=4, min_vert=40, seed=1)
        self.assertTrue(dh)
        tower_lines = [d for d in dv if 35 <= d[2] <= 65 and d[1] - d[0] > 6]
        self.assertTrue(tower_lines, "the tall tower should keep vertical lines")
        figure_lines = [d for d in dv if 146 <= d[2] <= 162 and d[1] - d[0] > 6]
        self.assertFalse(figure_lines, "the small figure should use horizontal ticks")

    def test_same_seed_same_dashes(self):
        a = core.make_dashes(self.dark, self.edges, row=5, seed=3)
        b = core.make_dashes(self.dark, self.edges, row=5, seed=3)
        c = core.make_dashes(self.dark, self.edges, row=5, seed=4)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_region_render_matches_full_render(self):
        """The live preview draws regions; they must match the final full render."""
        dashes = core.make_dashes(self.dark, self.edges, row=5, seed=7)
        out = (self.W * 3, self.H * 3)
        full = core.render_coverage(dashes, (self.W, self.H), out, None, 1.33)
        for x, y, w, h in [(0, 0, 50, 40), (100, 90, 130, 170), (500, 300, 220, 180)]:
            part = core.render_coverage(dashes, (self.W, self.H), out, (x, y, w, h), 1.33)
            for row in range(h):
                o = (y + row) * out[0] + x
                self.assertEqual(part[row * w:(row + 1) * w], full[o:o + w],
                                 f"region {(x, y, w, h)} row {row}")

    def test_composites(self):
        cov = bytes([0, 128, 255])
        rgb = core.composite_rgb(cov, (0, 0, 0), (200, 200, 200))
        self.assertEqual(rgb[0:3], b"\xc8\xc8\xc8")
        self.assertEqual(rgb[6:9], b"\x00\x00\x00")
        over = core.composite_over(cov, (0, 0, 0, ), bytes([100, 0, 100, 0, 100, 0]), 2)
        self.assertEqual(over[1], 0)       # no ink keeps transparency
        self.assertEqual(over[5], 255)     # full ink becomes opaque

    def test_grain_tile_wraps(self):
        tile = core.grain_tile(64, 0.05, 220, 1, 4.0)
        self.assertEqual(len(tile), 64 * 64)
        part = core.tile_grain(tile, 64, 10, 3, 60, 62)
        self.assertEqual(part[:4], tile[62 * 64 + 60:62 * 64 + 64])
        self.assertEqual(part[4:10], tile[62 * 64:62 * 64 + 6])


if __name__ == "__main__":
    unittest.main()
