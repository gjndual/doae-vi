#!/usr/bin/env python3
"""Extract all text tables, menus, officers, items, tactics, cities, and dialogues
from Destiny of an Emperor (USA).nes into JSON files under data/."""

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROM_PATH = ROOT / "Destiny of an Emperor (USA).nes"
DATA_DIR = ROOT / "data"

# Base character table (PRG 0x27A00..0x27DFF, tiles 0x00..0x7F)
TILE_TO_CHAR = {i: chr(ord("0") + i) for i in range(10)}
TILE_TO_CHAR[0x0A] = " "
for i in range(26):
    TILE_TO_CHAR[0x10 + i] = chr(ord("A") + i)
for i in range(16):
    TILE_TO_CHAR[0x30 + i] = chr(ord("a") + i)
TILE_TO_CHAR[0x2C] = "q"
TILE_TO_CHAR[0x2D] = "r"
TILE_TO_CHAR[0x2E] = "s"
TILE_TO_CHAR[0x2F] = "t"
TILE_TO_CHAR[0x64] = "u"
TILE_TO_CHAR[0x65] = "v"
TILE_TO_CHAR[0x66] = "w"
TILE_TO_CHAR[0x67] = "x"
TILE_TO_CHAR[0x68] = "y"
TILE_TO_CHAR[0x69] = "z"
TILE_TO_CHAR[0x60] = '"'
TILE_TO_CHAR[0x61] = "'"
TILE_TO_CHAR[0x62] = ","
TILE_TO_CHAR[0x63] = "."
TILE_TO_CHAR[0x77] = "("
TILE_TO_CHAR[0x78] = "·"
TILE_TO_CHAR[0x79] = "-"
TILE_TO_CHAR[0x7A] = "!"
TILE_TO_CHAR[0x7B] = "?"
TILE_TO_CHAR[0x7C] = "/"
TILE_TO_CHAR[0x7F] = "×"


def decode_tiles(bs):
    out = []
    for b in bs:
        if b in TILE_TO_CHAR:
            out.append(TILE_TO_CHAR[b])
        else:
            out.append(f"<{b:02X}>")
    return "".join(out)


def read_ff_string(prg, off, max_len=64, stop_ge=0xFF):
    out = []
    for _ in range(max_len):
        b = prg[off]
        if b >= stop_ge:
            break
        out.append(b)
        off += 1
    return bytes(out)


def main():
    DATA_DIR.mkdir(exist_ok=True)
    rom = ROM_PATH.read_bytes()
    prg = rom[16:]

    # 1. Dictionaries (Bank 12 $9B00/$9C00 and Bank 13 $B700/$B800)
    dict_b12 = []
    for i in range(256):
        addr = prg[0x31B00 + i] | (prg[0x31C00 + i] << 8)
        off = 0x30000 + (addr - 0x8000)
        raw = read_ff_string(prg, off, 64, 0xFF)
        dict_b12.append({"id": i, "addr": f"${addr:04X}", "text": decode_tiles(raw)})

    dict_b13 = []
    for i in range(256):
        addr = prg[0x37700 + i] | (prg[0x37800 + i] << 8)
        off = 0x34000 + (addr - 0x8000)
        raw = read_ff_string(prg, off, 64, 0xFF)
        dict_b13.append({"id": i, "addr": f"${addr:04X}", "text": decode_tiles(raw)})

    # 2. Cities (Bank 15 $FC00/$FC40, 64 slots)
    cities = []
    city_map = {}
    for i in range(64):
        addr = prg[0x3FC00 + i] | (prg[0x3FC40 + i] << 8)
        off = 0x3C000 + (addr - 0xC000)
        raw = read_ff_string(prg, off, 40, 0xFF)
        txt = decode_tiles(raw)
        city_map[i] = txt
        cities.append({"id": f"0x{i:02X}", "addr": f"${addr:04X}", "en": txt, "vi": ""})

    # 3. Officers (Bank 12 $A600/$A700, 0x00..0xD8)
    officers = []
    off_map = {}
    for i in range(0xD9):
        addr = prg[0x32600 + i] | (prg[0x32700 + i] << 8)
        off = 0x30000 + (addr - 0x8000)
        stats = prg[off : off + 0x14]
        raw = read_ff_string(prg, off + 0x14, 40, 0xFE)
        term = prg[off + 0x14 + len(raw)]
        txt = decode_tiles(raw)
        off_map[i] = txt
        officers.append({
            "id": f"0x{i:02X}",
            "addr": f"${addr:04X}",
            "stats_hex": stats.hex(),
            "term": f"0x{term:02X}",
            "en": txt,
            "vi": "",
        })

    # 4. Items (Bank 11 $BA00/$BA70, 0x00..0x6F)
    items = []
    item_map = {}
    for i in range(0x70):
        addr = prg[0x2FA00 + i] | (prg[0x2FA70 + i] << 8)
        off = 0x2C000 + (addr - 0x8000)
        hdr = prg[off : off + 2]
        raw = read_ff_string(prg, off + 2, 40, 0xFF)
        txt = decode_tiles(raw)
        item_map[i] = txt
        items.append({
            "id": f"0x{i:02X}",
            "addr": f"${addr:04X}",
            "hdr_hex": hdr.hex(),
            "en": txt,
            "vi": "",
        })

    # 5. Tactics (Bank 11 $BE00/$BE20, 0x00..0x1F)
    tactics = []
    for i in range(0x20):
        addr = prg[0x2FE00 + i] | (prg[0x2FE20 + i] << 8)
        if not (0x8000 <= addr < 0xC000):
            continue
        off = 0x2C000 + (addr - 0x8000)
        raw = read_ff_string(prg, off, 40, 0xFF)
        tactics.append({
            "id": f"0x{i:02X}",
            "addr": f"${addr:04X}",
            "en": decode_tiles(raw),
            "vi": "",
        })

    # 6. Bank 15 Menus ($EDA8/$EDD8, 47 entries)
    menus = []
    for i in range(47):
        addr = prg[0x3EDA8 + i] | (prg[0x3EDD8 + i] << 8)
        off = 0x3C000 + (addr - 0xC000)
        # First 3 bytes are window header (flags/X, Y, width/mode); body ends at 0xFF (or before $EDA8)
        raw = list(prg[off : off + 3])
        k = 3
        while off + k < 0x3EDA8 and k < 256:
            b = prg[off + k]
            raw.append(b)
            k += 1
            if b == 0xFF:
                break
        hdr = bytes(raw[:3]).hex()
        body = bytes(raw[3:])
        menus.append({
            "id": i,
            "addr": f"${addr:04X}",
            "hdr_hex": hdr,
            "raw_hex": bytes(raw).hex(),
            "preview": decode_tiles(body[:-1] if body.endswith(b"\xff") else body).replace("<FA>", "\n"),
        })

    # 7. Title Menu (Bank 13 $90E9..$9136)
    title_menu = []
    for i in range(4):
        addr = prg[0x350E9 + i * 2] | (prg[0x350E9 + i * 2 + 1] << 8)
        off = 0x34000 + (addr - 0x8000)
        raw = read_ff_string(prg, off, 40, 0xFF)
        title_menu.append({
            "id": i,
            "addr": f"${addr:04X}",
            "en": decode_tiles(raw),
            "vi": "",
        })

    # 8. Dialogues (Bank 10 & Bank 11)
    def decode_dialogue_at(bank_off, addr):
        off = bank_off + (addr - 0x8000)
        start_off = off
        out = []
        steps = 0
        while steps < 500:
            steps += 1
            b = prg[off]
            off += 1
            if b == 0xFF:
                out.append("{END}")
                break
            elif b == 0xFE:
                out.append("{CLS}")
            elif b == 0xFD:
                out.append("\n")
            elif b == 0xFC:
                out.append("{PAUSE}\n")
            elif b == 0xFB:
                out.append("{BR}")
            elif b == 0xFA:
                out.append("{INDENT}")
            elif b == 0xF9:
                l2, h2 = prg[off], prg[off + 1]
                off += 2
                out.append(f"{{JMP:${h2:02X}{l2:02X}}}")
                break
            elif b == 0xF8:
                l2, h2 = prg[off], prg[off + 1]
                off += 2
                out.append(f"{{ASM:${h2:02X}{l2:02X}}}")
            elif b < 0x80:
                out.append(TILE_TO_CHAR.get(b, f"<{b:02X}>"))
            else:
                if b == 0xEC:
                    out.append(".{END}")
                    break
                elif b == 0xEB:
                    out.append(". ")
                elif b == 0xEA:
                    out.append(", ")
                else:
                    lead = " " if (b & 0x40) == 0 else ""
                    trail = " " if (b & 0x20) == 0 else ""
                    v = b | 0x60
                    if v < 0xEE:
                        v |= 0x10
                    case = v - 0xEE
                    if case == 0:
                        txt = dict_b12[prg[off]]["text"]
                        off += 1
                    elif case == 1:
                        widx = prg[off]
                        off += 1
                        txt = city_map.get(widx - 0x40, f"{{CITY:0x{widx:02X}}}")
                    elif case == 2:
                        txt = dict_b13[prg[off]]["text"]
                        off += 1
                    elif case == 3:
                        widx = prg[off] & 0x7F
                        off += 1
                        txt = item_map.get(widx, f"{{ITEM:0x{widx:02X}}}")
                    elif case == 4:
                        widx = prg[off]
                        off += 1
                        txt = off_map.get(widx, f"{{OFF:0x{widx:02X}}}")
                    elif case == 5:
                        txt = "{OFF_6E_4D}"
                    elif case == 6:
                        txt = "{OFF_4C_4B}"
                    elif case == 7:
                        txt = "{OFF_4A}"
                    elif case == 8:
                        txt = "{OFF_4C_4B_2}"
                    elif case == 9:
                        txt = "{OFF_72}"
                    else:
                        txt = f"{{C{case}}}"
                    out.append(lead + txt + trail)
        return "".join(out), prg[start_off:off].hex()

    def extract_bank_dialogues(bank_num, bank_off, max_ptrs):
        ptrs = []
        unique = {}
        for i in range(max_ptrs):
            addr = prg[bank_off + i] | (prg[bank_off + 0x200 + i] << 8)
            if 0x8000 <= addr < 0xC000:
                ptrs.append({"id": i, "addr": f"${addr:04X}"})
                if addr not in unique:
                    en, raw_hex = decode_dialogue_at(bank_off, addr)
                    unique[addr] = {
                        "addr": f"${addr:04X}",
                        "raw_hex": raw_hex,
                        "en": en,
                        "vi": "",
                    }
            else:
                ptrs.append({"id": i, "addr": f"${addr:04X}"})
        entries = [unique[a] for a in sorted(unique.keys())]
        return {"bank": bank_num, "pointers": ptrs, "strings": entries}

    dlg_b10 = extract_bank_dialogues(10, 0x28000, 488)
    dlg_b11 = extract_bank_dialogues(11, 0x2C000, 384)

    outputs = {
        "dict_b12.json": dict_b12,
        "dict_b13.json": dict_b13,
        "cities.json": cities,
        "officers.json": officers,
        "items.json": items,
        "tactics.json": tactics,
        "menus.json": menus,
        "title_menu.json": title_menu,
        "dialogues_b10.json": dlg_b10,
        "dialogues_b11.json": dlg_b11,
    }
    for fname, obj in outputs.items():
        (DATA_DIR / fname).write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"Wrote data/{fname}")

    print(
        f"Summary: B10={len(dlg_b10['strings'])} unique strings, "
        f"B11={len(dlg_b11['strings'])} unique strings, "
        f"Officers={len(officers)}, Items={len(items)}, Tactics={len(tactics)}, "
        f"Cities={len(cities)}, Menus={len(menus)}"
    )


if __name__ == "__main__":
    main()
