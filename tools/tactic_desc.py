#!/usr/bin/env python3
"""In-game Battle Tactic Description patch (Press SELECT in Battle Tactic menu).

Places:
  - Bank 14 ($A586, 3B): JMP $ED7B (hook menu 0x17 cursor loop)
  - Bank 15 ($ED7B..$ED82, 8B): switch to Bank 11 & JMP b11_entry
  - Bank 15 ($FEF8..$FEFD, 6B): JSR $C9B8 (redraw Menu 0x17) & JMP $ED7B
  - Bank 11 ($BD2F..$BDFF, 209B + $BF5A..$BFD7, 126B): 6502 ASM code & small tables
  - Bank 11 (free tail after dialogues .. $B9FF): token dictionary + 30 tactic descriptions
"""

from __future__ import annotations

import json
from pathlib import Path
import font_vi

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

# 1-byte shortcut tokens (0x80..0x9F) to pack all 30 descriptions cleanly into Bank 11 free space.
# Tokens never contain '\n' (0xFA) so the 6502 token copier only checks for 0xFF terminator.
TOKENS = [
    "Gần sông. Đánh nước",
    " địch.",
    "1 tướng ta.",
    "nh ",
    "sát thương",
    " đội",
    "toàn",
    " ta.",
    "cho",
    "Giảm nửa",
    "lửa ",
    "Hồi ",
    "ng ",
    "mưu kế",
    "Gần sông. ",
    "lên",
    " bi",
    " 1 địch ",
    " 1 tướng",
    "vừa ",
    "Đánh ",
]


class Asm6502:
    """Minimal 2-pass 6502 assembler with label support."""

    OP_IMP = {
        "BRK": 0x00, "PHP": 0x08, "ASL A": 0x0A, "CLC": 0x18, "PLP": 0x28,
        "ROL A": 0x2A, "SEC": 0x38, "PHA": 0x48, "LSR A": 0x4A, "CLI": 0x58,
        "RTS": 0x60, "PLA": 0x68, "ROR A": 0x6A, "SEI": 0x78, "DEY": 0x88,
        "TXA": 0x8A, "TYA": 0x98, "TXS": 0x9A, "TAY": 0xA8, "TAX": 0xAA,
        "CLV": 0xB8, "TSX": 0xBA, "INY": 0xC8, "DEX": 0xCA, "CLD": 0xD8,
        "INX": 0xE8, "NOP": 0xEA, "SED": 0xF8,
    }
    OP_IMM = {
        "ORA": 0x09, "AND": 0x29, "EOR": 0x49, "ADC": 0x69,
        "LDY": 0xA0, "LDX": 0xA2, "LDA": 0xA9, "CPY": 0xC0,
        "CMP": 0xC9, "CPX": 0xE0, "SBC": 0xE9,
    }
    OP_ZP = {
        "ORA": 0x05, "ASL": 0x06, "BIT": 0x24, "AND": 0x25, "ROL": 0x26,
        "EOR": 0x45, "LSR": 0x46, "ADC": 0x65, "ROR": 0x66, "STY": 0x84,
        "STA": 0x85, "STX": 0x86, "LDY": 0xA4, "LDA": 0xA5, "LDX": 0xA6,
        "CPY": 0xC4, "CMP": 0xC5, "DEC": 0xC6, "CPX": 0xE4, "SBC": 0xE5,
        "INC": 0xE6,
    }
    OP_ABS = {
        "ORA": 0x0D, "ASL": 0x0E, "JSR": 0x20, "BIT": 0x2C, "AND": 0x2D,
        "ROL": 0x2E, "JMP": 0x4C, "EOR": 0x4D, "LSR": 0x4E, "ADC": 0x6D,
        "ROR": 0x6E, "STY": 0x8C, "STA": 0x8D, "STX": 0x8E, "LDY": 0xAC,
        "LDA": 0xAD, "LDX": 0xAE, "CPY": 0xCC, "CMP": 0xCD, "DEC": 0xCE,
        "CPX": 0xEC, "SBC": 0xED, "INC": 0xEE,
    }
    OP_ABSX = {
        "ORA": 0x1D, "ASL": 0x1E, "AND": 0x3D, "ROL": 0x3E, "EOR": 0x5D,
        "LSR": 0x5E, "ADC": 0x7D, "ROR": 0x7E, "STA": 0x9D, "LDY": 0xBC,
        "LDA": 0xBD, "CMP": 0xDD, "DEC": 0xDE, "SBC": 0xFD, "INC": 0xFE,
    }
    OP_ABSY = {
        "ORA": 0x19, "AND": 0x39, "EOR": 0x59, "ADC": 0x79, "STA": 0x99,
        "LDA": 0xB9, "LDX": 0xBE, "CMP": 0xD9, "SBC": 0xF9,
    }
    OP_INDY = {
        "ORA": 0x11, "AND": 0x31, "EOR": 0x51, "ADC": 0x71,
        "STA": 0x91, "LDA": 0xB1, "CMP": 0xD1, "SBC": 0xF1,
    }
    OP_REL = {
        "BPL": 0x10, "BMI": 0x30, "BVC": 0x50, "BVS": 0x70,
        "BCC": 0x90, "BCS": 0xB0, "BNE": 0xD0, "BEQ": 0xF0,
    }

    def __init__(self, org: int):
        self.org = org
        self.pc = org
        self.labels: dict[str, int] = {}
        self.ops: list[tuple[int, str, object]] = []

    def label(self, name: str) -> None:
        assert name not in self.labels, f"Duplicate label {name}"
        self.labels[name] = self.pc

    def db(self, data: bytes | list[int]) -> None:
        b = bytes(data)
        self.ops.append((self.pc, "DB", b))
        self.pc += len(b)

    def emit(self, line: str) -> None:
        s = line.split(";")[0].strip()
        if not s:
            return
        if s.endswith(":"):
            self.label(s[:-1].strip())
            return
        if s in self.OP_IMP:
            self.ops.append((self.pc, "IMP", self.OP_IMP[s]))
            self.pc += 1
            return
        parts = s.split(None, 1)
        mnem = parts[0]
        arg = parts[1].strip() if len(parts) > 1 else ""
        if mnem in self.OP_REL:
            self.ops.append((self.pc, "REL", (self.OP_REL[mnem], arg)))
            self.pc += 2
        elif arg.startswith("#"):
            self.ops.append((self.pc, "IMM", (self.OP_IMM[mnem], arg[1:])))
            self.pc += 2
        elif arg.endswith(",Y") and arg.startswith("("):
            inner = arg[1:-3].strip()
            self.ops.append((self.pc, "ZP", (self.OP_INDY[mnem], inner)))
            self.pc += 2
        elif arg.endswith(",X"):
            inner = arg[:-2].strip()
            self.ops.append((self.pc, "ABS", (self.OP_ABSX[mnem], inner)))
            self.pc += 3
        elif arg.endswith(",Y"):
            inner = arg[:-2].strip()
            self.ops.append((self.pc, "ABS", (self.OP_ABSY[mnem], inner)))
            self.pc += 3
        else:
            # Treat numeric $00..$FF (non-label) as ZP unless JSR/JMP
            if mnem not in ("JSR", "JMP") and arg.startswith("$") and len(arg) == 3:
                self.ops.append((self.pc, "ZP", (self.OP_ZP[mnem], arg)))
                self.pc += 2
            else:
                self.ops.append((self.pc, "ABS", (self.OP_ABS[mnem], arg)))
                self.pc += 3

    def _eval(self, expr: str, extra_labels: dict[str, int]) -> int:
        expr = expr.strip()
        if expr.startswith("$"):
            return int(expr[1:], 16)
        if expr in self.labels:
            return self.labels[expr]
        if expr in extra_labels:
            return extra_labels[expr]
        raise KeyError(f"Unknown symbol: {expr!r}")

    def assemble(self, extra_labels: dict[str, int] | None = None) -> bytes:
        ext = extra_labels or {}
        out = bytearray()
        for pc, kind, val in self.ops:
            if kind == "DB":
                out.extend(val)  # type: ignore[arg-type]
            elif kind == "IMP":
                out.append(val)  # type: ignore[arg-type]
            elif kind in ("IMM", "ZP"):
                op, expr = val  # type: ignore[misc]
                v = self._eval(expr, ext)
                assert 0 <= v <= 0xFF, f"Byte overflow for {expr}: {v}"
                out.extend((op, v))
            elif kind == "REL":
                op, expr = val  # type: ignore[misc]
                tgt = self._eval(expr, ext)
                rel = tgt - (pc + 2)
                assert -128 <= rel <= 127, f"Branch out of range at ${pc:04X} -> {expr} ({rel})"
                out.extend((op, rel & 0xFF))
            elif kind == "ABS":
                op, expr = val  # type: ignore[misc]
                v = self._eval(expr, ext)
                out.extend((op, v & 0xFF, (v >> 8) & 0xFF))
        return bytes(out)


def encode_desc_string(text: str, enc) -> bytes:
    out = bytearray()
    i = 0
    while i < len(text):
        if text[i] == "\n":
            out.append(0xFA)
            i += 1
            continue
        matched = False
        for tidx, tok in enumerate(TOKENS):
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


def _encode_text_with_nl(s: str, enc) -> bytes:
    out = bytearray()
    for part_i, part in enumerate(s.split("\n")):
        if part_i > 0:
            out.append(0xFA)
        if part:
            out.extend(enc(part))
    return bytes(out)


def decode_desc_string(raw: bytes, enc) -> bytes:
    tok_enc = [_encode_text_with_nl(t, enc) for t in TOKENS]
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


def pack_desc_data(tactics: list[dict], base_addr: int, desc_ptr_addr: int) -> tuple[bytes, dict[str, int]]:
    e = font_vi.encode_1tile
    by_id = {int(row["id"], 16): row for row in tactics}

    enc_descs = []
    for tid in range(0x01, 0x1F):
        desc = by_id[tid]["desc"]
        lines = desc.split("\n")
        assert len(lines) == 2, f"Tactic 0x{tid:02X} must have 2 lines: {desc!r}"
        for ln in lines:
            assert len(ln) <= 20, f"Tactic 0x{tid:02X} line > 20 chars ({len(ln)}): {ln!r}"
            _ = e(ln)
        raw = encode_desc_string(desc, e)
        expected = b"\xfa".join(e(ln) for ln in lines)
        assert decode_desc_string(raw, e) == expected, f"Roundtrip failed for 0x{tid:02X}"
        enc_descs.append(raw)

    enc_toks = [_encode_text_with_nl(tok, e) + b"\xff" for tok in TOKENS]

    # Layout at base_addr:
    #   TOK_PTR_LO (len(TOKENS))
    #   TOK_PTR_HI (len(TOKENS))
    #   token strings + description strings
    # (DESC_PTR_LO/HI live in $BF5A..$BF95)
    n_tok = len(TOKENS)
    hdr_size = n_tok * 2
    pool_addr = base_addr + hdr_size

    pool = bytearray()
    tok_addrs = []
    for tb in enc_toks:
        tok_addrs.append(pool_addr + len(pool))
        pool.extend(tb)

    desc_addrs = []
    for db in enc_descs:
        desc_addrs.append(pool_addr + len(pool))
        pool.extend(db)

    blob = bytearray()
    blob.extend(a & 0xFF for a in tok_addrs)
    blob.extend(a >> 8 for a in tok_addrs)
    blob.extend(pool)

    desc_ptr_blob = bytes(a & 0xFF for a in desc_addrs) + bytes(a >> 8 for a in desc_addrs)

    labels = {
        "TOK_PTR_LO": base_addr,
        "TOK_PTR_HI": base_addr + n_tok,
        "DESC_PTR_LO": desc_ptr_addr,
        "DESC_PTR_HI": desc_ptr_addr + 30,
    }
    return bytes(blob), desc_ptr_blob, labels


def patch_tactic_descriptions(prg: bytearray, dstats: dict, menu_end_addr: int) -> None:
    """Assemble and patch tactic description handler & data into Bank 14/15/11."""
    e = font_vi.encode_1tile
    tactics = json.loads((DATA_DIR / "tactics.json").read_text(encoding="utf-8"))

    # 1. Pack token table + description strings into Bank 11 free tail ($B664..$B9FF)
    #    and DESC_PTR_LO/HI (60B) + TP_TABLE (31B) + flush_blank/flush_row into $BF5A..$BFD7 (126B)
    b11_free_start = 0x8380 + dstats["b11_bytes"]
    data_blob, desc_ptr_blob, data_labels = pack_desc_data(tactics, b11_free_start, 0xBF5A)

    assert prg[11 * 0x4000 + 0x3F5A : 11 * 0x4000 + 0x3FD8] == b"\x00" * 126, (
        "Expected zero padding at Bank 11 $BF5A..$BFD7"
    )
    tp_table = bytes(prg[14 * 0x4000 + 0x3BC9 : 14 * 0x4000 + 0x3BC9 + 31])
    bf_data = desc_ptr_blob + tp_table
    bf_code_org = 0xBF5A + len(bf_data)

    asm_bf = Asm6502(bf_code_org)
    for line in [
        "flush_row:",
        "  LDA #$18",
        "  STA $55",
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
        "  BCC fr_no_hi",
        "  INC $69",
        "fr_no_hi:",
        "  RTS",
    ]:
        asm_bf.emit(line)

    # Constant UI byte strings placed right after data_blob in $B664..$B9FF
    box_top = bytes([0x6D, 0x0C, 0x0C, 0x0C]) + e(" Công dụng kế ") + bytes([0x0C, 0x0C, 0x0C, 0x0C, 0x0C, 0x6E])
    assert len(box_top) == 24
    box_hint = bytes([0x7D, 0x0A]) + e("Bấm nút để quay lại") + bytes([0x0A, 0x0A, 0x7E])
    assert len(box_hint) == 24
    txt_ton = bytes([0x0A, 0x70, 0x0A, 0xFF])  # " ► "
    ui_const_blob = box_top + box_hint + txt_ton
    ui_const_org = b11_free_start + len(data_blob)

    const_labels = {
        "TP_TABLE": 0xBF5A + len(desc_ptr_blob),
        "BOX_TOP": ui_const_org,
        "BOX_HINT": ui_const_org + len(box_top),
        "TXT_TON": ui_const_org + len(box_top) + len(box_hint),
    }

    # 2. Assemble Bank 11 ASM into:
    #    - $BD2F..$BDFF (209B): main entry, cursor loop, show_desc header/name
    #    - $8180..$81FF (128B): draw_desc_line, prep_blank
    #    - $B664..$B9FF tail (after data_blob + ui_const_blob): draw_body & wait_close
    asm_main = Asm6502(0xBD2F)
    for line in [
        "b11_entry:",
        "  LDA $50",
        "  CMP #$17",
        "  BEQ is_tactic",
        "  JMP go_b13",

        "is_tactic:",
        "  LDA $0180",
        "  CMP #$A5",
        "  BNE init_fresh",
        "  LDA $0181",
        "  CMP #$5A",
        "  BNE init_fresh",
        "  LDA #$00",
        "  STA $0180",
        "  DEC $7B",
        "  BNE resume_pos",
        "  LDA #$01",
        "  STA $54",
        "resume_pos:",
        "  LDA $0182",
        "  STA $5B",
        "  LDA $0183",
        "  STA $5C",
        "  LDA #$00",
        "  STA $5D",
        "  STA $5E",
        "  BEQ loop",

        "init_fresh:",
        "  JSR $CD14",

        "loop:",
        "  JSR $CD1F",
        "  JSR $C0D5",
        "  LDA $F5",
        "  AND #$20",
        "  BNE show_desc",
        "  LDA $F5",
        "  AND #$80",
        "  BNE exit_a",
        "  LDA $F5",
        "  AND #$40",
        "  BEQ loop",
        "  JMP $CDCD",
        "exit_a:",
        "  JMP $CDD0",

        "show_desc:",
        "  JSR $DF0C",
        "  STY $F3",
        "  LDA $5B",
        "  ASL A",
        "  ADC $5C",
        "  ADC $F3",
        "  TAY",
        "  LDA $65A0,Y",
        "  BEQ loop",
        "  STA $0184",
        "  LDA #$09",
        "  JSR $C4D5",
        "  JSR $CC95",
        "  JSR $C09F",

        "  LDA #$48",
        "  STA $68",
        "  LDA #$26",
        "  STA $69",

        "  LDX #$17",
        "copy_hdr:",
        "  LDA BOX_TOP,X",
        "  STA $0300,X",
        "  DEX",
        "  BPL copy_hdr",
        "  JSR flush_row",

        "  JSR flush_blank",

        "  JSR prep_blank",
        "  LDY $0184",
        "  LDA $BE00,Y",
        "  STA $F3",
        "  LDA $BE20,Y",
        "  STA $F4",
        "  LDY #$00",
        "name_lp:",
        "  LDA ($F3),Y",
        "  CMP #$FF",
        "  BEQ name_done",
        "  STA $0300,X",
        "  INX",
        "  INY",
        "  BNE name_lp",
        "name_done:",
        "  JMP draw_body",

        "resume_save:",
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
        "  LDX #$17",
        "  JMP $FEF8",
    ]:
        asm_main.emit(line)

    body_org = ui_const_org + len(ui_const_blob)
    asm_body = Asm6502(body_org)
    for line in [
        "draw_body:",
        "  LDY #$00",
        "ton_lp:",
        "  LDA TXT_TON,Y",
        "  CMP #$FF",
        "  BEQ ton_done",
        "  STA $0300,X",
        "  INX",
        "  INY",
        "  BNE ton_lp",
        "ton_done:",
        "  LDY $0184",
        "  LDA TP_TABLE,Y",
        "  CMP #$0A",
        "  BCC one_digit",
        "  SBC #$0A",
        "  PHA",
        "  LDA #$01",
        "  STA $0300,X",
        "  INX",
        "  PLA",
        "one_digit:",
        "  STA $0300,X",
        "  INX",
        "  LDA #$0A",
        "  STA $0300,X",
        "  INX",
        "  LDA #$1C",
        "  STA $0300,X",
        "  INX",
        "  LDA #$1B",
        "  STA $0300,X",
        "  JSR flush_row",

        "  JSR flush_blank",

        "  LDA #$00",
        "  STA $0186",
        "  JSR draw_desc_line",
        "  JSR draw_desc_line",

        "  LDX #$17",
        "copy_hint:",
        "  LDA BOX_HINT,X",
        "  STA $0300,X",
        "  DEX",
        "  BPL copy_hint",
        "  JSR flush_row",

        "  LDA #$0B",
        "  STA $0300",
        "  LDA #$6F",
        "  STA $0317",
        "  LDA #$0D",
        "  LDX #$16",
        "bot_lp:",
        "  STA $0300,X",
        "  DEX",
        "  BNE bot_lp",
        "  JSR flush_row",

        "wait_close:",
        "  JSR $C0D5",
        "  LDA $F5",
        "  AND #$F0",
        "  BEQ wait_close",
        "  LDA #$09",
        "  JSR $C4D5",
        "  JMP resume_save",

        # Dispatch non-tactic Select menus (Menu 0x16/0x06/0x1A/etc.) to Bank 13 $8317
        # via Bank 15 $C4E4 RAM trampoline ($0601..), leaving Bank 15 untouched.
        "go_b13:",
        "  JSR $C4E4",
        "  LDA #$0D",
        "  JSR $C482",
        "  JMP $8317",
    ]:
        asm_body.emit(line)

    asm_helpers = Asm6502(0x8180)
    for line in [
        "draw_desc_line:",
        "  LDY $0184",
        "  DEY",
        "  LDA DESC_PTR_LO,Y",
        "  STA $F3",
        "  LDA DESC_PTR_HI,Y",
        "  STA $F4",
        "  JSR prep_blank",
        "  LDY $0186",
        "rdl_lp:",
        "  LDA ($F3),Y",
        "  INY",
        "  CMP #$FF",
        "  BEQ rdl_end",
        "  CMP #$FA",
        "  BEQ rdl_nl",
        "  CMP #$80",
        "  BCS rdl_tok",
        "  STA $0300,X",
        "  INX",
        "  BNE rdl_lp",
        "rdl_tok:",
        "  STY $0186",
        "  SEC",
        "  SBC #$80",
        "  TAY",
        "  LDA TOK_PTR_LO,Y",
        "  STA $14",
        "  LDA TOK_PTR_HI,Y",
        "  STA $15",
        "  LDY #$00",
        "tok_lp:",
        "  LDA ($14),Y",
        "  CMP #$FF",
        "  BEQ tok_done",
        "  STA $0300,X",
        "  INX",
        "  INY",
        "  BNE tok_lp",
        "tok_done:",
        "  LDY $0186",
        "  BNE rdl_lp",
        "rdl_nl:",
        "  STY $0186",
        "  JSR flush_row",
        "  JMP flush_blank",
        "rdl_end:",
        "  DEY",
        "  STY $0186",
        "  JSR flush_row",
        "  JMP flush_blank",

        "flush_blank:",
        "  JSR prep_blank",
        "  JMP flush_row",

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
    ]:
        asm_helpers.emit(line)

    all_labels = {
        **data_labels, **const_labels,
        **asm_main.labels, **asm_body.labels, **asm_helpers.labels, **asm_bf.labels,
    }
    code_main = asm_main.assemble(all_labels)
    code_body = asm_body.assemble(all_labels)
    code_helpers = asm_helpers.assemble(all_labels)
    code_bf = asm_bf.assemble(all_labels)

    assert len(bf_data) + len(code_bf) <= 126, (
        f"Bank 11 $BF5A overflow: {len(bf_data) + len(code_bf)} > 126"
    )
    assert len(code_main) <= (0xBE00 - 0xBD2F), f"Main ASM overflow at $BD2F: {len(code_main)} > {0xBE00 - 0xBD2F}"
    assert len(code_helpers) <= 128, f"Helper ASM overflow at $8180: {len(code_helpers)} > 128"
    assert body_org + len(code_body) <= 0xBA00, (
        f"Body ASM overflow at ${body_org:04X}: ${body_org + len(code_body):04X} > $BA00"
    )
    assert prg[11 * 0x4000 + 0x3D2F : 11 * 0x4000 + 0x3E00] == b"\x00" * (0xBE00 - 0xBD2F), (
        "Expected zero padding at Bank 11 $BD2F..$BDFF"
    )
    assert prg[11 * 0x4000 + 0x0180 : 11 * 0x4000 + 0x0200] == b"\x00" * 128, (
        "Expected zero padding at Bank 11 $8180..$81FF"
    )

    b11_data_off = 11 * 0x4000 + (b11_free_start - 0x8000)
    prg[b11_data_off : b11_data_off + len(data_blob)] = data_blob
    u_off = 11 * 0x4000 + (ui_const_org - 0x8000)
    prg[u_off : u_off + len(ui_const_blob)] = ui_const_blob
    b_off = 11 * 0x4000 + (body_org - 0x8000)
    prg[b_off : b_off + len(code_body)] = code_body

    prg[11 * 0x4000 + 0x3F5A : 11 * 0x4000 + 0x3F5A + len(bf_data)] = bf_data
    bf_c_off = 11 * 0x4000 + (bf_code_org - 0x8000)
    prg[bf_c_off : bf_c_off + len(code_bf)] = code_bf

    prg[11 * 0x4000 + 0x3D2F : 11 * 0x4000 + 0x3D2F + len(code_main)] = code_main
    prg[11 * 0x4000 + 0x0180 : 11 * 0x4000 + 0x0180 + len(code_helpers)] = code_helpers

    # 4. Patch Bank 15 trampolines:
    #    $ED7B..$ED82 (8B before tw_code at $ED83): LDA #$0B; JSR $C482; JMP $BD2F
    assert menu_end_addr <= 0xED7B, f"Menu end (${menu_end_addr:04X}) overlaps $ED7B!"
    tramp_enter = bytes([0xA9, 0x0B, 0x20, 0x82, 0xC4, 0x4C, 0x2F, 0xBD])
    prg[0x3C000 + (0xED7B - 0xC000) : 0x3C000 + (0xED83 - 0xC000)] = tramp_enter

    #    $FEF8..$FEFD (6B inside 8B zero padding $FEF8..$FEFF): JSR $C9B8; JMP $ED7B
    assert prg[0x3FEF8:0x3FF00] == b"\x00" * 8, "Unexpected non-zero bytes at $FEF8..$FEFF"
    tramp_redraw = bytes([0x20, 0xB8, 0xC9, 0x4C, 0x7B, 0xED])
    prg[0x3FEF8 : 0x3FEF8 + len(tramp_redraw)] = tramp_redraw

    # 5. Patch Bank 14 $A586: JMP $CDB3 -> JMP $ED7B
    b14_a586 = 14 * 0x4000 + (0xA586 - 0x8000)
    assert prg[b14_a586 : b14_a586 + 3] == bytes([0x4C, 0xB3, 0xCD]), (
        f"Unexpected bytes at B14 $A586: {prg[b14_a586 : b14_a586 + 3].hex()}"
    )
    prg[b14_a586 : b14_a586 + 3] = bytes([0x4C, 0x7B, 0xED])

    print(
        f"Patched Tactic Descriptions: pool={len(data_blob) + len(ui_const_blob) + len(code_body)}B "
        f"at ${b11_free_start:04X}..${body_org + len(code_body) - 1:04X} "
        f"({0xBA00 - (body_org + len(code_body))}B free), "
        f"main={len(code_main)}/{0xBE00 - 0xBD2F}B at $BD2F, "
        f"helpers={len(code_helpers)}/128B at $8180, "
        f"bf={len(bf_data) + len(code_bf)}/126B at $BF5A"
    )
