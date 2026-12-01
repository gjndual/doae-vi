#!/usr/bin/env python3
"""Build Destiny of an Emperor (VI).nes — Phase 1 Vietnamese localization.

Patches:
  1. Bank 09 ($BA00..$BDFF, PRG 0x27A00..0x27DFF): 1bpp Vietnamese font
  2. Bank 13 ($8990..$8A3F, PRG 0x34990..0x34A3F): Title screen PUSH START & Copyright
  3. Bank 13 ($90E9..$9136, PRG 0x350E9..0x35136): Title menu
  4. Bank 15 ($E9A2..$EE07, PRG 0x3E9A2..0x3EE07): In-game menus & windows
  5. Bank 15 ($FC00..$FDD1, PRG 0x3FC00..0x3FDD1): City / location names
  6. Bank 11 ($BE00..$BF36, PRG 0x2FE00..0x2FF36): Tactic names
  7. Bank 11 ($BA00..$BD2C, PRG 0x2FA00..0x2FD2C): Item / weapon / armor names
  8. Bank 12 ($A600..$BE15, PRG 0x32600..0x33E15): Officer names
"""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import font_vi
import pack_dialogues
import bank7_vi
import tactic_desc
import item_desc

SRC_ROM = ROOT / "Destiny of an Emperor (USA).nes"
OUT_ROM = ROOT / "Destiny of an Emperor (VI).nes"
DATA_DIR = ROOT / "data"


# Clean Vietnamese translations for text-bearing Bank 15 menu entries.
# Preserves exact 3-byte window headers, <F8><addr> ASM calls, and layout columns.
def build_menu_table(prg: bytes):
    # Read original 47 entries
    orig = []
    for i in range(47):
        addr = prg[0x3EDA8 + i] | (prg[0x3EDD8 + i] << 8)
        off = 0x3C000 + (addr - 0xC000)
        raw = list(prg[off : off + 3])
        k = 3
        while off + k < 0x3EDA8 and k < 256:
            b = prg[off + k]
            raw.append(b)
            k += 1
            if b == 0xFF:
                break
        orig.append((i, addr, bytes(raw)))

    e = font_vi.encode_1tile
    # Helper to build a menu block with raw bytes/tokens
    # Tokens: 0x0B='└', 0x0C='─'(top), 0x0D='─'(bot), 0x6D='┌', 0x6E='┐', 0x6F='┘', 0x7D='│', 0x7E='│', 0xFA='\n', 0xFB, 0xFC, 0xFE, 0xFF
    repl = {}

    # [00] $E9A2: Command menu (width 10 inside borders)
    repl[0] = (
        bytes.fromhex("fa020c6d0c0c") + e("Lệnh") + bytes.fromhex("0c0c0c0c6efa")
        + e("Hỏi") + b"\xfa"
        + e("Tìm") + b"\xfa"
        + e("Trận") + b"\xfa"
        + e("Tướng") + b"\xfa"
        + e("Túi") + b"\xff"
    )

    # [02] $E9DD: YES / NO
    repl[2] = bytes.fromhex("020308fa") + e("Có") + b"\xfa" + e("Không") + b"\xff"

    # [04] $E9F1: ORDER / STRAT.
    repl[4] = bytes.fromhex("02020afa") + e("Thứ tự") + b"\xfa" + e("Quân sư") + b"\xff"

    # [07] $EA14: USE / PASS / EQUIP / DROP
    repl[7] = (
        bytes.fromhex("020308fa")
        + e("Dùng") + b"\xfa"
        + e("Trao") + b"\xfa"
        + e("Mặc") + b"\xfa"
        + e("Bỏ") + b"\xff"
    )

    # [08] $EA2C shares [09] $EA35 and [10] $EA65!
    # Original:
    # [08] ff f9 08 0a fb f8 f2 d4 fe  (9 bytes)
    # [09] fa fd 14 0a fb STR  <F8>(<85><FB>INT  <F8>(<85><FB>A.P  <F8>(<85><FB>A.C  <F8>(<85><FB><F8><0D><86><F8>(<85><FE>
    # [10] 00 00 0e 6d 0c 0c 0c TACTIC 0c 0c 0c 6e fa f8 0e b7 fb ff
    part10 = (
        bytes.fromhex("00000e6d0c0c0c") + e("Mưu kế") + bytes.fromhex("0c0c0c6efaf80eb7fbff")
    )
    part09_body = (
        bytes.fromhex("fafd140afb")
        + e("Sức  ") + bytes.fromhex("f87785fb")
        + e("Trí  ") + bytes.fromhex("f87785fb")
        + e("Công ") + bytes.fromhex("f87785fb")
        + e("Thủ  ") + bytes.fromhex("f87785fb")
        + e("Mưu  ") + bytes.fromhex("f87785fe")
    )
    part08 = bytes.fromhex("fff9080afbf8f2d4fe") + part09_body + part10
    repl[8] = ("COMPOUND_8_9_10", part08, 9, 9 + len(part09_body))  # offsets of [09] and [10] inside [08]

    # [11] $EA7C: EQUIP box (23 bytes)
    repl[11] = (
        bytes.fromhex("02f90e6d0c") + e("Trang bị") + bytes.fromhex("0c0c6efaf83486fbff")
    )

    # [13] $EA9C: LEVEL01 box (keep 00 01 at exact offset!)
    repl[13] = (
        bytes.fromhex("fb010c6d0c")
        + e("Cấp  ")
        + bytes.fromhex("00010c0c6efa0af85896fa0af86596fa0af87296ff")
    )

    # [17] $EAE5: BATTLE ALL-OUT / TACTIC RETREAT / DEFEND REPORT / ITEM
    repl[17] = (
        bytes.fromhex("02fc11fa")
        + e("Đánh   Tự đánh") + b"\xfa"
        + e("Mưu kế Rút lui") + b"\xfa"
        + e("Thủ    Báo cáo") + b"\xfa"
        + e("Túi") + b"\xff"
    )

    # [18] $EB1A: BATTLE / TACTIC / DEFEND / ITEM
    repl[18] = (
        bytes.fromhex("02fc09fa")
        + e("Đánh") + b"\xfa"
        + e("Mưu kế") + b"\xfa"
        + e("Thủ") + b"\xfa"
        + e("Túi") + b"\xff"
    )

    # [23] $EB75: TP LEFT box (24 chars wide; cols 12-13 hold 2-digit TP, cols 15-21 hold Sel►Xem)
    repl[23] = (
        bytes.fromhex("02fc186d0c0c")
        + e("Mưu lực    ") + b"\x0c" + e("Sel") + b"\x70" + e("Xem")
        + bytes.fromhex("0c6efaf89996f80eb7f80eb7faf80eb7f80eb7faf80eb7f80eb7ff")
    )

    # [24] $EBA9: Shop/Inn MONEY & FOOD box -> updated $923E -> $9239 for 'Lương'
    repl[24] = bytes.fromhex("ff020afaf82292faf83992ff")

    # [25] $EBB5: FOOD / MONEY table
    repl[25] = (
        bytes.fromhex("fbf90e6d")
        + e("Lương") + bytes.fromhex("0c0c") + e("Tiền") + bytes.fromhex("0c6e")
        + bytes.fromhex("fa0a0a030000700a0a010000fa0a03000000700a01000000fa0300000000700100000000ff")
    )

    # [28] $EBFD: BUY / SELL
    repl[28] = bytes.fromhex("ff0308fa") + e("Mua") + b"\xfa" + e("Bán") + b"\xff"

    # [31] $EC1D: STATS / NEW MEM / DEL MEM / FIRE
    repl[31] = (
        bytes.fromhex("02030afa")
        + e("Chỉ số") + b"\xfa"
        + e("Thêm") + b"\xfa"
        + e("Rút") + b"\xfa"
        + e("Đuổi") + b"\xff"
    )

    # [33] $EC45: CONVERT / LET GO
    repl[33] = bytes.fromhex("ff020afa") + e("Thu") + b"\xfa" + e("Thả") + b"\xff"

    # [34] $EC58: Train/Palace MONEY, FOOD, EXP -> updated $923E -> $9239
    repl[34] = bytes.fromhex("fa010cfa0af82292fa0af83992fa0af85592ff")

    # [36] $EC74: RECORD / INVITE
    repl[36] = bytes.fromhex("02030afa") + e("Lưu") + b"\xfa" + e("Mời") + b"\xff"

    # [37] $EC86: YES / NO
    repl[37] = bytes.fromhex("02ff08fa") + e("Có") + b"\xfa" + e("Không") + b"\xff"

    # [38] $EC91 shares [39] $ED44! (Name Entry screen — exact 188 bytes)
    ne_grid = (
        bytes.fromhex("fcfb180afb")
        + e("0 1 2 3 4 5 6 7 8 9") + b"\xfb"
        + e("A B C D Đ G H I   !") + b"\xfb"
        + e("K L M N O P Q R ă Lùi. ") + b"\xfb"
        + e("S T U V X Y Ý â Tới. ") + b"\xfb"
        + e("  , . ? ! á à ả   Xong") + b"\xfb"
        + e("a b c d e ê g h") + b"\xfb"
        + e("i k l m n o ô ơ") + b"\xfb"
        + e("p q r s t u ư v") + b"\xfb"
        + e("x y") + b"\xfe\xfb"
    )
    ne_tail = bytes.fromhex("fbfa18faf80990fbff")  # [39] $ED44
    repl[38] = ("COMPOUND_38_39", ne_grid + ne_tail[1:], len(ne_grid) - 1)

    # [41] $ED56: FAST / MEDIUM / SLOW
    repl[41] = bytes.fromhex("ff0309fa") + e("Nhanh") + b"\xfa" + e("Vừa") + b"\xfa" + e("Chậm") + b"\xff"

    # [42] $ED6B: YES / NO
    repl[42] = bytes.fromhex("ffff06fa") + e("Có") + b"\xfa" + e("Không") + b"\xff"

    # [45] $ED88 shares [46] $ED98: SOLDIER
    part46 = bytes.fromhex("fdfc080a0a0a0a0a0a0a0afaf8f2d4fe")
    part45 = bytes.fromhex("00f90d0afb") + e("Binh sĩ") + bytes.fromhex("f81f86fe") + part46
    repl[45] = ("COMPOUND_45_46", part45, len(part45) - len(part46))

    # Pack all 47 menu entries sequentially from $E9A2..$EDA7!
    buf = bytearray()
    addrs = {}
    skip = {9, 10, 16, 39, 46}
    for i, old_addr, raw in orig:
        if i in skip:
            continue
        cur_addr = 0xE9A2 + len(buf)
        if i == 15:
            addrs[15] = cur_addr
            addrs[16] = cur_addr + 23
            buf.extend(raw)
        elif i in repl:
            val = repl[i]
            if isinstance(val, tuple):
                tag = val[0]
                if tag == "COMPOUND_8_9_10":
                    _, blob, off9, off10 = val
                    addrs[8] = cur_addr
                    addrs[9] = cur_addr + off9
                    addrs[10] = cur_addr + off10
                    buf.extend(blob)
                elif tag == "COMPOUND_38_39":
                    _, blob, off39 = val
                    addrs[38] = cur_addr
                    addrs[39] = cur_addr + off39
                    buf.extend(blob)
                elif tag == "COMPOUND_45_46":
                    _, blob, off46 = val
                    addrs[45] = cur_addr
                    addrs[46] = cur_addr + off46
                    buf.extend(blob)
            else:
                addrs[i] = cur_addr
                buf.extend(val)
        else:
            addrs[i] = cur_addr
            buf.extend(raw)

    max_size = 0x3EDA8 - 0x3E9A2
    assert len(buf) <= max_size, f"Menu overflow: {len(buf)} > {max_size} bytes!"
    print(f"Menus packed: {len(buf)}/{max_size} bytes ({max_size - len(buf)} bytes free)")
    return bytes(buf), addrs


def apply_two_row_asm_patch(prg: bytearray, menu_end_addr: int) -> None:
    """Install Bank 15 6502 ASM hooks for 2-row accented dialogue & ' quân' suffix."""
    # 1. Typewriter hook at $ED83..$EDA7 (37 bytes inside freed Bank 15 menu tail)
    tw_code = bytes.fromhex(
        "b90003c90af01848"
        "a5699d0004e8"
        "a5689d0004e8"
        "a9019d0004e8"
        "689d0004e8"
        "a5f49d000460"
    )
    assert len(tw_code) == 37
    tw_addr = 0xEDA8 - len(tw_code)
    assert menu_end_addr <= tw_addr, (
        f"Menu table (${menu_end_addr:04X}) overlaps typewriter hook (${tw_addr:04X})!"
    )
    tw_off = 0x3C000 + (tw_addr - 0xC000)
    prg[tw_off : tw_off + len(tw_code)] = tw_code

    # Patch $DC6A: LDA $F4; STA $0400,X -> JSR tw_addr; NOP; NOP
    assert prg[0x3DC6A:0x3DC6F] == bytes.fromhex("a5f49d0004"), "Unexpected bytes at $DC6A"
    prg[0x3DC6A:0x3DC6F] = bytes([0x20, tw_addr & 0xFF, tw_addr >> 8, 0xEA, 0xEA])

    # 2. Replace "'s army" ($D564..$D576) with " quân" & put 2-row handler at $D577..$D589
    assert prg[0x3D564:0x3D568] == bytes.fromhex("9023a961") and prg[0x3D589] == 0x60, (
        "Unexpected bytes at $D564..$D589"
    )
    quân_rev = font_vi.encode_1tile(" quân")[::-1]
    assert len(quân_rev) == 5
    army_vi = bytes.fromhex("900ba004b972d520a9d38810f760") + quân_rev
    assert len(army_vi) == 19
    prg[0x3D564:0x3D577] = army_vi

    handler_2row = bytes.fromhex("c8b1519d0003c8b1519d1803e8c884534c4ad2")
    assert len(handler_2row) == 19
    prg[0x3D577:0x3D58A] = handler_2row

    # 3. Trampoline at $FFE0..$FFEF (16 bytes in verified zero padding $FFE0..$FFEF)
    # Must reload Y=$53 before handler_2row because $D28A overwrote Y with the token byte!
    assert prg[0x3FFE0:0x3FFF0] == b"\x00" * 16, "Unexpected non-zero bytes at $FFE0..$FFEF"
    tramp = bytes.fromhex("98c9edf0064809604cb9d2a4534c77d5")
    assert len(tramp) == 16
    prg[0x3FFE0 : 0x3FFE0 + len(tramp)] = tramp

    # Patch $D2B5: TYA; PHA; ORA #$60 -> JMP $FFE0; NOP
    assert prg[0x3D2B5:0x3D2B9] == bytes.fromhex("98480960"), "Unexpected bytes at $D2B5"
    prg[0x3D2B5:0x3D2B9] = bytes.fromhex("4ce0ffea")
    # Point bit-6 equip icon (0x0F, reused as 'ờ') to restored 0x0E equipped icon
    assert prg[0x384CB:0x384CD] == b"\xa9\x0f", f"Unexpected B14 $84CB: {prg[0x384CB:0x384CD].hex()}"
    assert prg[0x396C6:0x396C8] == b"\xa9\x0f", f"Unexpected B14 $96C6: {prg[0x396C6:0x396C8].hex()}"
    prg[0x384CC] = 0x0E
    prg[0x396C7] = 0x0E
    print(f"Patched 2-row ASM hooks: tw=${tw_addr:04X} (37B), handler=$D577 (19B), tramp=$FFE0 (16B)")


def main():
    rom = bytearray(SRC_ROM.read_bytes())
    hdr = rom[:16]
    prg = bytearray(rom[16:])

    # 1. Patch 1bpp font at PRG 0x27A00..0x27DFF
    prg[0x27A00:0x27E00] = font_vi.build_font_bytes(bytes(prg[0x27A00:0x27E00]))
    print("Patched 1bpp Vietnamese font at PRG 0x27A00..0x27DFF")

    # 2. Patch Title Screen Copyright & PUSH START (Bank 13 0x34990..0x34A3F)
    # Keep exact packet headers & lengths!
    e = font_vi.encode_1tile
    title_patches = [
        (0x34994, 11, e("Nhấn  START")),
        (0x349A3, 23, e("  HIROSHI MOTOMIYA 1989")),
        (0x349BD, 18, e("  M AND M CO. 1989")),
        (0x349D2, 15, e("  Shueisha 1989")),
        (0x349E4, 29, e("Sản xuất CAPCOM CO., LTD.    ")),
        (0x34A04, 19, e("CAPCOM U.S.A., INC.")),
        (0x34A1A, 11, e("Phát hành  ")),
        (0x34A28, 24, e("Nintendo America Inc.   ")),
    ]
    for off, length, bs in title_patches:
        assert len(bs) == length, f"Title patch at 0x{off:05X}: {len(bs)} != {length}"
        prg[off : off + length] = bs

    # 3. Patch Title Menu (Bank 13 $90E9..$9136 -> PRG 0x350E9..0x35136)
    tm = json.loads((DATA_DIR / "title_menu.json").read_text(encoding="utf-8"))
    tm_buf = bytearray()
    tm_ptrs = []
    for row in tm:
        tm_ptrs.append(0x90F1 + len(tm_buf))
        tm_buf.extend(e(row["vi"]))
        tm_buf.append(0xFF)
    assert len(tm_buf) <= (0x9137 - 0x90F1), f"Title menu overflow: {len(tm_buf)}"
    for i, addr in enumerate(tm_ptrs):
        prg[0x350E9 + i * 2] = addr & 0xFF
        prg[0x350E9 + i * 2 + 1] = addr >> 8
    prg[0x350F1 : 0x350F1 + len(tm_buf)] = tm_buf
    print(f"Title menu packed: {len(tm_buf)}/{0x9137 - 0x90F1} bytes")

    # 4. Patch Bank 15 Menus ($E9A2..$EDA7 + pointers $EDA8/$EDD8 + $CB8D/$CF58 refs to menu[21])
    menu_buf, menu_addrs = build_menu_table(bytes(prg))
    prg[0x3E9A2 : 0x3E9A2 + len(menu_buf)] = menu_buf
    for k in range(len(menu_buf), 0x3EDA8 - 0x3E9A2):
        prg[0x3E9A2 + k] = 0xFF
    for i in range(47):
        addr = menu_addrs[i]
        prg[0x3EDA8 + i] = addr & 0xFF
        prg[0x3EDD8 + i] = addr >> 8

    # 4b. Apply Bank 15 2-row dialogue & ' quân' ASM hooks
    apply_two_row_asm_patch(prg, 0xE9A2 + len(menu_buf))

    # 4c. Patch Bank 14 Overworld/Shop/Status HUD PPU labels ($9725/$9738) & Bank 13 Name Entry
    hud1 = (
        bytes.fromhex("20c905") + e("Tướng")
        + bytes.fromhex("21f806") + e("Mưu sĩ")
        + b"\xff"
    )
    assert len(hud1) <= 20 and prg[0x3BFE0:0x3BFF4] == b"\x00" * 20
    assert prg[0x395CE:0x395D3] == bytes.fromhex("2064dd2597")
    prg[0x3BFE0 : 0x3BFE0 + len(hud1)] = hud1
    prg[0x395D1:0x395D3] = bytes.fromhex("e0bf")

    hud2 = (
        bytes.fromhex("20b404") + e("Tiền")
        + bytes.fromhex("20f405") + e("Lương")
        + bytes.fromhex("213408") + e("K.Nghiệm")
        + bytes.fromhex("229703") + e("Mưu")
        + bytes.fromhex("22d706") + e("Tối đa")
        + b"\xff"
    )
    assert len(hud2) <= (0x9759 - 0x9725), f"HUD2 overflow: {len(hud2)}"
    assert prg[0x3963D:0x39642] == bytes.fromhex("2064dd3897") and prg[0x39758] == 0xFF
    prg[0x39725 : 0x39725 + len(hud2)] = hud2
    for k in range(len(hud2), 0x9759 - 0x9725):
        prg[0x39725 + k] = 0xFF
    prg[0x39640:0x39642] = bytes.fromhex("2597")

    assert prg[0x3534E:0x35351] == bytes.fromhex("206516")
    assert prg[0x35367:0x3536B] == bytes.fromhex("20cc4879")
    ne_prompt = e("Hãy nhập tên của bạn  ")
    assert len(ne_prompt) == 22
    prg[0x35351:0x35367] = ne_prompt
    prg[0x3536A] = 0x0D  # Use horizontal line '─' instead of 0x79 ('ô') for underline

    # 4d. Patch Bank 14 Shop/Inn/Train inline label printers ($9222..$9266: 69 bytes exact)
    orig_9222_hdr = bytes.fromhex("a91c8d3203a91e8d3303")
    assert prg[0x39222:0x3922C] == orig_9222_hdr and prg[0x39264:0x39267] == bytes.fromhex("4c7296")
    asm_hud = bytearray()
    for i, t in enumerate(e("Tiền")):
        asm_hud.extend([0xA9, t, 0x8D, 0x32 + i, 0x03])
    asm_hud.extend(bytes.fromhex("4c5896"))
    assert 0x9222 + len(asm_hud) == 0x9239
    for i, t in enumerate(e("Lương")):
        asm_hud.extend([0xA9, t, 0x8D, 0x02 + i, 0x03])
    asm_hud.extend(bytes.fromhex("4c6596"))
    assert 0x9222 + len(asm_hud) == 0x9255
    for i, t in enumerate(e("K.N")):
        asm_hud.extend([0xA9, t, 0x8D, 0x32 + i, 0x03])
    asm_hud.extend(bytes.fromhex("4c7296"))
    assert len(asm_hud) == 0x9267 - 0x9222
    prg[0x39222:0x39267] = asm_hud

    # 5. Patch Bank 15 Cities ($FC00/$FC40, strings at $FC80..$FDD1)
    cities = json.loads((DATA_DIR / "cities.json").read_text(encoding="utf-8"))
    city_buf = bytearray()
    city_cache = {}
    for row in cities:
        idx = int(row["id"], 16)
        vi = row["vi"]
        if vi not in city_cache:
            city_cache[vi] = 0xFC80 + len(city_buf)
            city_buf.extend(e(vi))
            city_buf.append(0xFF)
        addr = city_cache[vi]
        prg[0x3FC00 + idx] = addr & 0xFF
        prg[0x3FC40 + idx] = addr >> 8
    max_city = 0x3FDD2 - 0x3FC80
    assert len(city_buf) <= max_city, f"Cities overflow: {len(city_buf)} > {max_city}"
    prg[0x3FC80 : 0x3FC80 + len(city_buf)] = city_buf
    print(f"Cities packed: {len(city_buf)}/{max_city} bytes")

    # 6. Patch Bank 11 Tactics ($BE00/$BE20, strings at $BE3F..$BF36 + free space up to $BFFF)
    tactics = json.loads((DATA_DIR / "tactics.json").read_text(encoding="utf-8"))
    tac_buf = bytearray()
    tac_cache = {}
    for row in tactics:
        idx = int(row["id"], 16)
        vi = row["vi"]
        if vi not in tac_cache:
            tac_cache[vi] = 0xBE3F + len(tac_buf)
            tac_buf.extend(e(vi))
            tac_buf.append(0xFF)
        addr = tac_cache[vi]
        prg[0x2FE00 + idx] = addr & 0xFF
        prg[0x2FE20 + idx] = addr >> 8
    max_tac = 0x30000 - 0x2FE3F
    assert len(tac_buf) <= max_tac, f"Tactics overflow: {len(tac_buf)} > {max_tac}"
    prg[0x2FE3F : 0x2FE3F + len(tac_buf)] = tac_buf
    print(f"Tactics packed: {len(tac_buf)}/{max_tac} bytes")

    # 7. Patch Bank 11 Items ($BA00/$BA70, entries at $BAE0..$BDFF)
    items = json.loads((DATA_DIR / "items.json").read_text(encoding="utf-8"))
    item_buf = bytearray()
    item_cache = {}
    for row in items:
        idx = int(row["id"], 16)
        key = (row["hdr_hex"], row["vi"])
        if key not in item_cache:
            item_cache[key] = 0xBAE0 + len(item_buf)
            item_buf.extend(bytes.fromhex(row["hdr_hex"]))
            item_buf.extend(e(row["vi"]))
            item_buf.append(0xFF)
        addr = item_cache[key]
        prg[0x2FA00 + idx] = addr & 0xFF
        prg[0x2FA70 + idx] = addr >> 8
    max_item = 0x2FE00 - 0x2FAE0
    assert len(item_buf) <= max_item, f"Items overflow: {len(item_buf)} > {max_item}"
    prg[0x2FAE0 : 0x2FAE0 + len(item_buf)] = item_buf
    print(f"Items packed: {len(item_buf)}/{max_item} bytes")

    # 8. Patch Bank 12 Officers ($A600/$A700, entries at $A7F0..$BE15, overflow into $A400..$A5FF)
    officers = json.loads((DATA_DIR / "officers.json").read_text(encoding="utf-8"))
    main_buf = bytearray()
    spill_buf = bytearray()
    off_cache = {}
    max_main = 0x33E16 - 0x327F0
    max_spill = 0x32600 - 0x32400
    for row in officers:
        idx = int(row["id"], 16)
        key = (row["addr"], row["stats_hex"], row["vi"], row["term"])
        if key not in off_cache:
            rec = bytes.fromhex(row["stats_hex"]) + e(row["vi"]) + bytes([int(row["term"], 16)])
            if len(main_buf) + len(rec) <= max_main:
                off_cache[key] = 0xA7F0 + len(main_buf)
                main_buf.extend(rec)
            else:
                assert len(spill_buf) + len(rec) <= max_spill, "Officers overflow even with $A400..$A5FF!"
                off_cache[key] = 0xA400 + len(spill_buf)
                spill_buf.extend(rec)
        addr = off_cache[key]
        prg[0x32600 + idx] = addr & 0xFF
        prg[0x32700 + idx] = addr >> 8
    prg[0x327F0 : 0x327F0 + len(main_buf)] = main_buf
    if spill_buf:
        prg[0x32400 : 0x32400 + len(spill_buf)] = spill_buf
    print(f"Officers packed: main={len(main_buf)}/{max_main}B, spill($A400)={len(spill_buf)}/{max_spill}B")

    # 9. Patch Bank 7 Intro Character Bios & Ending Credits (exact lengths, 1-tile only)
    for off, length, txt in bank7_vi.BANK7_PATCHES:
        assert prg[off - 3] in (0x20, 0x21, 0x22, 0x23) and prg[off - 1] == length, (
            f"Bank 7 header mismatch at PRG 0x{off:05X}"
        )
        bs = e(txt)
        assert len(bs) == length, f"Bank 7 length mismatch at PRG 0x{off:05X}: {len(bs)} != {length}"
        prg[off : off + length] = bs
    print(f"Patched {len(bank7_vi.BANK7_PATCHES)} Bank 7 Intro/Credits PPU strings")

    # 10. Patch Bank 12/13 Dictionaries & all 764 Bank 10/11 Dialogues
    dstats = pack_dialogues.pack_and_patch_dialogues(prg)
    print(
        f"Dialogues packed: Dict12={dstats['d12_bytes']}/1792B, Dict13={dstats['d13_bytes']}/1253B, "
        f"B10={dstats['b10_bytes']}/15384B (max={dstats['b10_max']}B), "
        f"B11={dstats['b11_bytes']}/13952B (max={dstats['b11_max']}B)"
    )

    # 11. Patch Battle Tactic Description Viewer (Select in Menu 0x17)
    tactic_desc.patch_tactic_descriptions(prg, dstats, 0xE9A2 + len(menu_buf))

    # 12. Patch Item Description Viewer (Select in Battle Bag 0x16, Overworld Bag 0x06, Shop 0x1A)
    item_desc.patch_item_descriptions(prg)

    OUT_ROM.write_bytes(bytes(hdr) + bytes(prg))
    print(f"SUCCESS: Wrote {OUT_ROM}")


if __name__ == "__main__":
    main()
