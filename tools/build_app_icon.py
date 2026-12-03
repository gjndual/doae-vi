#!/usr/bin/env python3
"""Build the Android launcher icon from an ORIGINAL (non-HD) NES portrait.

The 8x8 CHR tile data of every portrait is stored in the HD Pack hires.txt
(<tile>img,TILEDATA,PALETTE,x,y,...). This script rebuilds the 48x48 native
portrait of one officer from those tiles + its NES palette, then writes:

  res/mipmap-<dpi>/ic_launcher.png             (48dp legacy icon)
  res/mipmap-<dpi>/ic_launcher_foreground.png  (108dp adaptive foreground)
  res/mipmap-anydpi-v26/ic_launcher.xml        (adaptive icon, Android 8+)

Usage: python tools/build_app_icon.py [--officer "Liu Bei"]
"""
import argparse
import pathlib

from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
HIRES = ROOT / "hdpack" / "Destiny of an Emperor (VI)" / "hires.txt"
RES = ROOT / "android" / "app" / "src" / "main" / "res"

GRID = 6          # portrait = 6x6 NES tiles (48x48 px)
HD_TILE = 32      # tile size inside the 4x HD sheets
SLOT = GRID * HD_TILE

DENSITIES = {"mdpi": 1.0, "hdpi": 1.5, "xhdpi": 2.0, "xxhdpi": 3.0, "xxxhdpi": 4.0}

# Standard 2C02 NES palette (64 entries)
NES = [
    (84, 84, 84), (0, 30, 116), (8, 16, 144), (48, 0, 136), (68, 0, 100), (92, 0, 48), (84, 4, 0), (60, 24, 0),
    (32, 42, 0), (8, 58, 0), (0, 64, 0), (0, 60, 0), (0, 50, 60), (0, 0, 0), (0, 0, 0), (0, 0, 0),
    (152, 150, 152), (8, 76, 196), (48, 50, 236), (92, 30, 228), (136, 20, 176), (160, 20, 100), (152, 34, 32), (120, 60, 0),
    (84, 90, 0), (40, 114, 0), (8, 124, 0), (0, 118, 40), (0, 102, 120), (0, 0, 0), (0, 0, 0), (0, 0, 0),
    (236, 238, 236), (76, 154, 236), (120, 124, 236), (176, 98, 236), (228, 84, 236), (236, 88, 180), (236, 106, 100), (212, 136, 32),
    (160, 170, 0), (116, 196, 0), (76, 208, 32), (56, 204, 108), (56, 180, 204), (60, 60, 60), (0, 0, 0), (0, 0, 0),
    (236, 238, 236), (168, 204, 236), (188, 188, 236), (212, 178, 236), (236, 174, 236), (236, 174, 212), (236, 180, 176), (228, 196, 144),
    (204, 210, 120), (180, 222, 120), (168, 226, 144), (152, 226, 180), (160, 214, 228), (160, 162, 160), (0, 0, 0), (0, 0, 0),
]

ADAPTIVE_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@android:color/black" />
    <foreground android:drawable="@mipmap/ic_launcher_foreground" />
</adaptive-icon>
"""


def _tile_fields(line: str) -> list:
    return line.split("<tile>", 1)[1].split(",")


def build_portrait(officer: str) -> Image.Image:
    lines = HIRES.read_text(encoding="utf-8").splitlines()

    marker = f"# Portrait: {officer} [N]"
    try:
        start = next(i for i, l in enumerate(lines) if l.startswith(marker))
    except StopIteration:
        raise SystemExit(f"[ICON] Portrait '{officer}' not found in {HIRES}")

    pal_hex = lines[start].split("pal=", 1)[1].strip()
    first = next(l for l in lines[start + 1:] if "<tile>" in l)
    f = _tile_fields(first)
    img_idx, tx, ty = f[0], int(f[3]), int(f[4])
    base_x, base_y = tx - tx % SLOT, ty - ty % SLOT

    grid = {}
    for l in lines:
        if "<tile>" not in l:
            continue
        g = _tile_fields(l)
        if g[0] != img_idx or g[2] != pal_hex:
            continue
        x, y = int(g[3]), int(g[4])
        if base_x <= x < base_x + SLOT and base_y <= y < base_y + SLOT:
            grid[((y - base_y) // HD_TILE, (x - base_x) // HD_TILE)] = bytes.fromhex(g[1])

    missing = [(r, c) for r in range(GRID) for c in range(GRID) if (r, c) not in grid]
    if missing:
        raise SystemExit(f"[ICON] '{officer}' missing tiles: {missing}")

    pal = [NES[int(pal_hex[i:i + 2], 16)] for i in range(0, 8, 2)]
    im = Image.new("RGBA", (GRID * 8, GRID * 8), pal[0] + (255,))
    for (r, c), tb in grid.items():
        for yy in range(8):
            lo, hi = tb[yy], tb[yy + 8]
            for xx in range(8):
                bit = 7 - xx
                v = ((lo >> bit) & 1) | (((hi >> bit) & 1) << 1)
                im.putpixel((c * 8 + xx, r * 8 + yy), pal[v] + (255,))

    print(f"[ICON] {officer}: img={img_idx} slot=({base_x},{base_y}) pal={pal_hex}")
    return im


def write_icons(portrait: Image.Image) -> None:
    for name, k in DENSITIES.items():
        d = RES / f"mipmap-{name}"
        d.mkdir(parents=True, exist_ok=True)
        s = round(48 * k)
        portrait.resize((s, s), Image.NEAREST).save(d / "ic_launcher.png", optimize=True)
        fg = round(108 * k)
        portrait.resize((fg, fg), Image.NEAREST).save(d / "ic_launcher_foreground.png", optimize=True)
        print(f"[ICON] {d.name}: {s}px / foreground {fg}px")

    a = RES / "mipmap-anydpi-v26"
    a.mkdir(parents=True, exist_ok=True)
    (a / "ic_launcher.xml").write_text(ADAPTIVE_XML, encoding="utf-8")
    print(f"[ICON] {a / 'ic_launcher.xml'}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--officer", default="Liu Bei", help='Name as in "# Portrait: <name> [N]"')
    args = ap.parse_args()
    write_icons(build_portrait(args.officer))


if __name__ == "__main__":
    main()
