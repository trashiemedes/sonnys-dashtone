"""Tests for the plug-in's own logic: the dialog's live preview bookkeeping and the
clean-up when creating the layers fails. Standard library only, no GIMP: the plug-in
is loaded with stand-ins (mocks) for GIMP's gi modules, which record its GIMP calls.
Worker threads and GLib idle callbacks are run by hand, so the order of events is
under test control.

    python -m unittest discover -s tests
"""
import importlib.util
import os
import sys
import threading
import types
import unittest
from unittest import mock

PLUGIN = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "plug-in", "sonnys-dashtone", "sonnys-dashtone.py")


def load_plugin():
    """Import sonnys-dashtone.py with mock gi modules in place of GIMP's."""
    gi = types.ModuleType("gi")
    gi.require_version = lambda *args: None
    repo = types.ModuleType("gi.repository")
    for name in ("GdkPixbuf", "Gegl", "Gimp", "GimpUi", "GLib", "GObject", "Gtk"):
        setattr(repo, name, mock.MagicMock(name=name))
    repo.Gimp.PlugIn = type("PlugIn", (), {"__gtype__": None})
    gi.repository = repo
    saved = {k: sys.modules.get(k) for k in ("gi", "gi.repository")}
    sys.modules.update({"gi": gi, "gi.repository": repo})
    try:
        spec = importlib.util.spec_from_file_location("sonnys_dashtone_plugin", PLUGIN)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return module


plugin = load_plugin()


class Config:
    """Stand-in for the procedure config: plain properties."""

    def __init__(self, **props):
        self.props = {"detail": 1400, "row-spacing": 5, "line-weight": 1.33,
                      "tone-curve": 1.6, "seed": 7, "smoothing": 0, "min-edge": 1.5,
                      "min-vertical": 5.0, "dark-limit": 1.0, "output": "group",
                      "ink-color": None, "paper-color": None, "grain": 0.0, **props}

    def get_property(self, name):
        return self.props[name]

    def set_property(self, name, value):
        self.props[name] = value


def fetch(region, wa, ha, smoothing):
    """Analysis pixels: a dark block on a light background, at wa x ha."""
    px = bytearray()
    for y in range(ha):
        for x in range(wa):
            v = 40 if wa // 3 <= x < 2 * wa // 3 and ha // 4 <= y < 3 * ha // 4 else 215
            px += bytes((v, v, v))
    return bytes(px)


class PreviewTest(unittest.TestCase):
    W, H = 120, 80

    def setUp(self):
        self.workers, self.idle = [], []
        test = self

        class Thread:
            def __init__(self, target, daemon):
                self.target = target

            def start(self):
                test.workers.append(self.target)

        plugin.threading = types.SimpleNamespace(Thread=Thread, Lock=threading.Lock)
        self.addCleanup(setattr, plugin, "threading", threading)
        plugin.GLib.idle_add.side_effect = lambda fn, *args: self.idle.append((fn, args))
        self.addCleanup(setattr, plugin.GLib.idle_add, "side_effect", None)

        self.config = Config()
        d = self.dialog = plugin.Dialog.__new__(plugin.Dialog)    # no GTK widgets
        d.config, d.pipe = self.config, plugin.Pipeline(fetch, (0, 0, self.W, self.H))
        d.gen, d.timer, d.closed, d.dashes, d.bpp, d.centred = 0, 0, False, None, 3, True
        d.status, d.preview, d.drawable = mock.MagicMock(), mock.MagicMock(), mock.MagicMock()
        d.draw_overview = lambda: None
        d.preview.get_size.return_value = (self.W, self.H)
        d.preview.get_position.return_value = (0, 0)

    def finish_work(self):
        """Run the started workers, then the idle callbacks they queued."""
        while self.workers:
            self.workers.pop(0)()
        while self.idle:
            fn, args = self.idle.pop(0)
            fn(*args)

    def test_late_worker_does_not_replace_current_preview(self):
        d = self.dialog
        d.start_update()
        self.finish_work()
        self.assertEqual(d.dashes[0].seed, 7)
        self.config.set_property("seed", 8)
        d.start_update()                    # a worker for seed 8 starts...
        self.config.set_property("seed", 7)
        d.start_update()                    # ...the user goes back to 7, which is cached
        self.assertEqual(d.dashes[0].seed, 7)
        self.finish_work()                  # the seed 8 worker finishes late
        self.assertEqual(d.dashes[0].seed, 7, "preview shows dashes for old settings")

    def test_preview_keeps_scale_while_detail_is_recomputed(self):
        d = self.dialog
        d.start_update()
        self.finish_work()
        d.on_invalidated(d.preview)
        before = d.preview.draw_buffer.call_args[0][0]
        # New Detail: until its dashes are ready, the preview must draw the old dashes
        # at the size they were made at, e.g. when the user scrolls meanwhile.
        self.config.set_property("detail", self.W // 2)
        d.on_invalidated(d.preview)
        self.assertTrue(d.preview.draw_buffer.call_args[0][0] == before,
                        "preview redrawn the old dashes at the new Detail's scale")


class ApplyTest(unittest.TestCase):
    """apply() creates the result layers; if it fails, it removes what it added."""

    def setUp(self):
        gimp = plugin.Gimp
        gimp.reset_mock()
        gimp.Layer.new.side_effect = lambda image, name, *args: mock.MagicMock(name=name)
        gimp.GroupLayer.new.side_effect = lambda image, name: mock.MagicMock(name="group")
        self.addCleanup(setattr, gimp.Layer.new, "side_effect", None)
        self.addCleanup(setattr, gimp.GroupLayer.new, "side_effect", None)
        self.image = mock.MagicMock(name="image")
        self.image.get_item_position.return_value = 0
        self.drawable = mock.MagicMock(name="drawable")
        self.drawable.get_offsets.return_value = (True, 0, 0)
        self.drawable.get_parent.return_value = None          # a top-level layer
        self.pipe = plugin.Pipeline(fetch, (0, 0, 120, 80))

    def run_apply(self, output):
        plugin.apply(self.image, self.drawable, self.pipe, plugin.Settings(Config(output=output)))

    def top_level_inserted(self):
        return [c.args[0] for c in self.image.insert_layer.call_args_list if c.args[1] is None]

    def test_failure_removes_the_new_layers(self):
        for output in ("group", "flat", "ink"):
            with self.subTest(output=output):
                self.image.reset_mock()
                plugin.Gimp.progress_end.reset_mock()
                with mock.patch.object(plugin.core, "render_coverage", side_effect=MemoryError):
                    with self.assertRaises(MemoryError):
                        self.run_apply(output)
                inserted = self.top_level_inserted()
                self.assertTrue(inserted)
                removed = [c.args[0] for c in self.image.remove_layer.call_args_list]
                self.assertEqual(removed, inserted[::-1])
                for c in self.image.insert_layer.call_args_list:
                    self.assertFalse(c.args[0].delete.called, "inserted layers are not deleted")
                plugin.Gimp.progress_end.assert_called_once()

    def test_failure_before_drawing_leaves_image_alone(self):
        self.pipe.fetch = mock.MagicMock(side_effect=RuntimeError("no pixels"))
        with self.assertRaises(RuntimeError):
            self.run_apply("group")
        self.image.insert_layer.assert_not_called()
        self.image.remove_layer.assert_not_called()
        plugin.Gimp.progress_end.assert_called_once()

    def test_success_keeps_the_new_layers(self):
        for output in ("group", "flat", "ink"):
            with self.subTest(output=output):
                self.image.reset_mock()
                self.run_apply(output)
                self.assertTrue(self.top_level_inserted())
                self.image.remove_layer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
