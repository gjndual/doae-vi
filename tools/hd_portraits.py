#!/usr/bin/env python3
"""Portrait HD Pack builder for Destiny of an Emperor (VI).nes.

Uses official 256x256 Koei Romance of the Three Kingdoms XI portraits from
data/portraits_rtk11/, downscales cleanly to 192x192 (4x NES scale, 6x6 tiles),
packs normal + horizontally-flipped variants into <=1920x1920 RGBA sprite
sheets, and generates disambiguated Mesen `hires.txt` rules for all 184
active portraits (368 normal+flipped variants).
"""

import json
import subprocess
import tempfile
from pathlib import Path

PORTRAIT_GRID = 6  # 6x6 NES 8x8 tiles (48x48 native -> 192x192 at 4x)
TILE_PX = 32
PORTRAIT_PX = PORTRAIT_GRID * TILE_PX  # 192
SHEET_COLS = 10  # 1920 px wide
SHEET_ROWS = 10  # up to 100 portraits per sheet (1920x1920 max)

# Accent byte table at Bank 15 $D0FD..$D106 (PRG 0x3D0FD..0x3D106)
PALETTE_ACCENT_OFF = 0x3D0FD

PS_PACK_SCRIPT = r'''
param(
    [string]$SpecJson
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

$spec = Get-Content -Raw -Encoding UTF8 $SpecJson | ConvertFrom-Json
$px = [int]$spec.portraitPx
$srcCache = @{}

foreach ($sheet in $spec.sheets) {
    $bmp = New-Object System.Drawing.Bitmap([int]$sheet.width, [int]$sheet.height, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.Clear([System.Drawing.Color]::Transparent)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::HighQuality
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality

    foreach ($slot in $sheet.slots) {
        if (-not $srcCache.ContainsKey($slot.src)) {
            $orig = [System.Drawing.Bitmap]::FromFile($slot.src)
            $flipped = $orig.Clone()
            $flipped.RotateFlip([System.Drawing.RotateFlipType]::RotateNoneFlipX)
            $srcCache[$slot.src] = @{ normal = $orig; flipped = $flipped }
        }
        $imgObj = if ([bool]$slot.flip) { $srcCache[$slot.src].flipped } else { $srcCache[$slot.src].normal }
        $dstRect = New-Object System.Drawing.Rectangle([int]$slot.x, [int]$slot.y, $px, $px)
        $srcRect = New-Object System.Drawing.Rectangle(0, 0, $imgObj.Width, $imgObj.Height)
        $g.DrawImage($imgObj, $dstRect, $srcRect, [System.Drawing.GraphicsUnit]::Pixel)
    }
    $g.Dispose()
    $bmp.Save($sheet.out, [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}

foreach ($pair in $srcCache.Values) {
    $pair.normal.Dispose()
    $pair.flipped.Dispose()
}
'''


def _get_strip_tiles(prg: bytes, piece_id: int) -> list:
    bank = 2 if piece_id < 0x80 else 3
    idx = piece_id & 0x7F
    base = bank * 0x4000 + 0x0800 + idx * 0x60
    return [prg[base + t * 16 : base + (t + 1) * 16] for t in range(6)]


def _flip_tile_h(b16: bytes) -> bytes:
    """Bit-reverse each byte of a 16-byte 2bpp tile (matches ROM $D084)."""
    return bytes(int(f"{x:08b}"[::-1], 2) for x in b16)


def _is_trivial_tile(tb: bytes) -> bool:
    return tb == b"\x00" * 16 or tb == b"\xff" * 16


def _resolve_portrait_visuals(officers: list, rtk_index: list) -> list:
    """Map every active ROM (pieces, pal) portrait to its RTK XI image file."""
    by_key = {(tuple(item["pieces"]), item["pal"]): item for item in rtk_index}

    rom_portraits = {}
    for o in officers:
        if o["en"] == "10UV":
            continue
        b = bytes.fromhex(o["stats_hex"])
        pieces = tuple(b[10:16])
        pal = b[16] & 0x0F
        if pal == 0:
            continue
        rom_portraits.setdefault((pieces, pal), []).append(o["en"])

    resolved = []
    for (pieces, pal), names in sorted(rom_portraits.items(), key=lambda kv: kv[1][0]):
        if (pieces, pal) not in by_key:
            raise RuntimeError(f"Missing RTK11 portrait mapping for {names}: {[hex(x) for x in pieces]} pal={pal}")
        item = by_key[(pieces, pal)]
        resolved.append({
            "pieces": pieces,
            "pal": pal,
            "names": names,
            "label": item["label"],
            "file": item["file"],
        })
    return resolved


def _pack_sheets(resolved: list, portraits_dir: Path, out_dir: Path, img_start_idx: int):
    """Deduplicate (file, is_flipped) slots and pack into <=1920x1920 PNG sheets."""
    for old_sheet in out_dir.glob("portraits_hd_*.png"):
        old_sheet.unlink()

    unique_slots = []
    seen = set()
    for entry in resolved:
        for is_flip in (False, True):
            sk = (entry["file"], is_flip)
            if sk not in seen:
                seen.add(sk)
                unique_slots.append(sk)

    per_sheet = SHEET_COLS * SHEET_ROWS
    sheet_names = []
    slot_coords = {}
    spec_sheets = []

    for s_idx in range(0, len(unique_slots), per_sheet):
        chunk = unique_slots[s_idx : s_idx + per_sheet]
        sheet_num = s_idx // per_sheet + 1
        fname = f"portraits_hd_{sheet_num}.png"
        sheet_names.append(fname)
        img_idx = img_start_idx + sheet_num - 1

        rows_needed = (len(chunk) + SHEET_COLS - 1) // SHEET_COLS
        cols_needed = SHEET_COLS if len(chunk) >= SHEET_COLS else len(chunk)
        sheet_w = cols_needed * PORTRAIT_PX
        sheet_h = rows_needed * PORTRAIT_PX

        ps_slots = []
        for idx, (src_file, is_flip) in enumerate(chunk):
            col = idx % SHEET_COLS
            row = idx // SHEET_COLS
            x = col * PORTRAIT_PX
            y = row * PORTRAIT_PX
            slot_coords[(src_file, is_flip)] = (img_idx, x, y)
            ps_slots.append({
                "src": str(portraits_dir / src_file),
                "flip": is_flip,
                "x": x,
                "y": y,
            })

        spec_sheets.append({
            "out": str(out_dir / fname),
            "width": sheet_w,
            "height": sheet_h,
            "slots": ps_slots,
        })

    spec = {"portraitPx": PORTRAIT_PX, "sheets": spec_sheets}
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        spec_path = td_path / "pack_spec.json"
        ps_path = td_path / "pack.ps1"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        ps_path.write_text(PS_PACK_SCRIPT, encoding="utf-8-sig")
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_path), "-SpecJson", str(spec_path)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"Portrait sheet pack failed:\n{res.stdout}\n{res.stderr}")

    return sheet_names, slot_coords


def _find_disambiguating_anchors(vlist: list, vi: int, r: int, c: int, others: list) -> list:
    """Find 1 or 2 non-trivial (ar, ac) neighbor anchors in vlist[vi] eliminating all `others`."""
    grid = vlist[vi]["grid"]
    for ar in range(PORTRAIT_GRID):
        for ac in range(PORTRAIT_GRID):
            if ar == r and ac == c:
                continue
            atb = grid[ar][ac]
            if _is_trivial_tile(atb):
                continue
            dr, dc = ar - r, ac - c
            if all(
                not (0 <= orow + dr < PORTRAIT_GRID and 0 <= ocol + dc < PORTRAIT_GRID and vlist[ovi]["grid"][orow + dr][ocol + dc] == atb)
                for ovi, orow, ocol in others
            ):
                return [(ar, ac)]

    cands = []
    for ar in range(PORTRAIT_GRID):
        for ac in range(PORTRAIT_GRID):
            if ar == r and ac == c:
                continue
            atb = grid[ar][ac]
            if _is_trivial_tile(atb):
                continue
            dr, dc = ar - r, ac - c
            rem = {
                idx_o
                for idx_o, (ovi, orow, ocol) in enumerate(others)
                if 0 <= orow + dr < PORTRAIT_GRID and 0 <= ocol + dc < PORTRAIT_GRID and vlist[ovi]["grid"][orow + dr][ocol + dc] == atb
            }
            cands.append((len(rem), ar, ac, rem))
    cands.sort(key=lambda x: x[0])

    for _, ar1, ac1, rem1 in cands[:15]:
        for _, ar2, ac2, rem2 in cands[:25]:
            if (ar1, ac1) == (ar2, ac2):
                continue
            if not (rem1 & rem2):
                return [(ar1, ac1), (ar2, ac2)]

    raise RuntimeError(f"Could not disambiguate portrait tile at ({r},{c}) for {vlist[vi]['label']}")


def build_portraits_hd(prg: bytes, data_dir: Path, out_dir: Path, img_start_idx: int = 1):
    """Build RTK XI portrait sprite sheets and return (sheet_names, hires_lines, stats)."""
    officers = json.loads((data_dir / "officers.json").read_text(encoding="utf-8"))
    portraits_dir = data_dir / "portraits_rtk11"
    rtk_index = json.loads((portraits_dir / "index.json").read_text(encoding="utf-8"))
    accents = list(prg[PALETTE_ACCENT_OFF : PALETTE_ACCENT_OFF + 10])

    resolved = _resolve_portrait_visuals(officers, rtk_index)
    sheet_names, slot_coords = _pack_sheets(resolved, portraits_dir, out_dir, img_start_idx)

    by_pal = {}
    for entry in resolved:
        pal = entry["pal"]
        grid_n = [_get_strip_tiles(prg, p) for p in entry["pieces"]]
        grid_f = [[_flip_tile_h(t) for t in reversed(row)] for row in grid_n]
        for is_flip, grid in ((False, grid_n), (True, grid_f)):
            sk = (entry["file"], is_flip)
            by_pal.setdefault(pal, []).append({
                "label": entry["label"],
                "flip": is_flip,
                "grid": grid,
                "slot": slot_coords[sk],
            })

    cond_defs = {}
    cond_lines = []
    tile_lines_cond = []
    tile_lines_uncond = []
    cond_rules = 0
    uncond_rules = 0

    for pal, vlist in sorted(by_pal.items()):
        pal_hex = f"0F3726{accents[pal]:02X}"
        occ = {}
        for vi, v in enumerate(vlist):
            for r in range(PORTRAIT_GRID):
                for c in range(PORTRAIT_GRID):
                    occ.setdefault(v["grid"][r][c], []).append((vi, r, c))

        for vi, v in enumerate(vlist):
            img_idx, base_x, base_y = v["slot"]
            grid = v["grid"]
            tag = "F" if v["flip"] else "N"
            tile_lines_cond.append(f"# Portrait: {v['label']} [{tag}] pal={pal_hex}")
            for r in range(PORTRAIT_GRID):
                for c in range(PORTRAIT_GRID):
                    tb = grid[r][c]
                    tb_hex = tb.hex().upper()
                    tx = base_x + c * TILE_PX
                    ty = base_y + r * TILE_PX
                    others = [
                        (ovi, orow, ocol)
                        for (ovi, orow, ocol) in occ[tb]
                        if not (ovi == vi and orow == r and ocol == c)
                    ]
                    if not others and not _is_trivial_tile(tb):
                        tile_lines_uncond.append(f"<tile>{img_idx},{tb_hex},{pal_hex},{tx},{ty},1,N")
                        uncond_rules += 1
                    else:
                        anchors = _find_disambiguating_anchors(vlist, vi, r, c, others)
                        cnames = []
                        for ar, ac in anchors:
                            dx = (ac - c) * 8
                            dy = (ar - r) * 8
                            a_hex = grid[ar][ac].hex().upper()
                            ckey = (dx, dy, a_hex, pal_hex)
                            if ckey not in cond_defs:
                                cname = f"pt_{len(cond_defs):04d}"
                                cond_defs[ckey] = cname
                                cond_lines.append(f"<condition>{cname},tileNearby,{dx},{dy},{a_hex},{pal_hex}")
                            cnames.append(cond_defs[ckey])
                        cond_prefix = "&".join(cnames)
                        tile_lines_cond.append(f"[{cond_prefix}]<tile>{img_idx},{tb_hex},{pal_hex},{tx},{ty},1,N")
                        cond_rules += 1

    lines = [
        "# Officer HD Portraits (RTK XI, 192x192 / 6x6 tiles @ 4x scale, normal + flipped)",
        *cond_lines,
        "",
        *tile_lines_cond,
        "",
        *tile_lines_uncond,
    ]
    stats = {
        "portraits": len(resolved),
        "variants": len(resolved) * 2,
        "unique_images": len(slot_coords),
        "sheets": len(sheet_names),
        "conditions": len(cond_defs),
        "cond_rules": cond_rules,
        "uncond_rules": uncond_rules,
    }
    return sheet_names, lines, stats
