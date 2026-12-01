#!/usr/bin/env python3
"""In-game Item Description & Equipment Stat Viewer (Press SELECT in Bag/Shop menus).

Supports:
  - Battle Bag (Menu 0x16): shows item description / exact +Công / +Thủ bonus at $2648
  - Overworld Bag (Menu 0x06): Lệnh -> Túi, Cất/Bỏ, Shop -> Bán (draws cleanly at
    bottom band dy=+2, dx=-6 and restores Overworld map metatiles & attributes on close)
  - Shop Buy (Menu 0x1A): Shop -> Mua (same clean Overworld bottom popup & restore)

Memory placement:
  - Bank 15 ($CDB3..$CDDC, 42/44B): check Select ($F5 & $20) -> JMP $ED7B
  - Bank 11 -> Bank 13 dispatch via tactic_desc.py go_b13 ($C4E4 -> $0601 -> Bank 13 $8317)
  - Bank 13 ($8317..$87FF, 1257B): 6502 code + UI box headers/hints
  - Bank 13 ($8DA4..$8FFF, 604B): unique Vietnamese item name strings
  - Bank 13 ($97BF..$9BFF, 1089B): ID map, name/desc/token ptrs, tokens & compressed descs
"""

from __future__ import annotations

import json
from pathlib import Path
import font_vi
from tactic_desc import Asm6502

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

# 1-byte shortcut tokens (0x80..0x9F), single-line only (never contain '\n' / 0xFA).
ITEM_TOKENS = [
    "Trang bị vũ khí.",
    "Đánh 2 lần mỗi lượt.",
    "Tăng gấp đôi ",
    "cho 1 tướng ta.",
    "ngoài bản đồ.",
    "Dùng chế Hỏa Dược.",
    "Trang bị giáp.",
    "Trang bị mũ.",
    " quân lính",
    "Công.",
    "Thủ.",
    "Tăng ",
    "Chìa khóa ",
    "quý hiếm.",
    "Dùng để mở ",
    "Hồi ",
    "bản đồ.",
    "lối đi.",
    "độ",
    "tướng ",
]


def _encode_item_desc(text: str, enc) -> bytes:
    out = bytearray()
    i = 0
    while i < len(text):
        if text[i] == "\n":
            out.append(0xFA)
            i += 1
            continue
        matched = False
        for tidx, tok in enumerate(ITEM_TOKENS):
            if text.startswith(tok, i):
                out.append(0x80 + tidx)
                i += len(tok)
                matched = True
                break
        if not matched:
            out.extend(enc(text[i]))
            i += 1
    out.append(0xFF)
    return bytes(out)


def _decode_item_desc(raw: bytes, enc) -> bytes:
    tok_enc = [enc(t) for t in ITEM_TOKENS]
    out = bytearray()
    for b in raw:
        if b == 0xFF:
            break
        if b == 0xFA:
            out.append(0xFA)
        elif b >= 0x80:
            out.extend(tok_enc[b - 0x80])
        else:
            out.append(b)
    return bytes(out)


def pack_item_data(
    items: list[dict],
    names_org: int,
    descs_org: int,
    ptr_org: int,
    tok_org: int,
) -> tuple[bytes, bytes, bytes, bytes, dict[str, int]]:
    """Pack unique names, item ID map, pointer tables, tokens, and descriptions."""
    e = font_vi.encode_1tile
    unique: list[tuple[str, str]] = []
    seen: dict[tuple[str, str], int] = {}
    id_map: list[int] = []

    for item_id in range(0x17, 0x70):
        row = items[item_id]
        name = row.get("vi", "")
        desc = row.get("desc", "")
        if not name or not desc:
            id_map.append(0xFF)
            continue
        assert len(name) <= 20, f"Item 0x{item_id:02X} name > 20 chars: {name!r}"
        lines = desc.split("\n")
        assert len(lines) == 2, f"Item 0x{item_id:02X} desc must have 2 lines: {desc!r}"
        for ln in lines:
            assert len(ln) <= 20, f"Item 0x{item_id:02X} line > 20 chars ({len(ln)}): {ln!r}"
            _ = e(ln)
        _ = e(name)
        key = (name, desc)
        if key not in seen:
            seen[key] = len(unique)
            unique.append(key)
        id_map.append(seen[key])

    n_uniq = len(unique)
    assert n_uniq <= 254, f"Too many unique items: {n_uniq}"
    assert len(id_map) == (0x70 - 0x17)  # 89 entries

    # Region C ($8DA4..$8FFF): unique item name strings
    names_blob = bytearray()
    name_addrs: list[int] = []
    for name, _ in unique:
        name_addrs.append(names_org + len(names_blob))
        names_blob.extend(e(name))
        names_blob.append(0xFF)

    # Region E ($BED3..$BFD7): TOK_PTR_LO/HI + token strings
    n_tok = len(ITEM_TOKENS)
    tok_pool_org = tok_org + n_tok * 2
    tok_pool = bytearray()
    tok_addrs: list[int] = []
    for tok in ITEM_TOKENS:
        assert "\n" not in tok
        tok_addrs.append(tok_pool_org + len(tok_pool))
        tok_pool.extend(e(tok))
        tok_pool.append(0xFF)
    tok_blob = bytearray()
    tok_blob.extend(a & 0xFF for a in tok_addrs)
    tok_blob.extend(a >> 8 for a in tok_addrs)
    tok_blob.extend(tok_pool)

    # Region B ($97BF..$9BFF): compressed description strings
    descs_blob = bytearray()
    desc_addrs: list[int] = []
    for name, desc in unique:
        raw = _encode_item_desc(desc, e)
        expected = b"\xfa".join(e(ln) for ln in desc.split("\n"))
        assert _decode_item_desc(raw, e) == expected, f"Roundtrip failed for {name!r}"
        desc_addrs.append(descs_org + len(descs_blob))
        descs_blob.extend(raw)

    # Region D ($B4BA..$B700): ITEM_DESC_ID + NAME_PTR_LO/HI + DESC_PTR_LO/HI
    ptr_blob = bytearray()
    ptr_blob.extend(id_map)
    ptr_blob.extend(a & 0xFF for a in name_addrs)
    ptr_blob.extend(a >> 8 for a in name_addrs)
    ptr_blob.extend(a & 0xFF for a in desc_addrs)
    ptr_blob.extend(a >> 8 for a in desc_addrs)

    off_name_lo = ptr_org + len(id_map)
    off_name_hi = off_name_lo + n_uniq
    off_desc_lo = off_name_hi + n_uniq
    off_desc_hi = off_desc_lo + n_uniq

    labels = {
        "ITEM_DESC_ID": ptr_org,
        "NAME_PTR_LO": off_name_lo,
        "NAME_PTR_HI": off_name_hi,
        "DESC_PTR_LO": off_desc_lo,
        "DESC_PTR_HI": off_desc_hi,
        "TOK_PTR_LO": tok_org,
        "TOK_PTR_HI": tok_org + n_tok,
    }
    return bytes(names_blob), bytes(descs_blob), bytes(ptr_blob), bytes(tok_blob), labels


def patch_item_descriptions(prg: bytearray) -> None:
    """Assemble and patch item description viewer into Bank 15 & Bank 13."""
    e = font_vi.encode_1tile
    items = json.loads((DATA_DIR / "items.json").read_text(encoding="utf-8"))

    # Verify target Bank 13 free slots are clean zeros before writing
    b13_code_off = 13 * 0x4000 + (0x8317 - 0x8000)
    b13_code_len = 0x8800 - 0x8317   # 1257B
    b13_names_off = 13 * 0x4000 + (0x8DA4 - 0x8000)
    b13_names_len = 0x9000 - 0x8DA4  # 604B
    b13_descs_off = 13 * 0x4000 + (0x97BF - 0x8000)
    b13_descs_len = 0x9C00 - 0x97BF  # 1089B
    b13_ptr_off = 13 * 0x4000 + (0xB4BA - 0x8000)
    b13_ptr_len = 0xB701 - 0xB4BA    # 583B
    b13_tok_off = 13 * 0x4000 + (0xBED3 - 0x8000)
    b13_tok_len = 0xBFD8 - 0xBED3    # 261B

    for name_slot, off, ln in [
        ("$8317..$87FF", b13_code_off, b13_code_len),
        ("$8DA4..$8FFF", b13_names_off, b13_names_len),
        ("$97BF..$9BFF", b13_descs_off, b13_descs_len),
        ("$B4BA..$B700", b13_ptr_off, b13_ptr_len),
        ("$BED3..$BFD7", b13_tok_off, b13_tok_len),
    ]:
        assert prg[off : off + ln] == b"\x00" * ln, f"Expected zero padding at Bank 13 {name_slot}"

    names_blob, descs_blob, ptr_blob, tok_blob, data_labels = pack_item_data(
        items, 0x8DA4, 0x97BF, 0xB4BA, 0xBED3
    )
    assert len(names_blob) <= b13_names_len, f"Bank 13 names overflow: {len(names_blob)} > {b13_names_len}"
    assert len(descs_blob) <= b13_descs_len, f"Bank 13 descs overflow: {len(descs_blob)} > {b13_descs_len}"
    assert len(ptr_blob) <= b13_ptr_len, f"Bank 13 ptrs overflow: {len(ptr_blob)} > {b13_ptr_len}"
    assert len(tok_blob) <= b13_tok_len, f"Bank 13 tok overflow: {len(tok_blob)} > {b13_tok_len}"

    # UI row constants (24 tiles each)
    box_top = bytes([0x6D, 0x0C, 0x0C, 0x0C]) + e(" Thông tin đồ ") + bytes([0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x6E])
    assert len(box_top) == 24
    box_hint = bytes([0x7D, 0x0A]) + e("Bấm nút để quay lại") + bytes([0x0A, 0x0A, 0x7E])
    assert len(box_hint) == 24
    ui_blob = box_top + box_hint

    # Bank 13 ASM at $8317..$87FF
    # RAM usage:
    #   Battle mode ($50 == $16):
    #     $0180/$0181 = $A5/$5A resume magic
    #     $0182/$0183 = saved $5B/$5C cursor
    #     $0184       = unique_idx
    #     $0186       = desc string read offset
    #   Overworld mode ($50 == $06 or $1A):
    #     Note: $CF5B uses $0180..$01DF, so use $01E0..$01F0 instead!
    #     $01E0..$01EC = saved $60,$61,$62,$63,$87,$54,$55,$56,$58,$59,$5A,$5B,$5C (13B)
    #     $01ED       = unique_idx (shared as $01E0+13 -> safe? Let's keep $0184 for draw?
    #                   NO: $CF5B uses $0180..$01DF, so BOTH Battle and Overworld can use
    #                   $01EE/$01EF/$01F0 safely during popup since stack max depth < 12B!)
    #     Let's map:
    #       $01ED = cur_uniq_idx
    #       $01EE = desc_read_off
    #       $01EF = mode_flag (0=battle $2648, 1=overworld dy/dx metatile)
    #       $01F0 = row/col loop counter
    #     Stack starts at $01FF downward ($01F5..$01FF used, never touches <= $01F0!).
    asm = Asm6502(0x8317)

    lines = [
        "item_entry:",
        "  LDA $50",
        "  CMP #$16",
        "  BEQ battle_bag",
        "  CMP #$06",
        "  BEQ go_ow",
        "  CMP #$1A",
        "  BEQ go_ow",
        "ret_cdb6:",
        "  LDA #$CD",
        "  PHA",
        "  LDA #$B5",
        "  PHA",
        "  JMP $C47E",
        "go_ow:",
        "  JMP ow_from_cdb",

        # ----- BATTLE BAG (Menu 0x16) -----
        "battle_bag:",
        "  LDA $0180",
        "  CMP #$A5",
        "  BNE bt_fresh",
        "  LDA $0181",
        "  CMP #$5A",
        "  BNE bt_fresh",
        "  LDA #$00",
        "  STA $0180",
        "  DEC $7B",
        "  BNE bt_res_pos",
        "  LDA #$01",
        "  STA $54",
        "bt_res_pos:",
        "  LDA $0182",
        "  STA $5B",
        "  LDA $0183",
        "  STA $5C",
        "  LDA #$00",
        "  STA $5D",
        "  STA $5E",
        "  BEQ bt_loop",
        "bt_fresh:",
        "  JSR $CD14",

        "bt_loop:",
        "  JSR $CD1F",
        "  JSR $C0D5",
        "  LDA $F5",
        "  AND #$20",
        "  BNE bt_select",
        "  LDA $F5",
        "  AND #$80",
        "  BNE bt_exit_a",
        "  LDA $F5",
        "  AND #$40",
        "  BEQ bt_loop",
        "  JMP $CDCD",
        "bt_exit_a:",
        "  JMP $CDD0",

        "bt_select:",
        "  LDA $5B",
        "  ASL A",
        "  ADC $5C",
        "  STA $F3",
        "  LDA $78",
        "  CMP #$05",
        "  BCC bt_act_lt5",
        "  ADC #$01",       # Carry=1 -> A + 2 (matches B14:$DF4F)
        "  BNE bt_act_mul8",
        "bt_act_lt5:",
        "  TAX",
        "  LDA $6097,X",
        "bt_act_mul8:",
        "  ASL A",
        "  ASL A",
        "  ASL A",
        "  CLC",
        "  ADC $F3",
        "  TAY",
        "  LDA $6100,Y",
        "  AND #$7F",
        "  JSR lookup_item",
        "  BCS bt_loop",

        "  LDA #$09",
        "  JSR $C4D5",
        "  JSR $CC95",
        "  JSR $C09F",
        "  LDA #$48",
        "  STA $68",
        "  LDA #$26",
        "  STA $69",
        "  LDA #$00",
        "  STA $01EF",
        "  STA $56",
        "  JSR draw_box",
        "  JSR wait_close",

        "  LDA #$A5",
        "  STA $0180",
        "  LDA #$5A",
        "  STA $0181",
        "  LDA $5B",
        "  STA $0182",
        "  LDA $5C",
        "  STA $0183",
        "  LDA #$00",
        "  STA $7B",
        "  LDX #$16",
        "  JMP $FEF8",

        # ----- OVERWORLD BAG (0x06) & SHOP BUY (0x1A) -----
        "ow_from_cdb:",
        "  LDA $50",
        "  CMP #$1A",
        "  BEQ ow_shop_id",
        "  LDA $4A",
        "  ASL A",
        "  ASL A",
        "  ASL A",
        "  CLC",
        "  ADC $5B",
        "  TAY",
        "  LDA $6100,Y",
        "  AND #$7F",
        "  JMP ow_have_id",
        "ow_shop_id:",
        "  JSR $C4E4",
        "  LDA #$0E",
        "  JSR $C482",
        "  LDY $5B",
        "  LDA ($6E),Y",
        "  PHA",
        "  LDA #$0D",
        "  JSR $C482",
        "  PLA",
        "  AND #$7F",
        "  JMP ow_have_id",
        "ow_have_id:",
        "  JSR lookup_item",
        "  BCC ow_show",
        "  JMP ret_cdb6",

        "ow_show:",
        "  LDA #$09",
        "  JSR $C4D5",
        "  JSR $CC95",
        "  JSR $C09F",

        # Save 13 ZP bytes ($60..$63,$87,$54..$5C) into $01E0..$01EC
        "  LDX #$0C",
        "sv_zp:",
        "  LDY zp_save_idx,X",
        "  LDA $0000,Y",
        "  STA $01E0,X",
        "  DEX",
        "  BPL sv_zp",

        # Set attributes = palette #3 ($FF) over 5 metatile rows x 12 cols (dy=+2, dx=-6)
        "  LDA #$02",
        "  JSR $D80F",
        "  LDA #$05",
        "  STA $01F0",
        "ow_attr_row:",
        "  LDA #$FA",
        "  JSR $D82F",
        "  LDY #$0C",
        "ow_attr_col:",
        "  STY $F2",
        "  JSR $D9B9",
        "  LDA $1C",
        "  LSR A",
        "  LDA #$0F",
        "  BCC attr_y_even",
        "  LDA #$F0",
        "attr_y_even:",
        "  STA $F3",
        "  LDA $1E",
        "  LSR A",
        "  LDA #$33",
        "  BCC attr_x_even",
        "  LDA #$CC",
        "attr_x_even:",
        "  AND $F3",
        "  ORA $0780,X",
        "  STA $0780,X",
        "  LDA #$01",
        "  JSR $D837",
        "  LDY $F2",
        "  DEY",
        "  BNE ow_attr_col",

        "  LDA #$FA",
        "  JSR $D82F",
        "  JSR $D9B9",
        "  STX $6C",
        "  LDA #$00",
        "  STA $6A",
        "  LDA #$07",
        "  STA $42",
        "  JSR $DB58",
        "  JSR $C09F",
        "  LDA #$01",
        "  JSR $D817",
        "  DEC $01F0",
        "  BNE ow_attr_row",

        # Draw 24x10 box at dy=+2, dx=-6 in Overworld
        "  LDA $01E0",
        "  STA $60",
        "  LDA $01E1",
        "  STA $61",
        "  LDA $01E2",
        "  STA $62",
        "  LDA $01E3",
        "  STA $63",
        "  LDA #$02",
        "  JSR $D80F",
        "  LDA #$FA",
        "  JSR $D82F",
        "  LDA #$00",
        "  STA $56",
        "  STA $58",
        "  STA $01F0",
        "  LDA #$01",
        "  STA $01EF",
        "  JSR draw_box",
        "  JSR wait_close",

        # Restore bottom 5 Overworld metatile rows (dy=+6 down to +2) + attributes
        "  LDA $01E0",
        "  STA $60",
        "  LDA $01E1",
        "  STA $61",
        "  LDA $01E2",
        "  STA $62",
        "  LDA $01E3",
        "  STA $63",
        "  LDA #$01",
        "  STA $87",
        "  LDA #$FA",
        "  JSR $D80F",
        "  LDA $1C",
        "  STA $60",
        "  LDA $1D",
        "  STA $61",
        "  LDA #$05",
        "  STA $01F0",
        "  JSR $C4E4",
        # Relocated to WRAM $0601..$06FF by $C4E4 so $F563/$F54D can freely switch
        # PRG banks ($09/$0C/$0D/$0E) without unmapping our restore loop!
        # Must use only PC-relative branches & fixed Bank 15 ($C000+) calls before switching back to $0D.
        "ram_rst_lp:",
        "  JSR $C0CE",
        "  JSR $F653",
        "  JSR $F563",
        "  JSR $F54D",
        "  JSR $F621",
        "  JSR $F681",
        "  JSR $F63A",
        "  JSR $C09F",
        "  DEC $01F0",
        "  BNE ram_rst_lp",
        "  LDA #$0D",
        "  JSR $C482",
        "  JMP ow_after_rst",

        # Restore saved ZP bytes & resume cursor polling in Bank 15 $CDB6
        "ow_after_rst:",
        "  LDX #$0C",
        "rs_zp:",
        "  LDY zp_save_idx,X",
        "  LDA $01E0,X",
        "  STA $0000,Y",
        "  DEX",
        "  BPL rs_zp",
        "  JMP ret_cdb6",

        # ----- SHARED HELPERS -----
        # Input: A = item_id & 0x7F. Output: Carry=0 & $01ED = unique_idx if valid, else Carry=1.
        "lookup_item:",
        "  CMP #$17",
        "  BCC li_bad",
        "  CMP #$70",
        "  BCS li_bad",
        "  SEC",
        "  SBC #$17",
        "  TAX",
        "  LDA ITEM_DESC_ID,X",
        "  CMP #$FF",
        "  BEQ li_bad",
        "  STA $01ED",
        "  CLC",
        "  RTS",
        "li_bad:",
        "  SEC",
        "  RTS",

        "draw_box:",
        "  LDX #$17",
        "db_top:",
        "  LDA BOX_TOP,X",
        "  STA $0300,X",
        "  DEX",
        "  BPL db_top",
        "  JSR flush_row",
        "  JSR flush_blank",

        "  JSR prep_blank",
        "  LDY $01ED",
        "  LDA NAME_PTR_LO,Y",
        "  STA $F3",
        "  LDA NAME_PTR_HI,Y",
        "  STA $F4",
        "  LDY #$00",
        "db_nm:",
        "  LDA ($F3),Y",
        "  CMP #$FF",
        "  BEQ db_nm_done",
        "  STA $0300,X",
        "  INX",
        "  INY",
        "  BNE db_nm",
        "db_nm_done:",
        "  JSR flush_row",
        "  JSR flush_blank",

        "  LDA #$00",
        "  STA $01EE",
        "  JSR draw_desc_line",
        "  JSR draw_desc_line",

        "  LDX #$17",
        "db_hint:",
        "  LDA BOX_HINT,X",
        "  STA $0300,X",
        "  DEX",
        "  BPL db_hint",
        "  JSR flush_row",

        "  LDA #$0B",
        "  STA $0300",
        "  LDA #$6F",
        "  STA $0317",
        "  LDA #$0D",
        "  LDX #$16",
        "db_bot:",
        "  STA $0300,X",
        "  DEX",
        "  BNE db_bot",
        "  JMP flush_row",

        "draw_desc_line:",
        "  LDY $01ED",
        "  LDA DESC_PTR_LO,Y",
        "  STA $F3",
        "  LDA DESC_PTR_HI,Y",
        "  STA $F4",
        "  JSR prep_blank",
        "  LDY $01EE",
        "ddl_lp:",
        "  LDA ($F3),Y",
        "  INY",
        "  CMP #$FF",
        "  BEQ ddl_end",
        "  CMP #$FA",
        "  BEQ ddl_nl",
        "  CMP #$80",
        "  BCS ddl_tok",
        "  STA $0300,X",
        "  INX",
        "  BNE ddl_lp",
        "ddl_tok:",
        "  STY $01EE",
        "  SEC",
        "  SBC #$80",
        "  TAY",
        "  LDA TOK_PTR_LO,Y",
        "  STA $14",
        "  LDA TOK_PTR_HI,Y",
        "  STA $15",
        "  LDY #$00",
        "dt_lp:",
        "  LDA ($14),Y",
        "  CMP #$FF",
        "  BEQ dt_done",
        "  STA $0300,X",
        "  INX",
        "  INY",
        "  BNE dt_lp",
        "dt_done:",
        "  LDY $01EE",
        "  BNE ddl_lp",
        "ddl_nl:",
        "  STY $01EE",
        "  JSR flush_row",
        "  JMP flush_blank",
        "ddl_end:",
        "  DEY",
        "  STY $01EE",
        "  JSR flush_row",
        "  JMP flush_blank",

        "flush_blank:",
        "  JSR prep_blank",
        "flush_row:",
        "  LDA #$18",
        "  STA $55",
        "  LDA $01EF",
        "  BNE fr_ow",
        "  LDA $58",
        "  PHA",
        "  LDA #$00",
        "  STA $56",
        "  STA $58",
        "  JSR $DCE3",
        "  JSR $C09F",
        "  PLA",
        "  STA $58",
        "  LDA $68",
        "  CLC",
        "  ADC #$20",
        "  STA $68",
        "  BCC fr_bt_ok",
        "  INC $69",
        "fr_bt_ok:",
        "  RTS",
        "fr_ow:",
        "  JSR $D84F",
        "  LDA $01F0",
        "  BEQ fr_ow_even",
        "  LDA $68",
        "  ORA #$20",
        "  STA $68",
        "fr_ow_even:",
        "  JSR $DCE3",
        "  JSR $C09F",
        "  LDA $01F0",
        "  EOR #$01",
        "  STA $01F0",
        "  BNE fr_ow_ok",
        "  LDA #$01",
        "  JSR $D817",
        "fr_ow_ok:",
        "  RTS",

        "prep_blank:",
        "  LDA #$7D",
        "  STA $0300",
        "  LDA #$7E",
        "  STA $0317",
        "  LDA #$0A",
        "  LDX #$16",
        "pb_lp:",
        "  STA $0300,X",
        "  DEX",
        "  BNE pb_lp",
        "  LDX #$02",
        "  RTS",

        "wait_close:",
        "  JSR $C0D5",
        "  LDA $F5",
        "  AND #$F0",
        "  BEQ wait_close",
        "  LDA #$09",
        "  JMP $C4D5",
    ]
    for line in lines:
        asm.emit(line)
    asm.label("zp_save_idx")
    asm.db([0x60, 0x61, 0x62, 0x63, 0x87, 0x54, 0x55, 0x56, 0x58, 0x59, 0x5A, 0x5B, 0x5C])
    asm.label("BOX_TOP")
    asm.db(box_top)
    asm.label("BOX_HINT")
    asm.db(box_hint)

    assert asm.labels["item_entry"] == 0x8317, hex(asm.labels["item_entry"])
    all_labels = {
        **data_labels,
        **asm.labels,
    }
    total_code_blob = asm.assemble(all_labels)
    assert len(total_code_blob) <= b13_code_len, (
        f"Bank 13 code overflow: {len(total_code_blob)} > {b13_code_len}"
    )

    # Write Bank 13 blocks
    prg[b13_code_off : b13_code_off + len(total_code_blob)] = total_code_blob
    prg[b13_names_off : b13_names_off + len(names_blob)] = names_blob
    prg[b13_descs_off : b13_descs_off + len(descs_blob)] = descs_blob
    prg[b13_ptr_off : b13_ptr_off + len(ptr_blob)] = ptr_blob
    prg[b13_tok_off : b13_tok_off + len(tok_blob)] = tok_blob

    # Patch Bank 15 $CDB3..$CDDE (44B) to detect Select ($F5 & $20) and JMP $ED7B
    cdb3_asm = Asm6502(0xCDB3)
    for line in [
        "cdb_entry:",
        "  JSR $CD14",
        "cdb_loop:",
        "  JSR $CD1F",
        "  JSR $C0D5",
        "  BIT $F5",
        "  BMI cdb_a",
        "  BVS cdb_b",
        "  LDA $F5",
        "  AND #$20",
        "  BEQ cdb_loop",
        "  JMP $ED7B",
        "  NOP",
        "  NOP",
        "cdb_b:",
        "  SEC",
        "  BCS cdb_done",
        "cdb_a:",
        "  LDA #$0A",
        "  JSR $C4D5",
        "  CLC",
        "cdb_done:",
        "  PHP",
        "  JSR $CCA7",
        "  JSR $C47E",
        "  PLP",
        "  RTS",
    ]:
        cdb3_asm.emit(line)
    assert cdb3_asm.labels["cdb_b"] == 0xCDCD, hex(cdb3_asm.labels["cdb_b"])
    assert cdb3_asm.labels["cdb_a"] == 0xCDD0, hex(cdb3_asm.labels["cdb_a"])
    cdb_blob = cdb3_asm.assemble()
    assert len(cdb_blob) <= (0xCDDF - 0xCDB3), f"B15 $CDB3 overflow: {len(cdb_blob)} > 44"
    cdb_off = 0x3C000 + (0xCDB3 - 0xC000)
    # Verify expected original Bank 15 bytes at $CDB3..$CDDE before patching
    assert prg[cdb_off : cdb_off + 6] == bytes([0x20, 0x14, 0xCD, 0xA9, 0x0E, 0x20]), (
        f"Unexpected bytes at B15 $CDB3: {prg[cdb_off : cdb_off + 6].hex()}"
    )
    prg[cdb_off : cdb_off + len(cdb_blob)] = cdb_blob
    if len(cdb_blob) < 44:
        prg[cdb_off + len(cdb_blob) : cdb_off + 44] = b"\xEA" * (44 - len(cdb_blob))

    print(
        f"Patched Item Descriptions: code={len(total_code_blob)}/{b13_code_len}B at $8317, "
        f"names={len(names_blob)}/{b13_names_len}B at $8DA4, "
        f"descs={len(descs_blob)}/{b13_descs_len}B at $97BF, "
        f"ptrs={len(ptr_blob)}/{b13_ptr_len}B at $B4BA, "
        f"tok={len(tok_blob)}/{b13_tok_len}B at $BED3, "
        f"B15 $CDB3={len(cdb_blob)}/44B"
    )
