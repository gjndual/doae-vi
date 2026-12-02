#!/usr/bin/env python3
"""Overworld Character Pixel HD Pack builder for Destiny of an Emperor (VI).nes.

Upgrades all 66 NES overworld character models (0x00..0x29 in Bank 0 and
0x3B..0x52 in Bank 1) across all 4 overworld sprite palettes (0x3C600) to
16-bit Pixel HD (4x NES scale, 64x64 px per frame / 32x32 px per tile):
  - Clean two-stage Scale2x/EPX upscaling (16x16 -> 32x32 -> 64x64)
    preserving exact NES silhouettes, weapons, proportions, and walk cycles.
  - 4-tone 16-bit cel-shading color ramps per palette with directional rim
    highlights, seam ambient occlusion, and crisp tinted dark pixel outlines.
  - Packs all frames (6 base + 2 $C72C bit-flipped Left frames) into <=1920x1920
    RGBA sheets and emits disambiguated Mesen `hires.txt` rules.
"""

import json
import struct
import subprocess
import tempfile
from pathlib import Path

TILE_PX = 32
FRAME_PX = 64  # 2x2 NES 8x8 tiles @ 4x scale
SHEET_COLS = 30  # 1920 px wide
SHEET_ROWS = 30  # up to 900 64x64 frames per sheet (1920x1920 max)

# Bank 15 overworld sprite palettes table ($C600..$C60F, PRG 0x3C600..0x3C60F)
SPRITE_PAL_OFF = 0x3C600

# 4-tone 16-bit Pixel Art ramps per NES palette (0..3) and color index (1, 2, 3):
# (highlight, base, shadow, deep_shadow)
PIXEL_RAMPS = {
    # Pal 0: 0F 30 36 15 -> Ivory/Silver, Warm Skin, Royal Crimson
    0: {
        1: ((255, 255, 255), (238, 240, 246), (196, 202, 218), (92, 98, 124)),
        2: ((255, 232, 216), (248, 204, 182), (218, 162, 142), (132, 82, 74)),
        3: ((232, 84, 128),  (186, 32, 82),   (136, 18, 56),   (72, 10, 32)),
    },
    # Pal 1: 0F 30 27 03 -> Silver-White, Burnished Gold, Royal Indigo
    1: {
        1: ((255, 255, 255), (236, 240, 248), (188, 198, 218), (84, 96, 128)),
        2: ((255, 218, 112), (236, 162, 44),  (186, 112, 24),  (102, 54, 12)),
        3: ((112, 92, 214),  (64, 42, 166),   (40, 22, 118),   (20, 12, 62)),
    },
    # Pal 2: 0F 2B 37 06 -> Emerald Jade, Warm Peach, Rich Chestnut/Bronze
    2: {
        1: ((136, 244, 174), (66, 206, 120),  (36, 152, 82),   (16, 78, 42)),
        2: ((255, 232, 196), (246, 206, 156), (208, 158, 110), (128, 82, 50)),
        3: ((164, 62, 42),   (118, 30, 18),   (82, 16, 10),    (44, 8, 6)),
    },
    # Pal 3: 0F 29 37 14 -> Celadon/Sage, Warm Peach, Imperial Plum
    3: {
        1: ((188, 240, 104), (134, 198, 44),  (88, 146, 24),   (42, 78, 14)),
        2: ((255, 232, 196), (246, 206, 156), (208, 158, 110), (128, 82, 50)),
        3: ((196, 82, 182),  (142, 34, 128),  (98, 18, 88),    (50, 10, 46)),
    },
}


def _get_sprite_frame_tiles(prg: bytes, sid: int, frame: int) -> list:
    """Return 4 16-byte 2bpp tiles for (sid, frame) in column-major order: [TL, BL, TR, BR]."""
    bank = 0 if sid < 0x2A else 1
    loc = sid if sid < 0x2A else sid - 0x2A
    off = bank * 0x4000 + 0x0080 + loc * 384 + frame * 64
    return [prg[off + ti * 16 : off + (ti + 1) * 16] for ti in range(4)]


def _flip_tile_h(b16: bytes) -> bytes:
    """Bit-reverse each byte of a 16-byte 2bpp tile (matches ROM $C72C)."""
    return bytes(int(f"{x:08b}"[::-1], 2) for x in b16)


def _decode_frame_grid(tiles: list) -> list:
    """Decode 4 column-major 2bpp tiles [TL, BL, TR, BR] into a 16x16 color index grid."""
    grid = [[0] * 16 for _ in range(16)]
    for ti, tb in enumerate(tiles):
        bx = (ti // 2) * 8
        by = (ti % 2) * 8
        for r in range(8):
            p0, p1 = tb[r], tb[r + 8]
            for c in range(8):
                grid[by + r][bx + c] = ((p0 >> (7 - c)) & 1) | (((p1 >> (7 - c)) & 1) << 1)
    return grid


def _scale2x(grid: list) -> list:
    """Crisp Scale2x/EPX upscaling preserving pixel-art diagonals and symmetry."""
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


def _render_pixel_hd_64(grid16: list, pal_idx: int) -> list:
    """Render a 16x16 NES sprite frame to 64x64 16-bit Pixel HD RGBA rows."""
    p18 = [[0] * 18 for _ in range(18)]
    for y in range(16):
        for x in range(16):
            p18[y + 1][x + 1] = grid16[y][x]

    g36 = _scale2x(p18)
    g72 = _scale2x(g36)
    g = [[g72[y + 4][x + 4] for x in range(64)] for y in range(64)]

    ramps = PIXEL_RAMPS[pal_idx]
    rgba = [[(0, 0, 0, 0)] * 64 for _ in range(64)]

    for y in range(64):
        for x in range(64):
            v = g[y][x]
            n = g[y - 1][x] if y > 0 else 0
            s = g[y + 1][x] if y < 63 else 0
            w = g[y][x - 1] if x > 0 else 0
            e = g[y][x + 1] if x < 63 else 0

            if v == 0:
                adj = [c for c in (n, s, w, e) if c != 0]
                if adj:
                    deep = ramps[adj[0]][3]
                    rgba[y][x] = (max(10, deep[0] * 2 // 5), max(10, deep[1] * 2 // 5), max(10, deep[2] * 2 // 5), 245)
                continue

            hi, base, sh, _deep = ramps[v]
            n2 = g[y - 2][x] if y > 1 else 0
            w2 = g[y][x - 2] if x > 1 else 0
            s2 = g[y + 2][x] if y < 62 else 0
            e2 = g[y][x + 2] if x < 62 else 0

            is_tl = (n == 0 or w == 0 or n2 == 0 or w2 == 0)
            is_br = (s == 0 or e == 0 or s2 == 0 or e2 == 0)
            is_seam_br = (s != 0 and s != v) or (e != 0 and e != v)
            is_seam_tl = (n != 0 and n != v) or (w != 0 and w != v)

            if is_br and not is_tl:
                col = sh
            elif (s == 0 or e == 0) and is_tl:
                col = base
            elif is_tl and y < 44:
                col = hi if (n == 0 or w == 0) else base
            elif is_seam_br:
                col = sh
            elif is_seam_tl and y < 48:
                col = hi if (n != v and w != v) else base
            else:
                col = hi if y < 14 else (sh if y > 52 else base)

            rgba[y][x] = (col[0], col[1], col[2], 255)

    return rgba


def _save_sheets_png(sheet_buffers: list, out_dir: Path):
    """Write raw top-down BGRA buffers to true 32-bit RGBA transparent PNGs via LockBits."""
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
            raw_p = td_path / f"s_{idx}.bgra"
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
            raise RuntimeError(f"Sprite sheet PNG conversion failed:\n{res.stdout}\n{res.stderr}")


def _find_sprite_anchor(frames_dict: dict, fkey: tuple, ti: int, others: list) -> tuple:
    """Find 1 neighbor tile (ati) in the same 2x2 frame that disambiguates fkey's tile ti from others."""
    tiles = frames_dict[fkey]
    c_col, c_row = ti // 2, ti % 2
    for ati in range(4):
        if ati == ti:
            continue
        atb = tiles[ati]
        if atb == b"\x00" * 16:
            continue
        a_col, a_row = ati // 2, ati % 2
        dx = (a_col - c_col) * 8
        dy = (a_row - c_row) * 8
        conflict = False
        for o_fkey, o_ti in others:
            oc, orow = o_ti // 2, o_ti % 2
            tc, tr = oc + (a_col - c_col), orow + (a_row - c_row)
            if 0 <= tc < 2 and 0 <= tr < 2:
                if frames_dict[o_fkey][tc * 2 + tr] == atb:
                    conflict = True
                    break
        if not conflict:
            return (dx, dy, atb)
    raise RuntimeError(f"Could not disambiguate sprite tile {fkey} ti={ti}")


def build_sprites_hd(prg: bytes, data_dir: Path, out_dir: Path, img_start_idx: int):
    """Build 16-bit Pixel HD overworld sprite sheets and return (sheet_names, hires_lines, stats)."""
    for old_sheet in out_dir.glob("sprites_hd_*.png"):
        old_sheet.unlink()

    pal_list = []
    for p_idx in range(4):
        pbytes = prg[SPRITE_PAL_OFF + p_idx * 4 : SPRITE_PAL_OFF + (p_idx + 1) * 4]
        pal_list.append("".join(f"{b:02X}" for b in pbytes))

    officers = json.loads((data_dir / "officers.json").read_text(encoding="utf-8"))
    primary_pal = {}
    for o in officers:
        if o["en"] == "10UV":
            continue
        b = bytes.fromhex(o["stats_hex"])
        sid = b[3]
        pal = (b[4] >> 6) & 3
        primary_pal.setdefault(sid, pal)

    sids = list(range(0x00, 0x2A)) + list(range(0x3B, 0x53))
    frames_dict = {}
    occ = {}
    for sid in sids:
        for f in range(6):
            tiles = _get_sprite_frame_tiles(prg, sid, f)
            fkey = (sid, f, False)
            frames_dict[fkey] = tiles
            for ti, tb in enumerate(tiles):
                if tb != b"\x00" * 16:
                    occ.setdefault(tb, []).append((fkey, ti))
            if f >= 4:
                ftiles = [_flip_tile_h(tiles[ti ^ 2]) for ti in range(4)]
                ffkey = (sid, f, True)
                frames_dict[ffkey] = ftiles
                for ti, tb in enumerate(ftiles):
                    if tb != b"\x00" * 16:
                        occ.setdefault(tb, []).append((ffkey, ti))

    # Build all (sid, f, is_flip, p_idx) slots: 56 * 8 * 4 = 1792 64x64 frames (2 sheets)
    frame_order = [(0, False), (1, False), (2, False), (3, False), (4, False), (5, False), (4, True), (5, True)]
    slots = [
        (sid, f, is_flip, p_idx)
        for sid in sids
        for p_idx in range(4)
        for f, is_flip in frame_order
    ]

    per_sheet = SHEET_COLS * SHEET_ROWS
    sheet_names = []
    sheet_buffers = []
    slot_coords = {}

    # Cache rendered 64x64 RGBA by (sid, f, p_idx) and flip on demand
    for s_idx in range(0, len(slots), per_sheet):
        chunk = slots[s_idx : s_idx + per_sheet]
        sheet_num = s_idx // per_sheet + 1
        fname = f"sprites_hd_{sheet_num}.png"
        sheet_names.append(fname)
        img_idx = img_start_idx + sheet_num - 1

        rows_needed = (len(chunk) + SHEET_COLS - 1) // SHEET_COLS
        cols_needed = SHEET_COLS if len(chunk) >= SHEET_COLS else len(chunk)
        sheet_w = cols_needed * FRAME_PX
        sheet_h = rows_needed * FRAME_PX
        buf = bytearray(sheet_w * sheet_h * 4)

        for idx, (sid, f, is_flip, p_idx) in enumerate(chunk):
            col = idx % SHEET_COLS
            row = idx // SHEET_COLS
            bx = col * FRAME_PX
            by = row * FRAME_PX
            slot_coords[(sid, f, is_flip, p_idx)] = (img_idx, bx, by)

            tiles = frames_dict[(sid, f, False)]
            grid16 = _decode_frame_grid(tiles)
            if is_flip:
                grid16 = [r[::-1] for r in grid16]
            rgba = _render_pixel_hd_64(grid16, p_idx)

            for sy in range(FRAME_PX):
                r_row = rgba[sy]
                row_off = (by + sy) * sheet_w * 4
                for sx in range(FRAME_PX):
                    r, g, b, a = r_row[sx]
                    if a == 0:
                        continue
                    p_off = row_off + (bx + sx) * 4
                    buf[p_off] = b
                    buf[p_off + 1] = g
                    buf[p_off + 2] = r
                    buf[p_off + 3] = a

        sheet_buffers.append((fname, sheet_w, sheet_h, buf))

    _save_sheets_png(sheet_buffers, out_dir)

    cond_defs = {}
    cond_lines = []
    cond_tile_lines = []
    cond_fallback_lines = []
    uncond_tile_lines = []
    fallback_emitted = set()
    cond_rules = 0
    uncond_rules = 0

    for sid in sids:
        def_pal_idx = primary_pal.get(sid, 2)
        for f, is_flip in frame_order:
            fkey = (sid, f, is_flip)
            tiles = frames_dict[fkey]

            for ti, tb in enumerate(tiles):
                if tb == b"\x00" * 16:
                    continue
                tb_hex = tb.hex().upper()
                col, row = ti // 2, ti % 2
                others = [(ofk, oti) for (ofk, oti) in occ[tb] if not (ofk == fkey and oti == ti)]

                if not others:
                    for p_idx, pal_hex in enumerate(pal_list):
                        img_idx, base_x, base_y = slot_coords[(sid, f, is_flip, p_idx)]
                        tx = base_x + col * TILE_PX
                        ty = base_y + row * TILE_PX
                        is_def = "Y" if p_idx == def_pal_idx else "N"
                        uncond_tile_lines.append(f"<tile>{img_idx},{tb_hex},{pal_hex},{tx},{ty},1,{is_def}")
                        uncond_rules += 1
                else:
                    dx, dy, anchor_tb = _find_sprite_anchor(frames_dict, fkey, ti, others)
                    anchor_hex = anchor_tb.hex().upper()
                    for p_idx, pal_hex in enumerate(pal_list):
                        img_idx, base_x, base_y = slot_coords[(sid, f, is_flip, p_idx)]
                        tx = base_x + col * TILE_PX
                        ty = base_y + row * TILE_PX
                        ckey = (dx, dy, anchor_hex, pal_hex)
                        if ckey not in cond_defs:
                            cname = f"sp_{len(cond_defs):04d}"
                            cond_defs[ckey] = cname
                            cond_lines.append(f"<condition>{cname},tileNearby,{dx},{dy},{anchor_hex},{pal_hex}")
                        cname = cond_defs[ckey]
                        cond_tile_lines.append(f"[{cname}]<tile>{img_idx},{tb_hex},{pal_hex},{tx},{ty},1,N")
                        cond_rules += 1

                        if (tb_hex, pal_hex) not in fallback_emitted:
                            fallback_emitted.add((tb_hex, pal_hex))
                            is_def = "Y" if p_idx == def_pal_idx else "N"
                            cond_fallback_lines.append(f"<tile>{img_idx},{tb_hex},{pal_hex},{tx},{ty},1,{is_def}")
                            cond_rules += 1

    lines = [
        "# Overworld Character 16-bit Pixel HD Sprites (64x64 / 2x2 tiles @ 4x scale)",
        *cond_lines,
        "",
        *cond_tile_lines,
        "",
        *cond_fallback_lines,
        "",
        *uncond_tile_lines,
    ]
    stats = {
        "models": len(sids),
        "sheets": len(sheet_names),
        "conditions": len(cond_defs),
        "cond_rules": cond_rules,
        "uncond_rules": uncond_rules,
    }
    return sheet_names, lines, stats
