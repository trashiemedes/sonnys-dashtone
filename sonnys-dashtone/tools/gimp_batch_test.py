"""Headless test: run Sonny's Dashtone inside GIMP without the user interface.
Install the plug-in first, then run from the sonnys-dashtone/ folder:

  gimp-console-3.2 -i --batch-interpreter=python-fu-eval \
      -b "exec(open(r'tools/gimp_batch_test.py').read())" --quit

Reads its job from the environment:
  DASHTONE_IN      input image
  DASHTONE_OUT     output folder
  DASHTONE_MODES   output modes to test, comma separated (default group,flat,ink)
  DASHTONE_ARGS    extra settings, e.g. "smoothing=0,dark-limit=1.0,detail=900"
  DASHTONE_SELECT  optional rectangle selection "x,y,w,h" to test selections
  DASHTONE_GRAY    set to convert the image to grayscale first
  DASHTONE_SCALE   scale the image first, e.g. 3.0
  DASHTONE_SELFTEST_SNAPSHOT  run interactively (needs gimp-3.2, not gimp-console):
                   the plug-in saves a screenshot of its dialog there and presses OK
"""
import os
import time

import gi

gi.require_version("Gimp", "3.0")
from gi.repository import Gimp, Gio  # noqa: E402


def _value(v):
    try:
        return int(v)
    except ValueError:
        try:
            return float(v)
        except ValueError:
            return v


def _run():
    src = os.environ["DASHTONE_IN"]
    out_dir = os.environ["DASHTONE_OUT"]
    modes = os.environ.get("DASHTONE_MODES", "group,flat,ink").split(",")
    extra = [kv.split("=", 1) for kv in os.environ.get("DASHTONE_ARGS", "").split(",") if kv]
    os.makedirs(out_dir, exist_ok=True)
    proc = Gimp.get_pdb().lookup_procedure("plug-in-sonnys-dashtone")
    print("procedure found:", proc is not None, flush=True)
    stem = os.path.splitext(os.path.basename(src))[0][:40]
    for mode in modes:
        img = Gimp.file_load(Gimp.RunMode.NONINTERACTIVE, Gio.File.new_for_path(src))
        if os.environ.get("DASHTONE_GRAY"):
            img.convert_grayscale()
        scale = os.environ.get("DASHTONE_SCALE")
        if scale:
            img.scale(round(img.get_width() * float(scale)), round(img.get_height() * float(scale)))
        layer = img.get_layers()[0]
        sel = os.environ.get("DASHTONE_SELECT")
        if sel:
            x, y, w, h = (int(v) for v in sel.split(","))
            img.select_rectangle(Gimp.ChannelOps.REPLACE, x, y, w, h)
        cfg = proc.create_config()
        interactive = bool(os.environ.get("DASHTONE_SELFTEST_SNAPSHOT"))
        cfg.set_property("run-mode", Gimp.RunMode.INTERACTIVE if interactive
                         else Gimp.RunMode.NONINTERACTIVE)
        cfg.set_property("image", img)
        cfg.set_core_object_array("drawables", [layer])
        cfg.set_property("output", mode)
        for k, v in extra:
            cfg.set_property(k, _value(v))
        t = time.perf_counter()
        result = proc.run(cfg)
        status = result.index(0)
        layers = [(lay.get_name(), lay.get_width(), lay.get_height(), lay.get_offsets()[1:],
                   "mask" if lay.get_mask() else "")
                  for lay in img.get_layers()]
        print(f"{mode}: status={status.value_nick} {time.perf_counter() - t:.1f}s layers={layers}",
              flush=True)
        if status != Gimp.PDBStatusType.SUCCESS:
            print("  error:", result.index(1) if result.length() > 1 else "?", flush=True)
            continue
        if mode == "ink":
            # show the ink layer alone on transparency
            img.get_layers()[1].set_visible(False)
        merged = img.merge_visible_layers(Gimp.MergeType.CLIP_TO_IMAGE)
        out = os.path.join(out_dir, f"{stem}__{mode}.png")
        Gimp.file_save(Gimp.RunMode.NONINTERACTIVE, img, Gio.File.new_for_path(out), None)
        print("  saved", out, merged.get_width(), merged.get_height(), flush=True)
        img.delete()


try:
    _run()
except Exception as e:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    print("TEST FAILED:", e, flush=True)
