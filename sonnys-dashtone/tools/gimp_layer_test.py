"""Headless test: the plug-in redraws a layer's pixels whatever the layer's own
visibility, opacity, mode or locks. Install the plug-in first, then run:

  gimp-console-3.2 -i --batch-interpreter=python-fu-eval \
      -b "exec(open(r'tools/gimp_layer_test.py').read())" --quit

To test the plug-in from this folder without installing it, point GIMP3_DIRECTORY
to a scratch folder holding plug-ins/sonnys-dashtone/ with the two .py files.
Prints one line per case and "ALL PASSED" or "TEST FAILED" at the end.
"""
import gi

gi.require_version("Gimp", "3.0")
gi.require_version("Gegl", "0.4")
from gi.repository import Gegl, Gimp  # noqa: E402


def _image():
    """White layer with a black block."""
    img = Gimp.Image.new(300, 200, Gimp.ImageBaseType.RGB)
    lay = Gimp.Layer.new(img, "source", 300, 200, Gimp.ImageType.RGB_IMAGE, 100.0,
                         Gimp.LayerMode.NORMAL)
    img.insert_layer(lay, None, 0)
    lay.fill(Gimp.FillType.WHITE)
    img.select_rectangle(Gimp.ChannelOps.REPLACE, 100, 40, 60, 120)
    Gimp.context_push()
    Gimp.context_set_default_colors()
    lay.edit_fill(Gimp.FillType.FOREGROUND)
    Gimp.context_pop()
    Gimp.Selection.none(img)
    return img, lay


def _ink_pixels(img, layer, prepare):
    prepare(layer)
    proc = Gimp.get_pdb().lookup_procedure("plug-in-sonnys-dashtone")
    cfg = proc.create_config()
    cfg.set_property("run-mode", Gimp.RunMode.NONINTERACTIVE)
    cfg.set_property("image", img)
    cfg.set_core_object_array("drawables", [layer])
    cfg.set_property("output", "ink")
    cfg.set_property("smoothing", 0)
    cfg.set_property("dark-limit", 1.0)
    status = proc.run(cfg).index(0)
    if status != Gimp.PDBStatusType.SUCCESS:
        return f"status {status.value_nick}"
    ink = [la for la in img.get_layers() if la.get_name() == "Sonny's Dashtone"][0]
    w, h = ink.get_width(), ink.get_height()
    data = bytes(ink.get_buffer().get(Gegl.Rectangle.new(0, 0, w, h), 1.0, "R'G'B'A u8",
                                      Gegl.AbyssPolicy.CLAMP))
    return sum(1 for a in data[3::4] if a)


def _hidden_and_locked(layer):
    layer.set_visible(False)
    layer.set_lock_visibility(True)


CASES = [
    ("plain layer", lambda layer: None),
    ("hidden", lambda layer: layer.set_visible(False)),
    ("hidden, visibility locked", _hidden_and_locked),
    ("opacity 0", lambda layer: layer.set_opacity(0.0)),
    ("Screen mode", lambda layer: layer.set_mode(Gimp.LayerMode.SCREEN)),
    ("content locked", lambda layer: layer.set_lock_content(True)),
    ("position locked", lambda layer: layer.set_lock_position(True)),
]


def _run():
    results = []
    for name, prepare in CASES:
        img, layer = _image()
        try:
            results.append((name, _ink_pixels(img, layer, prepare)))
        finally:
            img.delete()
    expected = results[0][1]
    drew = isinstance(expected, int) and expected > 0
    passed = True
    for name, n in results:
        good = drew and n == expected
        passed = passed and good
        print(f"{'ok  ' if good else 'FAIL'} {name}: {n} ink pixels", flush=True)
    print("ALL PASSED" if passed else f"TEST FAILED: every case should draw {expected} ink pixels",
          flush=True)


try:
    _run()
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    print("TEST FAILED:", e, flush=True)
