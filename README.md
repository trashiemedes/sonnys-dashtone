# Sonny's Dashtone

## TOC

- [What is this?](#what-is-this)
- [How the filter works](#how-the-filter-works)
- [What works and what doesn't](#what-works-and-what-doesnt)
- [What this repo contains and how/which part to use](#what-this-repo-contains-and-howwhich-part-to-use)
- [How was this project created?](#how-was-this-project-created)
- [GNU Image Manipulation Program 3.2 plugin](#gnu-image-manipulation-program-32-plugin)
  - [Requirements](#requirements) · [How to install](#how-to-install) · [How to uninstall](#how-to-uninstall) · [How to use](#how-to-use) · [Settings](#settings) · [Tips](#tips) · [Speed](#speed) · [Scripting](#scripting) · [Developing the plug-in](#developing-the-plug-in)
- [Python scripts for usage without GNU Image Manipulation Program](#python-scripts-for-usage-without-gnu-image-manipulation-program)
  - [Setup](#setup) · [Processing one image](#processing-one-image) · [Processing a folder of images](#processing-a-folder-of-images) · [Earlier versions of the filter](#earlier-versions-of-the-filter) · [Fetching more images](#fetching-more-images) · [Comparison sheets](#comparison-sheets)
- [License](#license)

## What is this?

A Python filter that turns a photo or a drawing into a sketch made only of short horizontal and vertical dashes. It imitates the drawing of Sonny's recurring dream in the film *I, Robot* (2004): a suspension bridge, a lone figure on a hill and a crowd of robots, all built from scanline-like dashes. It comes as a plug-in for GIMP and as standalone Python scripts.

![A black-and-white street photo of a figure walking past a church window, and the same scene redrawn with dashes](sonnys-dashtone/docs/images/example-photo-reykjavik.jpg)

*Original: "[Small - Reykjavik, Iceland - Black and white street photography](https://commons.wikimedia.org/wiki/File:Small_-_Reykjavik,_Iceland_-_Black_and_white_street_photography_(23996976673).jpg)" by Giuseppe Milo, [CC BY 2.0](https://creativecommons.org/licenses/by/2.0). Redrawn with dashes and placed next to the original.*

This is a fan project. It isn't affiliated with the film or its makers, and the repository contains no frames from the film.

## How the filter works

- **Horizontal dashes do almost all the work.** They sit on evenly spaced rows, and diagonals and curves become stair-steps of short horizontal dashes.
- **Tone comes from density, not darkness.** Every mark has the same ink weight. Light areas get dashes on every third row only; dark areas get them on every row.
- **Vertical dashes are rare.** They're kept for long vertical structures such as towers, columns and tree trunks, and for the deepest shadows, where they form a crosshatch.
- **Small details become ticks.** Short vertical edges, like a distant figure's legs, are drawn as stacks of short horizontal ticks, the way the film draws the figure on the hill.
- **Texture is removed first.** The image is smoothed before edge detection, and only long edge chains are kept, so grass and foliage don't turn into noise.
- **Dark backgrounds stay airy.** Large, plain, dark areas touching the image border (a night sky, a black stage) get sparse rows instead of a solid crosshatch.

The result is dark ink on cool off-white paper with a light grain. At full size, every mark is a straight horizontal or vertical dash:

![Close-up at full size: small figures on a hill, drawn with short dashes](sonnys-dashtone/docs/images/detail-1to1.png)

*Original: "[People standing on hill in front of bay](https://commons.wikimedia.org/wiki/File:People_standing_on_hill_in_front_of_bay_(6967960552).jpg)" by D Coetzee, CC0.*

## What works and what doesn't

- **Pencil drawings work best.** The artist has already decided what gets an outline, what gets shading and what stays blank, so the filter only redraws those decisions in dashes. A page of small figures on a hill comes out closest to the film.
- **Photos work when the subject is clear.** Busy photos still produce texture noise. Blurring or removing the background before filtering helps a lot.

![A pencil drawing of an observatory, redrawn with dashes](sonnys-dashtone/docs/images/example-drawing-observatory.jpg)

*Original: "[Pritchett Observatory, Glasgow, Mo.](https://commons.wikimedia.org/wiki/File:Pencil_Drawing_%22Pritchett_Observatory_Glasgow_Mo.%22_by_A.B._Greene_(cropped).jpg)" by A. B. Greene, public domain.*

![A page of pencil sketches of figures, redrawn](sonnys-dashtone/docs/images/example-drawing-figures.jpg)

*Original: "[Studies of figures, Amalfi](https://commons.wikimedia.org/wiki/File:Johan_G%C3%B8rbitz_-_Studies_of_figures,_Amalfi_-_NG.K%26H.B.06571_-_National_Museum_of_Art,_Architecture_and_Design.jpg)" by Johan Gørbitz, public domain (National Museum of Art, Architecture and Design, Oslo).*

![A silhouette at sunset, redrawn](sonnys-dashtone/docs/images/example-photo-silhouette.jpg)

*Original: "[Videographer's Sunset Silhouette](https://commons.wikimedia.org/wiki/File:Videographer%27s_Sunset_Silhouette_(51842667734).jpg)" by Shenandoah National Park, public domain.*

## What this repo contains and how/which part to use

| Folder | What it is | Use it if you want to… |
|---|---|---|
| [`sonnys-dashtone/`](sonnys-dashtone/) | GIMP 3.2 plug-in with a live preview. Plain Python, nothing to install besides GIMP. | use the filter in GIMP |
| [`sonnys-dashtone-py-scripts/`](sonnys-dashtone-py-scripts/) | The standalone filter and its helper scripts (needs numpy and Pillow), and the list of test images with their licenses. | process images from the command line or in batches, or experiment with the algorithm |
| [`.github/workflows/`](.github/workflows/) | Tests and release builds for the GIMP plug-in. | — |

Both produce the same look. The plug-in's engine is a separate rewrite of the script in plain Python, because GIMP's Python can't install numpy.

## How was this project created?

Almost 100% vibe code; you can look up the redacted chat log in `CONVERSATION.md`. If something is not marked with a trashcan emoji, assume that it was written by Claude AI.

---

# GNU Image Manipulation Program 3.2 plugin

A GIMP filter with the same look:

- **Live preview** at 1:1 plus a whole-image overview. Changes to lines and colours show instantly; changes to the drawing itself take a moment at most.
- Works on **photos and on drawings or sketches**.
- Creates **new layers** above the original: an ink layer over a paper layer, a single layer, or ink only on transparency.
- Follows the **selection**: only the selected area is redrawn, and the selection becomes a layer mask.
- RGB and grayscale images at any bit depth.
- **Nothing extra to install**: plain Python using the Python that comes with GIMP.

## Requirements

- **GIMP 3.2 or later.** Tested with GIMP 3.2.8 on Windows 11.
- GIMP's Python plug-in support. It is part of the official Windows and macOS installers and of the Flatpak and AppImage builds. A few Linux distributions package it separately: if **Filters › Development › Python-Fu** is missing from your GIMP, install your distribution's GIMP Python package.

## How to install

1. Download `sonnys-dashtone-<version>.zip` from the repository's [Releases](../../releases/latest) page.
2. Find your personal plug-ins folder. In GIMP, open **Edit › Preferences › Folders › Plug-ins**; it is the folder inside your user profile. The usual locations are:

   | System  | Plug-ins folder |
   |---------|-----------------|
   | Windows | `%APPDATA%\GIMP\3.2\plug-ins` |
   | macOS   | `~/Library/Application Support/GIMP/3.2/plug-ins` |
   | Linux   | `~/.config/GIMP/3.2/plug-ins` |
   | Flatpak | `~/.var/app/org.gimp.GIMP/config/GIMP/3.2/plug-ins` |

3. Unzip the download into that folder, so that you end up with `plug-ins/sonnys-dashtone/sonnys-dashtone.py`. The folder name must match the file name.
4. On Linux and macOS, the file `sonnys-dashtone.py` must be executable. Standard unzip tools keep that flag; if the filter does not show up, run `chmod +x sonnys-dashtone.py` in that folder.
5. Restart GIMP.

## How to uninstall

1. Close GIMP.
2. In your plug-ins folder (see the table above), delete the `sonnys-dashtone` folder.
3. If you saved settings in the filter's dialog, also open the `plug-in-settings` folder next to `plug-ins` and delete the files whose names start with `plug-in-sonnys-dashtone`.
4. Start GIMP. The filter is gone from the menu; GIMP removes it from its list of plug-ins by itself.

Layers you already created with the filter are ordinary layers and stay in your images.

## How to use

1. Select the layer to redraw. Optionally, select an area.
2. Choose **Filters › Artistic › Sonny's Dashtone…**
3. Adjust the settings while watching the preview. Scroll the 1:1 preview, or use the arrow button at its corner to jump to another part of the image.
4. Click **OK**. The result is added above the original layer, which stays unchanged.

![The Sonny's Dashtone dialog with its preview](sonnys-dashtone/docs/images/dialog.png)

*Image in the preview: "[People standing on hill in front of bay](https://commons.wikimedia.org/wiki/File:People_standing_on_hill_in_front_of_bay_(6967960552).jpg)" by D Coetzee, CC0.*

## Settings

**Drawing**

| Setting | What it does |
|---|---|
| Detail | Width in pixels at which the image is analysed. Higher values draw finer detail but take longer. Images smaller than this are analysed at their own size. |
| Row spacing | Distance between the rows of dashes, in analysis pixels. |
| Line weight | Thickness of each dash, in analysis pixels. |
| Tone curve | Higher values keep mid-tones light, so only the darker parts get shaded. Lower values shade more of the image. |
| Random seed | Changes the random variation of the dash lengths and gaps. |

**Outlines and shading**

| Setting | What it does |
|---|---|
| Smoothing | Removes fine texture before outlines are found. Use 0 for drawings and sketches. |
| Shortest outline (%) | Outlines shorter than this share of the width are dropped, which quietens busy texture. |
| Shortest vertical line (%) | Vertical outlines shorter than this become stacks of short horizontal ticks; only longer ones (towers, walls, tree trunks) keep vertical lines. |
| Dark background limit | Large plain dark areas touching the image edge (a night sky, a black stage) are drawn no darker than this, so they become sparse rows instead of a solid block. 1 turns it off. |

**Output**

| Setting | What it does |
|---|---|
| Create | *Ink and paper layers*: a layer group with an ink layer over a paper layer. *Single layer*: the two merged. *Ink only*: just the dashes, on transparency. |
| Ink, Paper | Colours of the dashes and of the paper. |
| Paper grain (%) | Strength of the paper texture. |

## Tips

- **Simple subjects on plain backgrounds** give the clearest results: a figure against the sky, a building, a silhouette.
- **Drawings and sketches** often work even better than photos. Set **Smoothing** to 0 and **Dark background limit** to 1.
- **Busy photos** (markets, forests): raise **Shortest outline** to 2–4 % and **Smoothing** to 4–5.
- **Dark photos** (night scenes, concerts): keep **Dark background limit** around 0.3; lower values make dark skies lighter still.
- **Scans of paper**: crop away mounts, sheet edges and book spines first, or select the drawing. Everything with an edge gets drawn, including handwriting.
- **Large images**: lines scale with the image. For thinner lines, lower **Line weight**; for more detail, raise **Detail**.

## Speed

The plug-in is written in plain Python so that it needs nothing beyond GIMP. It is therefore slower than GIMP's built-in filters. Times measured on a typical desktop PC:

- Opening the dialog or changing **Detail**, **Smoothing**, **Tone curve**, **Shortest outline** or **Dark background limit**: about 2–4 seconds until the preview updates.
- Changing **Row spacing**, **Shortest vertical line** or **Random seed**: well under a second.
- Changing **Line weight**, colours, grain or **Create**: the preview simply redraws.
- Creating the layers: about 4–8 seconds for a 1920-pixel-wide image, about 12 seconds for a 6000-pixel-wide image.

## Scripting

The filter is registered as `plug-in-sonnys-dashtone` and can be called from Python or Script-Fu like any GIMP procedure. Its arguments have the same names as the settings above: `detail`, `row-spacing`, `line-weight`, `tone-curve`, `seed`, `smoothing`, `min-edge`, `min-vertical`, `dark-limit`, `output` (`group`, `flat` or `ink`), `ink-color`, `paper-color` and `grain`.

When calling it from another script, set `ink-color` and `paper-color` explicitly. GIMP 3.2 does not pass colour defaults between plug-ins; colours that arrive unset fall back to the default ink and paper.

## Developing the plug-in

Run these commands from the `sonnys-dashtone/` folder:

- `plug-in/sonnys-dashtone/` is the plug-in as it is installed. `dashtone_core.py` is the drawing engine and has no GIMP dependencies.
- `python -m unittest discover -s tests` runs the tests of the engine, the dialog's preview, layer creation and the release build with any Python 3.10+, without GIMP.
- `tools/dashtone_cli.py` runs the plug-in's engine outside GIMP, for testing (needs Pillow).
- `tools/gimp_batch_test.py` runs the plug-in inside GIMP without its window.
- `tools/gimp_layer_test.py` checks inside GIMP that hidden, transparent, locked or Screen-mode layers are redrawn like any other.
- `tools/build_release.py` builds the release zip into `dist/`.

The workflows in [`.github/workflows/`](.github/workflows/) test every change to the plug-in (`plugin-tests.yml`) and publish a release when a tag such as `v1.0.0` is pushed (`plugin-release.yml`). The steps for a release are in [RELEASING.md](RELEASING.md).

---

# Python scripts for usage without GNU Image Manipulation Program

## Setup

Needs Python 3 (tested with 3.13) and two packages, numpy and Pillow. All commands below are run from the `sonnys-dashtone-py-scripts/` folder:

```
cd sonnys-dashtone-py-scripts
pip install -r scripts/requirements.txt
```

The repository holds only the list of test images. To download them (41 images, about 30 MB, from Wikimedia Commons):

```
python scripts/fetch_cc_images.py restore
```

Each image is saved in `cc_images/` under its listed name, with its own `.LICENSE.txt`. Running the command again downloads only what is missing.

## Usage

### Processing one image

```
python scripts/sonny_filter.py input.jpg output.png
```

| Option | Default | What it does |
|---|---|---|
| `--width` | `1400` | Output width in pixels. Tiny details need more width. |
| `--row` | `5` | Spacing between scanlines, in pixels. |
| `--seed` | `7` | Random seed for dash lengths and gaps. The same seed always gives the same result. |
| `--smooth` | `3` | Smoothing passes before edge detection. Use `0` for drawings and scans. |
| `--min-edge` | 1.5% of width | Shortest edge chain kept, in pixels. `0` keeps every edge. |
| `--flat-cap` | `0.3` | Maximum tone in large, plain, dark background areas. `1` turns this off. |
| `--min-vert` | 5% of short side | Shortest vertical mark, in pixels. Shorter vertical edges become stacked horizontal ticks. `0` turns this off. |
| `--trim` | none | Crops a border before filtering, as a fraction of the size: one value for all sides, or `left,top,right,bottom`. Use it to remove mounts, sheet edges and captions from scans. |
| `--algorithm` | `v3` | Which version of the filter to run; see [Earlier versions of the filter](#earlier-versions-of-the-filter). |

### Processing a folder of images

```
python scripts/batch_filter.py cc_images cc_images_filtered/v3 --settings scripts/v3_settings.json
```

Each image becomes `<name>.png` in the output folder. Images are processed in parallel; `--jobs` sets how many at once.

The settings file gives every image, or individual images, their own options. [scripts/v3_settings.json](sonnys-dashtone-py-scripts/scripts/v3_settings.json) holds the settings used for the current results: smoothing off for drawings, and a crop for each scanned crowd drawing. Its `args` apply to every image; each rule matches part of a filename, all matching rules apply, and later rules win.

- `--only cat bridge` processes only files whose names contain one of those words.
- `--dry-run` lists each image with the options it would get.
- Options after `--` apply to every image and override the settings file, which is handy for A/B tests:

  ```
  python scripts/batch_filter.py cc_images cc_images_filtered/no-ticks --settings scripts/v3_settings.json -- --min-vert 0
  ```

### Earlier versions of the filter

The filter was developed in three rounds, and each can still be run. They give exactly the same pixels as when they were made.

| Version | What it is | Settings file |
|---|---|---|
| v1 | The first prototype: edges from brightness only, every strong edge kept, no special handling of dark backgrounds. | [v1_settings.json](sonnys-dashtone-py-scripts/scripts/v1_settings.json) |
| v2 | Adds smoothing against busy texture, colour-aware outlines, and lighter dark backgrounds. | [v2_settings.json](sonnys-dashtone-py-scripts/scripts/v2_settings.json) |
| v2 without smoothing | v2 with smoothing off, to check whether smoothing erases fine pencil lines. Used for the drawings only. | [v2_nosmooth_settings.json](sonnys-dashtone-py-scripts/scripts/v2_nosmooth_settings.json) |
| v3 | Adds short vertical edges as stacked ticks, plus per-image settings for drawings and scans. | [v3_settings.json](sonnys-dashtone-py-scripts/scripts/v3_settings.json) |

```
python scripts/batch_filter.py cc_images cc_images_filtered/v1 --settings scripts/v1_settings.json
python scripts/batch_filter.py cc_images cc_images_filtered/v2 --settings scripts/v2_settings.json
python scripts/batch_filter.py cc_images cc_images_filtered/v2_nosmooth --settings scripts/v2_nosmooth_settings.json --only _pencil
```

For a single image, use `--algorithm v1` or `--algorithm v2` with `sonny_filter.py`.

### Fetching more images

[scripts/fetch_cc_images.py](sonnys-dashtone-py-scripts/scripts/fetch_cc_images.py) searches Wikimedia Commons and downloads only images whose license allows reuse and modification (CC0, CC BY, CC BY-SA, public domain):

```
python scripts/fetch_cc_images.py search "suspension bridge" --limit 12 --thumbs cc_images_filtered/previews
python scripts/fetch_cc_images.py get "File:Example.jpg" --out cc_images --label pencil
```

Every download is recorded in `manifest.json` and `CREDITS.md` and gets its own `.LICENSE.txt`. The full text of each license used is saved in `licenses/`. Filenames start with a contrast tier and score, such as `low-12_`, and `--label` adds a tag such as `pencil` after it.

The script downloads only over https from Wikimedia and Creative Commons, and `restore` writes only plain file names into `cc_images/`, whatever `manifest.json` says. `python -m unittest discover -s tests` checks this without going online.

### Comparison sheets

Puts originals and one or more filtered versions side by side, a few images per sheet:

```
python scripts/compare_sheets.py --orig cc_images --versions cc_images_filtered/v3 cc_images_filtered/no-ticks --out cc_images_filtered/compare --rows 4
```

---

# License

Each part of the repository has its own license:

- The Python scripts in `sonnys-dashtone-py-scripts/` are released under the MIT License; see [sonnys-dashtone-py-scripts/LICENSE](sonnys-dashtone-py-scripts/LICENSE).
- The GIMP plug-in in `sonnys-dashtone/` is released under the GNU General Public License, version 3 or later; see [sonnys-dashtone/LICENSE](sonnys-dashtone/LICENSE).

The test images in `sonnys-dashtone-py-scripts/cc_images/` aren't part of the repository and aren't covered by either license. Each keeps its own license: CC0, public domain, CC BY or CC BY-SA. Authors, licenses and sources are listed in [cc_images/CREDITS.md](sonnys-dashtone-py-scripts/cc_images/CREDITS.md). Filtered versions of these images count as derivative works: for CC BY and CC BY-SA images you must credit the original author, and filtered CC BY-SA images must be shared under CC BY-SA too. The same applies to the example images in [`sonnys-dashtone/docs/images/`](sonnys-dashtone/docs/images/); each one's original is credited directly below it.
