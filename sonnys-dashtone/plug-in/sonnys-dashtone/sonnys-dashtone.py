#!/usr/bin/env python3
# Sonny's Dashtone - GIMP plug-in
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
"""Filters > Artistic > Sonny's Dashtone: redraw a layer with short horizontal and
vertical dashes, like a drawing made by a machine. Requires GIMP 3.2 or later."""

import contextlib
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gi  # noqa: E402

gi.require_version("Gimp", "3.0")
gi.require_version("GimpUi", "3.0")
gi.require_version("Gegl", "0.4")
gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gegl, Gimp, GimpUi, GLib, GObject, Gtk  # noqa: E402

import dashtone_core as core  # noqa: E402

PROC_NAME = "plug-in-sonnys-dashtone"
TITLE = "Sonny's Dashtone"
VERSION = "1.0.0"
RW = GObject.ParamFlags.READWRITE
PREVIEW_BPP = {Gimp.ImageType.RGB_IMAGE: 3, Gimp.ImageType.RGBA_IMAGE: 4,
               Gimp.ImageType.GRAY_IMAGE: 1, Gimp.ImageType.GRAYA_IMAGE: 2}
PIXEL_FORMAT = {1: "Y' u8", 2: "Y'A u8", 3: "R'G'B' u8", 4: "R'G'B'A u8"}
STRIP = 256                     # rows written per step when creating the layers


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------- settings

DEFAULT_INK = (38, 42, 46)
DEFAULT_PAPER = (218, 224, 226)


def srgb_bytes(color, fallback):
    """Gegl.Color -> (r, g, b) in 0-255 sRGB. GEGL hands out linear light.
    An unset colour (fully transparent) gives the fallback."""
    rgba = color.get_rgba() if color is not None else None
    if rgba is None or rgba[3] == 0:
        return fallback
    out = []
    for v in rgba[:3]:
        v = min(max(v, 0.0), 1.0)
        v = 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
        out.append(round(v * 255))
    return tuple(out)


def gegl_color(rgb):
    """(r, g, b) sRGB bytes -> Gegl.Color, without GEGL's string parser (which is not
    ready while GIMP queries the plug-in at start-up)."""
    def lin(v):
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    c = Gegl.Color.new("black")
    c.set_rgba(lin(rgb[0]), lin(rgb[1]), lin(rgb[2]), 1.0)
    return c


def gray_of(rgb):
    return (77 * rgb[0] + 150 * rgb[1] + 29 * rgb[2] + 128) >> 8


class Settings:
    """A snapshot of the procedure's config, in plain Python values."""

    def __init__(self, config):
        g = config.get_property
        self.detail = g("detail")
        self.row_spacing = g("row-spacing")
        self.line_weight = g("line-weight")
        self.tone_curve = g("tone-curve")
        self.seed = g("seed")
        self.smoothing = g("smoothing")
        self.min_edge = g("min-edge")
        self.min_vertical = g("min-vertical")
        self.dark_limit = g("dark-limit")
        self.output = g("output")
        self.ink = srgb_bytes(g("ink-color"), DEFAULT_INK)
        self.paper = srgb_bytes(g("paper-color"), DEFAULT_PAPER)
        self.grain = g("grain")


# --------------------------------------------------------------------------- pipeline

def _filter(layer, operation, **props):
    """Apply a GEGL operation destructively. It runs inside GIMP itself: plug-in
    processes have no GEGL operations of their own."""
    f = Gimp.DrawableFilter.new(layer, operation, "")
    cfg = f.get_config()
    for k, v in props.items():
        cfg.set_property(k.replace("_", "-"), v)
    f.update()
    layer.merge_filter(f)


def fetch_smoothed(drawable, region, wa, ha, smoothing):
    """Analysis pixels, prepared by GIMP (C speed) in a temporary image: crop the
    region, scale it to wa x ha, flatten transparency onto white, median-smooth
    `smoothing` times, then blur slightly. Returns packed R'G'B' u8 bytes."""
    rx, ry, rw, rh = region
    tmp = Gimp.Image.new(rw, rh, Gimp.ImageBaseType.RGB)
    try:
        tmp.undo_disable()                      # a scratch image needs no undo history
        layer = Gimp.Layer.new_from_drawable(drawable, tmp)
        tmp.insert_layer(layer, None, 0)
        # The copy keeps the layer's visibility (and its lock), opacity and mode, but the
        # filter works on its pixels: a hidden, transparent or Screen layer would
        # flatten to white.
        layer.set_lock_visibility(False)
        layer.set_visible(True)
        layer.set_opacity(100.0)
        layer.set_mode(Gimp.LayerMode.NORMAL)
        layer.set_offsets(-rx, -ry)
        layer.resize(rw, rh, -rx, -ry)          # crop to the region
        layer.set_offsets(0, 0)
        Gimp.context_push()
        try:
            Gimp.context_set_interpolation(Gimp.InterpolationType.LOHALO)
            layer.scale(wa, ha, False)
        finally:
            Gimp.context_pop()
        layer.set_offsets(0, 0)
        tmp.resize(wa, ha, 0, 0)
        white = Gimp.Layer.new(tmp, "paper", wa, ha, Gimp.ImageType.RGB_IMAGE, 100.0,
                               Gimp.LayerMode.NORMAL)
        tmp.insert_layer(white, None, 1)
        white.fill(Gimp.FillType.WHITE)
        flat = tmp.flatten()
        for _ in range(smoothing):
            _filter(flat, "gegl:median-blur", radius=2)
        _filter(flat, "gegl:gaussian-blur", std_dev_x=1.2, std_dev_y=1.2)
        return bytes(flat.get_buffer().get(Gegl.Rectangle.new(0, 0, wa, ha), 1.0,
                                           "R'G'B' u8", Gegl.AbyssPolicy.CLAMP))
    finally:
        tmp.delete()


class Pipeline:
    """The engine applied to one region of one drawable. Every stage is cached
    with the settings it depends on, so a change recomputes only what it affects."""

    def __init__(self, fetch, region):
        self.fetch = fetch              # fetch(region, wa, ha, smoothing) -> RGB bytes
        self.region = region            # (x, y, w, h) in drawable coordinates
        self.lock = threading.Lock()    # one computation at a time
        self._cache = {}
        self._grain = {}

    def _cached(self, stage, key, make):
        hit = self._cache.get(stage)
        if hit is not None and hit[0] == key:
            return hit[1]
        value = make()
        self._cache[stage] = (key, value)
        return value

    def size(self, s):
        """Analysis size: the detail width, but never more than the region itself."""
        rw, rh = self.region[2], self.region[3]
        wa = max(8, min(s.detail, rw))
        return wa, max(8, round(rh * wa / rw))

    def pixels(self, s):
        """Smoothed analysis pixels. Main thread only (talks to GIMP)."""
        wa, ha = self.size(s)
        return self._cached("pixels", (wa, ha, s.smoothing),
                            lambda: self.fetch(self.region, wa, ha, s.smoothing))

    def dashes_key(self, s):
        wa, ha = self.size(s)
        return (wa, ha, s.smoothing, s.tone_curve, s.dark_limit,
                round(wa * s.min_edge / 100), s.row_spacing,
                round(min(wa, ha) * s.min_vertical / 100), s.seed)

    def cached_dashes(self, s):
        hit = self._cache.get("dashes")
        return hit[1] if hit is not None and hit[0] == self.dashes_key(s) else None

    def dashes(self, s, rgb, cancelled=lambda: False, progress=lambda f: None):
        """Dashes for these settings. Pure Python, safe to run in a worker thread
        (hold self.lock)."""
        wa, ha = self.size(s)
        base = (wa, ha, s.smoothing)

        def step(fraction):
            if cancelled():
                raise Cancelled()
            progress(fraction)

        lum = self._cached("luma", base, lambda: core.luma(rgb))
        step(0.15)
        dark = self._cached("tone", base + (s.tone_curve, s.dark_limit),
                            lambda: core.tone_map(lum, wa, ha, s.tone_curve, s.dark_limit))
        step(0.3)
        min_edge = round(wa * s.min_edge / 100)
        edges = self._cached("edges", base + (min_edge,),
                             lambda: core.find_edges(rgb, wa, ha, min_edge))
        step(0.8)
        min_vert = round(min(wa, ha) * s.min_vertical / 100)
        return self._cached("dashes", self.dashes_key(s),
                            lambda: core.make_dashes(dark, edges, s.row_spacing, min_vert,
                                                     s.seed))

    def grain_tile(self, s):
        """Paper grain tile matching the output scale (None when grain is off)."""
        if s.grain <= 0:
            return None
        wa, _ = self.size(s)
        f = self.region[2] / wa
        key = (round(f, 3), s.grain, sum(s.paper))
        if key not in self._grain:
            self._grain.clear()
            self._grain[key] = core.grain_tile(512, s.grain / 100, sum(s.paper) / 3, 1, 2 * f)
        return self._grain[key]


# --------------------------------------------------------------------------- pixels

def paper_rgb(s, grain, n):
    out = bytearray(n * 3)
    for c in range(3):
        if grain is None:
            out[c::3] = bytes((s.paper[c],)) * n
        else:
            out[c::3] = grain.translate(bytes(min(255, max(0, s.paper[c] + v - 128))
                                              for v in range(256)))
    return out


def to_bpp(rgb, n, bpp):
    """Packed RGB -> packed pixels with 1-4 channels (gray and/or opaque alpha)."""
    if bpp == 3:
        return rgb
    if bpp == 4:
        out = bytearray(n * 4)
        for c in range(3):
            out[c::4] = rgb[c::3]
        out[3::4] = b"\xff" * n
        return out
    y = core.luma(bytes(rgb))
    if bpp == 1:
        return y
    out = bytearray(n * 2)
    out[0::2] = y
    out[1::2] = b"\xff" * n
    return out


def render_region(pipe, s, dashes, src_size, region, out_size, base_pixels=None, bpp=3):
    """Final look of one area: paper and ink, or ink over base_pixels ('ink' mode).
    src_size is the analysis size the dashes were made at, which differs from
    pipe.size(s) while new dashes for a changed Detail are still being computed.
    region is relative to the processed area, in output pixels."""
    cov = core.render_coverage(dashes, src_size, out_size, region, s.line_weight)
    n = region[2] * region[3]
    if s.output == "ink" and base_pixels is not None:
        ink = s.ink if bpp >= 3 else (gray_of(s.ink),)
        return core.composite_over(cov, ink, base_pixels, bpp)
    grain = None
    tile = pipe.grain_tile(s) if out_size[0] == pipe.region[2] else None
    if tile is not None:
        grain = core.tile_grain(tile, 512, region[2], region[3], region[0], region[1])
    rgb = core.composite_rgb(cov, s.ink, s.paper, grain)
    return to_bpp(rgb, n, bpp)


# --------------------------------------------------------------------------- output

def apply(image, drawable, pipe, s):
    """Create the result layers above the drawable. If something fails on the way,
    the layers made so far are removed again, so the image is left as it was."""
    Gimp.progress_init(TITLE)
    loose = []                      # layers made but not (yet) inserted into the image
    added = []                      # items inserted next to the drawable
    try:
        _apply(image, drawable, pipe, s, loose, added)
    except BaseException:
        for item in reversed(added):
            with contextlib.suppress(Exception):
                image.remove_layer(item)        # a group goes with its layers
        for layer in loose:
            with contextlib.suppress(Exception):
                layer.delete()
        raise
    finally:
        Gimp.progress_end()


def _apply(image, drawable, pipe, s, loose, added):
    """apply() without the cleanup. Keeps `loose` and `added` up to date."""
    rgb = pipe.pixels(s)
    with pipe.lock:
        dashes = pipe.dashes(s, rgb, progress=lambda f: Gimp.progress_update(0.6 * f))
    wa, ha = pipe.size(s)
    rx, ry, rw, rh = pipe.region
    _, ox, oy = drawable.get_offsets()
    gray = image.get_base_type() == Gimp.ImageBaseType.GRAY
    ltype = Gimp.ImageType.GRAYA_IMAGE if gray else Gimp.ImageType.RGBA_IMAGE
    fmt = "Y'A u8" if gray else "R'G'B'A u8"
    parent = drawable.get_parent()
    pos = image.get_item_position(drawable)

    def new_layer(name):
        layer = Gimp.Layer.new(image, name, rw, rh, ltype, 100.0, Gimp.LayerMode.NORMAL)
        loose.append(layer)
        layer.set_offsets(ox + rx, oy + ry)
        return layer

    def insert(item, into, position):
        image.insert_layer(item, into, position)
        loose.remove(item)
        if into is parent:
            added.append(item)

    ink_layer = new_layer("Ink")
    # blend in sRGB like the preview, so anti-aliased line edges look the same
    ink_layer.set_blend_space(Gimp.LayerColorSpace.RGB_PERCEPTUAL)
    ink_layer.set_composite_space(Gimp.LayerColorSpace.RGB_PERCEPTUAL)
    paper_layer = None if s.output == "ink" else new_layer("Paper")
    if s.output == "group":
        top = Gimp.GroupLayer.new(image, TITLE)
        loose.append(top)
        insert(top, parent, pos)
        insert(paper_layer, top, 0)
        insert(ink_layer, top, 0)
    elif s.output == "flat":
        insert(paper_layer, parent, pos)
        insert(ink_layer, parent, pos)
        top = None
    else:
        ink_layer.set_name(TITLE)
        insert(ink_layer, parent, pos)
        top = ink_layer

    ink_buf = ink_layer.get_buffer()
    paper_buf = paper_layer.get_buffer() if paper_layer else None
    tile = pipe.grain_tile(s)
    ink = (gray_of(s.ink),) if gray else s.ink
    for y0 in range(0, rh, STRIP):
        h = min(STRIP, rh - y0)
        n = rw * h
        rect = Gegl.Rectangle.new(0, y0, rw, h)
        cov = core.render_coverage(dashes, (wa, ha), (rw, rh), (0, y0, rw, h), s.line_weight)
        ch = len(ink)
        data = bytearray(n * (ch + 1))
        for c in range(ch):
            data[c::ch + 1] = bytes((ink[c],)) * n
        data[ch::ch + 1] = cov
        ink_buf.set(rect, fmt, bytes(data))
        if paper_buf is not None:
            grain = core.tile_grain(tile, 512, rw, h, 0, y0) if tile else None
            px = paper_rgb(s, grain, n)
            if gray:
                px = core.luma(bytes(px))
            data = bytearray(n * (ch + 1))
            for c in range(ch):
                data[c::ch + 1] = px[c::ch]
            data[ch::ch + 1] = b"\xff" * n
            paper_buf.set(rect, fmt, bytes(data))
        Gimp.progress_update(0.6 + 0.4 * (y0 + h) / rh)
    ink_buf.flush()
    ink_layer.update(0, 0, rw, rh)
    if paper_buf is not None:
        paper_buf.flush()
        paper_layer.update(0, 0, rw, rh)
    if s.output == "flat":
        top = image.merge_down(ink_layer, Gimp.MergeType.EXPAND_AS_NECESSARY)
        added[:] = [top]                        # the merged layer replaces both
        top.set_name(TITLE)
    if not Gimp.Selection.is_empty(image):
        top.add_mask(top.create_mask(Gimp.AddMaskType.SELECTION))


# --------------------------------------------------------------------------- dialog

class Dialog:
    """Settings dialog with a 1:1 live preview and a whole-image overview.
    Computation runs in a worker thread; each stage is cached, so changing the
    look of the lines (weight, colours, output) is instant and changing the
    drawing (row spacing, seed, tone) is quick."""

    OVERVIEW = 260

    def __init__(self, procedure, config, drawable, pipe):
        self.config, self.drawable, self.pipe = config, drawable, pipe
        self.gen = 0
        self.timer = 0
        self.closed = False
        self.dashes = None              # (settings, dashes) currently shown
        self.bpp = PREVIEW_BPP.get(drawable.type(), 3)

        # Colour defaults do not survive being passed between GIMP processes
        # (GIMP 3.2), so a first run can arrive with unset colours.
        for prop, default in (("ink-color", DEFAULT_INK), ("paper-color", DEFAULT_PAPER)):
            c = config.get_property(prop)
            if c is None or c.get_rgba()[3] == 0:
                config.set_property(prop, gegl_color(default))

        GimpUi.init("sonnys-dashtone")
        d = self.dlg = GimpUi.ProcedureDialog.new(procedure, config, TITLE)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.preview = GimpUi.DrawablePreview.new_from_drawable(drawable)
        self.preview.set_size(min(pipe.region[2], 560), min(pipe.region[3], 400))
        self.centred = False
        top.pack_start(self.preview, True, True, 0)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        label = Gtk.Label(label="Whole image")
        label.set_xalign(0)
        side.pack_start(label, False, False, 0)
        self.overview = Gtk.Image()
        self.overview.set_size_request(self.OVERVIEW, -1)
        side.pack_start(self.overview, False, False, 0)
        self.status = Gtk.Label(label="Preparing preview...")
        self.status.set_xalign(0)
        self.status.set_line_wrap(True)
        self.status.set_max_width_chars(32)
        side.pack_start(self.status, False, False, 0)
        top.pack_start(side, False, False, 0)
        d.get_content_area().pack_start(top, True, True, 0)
        top.show_all()

        groups = [("drawing", "Drawing", ["detail", "row-spacing", "line-weight",
                                          "tone-curve", "seed"]),
                  ("lines", "Outlines and shading", ["smoothing", "min-edge",
                                                     "min-vertical", "dark-limit"]),
                  ("output", "Output", ["output", "ink-color", "paper-color", "grain"])]
        for gid, title, props in groups:
            d.get_label(gid + "-title", title, False, False)
            d.fill_box(gid + "-box", props)
            d.fill_frame(gid + "-frame", gid + "-title", False, gid + "-box")
        row = d.fill_box("settings-row", [g[0] + "-frame" for g in groups])
        row.set_orientation(Gtk.Orientation.HORIZONTAL)
        row.set_spacing(12)
        row.set_homogeneous(True)
        d.fill(["settings-row"])

        self.preview.connect("invalidated", self.on_invalidated)
        config.connect("notify", self.on_changed)
        d.connect("map", self.on_map)
        GLib.idle_add(self.start_update)

    def on_map(self, _dialog):
        # GIMP sizes a new preview to 200 x 200; enlarge it once the dialog is shown
        rw, rh = self.pipe.region[2], self.pipe.region[3]
        self.preview.set_size(min(rw, 560), min(rh, 400))
        self.preview.get_area().set_size_request(min(rw, 560), min(rh, 400))

    def run(self):
        ok = self.dlg.run()
        self.closed = True
        self.gen += 1                   # cancel a running worker at its next stage
        if self.timer:
            GLib.source_remove(self.timer)
        self.dlg.destroy()
        return ok

    def on_changed(self, _config, _pspec):
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(200, self.start_update)

    def start_update(self):
        self.timer = 0
        if self.closed:
            return False
        s = Settings(self.config)
        self.gen += 1                   # a worker still busy with older settings is stale
        gen = self.gen
        cached = self.pipe.cached_dashes(s)
        if cached is not None:
            self.show(s, cached, None)
            return False
        self.status.set_text("Updating preview...")
        t0 = time.perf_counter()
        try:
            rgb = self.pipe.pixels(s)   # GEGL + GIMP calls stay on the main thread
        except Exception as e:          # noqa: BLE001
            self.status.set_text(f"Preview failed: {e}")
            return False

        def work():
            try:
                with self.pipe.lock:
                    dashes = self.pipe.dashes(s, rgb, cancelled=lambda: gen != self.gen)
            except Cancelled:
                return
            except Exception as e:      # noqa: BLE001
                GLib.idle_add(self.status.set_text, f"Preview failed: {e}")
                return
            GLib.idle_add(self.finish, gen, s, dashes, time.perf_counter() - t0)

        threading.Thread(target=work, daemon=True).start()
        return False

    def finish(self, gen, s, dashes, seconds):
        if gen == self.gen and not self.closed:
            self.show(s, dashes, seconds)
        return False

    def show(self, s, dashes, seconds):
        self.dashes = (s, dashes)
        self.preview.invalidate()
        self.draw_overview()
        if seconds is not None:
            n = len(dashes[0]) + len(dashes[1])
            took = f"{seconds:.2f} s" if seconds < 1 else f"{seconds:.1f} s"
            self.status.set_text(f"{n:,} dashes, updated in {took}")
        if os.environ.get("DASHTONE_SELFTEST_SNAPSHOT"):
            GLib.timeout_add(1500, self._selftest)

    _selftest_step = 0

    def _selftest(self):
        """Development hook (tools/gimp_batch_test.py): screenshot the dialog, change
        two settings, screenshot the updated preview, then press OK."""
        gi.require_version("Gdk", "3.0")
        from gi.repository import Gdk
        if self._selftest_step >= 2:
            return False
        win = self.dlg.get_window()
        if win is None or not win.is_viewable():
            return True                 # not on screen yet: try again shortly
        self._selftest_step += 1
        shot = Gdk.pixbuf_get_from_window(win, 0, 0, win.get_width(), win.get_height())
        path = os.environ["DASHTONE_SELFTEST_SNAPSHOT"]
        shot.savev(path.replace(".png", f"_{self._selftest_step}.png"), "png", [], [])
        if self._selftest_step == 1:
            self.config.set_property("row-spacing", 8)
            self.config.set_property("output", "ink")
        else:
            self.dlg.response(Gtk.ResponseType.OK)
        return False

    def on_invalidated(self, preview):
        if self.dashes is None or self.closed:
            return
        rx, ry, rw, rh = self.pipe.region
        w, h = preview.get_size()
        if not self.centred:            # open the 1:1 view on the centre of the image
            self.centred = True
            cx, cy = rx + max(0, (rw - w) // 2), ry + max(0, (rh - h) // 2)
            if (cx, cy) != tuple(preview.get_position()):
                preview.set_position(cx, cy)
                return                  # moving the view invalidates it again
        s = Settings(self.config)       # current colours / weight / output
        made_with, dashes = self.dashes
        x, y = preview.get_position()
        region = (x - rx, y - ry, w, h)
        base = None
        if s.output == "ink":
            base = bytes(self.drawable.get_buffer().get(
                Gegl.Rectangle.new(x, y, w, h), 1.0, PIXEL_FORMAT[self.bpp],
                Gegl.AbyssPolicy.CLAMP))
        px = render_region(self.pipe, s, dashes, self.pipe.size(made_with), region, (rw, rh),
                           base, self.bpp)
        preview.draw_buffer(bytes(px), w * self.bpp)

    def draw_overview(self):
        s = Settings(self.config)
        made_with, dashes = self.dashes
        src_size = self.pipe.size(made_with)
        rx, ry, rw, rh = self.pipe.region
        ow = min(self.OVERVIEW, rw)
        oh = max(1, round(rh * ow / rw))
        base = None
        if s.output == "ink":
            data, aw, ah, bpp = self.drawable.get_sub_thumbnail_data(rx, ry, rw, rh, ow, oh)
            if aw == ow and ah == oh:
                base = core.composite_over(
                    core.render_coverage(dashes, src_size, (ow, oh), None, s.line_weight),
                    s.ink if bpp >= 3 else (gray_of(s.ink),), bytes(data.get_data()), bpp)
                rgb = _to_rgb(base, ow * oh, bpp)
        if base is None:
            s.output = "paper"
            rgb = render_region(self.pipe, s, dashes, src_size, (0, 0, ow, oh), (ow, oh))
        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(bytes(rgb)),
                                             GdkPixbuf.Colorspace.RGB, False, 8, ow, oh, ow * 3)
        self.overview.set_from_pixbuf(pb)


def _to_rgb(px, n, bpp):
    if bpp == 3:
        return px
    out = bytearray(n * 3)
    for c in range(3):
        out[c::3] = px[(c if bpp >= 3 else 0)::bpp]
    return out


# --------------------------------------------------------------------------- plug-in

class SonnysDashtone(Gimp.PlugIn):

    def do_query_procedures(self):
        return [PROC_NAME]

    def do_set_i18n(self, _name):
        return False

    def do_create_procedure(self, name):
        p = Gimp.ImageProcedure.new(self, name, Gimp.PDBProcType.PLUGIN, self.run, None)
        p.set_image_types("RGB*, GRAY*")
        p.set_sensitivity_mask(Gimp.ProcedureSensitivityMask.DRAWABLE)
        p.set_menu_label("Sonny's _Dashtone...")
        p.add_menu_path("<Image>/Filters/Artistic")
        p.set_documentation(
            "Redraw the layer with short horizontal and vertical dashes",
            "Turns the selected layer (or the selected area) into a drawing made only "
            "of short horizontal and vertical dashes, like a drawing made by a machine. "
            "The result is added as new layers above the original.",
            name)
        p.set_attribution("trashiemedes", "trashiemedes", "2026")

        p.add_int_argument("detail", "_Detail", "Width in pixels at which the image is "
                           "analysed. Higher draws finer detail but takes longer.",
                           300, 6000, 1400, RW)
        p.add_int_argument("row-spacing", "Row spaci_ng", "Distance between the drawing's "
                           "rows, in analysis pixels.", 2, 30, 5, RW)
        p.add_double_argument("line-weight", "Line _weight", "Thickness of each dash, in "
                              "analysis pixels.", 0.3, 6.0, 1.33, RW)
        p.add_double_argument("tone-curve", "_Tone curve", "Higher values keep mid-tones "
                              "lighter; lower values shade more of the image.",
                              0.4, 4.0, 1.6, RW)
        p.add_int_argument("seed", "Random s_eed", "Changes the random variation of the "
                           "dashes.", 0, 2147483647, 7, RW)
        p.add_int_argument("smoothing", "S_moothing", "Removes fine texture before "
                           "outlines are found. Use 0 for drawings and sketches.",
                           0, 8, 3, RW)
        p.add_double_argument("min-edge", "Shortest o_utline (%)", "Outlines shorter than "
                              "this share of the width are dropped (hides busy texture).",
                              0.0, 10.0, 1.5, RW)
        p.add_double_argument("min-vertical", "Shortest _vertical line (%)", "Vertical "
                              "outlines shorter than this share of the image become stacks "
                              "of short horizontal ticks.", 0.0, 50.0, 5.0, RW)
        p.add_double_argument("dark-limit", "Dar_k background limit", "Large plain dark "
                              "areas touching the edge (night sky, black stage) are drawn "
                              "no darker than this. 1 = off; use 1 for drawings.",
                              0.0, 1.0, 0.3, RW)
        out = Gimp.Choice.new()
        out.add("group", 0, "Ink and paper layers", "A layer group with an ink layer "
                "over a paper layer")
        out.add("flat", 1, "Single layer", "Ink and paper merged into one layer")
        out.add("ink", 2, "Ink only (transparent)", "Only the dashes, on a transparent "
                "layer")
        p.add_choice_argument("output", "Cre_ate", "What to create", out, "group", RW)
        p.add_color_argument("ink-color", "_Ink", "Colour of the dashes", False,
                             gegl_color(DEFAULT_INK), RW)
        p.add_color_argument("paper-color", "_Paper", "Colour of the paper", False,
                             gegl_color(DEFAULT_PAPER), RW)
        p.add_double_argument("grain", "Paper _grain (%)", "Strength of the paper texture.",
                              0.0, 10.0, 2.5, RW)
        return p

    def run(self, procedure, run_mode, image, drawables, config, _data):
        def fail(msg):
            return procedure.new_return_values(Gimp.PDBStatusType.CALLING_ERROR,
                                               GLib.Error(msg))

        if len(drawables) != 1 or not isinstance(drawables[0], Gimp.Layer):
            return fail(f"{TITLE} works on one layer at a time. Select a single layer.")
        drawable = drawables[0]
        ok, x, y, w, h = drawable.mask_intersect()
        if not ok or w < 8 or h < 8:
            return fail("The selection does not cover enough of the layer.")

        def fetch(region, wa, ha, smoothing):
            return fetch_smoothed(drawable, region, wa, ha, smoothing)

        pipe = Pipeline(fetch, (x, y, w, h))
        if run_mode == Gimp.RunMode.INTERACTIVE:
            if not Dialog(procedure, config, drawable, pipe).run():
                return procedure.new_return_values(Gimp.PDBStatusType.CANCEL, GLib.Error())

        image.undo_group_start()
        try:
            apply(image, drawable, pipe, Settings(config))
        except Exception as e:          # noqa: BLE001
            return procedure.new_return_values(Gimp.PDBStatusType.EXECUTION_ERROR,
                                               GLib.Error(f"{TITLE}: {e}"))
        finally:
            image.undo_group_end()
        Gimp.displays_flush()
        return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())


Gimp.main(SonnysDashtone.__gtype__, sys.argv)
