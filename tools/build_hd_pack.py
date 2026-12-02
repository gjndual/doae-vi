#!/usr/bin/env python3
"""Generate a Mesen HD Pack (4x scale, 32x32 px/tile) for Destiny of an Emperor (VI).nes.

Features:
  - Renders all 128 1bpp ROM tiles (PRG 0x27A00..0x27DFF) onto a 512x320 RGBA sheet
    using Verdana Bold (wide, tight spacing) + Tahoma Bold (y/ý) + Consolas-styled
    curved lowercase l, with locked baseline (zero vertical jitter).
  - Adds 18 extra precomposed HD Vietnamese glyphs (ò, ẽ, ẳ, é, ẫ, ẻ, è, ằ, ỡ, õ,
    ỳ, Á, ỷ, À, ỹ, ẵ, Ủ, Ả) + a transparent blank tile on rows 8..9.
  - Emits Mesen `tileNearby` <condition> rules so 2-row fallback tones ($0300,X)
    automatically hide the upper floating mark and merge into 1-tile HD glyphs.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import font_vi
import hd_battle
import hd_bg
import hd_portraits
import hd_sprites

ROM_PATH = ROOT / "Destiny of an Emperor (VI).nes"
FONT_PRG_OFFSET = 0x27A00
TILE_COUNT = 128
SCALE = 4
TILE_PX = 8 * SCALE  # 32x32 px per tile
COLS = 16
ROWS = 11  # Rows 0..7: 128 ROM tiles; Rows 8..10: extra merged glyphs
SHEET_W = COLS * TILE_PX  # 512
SHEET_H = ROWS * TILE_PX  # 320

HDPACK_DIR = ROOT / "hdpack" / "Destiny of an Emperor (VI)"
SHEET_NAME = "font_hd.png"

UI_TILE_TYPES = {
    0x0B: "BOX_BL",
    0x0C: "BOX_TOP",
    0x0D: "BOX_BOT",
    0x0E: "STAR",
    0x6D: "BOX_TL",
    0x6E: "BOX_TR",
    0x6F: "BOX_BR",
    0x70: "CURSOR_RIGHT",
    0x71: "CURSOR_DOWN",
    0x7D: "BOX_LEFT",
    0x7E: "BOX_RIGHT",
}

# All 2-row (tone_key, base_char) -> precomposed Vietnamese char that can appear via $0300,X
MERGED_2ROW_SPECS = [
    ("ò", "GRAVE", "o"),
    ("ẽ", "TILDE", "e"),
    ("ẳ", "HOOK", "ă"),
    ("é", "ACUTE", "e"),
    ("ẫ", "TILDE", "â"),
    ("ẻ", "HOOK", "e"),
    ("è", "GRAVE", "e"),
    ("ằ", "GRAVE", "ă"),
    ("ỡ", "TILDE", "ơ"),
    ("õ", "TILDE", "o"),
    ("ỳ", "GRAVE", "y"),
    ("Á", "ACUTE", "A"),
    ("ỷ", "HOOK", "y"),
    ("À", "GRAVE", "A"),
    ("ỹ", "TILDE", "y"),
    ("ẵ", "TILDE", "ă"),
    ("Ủ", "HOOK", "U"),
    ("Ả", "HOOK", "A"),
    # Cutscene / fallback extras just in case:
    ("á", "ACUTE", "a"),
    ("à", "GRAVE", "a"),
    ("ả", "HOOK", "a"),
    ("ã", "TILDE", "a"),
    ("ắ", "ACUTE", "ă"),
    ("ấ", "ACUTE", "â"),
    ("ầ", "GRAVE", "â"),
    ("ẩ", "HOOK", "â"),
    ("ế", "ACUTE", "ê"),
    ("ề", "GRAVE", "ê"),
    ("ể", "HOOK", "ê"),
    ("ố", "ACUTE", "ô"),
    ("ồ", "GRAVE", "ô"),
    ("ổ", "HOOK", "ô"),
    ("ớ", "ACUTE", "ơ"),
    ("ờ", "GRAVE", "ơ"),
]

# Active BG text palettes extracted from Bank 15 + common fallback palettes
TEXT_PALETTES = [
    "0F202111",
    "0F202B00",
    "0F201C0C",
    "0F202C27",
    "0F203817",
    "0F201027",
    "0F200F0F",
    "0F200F17",
    "0F200F20",
    "0F203437",
    "0F200010",
    "0F302100",
    "0F302537",
    "0F302703",
    "0F302B1B",
    "0F302B27",
    "0F303615",
    "0F301000",
    "0F300F0F",
]


def build_tile_labels():
    inv_base = {tid: ch for ch, tid in font_vi.BASE_CHAR_MAP.items()}
    vi_map = {tid: ch for tid, (ch, _) in font_vi.VI_GLYPHS.items()}
    labels = {}
    for tid in range(TILE_COUNT):
        if tid in UI_TILE_TYPES:
            labels[tid] = ("UI", UI_TILE_TYPES[tid])
        elif tid in vi_map:
            ch = vi_map[tid]
            if ch.startswith("TONE_"):
                labels[tid] = ("TONE", ch)
            else:
                labels[tid] = ("CHAR", ch)
        elif tid in inv_base:
            labels[tid] = ("CHAR", inv_base[tid])
        else:
            labels[tid] = ("EMPTY", "")
    return labels


PS_RENDER_SCRIPT = r'''
param(
    [string]$SpecJson,
    [string]$OutPng,
    [string]$PreviewPng
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

$spec = Get-Content -Raw -Encoding UTF8 $SpecJson | ConvertFrom-Json
$tilePx = [int]$spec.tilePx
$cols = [int]$spec.cols
$rows = [int]$spec.rows
$w = $cols * $tilePx
$h = $rows * $tilePx

$bmp = New-Object System.Drawing.Bitmap($w, $h, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::Transparent)
$g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit

$pfc = New-Object System.Drawing.Text.PrivateFontCollection
$pfc.AddFontFile((Join-Path $env:WINDIR "Fonts\verdanab.ttf"))
$pfc.AddFontFile((Join-Path $env:WINDIR "Fonts\tahomabd.ttf"))
$pfc.AddFontFile((Join-Path $env:WINDIR "Fonts\consolab.ttf"))
$verdanaFamily = $pfc.Families | Where-Object { $_.Name -like "*Verdana*" } | Select-Object -First 1
$tahomaFamily  = $pfc.Families | Where-Object { $_.Name -like "*Tahoma*" }  | Select-Object -First 1
$consolasFamily = $pfc.Families | Where-Object { $_.Name -like "*Consolas*" } | Select-Object -First 1

$sf = New-Object System.Drawing.StringFormat([System.Drawing.StringFormat]::GenericTypographic)
$sf.FormatFlags = [System.Drawing.StringFormatFlags]::NoClip -bor [System.Drawing.StringFormatFlags]::NoWrap
$sf.Alignment = [System.Drawing.StringAlignment]::Center
$sf.LineAlignment = [System.Drawing.StringAlignment]::Near

$whiteBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 250, 250, 255))
$shadowBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(190, 12, 14, 24))
$borderBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 240, 244, 255))
$borderInnerBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 165, 190, 230))
$goldBrush = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(255, 255, 232, 130))

function Draw-LowercaseL {
    param($g, [float]$cx, [float]$cy, [float]$boxW, [float]$boxH)
    # Crisp sans-serif lowercase 'l' matching Verdana Bold stem thickness (~6px),
    # with NO top bar (never confused with 'I') and a subtle right-curved foot at baseline.
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $stemX = $cx + 11.5
    $topY  = $cy + 6.5
    $botY  = $cy + 24.8
    # Build closed outline: flat top, vertical left/right sides, gentle curved right foot
    $pts = @(
        (New-Object System.Drawing.PointF($stemX, $topY)),
        (New-Object System.Drawing.PointF(($stemX + 5.8), $topY)),
        (New-Object System.Drawing.PointF(($stemX + 5.8), ($botY - 5.2))),
        (New-Object System.Drawing.PointF(($stemX + 6.6), ($botY - 3.6))),
        (New-Object System.Drawing.PointF(($stemX + 9.2), ($botY - 3.2))),
        (New-Object System.Drawing.PointF(($stemX + 9.2), $botY)),
        (New-Object System.Drawing.PointF(($stemX + 3.8), $botY)),
        (New-Object System.Drawing.PointF(($stemX + 0.8), ($botY - 1.4))),
        (New-Object System.Drawing.PointF($stemX, ($botY - 4.2)))
    )
    $path.AddPolygon($pts)

    $sPath = $path.Clone()
    $sMat = New-Object System.Drawing.Drawing2D.Matrix
    $sMat.Translate(1.5, 1.5)
    $sPath.Transform($sMat)
    $g.FillPath($shadowBrush, $sPath)
    $g.FillPath($whiteBrush, $path)

    $sPath.Dispose(); $path.Dispose()
}

function Draw-GlyphCentered {
    param($g, [string]$ch, [float]$cx, [float]$cy, [float]$boxW, [float]$boxH)

    if ($ch -ceq "l") {
        Draw-LowercaseL -g $g -cx $cx -cy $cy -boxW $boxW -boxH $boxH
        return
    }

    # Verdana Bold fills horizontal cell space naturally;
    # Tahoma Bold for y/ý (clear curved tail);
    # Consolas Bold (thickened) for i-family so wide serifs close the gap around 'i'.
    $useConsolasI = "iìỉĩị".Contains($ch)
    $useTahoma = "yýỳỷỹ".Contains($ch)
    $activeFamily = if ($useConsolasI) { $consolasFamily } elseif ($useTahoma) { $tahomaFamily } else { $verdanaFamily }
    $emSize = if ($useConsolasI) { 20.5 } elseif ($useTahoma) { 21.5 } else { 20.0 }

    $refPath = New-Object System.Drawing.Drawing2D.GraphicsPath
    $refOrigin = New-Object System.Drawing.PointF(0.0, 0.0)
    $refPath.AddString("x", $activeFamily, [int][System.Drawing.FontStyle]::Bold, $emSize, $refOrigin, $sf)
    $refBounds = $refPath.GetBounds()
    $refPath.Dispose()
    $targetBaselineY = 24.8
    $baseOffsetY = $targetBaselineY - $refBounds.Bottom

    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $origin = New-Object System.Drawing.PointF(($cx + $boxW / 2.0), ($cy + $baseOffsetY))
    $path.AddString($ch, $activeFamily, [int][System.Drawing.FontStyle]::Bold, $emSize, $origin, $sf)
    $bounds = $path.GetBounds()

    if ($bounds.Width -gt 0 -and $bounds.Height -gt 0) {
        # Fill ~28.5-30.5 px out of 32 px so adjacent characters sit only ~2-3.5 px apart
        $scaleX = 1.45
        $targetMinW = 28.5
        $targetMaxW = 30.6
        if ($useConsolasI) {
            # Widen Consolas 'i' serifs to ~21 px to eliminate huge gaps around i
            $scaleX = [math]::Min(2.05, 21.0 / $bounds.Width)
        } elseif (".,!".Contains($ch)) {
            $scaleX = 1.35
        } elseif ("I".Contains($ch) -and ($ch -ceq "I")) {
            $scaleX = 1.90
        } elseif ("t1".Contains($ch)) {
            $scaleX = [math]::Min(1.95, 24.5 / $bounds.Width)
        } elseif ("r".Contains($ch)) {
            $scaleX = [math]::Min(1.85, 24.5 / $bounds.Width)
        } elseif ($useTahoma) {
            $scaleX = [math]::Min(1.85, 26.5 / $bounds.Width)
        } else {
            $estW = $bounds.Width * $scaleX
            if ($estW -lt $targetMinW) {
                $scaleX = [math]::Min(1.95, $targetMinW / $bounds.Width)
            } elseif ($estW -gt $targetMaxW) {
                $scaleX = $targetMaxW / $bounds.Width
            }
        }

        $gx = $bounds.X + $bounds.Width / 2.0
        $gy = $bounds.Y + $bounds.Height / 2.0
        $sMatX = New-Object System.Drawing.Drawing2D.Matrix
        $sMatX.Translate($gx, $gy)
        $sMatX.Scale($scaleX, 1.0)
        $sMatX.Translate(-$gx, -$gy)
        $path.Transform($sMatX)

        $bounds = $path.GetBounds()
        $dx = ($cx + $boxW / 2.0) - ($bounds.X + $bounds.Width / 2.0)
        $dy = 0.0

        $mat = New-Object System.Drawing.Drawing2D.Matrix
        $mat.Translate($dx, $dy)
        $path.Transform($mat)

        $shadowPath = $path.Clone()
        $sMat = New-Object System.Drawing.Drawing2D.Matrix
        $sMat.Translate(1.3, 1.3)
        $shadowPath.Transform($sMat)
        $g.FillPath($shadowBrush, $shadowPath)
        $shadowPath.Dispose()

        $g.FillPath($whiteBrush, $path)
        if ($useConsolasI) {
            # Thicken Consolas 'i' slightly to match Verdana Bold weight
            $tp = New-Object System.Drawing.Pen($whiteBrush.Color, 1.1)
            $tp.LineJoin = [System.Drawing.Drawing2D.LineJoin]::Round
            $g.DrawPath($tp, $path)
            $tp.Dispose()
        }
    }
    $path.Dispose()
}

function Draw-ToneMark {
    param($g, [string]$tone, [float]$cx, [float]$cy, [float]$boxW, [float]$boxH)
    $penW = 3.0
    $shadowPen = New-Object System.Drawing.Pen($shadowBrush.Color, $penW)
    $shadowPen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $shadowPen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round
    $whitePen = New-Object System.Drawing.Pen($whiteBrush.Color, $penW)
    $whitePen.StartCap = [System.Drawing.Drawing2D.LineCap]::Round
    $whitePen.EndCap = [System.Drawing.Drawing2D.LineCap]::Round

    switch ($tone) {
        "TONE_ACUTE" {
            $p1 = New-Object System.Drawing.PointF(($cx + 20.0), ($cy + 24.5))
            $p2 = New-Object System.Drawing.PointF(($cx + 13.0), ($cy + 30.5))
            $g.DrawLine($shadowPen, $p1.X + 1.2, $p1.Y + 1.2, $p2.X + 1.2, $p2.Y + 1.2)
            $g.DrawLine($whitePen, $p1, $p2)
        }
        "TONE_GRAVE" {
            $p1 = New-Object System.Drawing.PointF(($cx + 12.0), ($cy + 24.5))
            $p2 = New-Object System.Drawing.PointF(($cx + 19.0), ($cy + 30.5))
            $g.DrawLine($shadowPen, $p1.X + 1.2, $p1.Y + 1.2, $p2.X + 1.2, $p2.Y + 1.2)
            $g.DrawLine($whitePen, $p1, $p2)
        }
        "TONE_HOOK" {
            $pts = @(
                (New-Object System.Drawing.PointF(($cx + 13.0), ($cy + 25.5))),
                (New-Object System.Drawing.PointF(($cx + 16.5), ($cy + 23.8))),
                (New-Object System.Drawing.PointF(($cx + 19.5), ($cy + 26.2))),
                (New-Object System.Drawing.PointF(($cx + 17.5), ($cy + 29.2))),
                (New-Object System.Drawing.PointF(($cx + 14.0), ($cy + 30.2)))
            )
            $sPts = $pts | ForEach-Object { New-Object System.Drawing.PointF(($_.X + 1.2), ($_.Y + 1.2)) }
            $g.DrawCurve($shadowPen, $sPts, 0.5)
            $g.DrawCurve($whitePen, $pts, 0.5)
        }
        "TONE_TILDE" {
            $pts = @(
                (New-Object System.Drawing.PointF(($cx + 9.0), ($cy + 29.0))),
                (New-Object System.Drawing.PointF(($cx + 13.5), ($cy + 25.2))),
                (New-Object System.Drawing.PointF(($cx + 18.5), ($cy + 29.5))),
                (New-Object System.Drawing.PointF(($cx + 23.0), ($cy + 25.5)))
            )
            $sPts = $pts | ForEach-Object { New-Object System.Drawing.PointF(($_.X + 1.2), ($_.Y + 1.2)) }
            $g.DrawCurve($shadowPen, $sPts, 0.5)
            $g.DrawCurve($whitePen, $pts, 0.5)
        }
    }
    $shadowPen.Dispose()
    $whitePen.Dispose()
}

function Draw-UiTile {
    param($g, [string]$kind, [float]$cx, [float]$cy, [float]$boxW, [float]$boxH)
    $t = 6.0
    switch ($kind) {
        "BOX_TOP" {
            $g.FillRectangle($shadowBrush, $cx, $cy + 6.5, $boxW, $t)
            $g.FillRectangle($borderBrush, $cx, $cy + 5.0, $boxW, $t)
            $g.FillRectangle($borderInnerBrush, $cx, $cy + 9.0, $boxW, 2.0)
        }
        "BOX_BOT" {
            $g.FillRectangle($shadowBrush, $cx, $cy + 22.5, $boxW, $t)
            $g.FillRectangle($borderBrush, $cx, $cy + 21.0, $boxW, $t)
            $g.FillRectangle($borderInnerBrush, $cx, $cy + 25.0, $boxW, 2.0)
        }
        "BOX_LEFT" {
            $g.FillRectangle($shadowBrush, $cx + 6.5, $cy, $t, $boxH)
            $g.FillRectangle($borderBrush, $cx + 5.0, $cy, $t, $boxH)
            $g.FillRectangle($borderInnerBrush, $cx + 9.0, $cy, 2.0, $boxH)
        }
        "BOX_RIGHT" {
            $g.FillRectangle($shadowBrush, $cx + 22.5, $cy, $t, $boxH)
            $g.FillRectangle($borderBrush, $cx + 21.0, $cy, $t, $boxH)
            $g.FillRectangle($borderInnerBrush, $cx + 25.0, $cy, 2.0, $boxH)
        }
        "BOX_TL" {
            $g.FillRectangle($shadowBrush, $cx + 6.5, $cy + 6.5, $boxW - 6.5, $t)
            $g.FillRectangle($shadowBrush, $cx + 6.5, $cy + 6.5, $t, $boxH - 6.5)
            $g.FillRectangle($borderBrush, $cx + 5.0, $cy + 5.0, $boxW - 5.0, $t)
            $g.FillRectangle($borderBrush, $cx + 5.0, $cy + 5.0, $t, $boxH - 5.0)
            $g.FillRectangle($borderInnerBrush, $cx + 9.0, $cy + 9.0, $boxW - 9.0, 2.0)
            $g.FillRectangle($borderInnerBrush, $cx + 9.0, $cy + 9.0, 2.0, $boxH - 9.0)
        }
        "BOX_TR" {
            $g.FillRectangle($shadowBrush, $cx, $cy + 6.5, 28.5, $t)
            $g.FillRectangle($shadowBrush, $cx + 22.5, $cy + 6.5, $t, $boxH - 6.5)
            $g.FillRectangle($borderBrush, $cx, $cy + 5.0, 27.0, $t)
            $g.FillRectangle($borderBrush, $cx + 21.0, $cy + 5.0, $t, $boxH - 5.0)
            $g.FillRectangle($borderInnerBrush, $cx, $cy + 9.0, 27.0, 2.0)
            $g.FillRectangle($borderInnerBrush, $cx + 25.0, $cy + 9.0, 2.0, $boxH - 9.0)
        }
        "BOX_BL" {
            $g.FillRectangle($shadowBrush, $cx + 6.5, $cy, $t, 28.5)
            $g.FillRectangle($shadowBrush, $cx + 6.5, $cy + 22.5, $boxW - 6.5, $t)
            $g.FillRectangle($borderBrush, $cx + 5.0, $cy, $t, 27.0)
            $g.FillRectangle($borderBrush, $cx + 5.0, $cy + 21.0, $boxW - 5.0, $t)
            $g.FillRectangle($borderInnerBrush, $cx + 9.0, $cy, 2.0, 27.0)
            $g.FillRectangle($borderInnerBrush, $cx + 9.0, $cy + 25.0, $boxW - 9.0, 2.0)
        }
        "BOX_BR" {
            $g.FillRectangle($shadowBrush, $cx + 22.5, $cy, $t, 28.5)
            $g.FillRectangle($shadowBrush, $cx, $cy + 22.5, 28.5, $t)
            $g.FillRectangle($borderBrush, $cx + 21.0, $cy, $t, 27.0)
            $g.FillRectangle($borderBrush, $cx, $cy + 21.0, 27.0, $t)
            $g.FillRectangle($borderInnerBrush, $cx + 25.0, $cy, 2.0, 27.0)
            $g.FillRectangle($borderInnerBrush, $cx, $cy + 25.0, 27.0, 2.0)
        }
        "CURSOR_RIGHT" {
            $pts = @(
                (New-Object System.Drawing.PointF(($cx + 6.0), ($cy + 5.0))),
                (New-Object System.Drawing.PointF(($cx + 25.0), ($cy + 16.0))),
                (New-Object System.Drawing.PointF(($cx + 6.0), ($cy + 27.0)))
            )
            $sPts = $pts | ForEach-Object { New-Object System.Drawing.PointF(($_.X + 1.8), ($_.Y + 1.8)) }
            $g.FillPolygon($shadowBrush, $sPts)
            $g.FillPolygon($goldBrush, $pts)
        }
        "CURSOR_DOWN" {
            $pts = @(
                (New-Object System.Drawing.PointF(($cx + 5.0), ($cy + 9.0))),
                (New-Object System.Drawing.PointF(($cx + 27.0), ($cy + 9.0))),
                (New-Object System.Drawing.PointF(($cx + 16.0), ($cy + 25.0)))
            )
            $sPts = $pts | ForEach-Object { New-Object System.Drawing.PointF(($_.X + 1.8), ($_.Y + 1.8)) }
            $g.FillPolygon($shadowBrush, $sPts)
            $g.FillPolygon($goldBrush, $pts)
        }
        "STAR" {
            $mx = $cx + 16.0; $my = $cy + 16.0
            $pts = @(
                (New-Object System.Drawing.PointF($mx, ($my - 11.0))),
                (New-Object System.Drawing.PointF(($mx + 3.2), ($my - 3.2))),
                (New-Object System.Drawing.PointF(($mx + 11.0), $my)),
                (New-Object System.Drawing.PointF(($mx + 3.2), ($my + 3.2))),
                (New-Object System.Drawing.PointF($mx, ($my + 11.0))),
                (New-Object System.Drawing.PointF(($mx - 3.2), ($my + 3.2))),
                (New-Object System.Drawing.PointF(($mx - 11.0), $my)),
                (New-Object System.Drawing.PointF(($mx - 3.2), ($my - 3.2)))
            )
            $sPts = $pts | ForEach-Object { New-Object System.Drawing.PointF(($_.X + 1.5), ($_.Y + 1.5)) }
            $g.FillPolygon($shadowBrush, $sPts)
            $g.FillPolygon($goldBrush, $pts)
        }
    }
}

foreach ($t in $spec.tiles) {
    $cx = [float]($t.col * $tilePx)
    $cy = [float]($t.row * $tilePx)
    if ($t.kind -ceq "CHAR" -and $t.value -ne " ") {
        Draw-GlyphCentered -g $g -ch $t.value -cx $cx -cy $cy -boxW $tilePx -boxH $tilePx
    } elseif ($t.kind -ceq "TONE") {
        Draw-ToneMark -g $g -tone $t.value -cx $cx -cy $cy -boxW $tilePx -boxH $tilePx
    } elseif ($t.kind -ceq "UI") {
        Draw-UiTile -g $g -kind $t.value -cx $cx -cy $cy -boxW $tilePx -boxH $tilePx
    }
}

$bmp.Save($OutPng, [System.Drawing.Imaging.ImageFormat]::Png)

if ($PreviewPng) {
    $prev = New-Object System.Drawing.Bitmap($w, $h, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $pg = [System.Drawing.Graphics]::FromImage($prev)
    $pg.Clear([System.Drawing.Color]::FromArgb(255, 16, 18, 28))
    $gridPen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(60, 120, 140, 180), 1)
    for ($c = 0; $c -le $cols; $c++) { $pg.DrawLine($gridPen, $c * $tilePx, 0, $c * $tilePx, $h) }
    for ($r = 0; $r -le $rows; $r++) { $pg.DrawLine($gridPen, 0, $r * $tilePx, $w, $r * $tilePx) }
    $pg.DrawImage($bmp, 0, 0)
    $prev.Save($PreviewPng, [System.Drawing.Imaging.ImageFormat]::Png)
    $gridPen.Dispose()
    $pg.Dispose()
    $prev.Dispose()
}

$whiteBrush.Dispose()
$shadowBrush.Dispose()
$borderBrush.Dispose()
$borderInnerBrush.Dispose()
$goldBrush.Dispose()
$sf.Dispose()
$pfc.Dispose()
$g.Dispose()
$bmp.Dispose()
'''


def main():
    if not ROM_PATH.exists():
        raise FileNotFoundError(f"ROM not found: {ROM_PATH}")

    want_preview = "--preview" in sys.argv[1:]
    rom = ROM_PATH.read_bytes()
    prg = rom[16:]
    font_8 = prg[FONT_PRG_OFFSET : FONT_PRG_OFFSET + TILE_COUNT * 8]
    labels = build_tile_labels()

    HDPACK_DIR.mkdir(parents=True, exist_ok=True)
    out_png = HDPACK_DIR / SHEET_NAME
    preview_png = (HDPACK_DIR / "_preview_dark.png") if want_preview else None
    old_preview = HDPACK_DIR / "_preview_dark.png"
    if not want_preview and old_preview.exists():
        old_preview.unlink()

    spec = {
        "tilePx": TILE_PX,
        "cols": COLS,
        "rows": ROWS,
        "tiles": [],
    }
    for tid in range(TILE_COUNT):
        kind, val = labels[tid]
        spec["tiles"].append({
            "id": tid,
            "col": tid % COLS,
            "row": tid // COLS,
            "kind": kind,
            "value": val,
        })

    # Extra precomposed merged glyphs on rows 8..9 (indices 128..159), plus a blank transparent tile at index 159 (space 0x0A is also transparent)
    extra_coords = {}
    for idx, (ch, _tk, _base) in enumerate(MERGED_2ROW_SPECS):
        slot = TILE_COUNT + idx
        col = slot % COLS
        row = slot // COLS
        assert row < ROWS
        extra_coords[ch] = (col * TILE_PX, row * TILE_PX)
        spec["tiles"].append({
            "id": slot,
            "col": col,
            "row": row,
            "kind": "CHAR",
            "value": ch,
        })
    blank_x = (0x0A % COLS) * TILE_PX
    blank_y = (0x0A // COLS) * TILE_PX

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        spec_path = td_path / "spec.json"
        ps_path = td_path / "render.ps1"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        ps_path.write_text(PS_RENDER_SCRIPT, encoding="utf-8-sig")

        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(ps_path),
            "-SpecJson",
            str(spec_path),
            "-OutPng",
            str(out_png),
        ]
        if preview_png is not None:
            cmd.extend(["-PreviewPng", str(preview_png)])

        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"PowerShell render failed:\n{res.stdout}\n{res.stderr}")

    def hex32(tid: int) -> str:
        b8 = font_8[tid * 8 : (tid + 1) * 8]
        return (b8 + b"\x00" * 8).hex().upper()

    portrait_sheets, portrait_lines, p_stats = hd_portraits.build_portraits_hd(
        prg, ROOT / "data", HDPACK_DIR, img_start_idx=1
    )
    sprite_sheets, sprite_lines, s_stats = hd_sprites.build_sprites_hd(
        prg, ROOT / "data", HDPACK_DIR, img_start_idx=1 + len(portrait_sheets)
    )
    bg_sheets, bg_lines, b_stats = hd_bg.build_bg_hd(
        prg, HDPACK_DIR, img_start_idx=1 + len(portrait_sheets) + len(sprite_sheets)
    )
    battle_sheets, battle_lines, bt_stats = hd_battle.build_battle_hd(
        prg, HDPACK_DIR, img_start_idx=1 + len(portrait_sheets) + len(sprite_sheets) + len(bg_sheets)
    )

    lines = [
        "<ver>103",
        f"<scale>{SCALE}",
        f"<img>{SHEET_NAME}",
        *[f"<img>{sname}" for sname in portrait_sheets],
        *[f"<img>{sname}" for sname in sprite_sheets],
        *[f"<img>{sname}" for sname in bg_sheets],
        *[f"<img>{sname}" for sname in battle_sheets],
        "",
        "# Destiny of an Emperor (VI) - Mesen HD Font, UI, Portraits, Sprites, Scenery & Battle Pack (4x / 32x32 per tile)",
        "# Conditional tileNearby rules merge 2-row fallback tones into 1-tile HD glyphs.",
        "",
    ]

    # 1. Emit <condition> definitions + conditional <tile> rules FIRST (must precede unconditional rules)
    # IMPORTANT: In Mesen, adding any rule for (tile, pal) creates an entry in TileByKey[GetKey(false)].
    # If all conditions for (tile, pal) fail, Mesen does NOT fall back to defaultTile=Y (GetKey(true)).
    # Therefore every (tile, pal) that has conditional rules MUST end with an unconditional fallback rule!
    cond_lines = []
    cond_tile_rules = 0
    touched_tile_pals = set()  # (tid, pal)

    for ch, tone_key, base_ch in MERGED_2ROW_SPECS:
        tone_tid = font_vi.TONE_TILES[tone_key]
        base_tid = font_vi.CHAR_TO_TILE[base_ch]
        tone_hex = hex32(tone_tid)
        base_hex = hex32(base_tid)
        mx, my = extra_coords[ch]

        for pal in TEXT_PALETTES:
            h_cond = f"h_{tone_tid:02X}_{base_tid:02X}_{pal}"
            m_cond = f"m_{base_tid:02X}_{tone_tid:02X}_{pal}"

            cond_lines.append(f"<condition>{h_cond},tileNearby,0,8,{base_hex},{pal}")
            cond_lines.append(f"[{h_cond}]<tile>0,{tone_hex},{pal},{blank_x},{blank_y},1,N")
            cond_lines.append(f"<condition>{m_cond},tileNearby,0,-8,{tone_hex},{pal}")
            cond_lines.append(f"[{m_cond}]<tile>0,{base_hex},{pal},{mx},{my},1,N")
            cond_tile_rules += 2
            touched_tile_pals.add((tone_tid, pal))
            touched_tile_pals.add((base_tid, pal))

    # Emit unconditional exact-palette fallbacks for every (tid, pal) touched by conditions
    for tid, pal in sorted(touched_tile_pals):
        tx = (tid % COLS) * TILE_PX
        ty = (tid // COLS) * TILE_PX
        is_def = "Y" if pal == "0F202111" else "N"
        cond_lines.append(f"<tile>0,{hex32(tid)},{pal},{tx},{ty},1,{is_def}")
        cond_tile_rules += 1

    lines.extend(cond_lines)
    lines.append("")

    # 2. Emit unconditional fallback <tile> rules for all 128 ROM tiles
    uncond_rules = 0
    for tid in range(TILE_COUNT):
        kind, val = labels[tid]
        if kind == "EMPTY" or val == " ":
            continue
        b8 = font_8[tid * 8 : (tid + 1) * 8]
        if not any(b8):
            continue

        x = (tid % COLS) * TILE_PX
        y = (tid // COLS) * TILE_PX
        hex_p0 = (b8 + b"\x00" * 8).hex().upper()
        if (tid, "0F202111") not in touched_tile_pals:
            lines.append(f"# 0x{tid:02X} {val}")
            lines.append(f"<tile>0,{hex_p0},0F202111,{x},{y},1,Y")
            uncond_rules += 1

        if tid < 0x10:
            hex_both = (b8 + b8).hex().upper()
            hex_p1 = (b"\x00" * 8 + b8).hex().upper()
            lines.append(f"<tile>0,{hex_both},0F202111,{x},{y},1,Y")
            lines.append(f"<tile>0,{hex_p1},0F202111,{x},{y},1,Y")
            uncond_rules += 2

    lines.append("")
    lines.extend(portrait_lines)
    if sprite_lines:
        lines.append("")
        lines.extend(sprite_lines)
    if bg_lines:
        lines.append("")
        lines.extend(bg_lines)
    if battle_lines:
        lines.append("")
        lines.extend(battle_lines)

    hires_path = HDPACK_DIR / "hires.txt"
    hires_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Generated {out_png} ({SHEET_W}x{SHEET_H})")
    if preview_png is not None:
        print(f"Generated {preview_png} (for visual inspection)")
    print(
        f"Generated {len(portrait_sheets)} portrait sheets ({p_stats['unique_images']} unique images, "
        f"{p_stats['portraits']} portraits x2 = {p_stats['variants']} variants)"
    )
    if sprite_sheets:
        print(
            f"Generated {len(sprite_sheets)} sprite sheet(s) ({s_stats['models']} overworld models x 8 frames)"
        )
    if bg_sheets:
        print(
            f"Generated {len(bg_sheets)} BG scenery sheet(s) ({b_stats['unique_tiles']} unique tiles incl. {b_stats['water_frames']} animated water frames)"
        )
    if battle_sheets:
        print(
            f"Generated {len(battle_sheets)} battle VFX/UI sheet(s) ({bt_stats['unique_tiles']} unique tiles)"
        )
    print(
        f"Generated {hires_path} ({cond_tile_rules} font cond + {uncond_rules} font base + "
        f"{p_stats['cond_rules']} portrait cond + {p_stats['uncond_rules']} portrait base + "
        f"{s_stats['cond_rules']} sprite cond + {s_stats['uncond_rules']} sprite base + "
        f"{b_stats['rules']} BG scenery + {bt_stats['rules']} battle VFX/UI <tile> rules, "
        f"{p_stats['conditions']} portrait conditions, {s_stats['conditions']} sprite conditions)"
    )


if __name__ == "__main__":
    main()
