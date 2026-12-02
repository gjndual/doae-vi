#!/usr/bin/env python3
"""16-bit Pixel HD Battle VFX, Cursor & UI Pack builder for Destiny of an Emperor (VI).nes.

Upgrades all battle & cursor graphics at 4x NES scale (32x32 px per 8x8 tile):
  - Pointing Hand Cursor (Bank 9 0x27EF0..0x27F2F, 2x2 sprite = 64x64):
    Smooth 16-bit shaded white silk glove with crimson/gold cuff & crisp outline.
  - Attack Slash / Arrow Impact (Bank 1 0x07E00..0x07E7F, 8 tiles)
  - Fire Tactic / Hoa Ke (Bank 1 0x07E80..0x07EFF, 7 active tiles)
  - Water Tactic / Thuy Ke (Bank 1 0x07F00..0x07F7F, 6 active tiles)
  - Battle HP / Soldier Gauge Bars (Bank 9 0x27E00..0x27EEF, 15 tiles)
  - Battle UI Icons (Bank 9 0x27F30..0x27FAF: |, ||, M, S, P, ., etc.)
"""

import json
import subprocess
import tempfile
from pathlib import Path

TILE_PX = 32
SHEET_COLS = 32  # 1024 px wide
SPRITE_PAL_OFF = 0x3C600

# Text & Battle BG palettes (matching build_hd_pack.py + Battle BG palettes)
BATTLE_BG_PALS = [
    "0F202111",
    "0F202B00",
    "0F201C0C",
    "0F202C27",
    "0F203817",
    "0F201027",
    "0F200F20",
    "0F200F0F",
    "0F302100",
    "0F302537",
    "0F302703",
    "0F302B1B",
    "0F302B27",
    "0F303615",
    "0F301000",
    "0F372621",
    "0F372620",
]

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

# Vivid 16-bit Pixel Art color ramps (hi, base, sh, outline) for Battle VFX:
# 1 = core/brightest, 2 = mid-glow, 3 = outer/deep tone
VFX_RAMPS = {
    "slash": {
        1: ((255, 255, 255), (242, 248, 255), (186, 214, 248), (64, 96, 152)),
        2: ((210, 238, 255), (140, 200, 255), (84, 148, 232),  (38, 72, 136)),
        3: ((136, 186, 252), (72, 128, 228),  (42, 80, 176),   (22, 42, 102)),
    },
    "fire": {
        1: ((255, 255, 224), (255, 236, 112), (248, 176, 44),  (164, 72, 16)),
        2: ((255, 206, 84),  (255, 132, 24),  (212, 74, 14),   (126, 28, 10)),
        3: ((248, 104, 40),  (210, 42, 18),   (152, 20, 12),   (86, 10, 8)),
    },
    "water": {
        1: ((255, 255, 255), (236, 250, 255), (180, 226, 255), (72, 136, 204)),
        2: ((164, 232, 255), (88, 188, 255),  (44, 138, 228),  (22, 78, 158)),
        3: ((76, 158, 248),  (28, 96, 216),   (16, 62, 164),   (10, 34, 102)),
    },
}


def _decode_tile(tb: bytes) -> list:
    g = [[0] * 8 for _ in range(8)]
    for y in range(8):
        p0, p1 = tb[y], tb[y + 8]
        for x in range(8):
            g[y][x] = ((p0 >> (7 - x)) & 1) | (((p1 >> (7 - x)) & 1) << 1)
    return g


def _scale2x(grid: list) -> list:
    h, w = len(grid), len(grid[0])
    out = [[0] * (w * 2) for _ in range(h * 2)]
    for y in range(h):
        ym = grid[y - 1] if y > 0 else None
        yp = grid[y + 1] if y + 1 < h else None
        yc = grid[y]
        for x in range(w):
            P = yc[x]
            A = ym[x] if ym else 0
            B = yc[x + 1] if x + 1 < w else 0
            C = yc[x - 1] if x > 0 else 0
            D = yp[x] if yp else 0
            out[2 * y][2 * x] = A if (C == A and C != D and A != B) else P
            out[2 * y][2 * x + 1] = B if (A == B and A != C and B != D) else P
            out[2 * y + 1][2 * x] = C if (D == C and D != B and C != A) else P
            out[2 * y + 1][2 * x + 1] = D if (B == D and B != A and D != C) else P
    return out


def _render_vfx_32(tb: bytes, kind: str) -> list:
    """Upscale 8x8 battle VFX tile -> 32x32 16-bit Pixel HD RGBA with glowing cel-shading."""
    g8 = _decode_tile(tb)
    p10 = [[0] * 10 for _ in range(10)]
    for y in range(8):
        for x in range(8):
            p10[y + 1][x + 1] = g8[y][x]
    g20 = _scale2x(p10)
    g40 = _scale2x(g20)
    g = [[g40[y + 4][x + 4] for x in range(32)] for y in range(32)]

    ramps = VFX_RAMPS[kind]
    rgba = [[(0, 0, 0, 0)] * 32 for _ in range(32)]
    for y in range(32):
        for x in range(32):
            v = g[y][x]
            if v == 0:
                continue
            hi, base, sh, _out = ramps[v]
            n = g[y - 1][x] if y > 0 else 0
            s = g[y + 1][x] if y < 31 else 0
            w = g[y][x - 1] if x > 0 else 0
            e = g[y][x + 1] if x < 31 else 0
            if n == 0 or w == 0:
                col = hi
            elif s == 0 or e == 0:
                col = sh
            else:
                col = base
            rgba[y][x] = (col[0], col[1], col[2], 255)
    return rgba


def _render_hp_bar_32(tb: bytes, pal_hex: str) -> list:
    """Render 16-bit glossy beveled HP / soldier gauge bar tile (32x32)."""
    g8 = _decode_tile(tb)
    pbytes = bytes.fromhex(pal_hex)
    # HP bars use color index 2 (plane1); fallback to starting rose-pink (0x25) if color 2 is dark/black
    c2_idx = pbytes[2] & 0x3F
    rgb = NES_PAL[c2_idx]
    lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
    if lum < 30:
        rgb = NES_PAL[0x25]  # starting battle HP rose-pink
    r, g, b = rgb
    hi = (min(255, int(r + (255 - r) * 0.48)), min(255, int(g + (255 - g) * 0.48)), min(255, int(b + (255 - b) * 0.42)))
    mid = (min(255, int(r * 1.08 + 12)), min(255, int(g * 1.08 + 12)), min(255, int(b * 1.08 + 10)))
    sh = (max(0, int(r * 0.65)), max(0, int(g * 0.65)), max(0, int(b * 0.70)))
    rim = (max(0, int(r * 0.35)), max(0, int(g * 0.35)), max(0, int(b * 0.42)))

    rgba = [[(0, 0, 0, 0)] * 32 for _ in range(32)]
    # Check active columns in g8 (rows 1..7 are filled in all 15 HP bar tiles)
    active_cols = [any(g8[ry][cx] != 0 for ry in range(8)) for cx in range(8)]
    for y in range(4, 30):
        for x in range(32):
            if not active_cols[x // 4]:
                continue
            if y in (4, 29):
                col = rim
            elif y <= 8:
                col = hi
            elif y >= 25:
                col = sh
            else:
                col = mid
            rgba[y][x] = (col[0], col[1], col[2], 255)
    return rgba


def _render_icon_32(tb: bytes, pal_hex: str) -> list:
    """Upscale 8x8 battle UI icon (|, ||, M, S, P, ., etc.) -> 32x32 crisp shaded glyph."""
    g8 = _decode_tile(tb)
    g16 = _scale2x(g8)
    g = _scale2x(g16)
    pbytes = bytes.fromhex(pal_hex)
    c1 = NES_PAL[pbytes[1] & 0x3F]
    if 0.299 * c1[0] + 0.587 * c1[1] + 0.114 * c1[2] < 30:
        c1 = (248, 248, 252)
    r, gr, b = c1
    hi = (min(255, r + 24), min(255, gr + 24), min(255, b + 24))
    sh = (max(0, int(r * 0.78)), max(0, int(gr * 0.78)), max(0, int(b * 0.84)))

    rgba = [[(0, 0, 0, 0)] * 32 for _ in range(32)]
    for y in range(32):
        for x in range(32):
            if g[y][x] == 0:
                continue
            col = hi if y < 10 else (sh if y > 22 else c1)
            rgba[y][x] = (col[0], col[1], col[2], 255)
    return rgba


PS_HAND_SCRIPT = r'''
param([string]$OutHandPng, [string]$SpecJson, [string]$OutSheetPng)
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

# 1. Paint crisp 64x64 gloved pointing hand cursor (pointing LEFT to match 0x27EF0..0x27F2F)
# Upsampled at 256x256 -> downsampled cleanly to 64x64
$hi = New-Object System.Drawing.Bitmap(256, 256, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$g = [System.Drawing.Graphics]::FromImage($hi)
$g.Clear([System.Drawing.Color]::Transparent)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias

# Silhouette matching NES 16x16 hand (x=0..15, y=2..11 -> scaled 16x inside 256x256):
# Index finger pointing left: x=14..136, y=34..78
# Thumb tucked slightly: x=104..168, y=22..52
# Palm & curled fingers: x=104..220, y=52..188
# Gold/crimson sleeve cuff on right: x=204..242, y=44..176
$ink = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(255, 28, 32, 48), 10.0)
$ink.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
$ink.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
$ink.EndCap = [System.Drawing.Drawing2D.LineCap]::Round

# Soft drop shadow
$shPath = New-Object System.Drawing.Drawing2D.GraphicsPath
$shPath.AddPolygon([System.Drawing.PointF[]]@(
    (New-Object System.Drawing.PointF(16, 62)),
    (New-Object System.Drawing.PointF(132, 52)),
    (New-Object System.Drawing.PointF(158, 36)),
    (New-Object System.Drawing.PointF(214, 48)),
    (New-Object System.Drawing.PointF(218, 174)),
    (New-Object System.Drawing.PointF(146, 196)),
    (New-Object System.Drawing.PointF(94, 178)),
    (New-Object System.Drawing.PointF(92, 100)),
    (New-Object System.Drawing.PointF(16, 92))
))
$shBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(115, 10, 14, 24))
$g.FillPath($shBrush, $shPath)

# Main glove body
$glove = New-Object System.Drawing.Drawing2D.GraphicsPath
$glove.AddPolygon([System.Drawing.PointF[]]@(
    (New-Object System.Drawing.PointF(12, 54)),
    (New-Object System.Drawing.PointF(124, 44)),
    (New-Object System.Drawing.PointF(152, 28)),
    (New-Object System.Drawing.PointF(210, 42)),
    (New-Object System.Drawing.PointF(210, 166)),
    (New-Object System.Drawing.PointF(142, 188)),
    (New-Object System.Drawing.PointF(88, 170)),
    (New-Object System.Drawing.PointF(88, 92)),
    (New-Object System.Drawing.PointF(12, 84))
))
$gBrush = New-Object System.Drawing.Drawing2D.LinearGradientBrush(
    (New-Object System.Drawing.RectangleF(10, 26, 204, 164)),
    [System.Drawing.Color]::FromArgb(255, 255, 255, 255),
    [System.Drawing.Color]::FromArgb(255, 198, 212, 232),
    75
)
$g.FillPath($gBrush, $glove)
$g.DrawPath($ink, $glove)

# Curled finger crease lines
$creasePen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(255, 110, 126, 152), 7.5)
$creasePen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
$creasePen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
$g.DrawLine($creasePen, 92, 112, 152, 112)
$g.DrawLine($creasePen, 96, 140, 148, 140)
$g.DrawLine($creasePen, 128, 52, 152, 66)

# Gold & crimson wrist cuff on right
$cuff = New-Object System.Drawing.Drawing2D.GraphicsPath
$cuff.AddRectangle((New-Object System.Drawing.RectangleF(204, 44, 34, 122)))
$cBrush = New-Object System.Drawing.Drawing2D.LinearGradientBrush(
    (New-Object System.Drawing.RectangleF(204, 44, 34, 122)),
    [System.Drawing.Color]::FromArgb(255, 255, 214, 92),
    [System.Drawing.Color]::FromArgb(255, 186, 118, 24),
    90
)
$g.FillPath($cBrush, $cuff)
$g.DrawPath($ink, $cuff)

$g.Dispose()

$hand64 = New-Object System.Drawing.Bitmap(64, 64, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$hg = [System.Drawing.Graphics]::FromImage($hand64)
$hg.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$hg.DrawImage($hi, 0, 0, 64, 64)
$hg.Dispose()
$hi.Dispose()

# 2. Assemble full battle_hd_1.png sheet from raw BGRA tiles + hand64 quadrants
$spec = Get-Content -Raw -Encoding UTF8 $SpecJson | ConvertFrom-Json
$w = [int]$spec.w; $h = [int]$spec.h
$bytes = [System.IO.File]::ReadAllBytes($spec.raw)
$bmp = New-Object System.Drawing.Bitmap($w, $h, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$rect = New-Object System.Drawing.Rectangle(0, 0, $w, $h)
$bd = $bmp.LockBits($rect, [System.Drawing.Imaging.ImageLockMode]::WriteOnly, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
[System.Runtime.InteropServices.Marshal]::Copy($bytes, 0, $bd.Scan0, $bytes.Length)
$bmp.UnlockBits($bd)

$sg = [System.Drawing.Graphics]::FromImage($bmp)
$sg.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::NearestNeighbor
foreach ($hq in $spec.handQuads) {
    $srcR = New-Object System.Drawing.Rectangle([int]$hq.sx, [int]$hq.sy, 32, 32)
    $dstR = New-Object System.Drawing.Rectangle([int]$hq.dx, [int]$hq.dy, 32, 32)
    $sg.DrawImage($hand64, $dstR, $srcR, [System.Drawing.GraphicsUnit]::Pixel)
}
$sg.Dispose()
$hand64.Dispose()
$bmp.Save($OutSheetPng, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
'''


def build_battle_hd(prg: bytes, out_dir: Path, img_start_idx: int):
    """Build Battle VFX, Hand Cursor & HP Bar HD sheet and return (sheet_names, hires_lines, stats)."""
    for old in out_dir.glob("battle_hd_*.png"):
        old.unlink()

    sprite_pals = [
        "".join(f"{b:02X}" for b in prg[SPRITE_PAL_OFF + i * 4 : SPRITE_PAL_OFF + (i + 1) * 4])
        for i in range(4)
    ]

    jobs = []  # (kind, tb, pal_hex, is_default, quad_xy_or_none)
    seen = set()
    def_assigned = set()

    def add_job(kind, tb, pal_hex, quad=None):
        key = (tb, pal_hex)
        if key in seen:
            return
        seen.add(key)
        is_def = tb not in def_assigned
        if is_def:
            def_assigned.add(tb)
        jobs.append((kind, tb, pal_hex, is_def, quad))

    # 1. Hand Cursor (Bank 9 0x27EF0..0x27F2F, 4 column-major tiles: 0=TL, 1=BL, 2=TR, 3=BR)
    for ti in range(4):
        tb = prg[0x27EF0 + ti * 16 : 0x27EF0 + (ti + 1) * 16]
        quad = ((ti // 2) * 32, (ti % 2) * 32)
        for p_hex in sprite_pals:
            add_job("hand", tb, p_hex, quad=quad)

    # 2. Battle VFX: Slash (0x07E00), Fire (0x07E80), Water (0x07F00)
    vfx_specs = [
        ("slash", 0x07E00, 8, sprite_pals),
        ("fire", 0x07E80, 8, sprite_pals),
        ("water", 0x07F00, 8, [sprite_pals[1], sprite_pals[0], sprite_pals[2], sprite_pals[3]]),
    ]
    for kind, start, count, pals in vfx_specs:
        for i in range(count):
            tb = prg[start + i * 16 : start + (i + 1) * 16]
            if tb == b"\x00" * 16:
                continue
            for p_hex in pals:
                add_job(kind, tb, p_hex)

    # 3. Battle HP / Soldier Gauge Bars (Bank 9 0x27E00..0x27EEF, 15 tiles)
    # Dynamic HP bar colors from Bank 14 $ADE8: 25 (pink), 27 (orange), 38 (yellow), 31 (sky), 21 (blue), 2A (green)
    hp_pals = [
        "0F172517",
        "0F172717",
        "0F173817",
        "0F173117",
        "0F172117",
        "0F172A17",
        "0F170F17",
        *BATTLE_BG_PALS,
    ]
    for i in range(15):
        tb = prg[0x27E00 + i * 16 : 0x27E00 + (i + 1) * 16]
        for p_hex in hp_pals:
            add_job("hp", tb, p_hex)

    # 4. Battle UI Icons (Bank 9 0x27F30..0x27FAF: |, ||, M, S, P, ., etc.)
    for i in range(8):
        tb = prg[0x27F30 + i * 16 : 0x27F30 + (i + 1) * 16]
        if tb == b"\x00" * 16:
            continue
        for p_hex in BATTLE_BG_PALS:
            add_job("icon", tb, p_hex)

    # Pack into single <=1024x1024 battle_hd_1.png
    cols = min(SHEET_COLS, len(jobs))
    rows = (len(jobs) + SHEET_COLS - 1) // SHEET_COLS
    sheet_w = cols * TILE_PX
    sheet_h = rows * TILE_PX
    buf = bytearray(sheet_w * sheet_h * 4)

    hand_quads = []
    tile_lines = []
    fname = "battle_hd_1.png"

    for idx, (kind, tb, pal_hex, is_def, quad) in enumerate(jobs):
        bx = (idx % SHEET_COLS) * TILE_PX
        by = (idx // SHEET_COLS) * TILE_PX

        if kind == "hand":
            hand_quads.append({"sx": quad[0], "sy": quad[1], "dx": bx, "dy": by})
        else:
            if kind in ("slash", "fire", "water"):
                rgba = _render_vfx_32(tb, kind)
            elif kind == "hp":
                rgba = _render_hp_bar_32(tb, pal_hex)
            else:
                rgba = _render_icon_32(tb, pal_hex)

            for sy in range(TILE_PX):
                r_row = rgba[sy]
                row_off = (by + sy) * sheet_w * 4
                for sx in range(TILE_PX):
                    r, g, b, a = r_row[sx]
                    if a == 0:
                        continue
                    p_off = row_off + (bx + sx) * 4
                    buf[p_off] = b
                    buf[p_off + 1] = g
                    buf[p_off + 2] = r
                    buf[p_off + 3] = a

        def_flag = "Y" if is_def else "N"
        tile_lines.append(f"<tile>{img_start_idx},{tb.hex().upper()},{pal_hex},{bx},{by},1,{def_flag}")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        raw_p = td_path / "battle.bgra"
        spec_p = td_path / "spec.json"
        ps_p = td_path / "render_battle.ps1"
        raw_p.write_bytes(buf)
        spec_p.write_text(
            json.dumps({"w": sheet_w, "h": sheet_h, "raw": str(raw_p), "handQuads": hand_quads}),
            encoding="utf-8",
        )
        ps_p.write_text(PS_HAND_SCRIPT, encoding="utf-8-sig")
        res = subprocess.run(
            [
                "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-File", str(ps_p),
                "-OutHandPng", str(td_path / "hand.png"),
                "-SpecJson", str(spec_p),
                "-OutSheetPng", str(out_dir / fname),
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Battle sheet build failed:\n{res.stdout}\n{res.stderr}")

    lines = [
        "# Battle VFX, Pointing Hand Cursor, HP Bars & UI Icons (4x / 32x32 per tile)",
        *tile_lines,
    ]
    stats = {
        "unique_tiles": len(def_assigned),
        "rules": len(tile_lines),
        "sheets": 1,
    }
    return [fname], lines, stats
