#!/usr/bin/env python3
"""16-bit Pixel HD Background & Scenery Pack builder for Destiny of an Emperor (VI).nes.

Upgrades all 7 Bank 4 BG tilesets (PRG 0x10000..0x137FF: World Map, Interiors,
Caves, Palaces, Camps, Towns/Houses/Trees/Bricks, Ruined Towns) plus all 8
animated water frames (PRG 0x3DE12..0x3DE21 rotated per $DDD0..$DE11) to
4x NES scale (32x32 px per 8x8 tile):
  - Clean two-stage Scale2x/EPX upscaling with edge-clamping for seamless
    multi-tile castles/roofs/houses and periodic 3x3 wrapping for water/patterns.
  - Subtle 16-bit pixel-art relief bevels (applied only on solid structures,
    avoiding high-contrast noise on 1px sand/foliage dithering).
  - Exact per-tileset BG palettes read from Bank 15 ($C6B2/$C6C2).
  - Skips trivial solid tiles (0x00..00, 0xFF..FF, etc.) so UI boxes, text,
    and portrait borders remain completely untouched.
"""

import json
import subprocess
import tempfile
from pathlib import Path

TILE_PX = 32
SHEET_COLS = 60  # 1920 px wide
SHEET_ROWS = 60  # up to 3600 32x32 tiles per sheet (1920x1920 max)

BANK4_OFF = 0x10000
TILESET_COUNT = 7
TILES_PER_SET = 127  # $DEF0 uploads 0x7F (127) tiles to PPU $1800..$1FEF; tile 127 ($1FF0) is animated water

WATER_TILE_OFF = 0x3DE12
PAL_PTR_LO = 0x3C6B2
PAL_PTR_HI = 0x3C6C2

# Standard NES 2C02 Master Palette (64 RGB colors, 0x00..0x3F)
NES_PAL = [
    (84,84,84),    (0,30,116),    (8,16,144),    (48,0,136),    (68,0,100),    (92,0,48),     (84,4,0),      (60,24,0),
    (32,42,0),     (8,58,0),      (0,64,0),      (0,60,0),      (0,50,60),     (0,0,0),       (0,0,0),       (0,0,0),
    (152,150,152), (8,76,196),    (48,50,236),   (92,30,228),   (136,20,176),  (160,20,100),  (152,34,32),   (120,60,0),
    (84,90,0),     (40,114,0),    (8,124,0),     (0,118,40),    (0,102,120),   (0,0,0),       (0,0,0),       (0,0,0),
    (236,238,236), (76,154,236),  (120,124,236), (176,98,236),  (228,84,236),  (236,88,180),  (236,106,100), (212,136,32),
    (160,170,0),   (116,196,0),   (76,208,32),   (56,204,108),  (56,180,204),  (60,60,60),    (0,0,0),       (0,0,0),
    (236,238,236), (168,204,236), (188,188,236), (212,178,236), (236,174,236), (236,174,212), (236,180,176), (228,196,144),
    (204,210,120), (180,222,120), (168,226,144), (152,226,180), (160,214,228), (160,162,160), (0,0,0),       (0,0,0),
]

TRIVIAL_TILES = {
    b"\x00" * 16,
    b"\xff" * 16,
    b"\xff" * 8 + b"\x00" * 8,
    b"\x00" * 8 + b"\xff" * 8,
}


def _clamp_rgb(r, g, b):
    return (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))


def _make_bg_ramp(rgb: tuple) -> tuple:
    """Create bright, vibrant 16-bit (highlight, base, shadow) tones from an NES RGB color."""
    r, g, b = rgb
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    if lum < 12:
        return ((24, 24, 32), (6, 6, 10), (2, 2, 6))
    # Lift midtones/brights (~15-20%) to match vibrant Mesen CXA/Smooth output without clipping
    br = min(255, int(r * 1.12 + 16))
    bg = min(255, int(g * 1.12 + 16))
    bb = min(255, int(b * 1.12 + 14))
    base = (br, bg, bb)
    hi = _clamp_rgb(br + (255 - br) * 0.32, bg + (255 - bg) * 0.30, bb + (255 - bb) * 0.26)
    sh = _clamp_rgb(br * 0.87, bg * 0.87, bb * 0.90 + 4)
    return (hi, base, sh)


def _decode_tile(tb: bytes) -> list:
    g = [[0] * 8 for _ in range(8)]
    for y in range(8):
        p0, p1 = tb[y], tb[y + 8]
        for x in range(8):
            g[y][x] = ((p0 >> (7 - x)) & 1) | (((p1 >> (7 - x)) & 1) << 1)
    return g


def _scale2x(grid: list, wrap: bool = False) -> list:
    h, w = len(grid), len(grid[0])
    out = [[0] * (w * 2) for _ in range(h * 2)]
    for y in range(h):
        ym = grid[(y - 1) % h] if wrap else grid[max(0, y - 1)]
        yp = grid[(y + 1) % h] if wrap else grid[min(h - 1, y + 1)]
        yc = grid[y]
        for x in range(w):
            P = yc[x]
            A = ym[x]
            B = yc[(x + 1) % w] if wrap else yc[min(w - 1, x + 1)]
            C = yc[(x - 1) % w] if wrap else yc[max(0, x - 1)]
            D = yp[x]
            out[2 * y][2 * x] = A if (C == A and C != D and A != B) else P
            out[2 * y][2 * x + 1] = B if (A == B and A != C and B != D) else P
            out[2 * y + 1][2 * x] = C if (D == C and D != B and C != A) else P
            out[2 * y + 1][2 * x + 1] = D if (B == D and B != A and D != C) else P
    return out


def _is_periodic_texture(g8: list) -> bool:
    """Detect sparse repeating floor/sand/foliage dot patterns so wrapping preserves seam spacing."""
    counts = [0, 0, 0, 0]
    transitions = 0
    for y in range(8):
        for x in range(8):
            v = g8[y][x]
            counts[v] += 1
            if g8[y][(x + 1) % 8] != v:
                transitions += 1
            if g8[(y + 1) % 8][x] != v:
                transitions += 1
    # High transition count with one dominant background (>= 44/64 px) indicates repeating ground/sand/grass
    return max(counts) >= 44 and transitions >= 28


def _render_bg_tile_32(tb: bytes, pal_hex: str, force_wrap: bool = False) -> list:
    """Upscale 8x8 BG tile -> 32x32 16-bit Pixel HD RGBA rows."""
    g8 = _decode_tile(tb)
    wrap = force_wrap or _is_periodic_texture(g8)

    if wrap:
        g24 = [[g8[y % 8][x % 8] for x in range(24)] for y in range(24)]
        g48 = _scale2x(g24, wrap=True)
        g96 = _scale2x(g48, wrap=True)
        g = [[g96[32 + y][32 + x] for x in range(32)] for y in range(32)]
    else:
        g16 = _scale2x(g8, wrap=False)
        g = _scale2x(g16, wrap=False)

    pbytes = bytes.fromhex(pal_hex)
    ramps = [_make_bg_ramp(NES_PAL[b & 0x3F]) for b in pbytes]
    lums = [
        0.299 * NES_PAL[b & 0x3F][0] + 0.587 * NES_PAL[b & 0x3F][1] + 0.114 * NES_PAL[b & 0x3F][2]
        for b in pbytes
    ]

    def at(y, x):
        if wrap:
            return g[y % 32][x % 32]
        return g[max(0, min(31, y))][max(0, min(31, x))]

    rgba = [[(0, 0, 0, 255)] * 32 for _ in range(32)]
    for y in range(32):
        for x in range(32):
            v = g[y][x]
            hi, base, sh = ramps[v]
            lv = lums[v]
            n = at(y - 1, x)
            s = at(y + 1, x)
            w = at(y, x - 1)
            e = at(y, x + 1)

            # Only bevel solid regions (at least 2px thick opposite the lit/shaded edge)
            # so 1px sand/grass/foliage dithering stays smooth and clean!
            col = base
            if (n != v and lums[n] < lv - 18 and s == v) or (w != v and lums[w] < lv - 18 and e == v):
                col = hi
            elif (s != v and lums[s] < lv - 18 and n == v) or (e != v and lums[e] < lv - 18 and w == v):
                col = sh
            elif n != v and lums[n] > lv + 28 and s == v and lv > 12:
                col = sh
            rgba[y][x] = (col[0], col[1], col[2], 255)
    return rgba


def _read_tileset_palettes(prg: bytes) -> dict:
    """Read exact 4-palette sets for TS0..TS6 from Bank 15 $C6B2/$C6C2."""
    pal_sets = {}
    for ts in range(TILESET_COUNT):
        lo = prg[PAL_PTR_LO + ts]
        hi = prg[PAL_PTR_HI + ts]
        addr = lo | (hi << 8)
        off = 0x3C000 + (addr - 0xC000)
        end = prg.find(b"\xff", off)
        chunk = prg[off:end]
        if chunk[0] == 0x00:
            pals = [chunk[1 + i * 4 : 1 + (i + 1) * 4].hex().upper() for i in range(4)]
        else:
            pals = ["0F" + chunk[1:4].hex().upper()] + [
                chunk[4 + i * 4 : 4 + (i + 1) * 4].hex().upper()
                for i in range((len(chunk) - 4) // 4)
            ]
        pal_sets[ts] = pals
    return pal_sets


def _get_animated_water_tiles(prg: bytes) -> list:
    """Return all 8 horizontal wave frames of water tile $DE12 (matching $DDD0..$DE11)."""
    base = prg[WATER_TILE_OFF : WATER_TILE_OFF + 16]
    frames = []
    for f in range(8):
        wt = bytearray(16)
        for y in range(16):
            b = base[y]
            # $DDDD executes LSR $F2 x3 -> bit 2 (y & 4) selects ROL vs ROR per 4-row half-plane!
            if y & 4:
                wt[y] = ((b << f) | (b >> (8 - f))) & 0xFF
            else:
                wt[y] = ((b >> f) | (b << (8 - f))) & 0xFF
        frames.append(bytes(wt))
    return frames


def _save_sheets_png(sheet_buffers: list, out_dir: Path):
    """Write raw top-down BGRA buffers to RGBA PNGs via LockBits."""
    ps_script = r'''
param([string]$SpecJson)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing
$spec = Get-Content -Raw -Encoding UTF8 $SpecJson | ConvertFrom-Json
foreach ($sh in $spec.sheets) {
    $w = [int]$sh.w; $h = [int]$sh.h
    $bytes = [System.IO.File]::ReadAllBytes($sh.raw)
    $bmp = New-Object System.Drawing.Bitmap($w, $h, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $rect = New-Object System.Drawing.Rectangle(0, 0, $w, $h)
    $bd = $bmp.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::WriteOnly, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    [System.Runtime.InteropServices.Marshal]::Copy($bytes, 0, $bd.Scan0, $bytes.Length)
    $bmp.UnlockBits($bd)
    $bmp.Save($sh.out, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}
'''
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        spec_sheets = []
        for idx, (fname, w, h, buf) in enumerate(sheet_buffers):
            raw_p = td_path / f"bg_{idx}.bgra"
            raw_p.write_bytes(buf)
            spec_sheets.append({"w": w, "h": h, "raw": str(raw_p), "out": str(out_dir / fname)})
        spec_p = td_path / "spec.json"
        ps_p = td_path / "conv.ps1"
        spec_p.write_text(json.dumps({"sheets": spec_sheets}), encoding="utf-8")
        ps_p.write_text(ps_script, encoding="utf-8-sig")
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_p), "-SpecJson", str(spec_p)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"BG sheet PNG conversion failed:\n{res.stdout}\n{res.stderr}")


def build_bg_hd(prg: bytes, out_dir: Path, img_start_idx: int):
    """Build 16-bit Pixel HD BG scenery sheets and return (sheet_names, hires_lines, stats)."""
    for old_sheet in out_dir.glob("bg_hd_*.png"):
        old_sheet.unlink()

    pal_sets = _read_tileset_palettes(prg)
    water_tiles = _get_animated_water_tiles(prg)

    # Deduplicate (tb, pal_hex) slots across TS0..TS6, plus track which pal_hex gets defaultTile=Y per tb
    jobs = []  # (tb, pal_hex, is_water, is_default)
    seen_pairs = set()
    default_assigned = set()

    # 1. Animated water frames across all water/BG3 palettes used in the game
    water_pals = ["0F202111", "0F201C0C", "0F202C27", "0F203817", "0F202B00", "0F201027"]
    for wt in water_tiles:
        for p_idx, pal_hex in enumerate(water_pals):
            key = (wt, pal_hex)
            if key not in seen_pairs:
                seen_pairs.add(key)
                is_def = wt not in default_assigned
                if is_def:
                    default_assigned.add(wt)
                jobs.append((wt, pal_hex, True, is_def))

    # 2. All patterned tiles in TS0..TS6 paired with their tileset's 4 palettes
    for ts in range(TILESET_COUNT):
        base = BANK4_OFF + ts * 0x800
        pals = pal_sets[ts]
        for tid in range(TILES_PER_SET):
            tb = prg[base + tid * 16 : base + (tid + 1) * 16]
            if tb in TRIVIAL_TILES:
                continue
            for pal_hex in pals:
                key = (tb, pal_hex)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    is_def = tb not in default_assigned
                    if is_def:
                        default_assigned.add(tb)
                    jobs.append((tb, pal_hex, False, is_def))

    per_sheet = SHEET_COLS * SHEET_ROWS
    sheet_names = []
    sheet_buffers = []
    tile_lines = []

    for s_idx in range(0, len(jobs), per_sheet):
        chunk = jobs[s_idx : s_idx + per_sheet]
        sheet_num = s_idx // per_sheet + 1
        fname = f"bg_hd_{sheet_num}.png"
        sheet_names.append(fname)
        img_idx = img_start_idx + sheet_num - 1

        rows_needed = (len(chunk) + SHEET_COLS - 1) // SHEET_COLS
        cols_needed = SHEET_COLS if len(chunk) >= SHEET_COLS else len(chunk)
        sheet_w = cols_needed * TILE_PX
        sheet_h = rows_needed * TILE_PX
        buf = bytearray(sheet_w * sheet_h * 4)

        for idx, (tb, pal_hex, is_water, is_def) in enumerate(chunk):
            col = idx % SHEET_COLS
            row = idx // SHEET_COLS
            bx = col * TILE_PX
            by = row * TILE_PX

            rgba = _render_bg_tile_32(tb, pal_hex, force_wrap=is_water)
            for sy in range(TILE_PX):
                r_row = rgba[sy]
                row_off = (by + sy) * sheet_w * 4
                for sx in range(TILE_PX):
                    r, g, b, a = r_row[sx]
                    p_off = row_off + (bx + sx) * 4
                    buf[p_off] = b
                    buf[p_off + 1] = g
                    buf[p_off + 2] = r
                    buf[p_off + 3] = a

            def_flag = "Y" if is_def else "N"
            tile_lines.append(f"<tile>{img_idx},{tb.hex().upper()},{pal_hex},{bx},{by},1,{def_flag}")

        sheet_buffers.append((fname, sheet_w, sheet_h, buf))

    _save_sheets_png(sheet_buffers, out_dir)

    lines = [
        "# Background & Scenery 16-bit Pixel HD Tiles (Castles, Towns, Trees, Terrain, Animated Water @ 4x)",
        *tile_lines,
    ]
    stats = {
        "unique_tiles": len(default_assigned),
        "rules": len(tile_lines),
        "sheets": len(sheet_names),
        "water_frames": len(water_tiles),
    }
    return sheet_names, lines, stats
