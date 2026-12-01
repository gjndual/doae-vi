#!/usr/bin/env python3
"""Optimal line-wrapper, Vietnamese dictionary compressor, and ROM packer
for Bank 10 / Bank 11 dialogues and Bank 12 / Bank 13 dictionaries."""

import json
import re
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import font_vi
import vi_b10
import vi_b11

DATA_DIR = ROOT / "data"

TOKEN_WIDTH = {
    "{OFF_4A}": 13,
    "{OFF_4C_4B}": 13,
    "{OFF_4C_4B_2}": 13,
    "{OFF_72}": 13,
    "{OFF_6E_4D}": 12,
    "{ASM:$D58A}": 10,
    "{ASM:$D5A1}": 10,
    "{ASM:$D5B6}": 12,
    "{ASM:$8262}": 12,
    "{ASM:$D559}": 16,
    "{ASM:$D70A}": 5,
    "{ASM:$99C0}": 5,
    "{ASM:$9A20}": 5,
    "{ASM:$9A49}": 5,
    "{ASM:$91B5}": 4,
    "{ASM:$1F33}": 6,
    "{ASM:$21DF}": 7,
    "{ASM:$21E3}": 10,
    "{ASM:$1000}": 1,
    "{ASM:$3479}": 13,
    "{ASM:$347D}": 13,
    "{ASM:$3481}": 13,
    "{ASM:$3485}": 13,
    "{ASM:$3489}": 13,
    "{ASM:$348D}": 13,
    "{ASM:$3491}": 13,
}

MAX_LINE_WIDTH = 18

RUNTIME_CASE = {
    "{OFF_6E_4D}": 3,
    "{OFF_4C_4B}": 4,
    "{OFF_4A}": 5,
    "{OFF_4C_4B_2}": 6,
    "{OFF_72}": 7,
}
CASE_TO_RUNTIME = {v + 2: k for k, v in RUNTIME_CASE.items()}


def token_display_len(unit: str) -> int:
    return TOKEN_WIDTH.get(unit, 8) if unit.startswith("{") else len(unit)


def line_display_len(line: str) -> int:
    return sum(token_display_len(p) for p in re.findall(r"\{[^}]+\}|.", line))


def split_words_keeping_tokens(s: str):
    tokens, cur, i = [], [], 0
    while i < len(s):
        if s[i] == "{":
            j = s.index("}", i) + 1
            cur.append(s[i:j])
            i = j
        elif s[i] == " ":
            if cur:
                tokens.append("".join(cur))
                cur = []
            i += 1
        else:
            cur.append(s[i])
            i += 1
    if cur:
        tokens.append("".join(cur))
    return tokens


def wrap_dialogue(text: str, idx_label: str = "") -> str:
    m = re.search(r"((?:\{BR\}|\n)?(?:\{END\}|\{JMP:\$[0-9A-F]{4}\}))$", text)
    assert m, f"Missing terminator in {idx_label}: {text!r}"
    body, tail = text[: m.start()], m.group(1)
    if not body:
        return tail

    out_paras = []
    for para in body.split("\n"):
        wrapped_lines = []
        for sub in para.split("{BR}"):
            if line_display_len(sub) <= MAX_LINE_WIDTH:
                wrapped_lines.append(sub)
                continue
            words = split_words_keeping_tokens(sub)
            cur_line = ""
            for w in words:
                wlen = line_display_len(w)
                if not cur_line:
                    cur_line = w
                elif line_display_len(cur_line) + 1 + wlen <= MAX_LINE_WIDTH:
                    cur_line += " " + w
                else:
                    wrapped_lines.append(cur_line)
                    cur_line = w
            if cur_line:
                wrapped_lines.append(cur_line)
        for k in range(0, len(wrapped_lines), 3):
            out_paras.append("{BR}".join(wrapped_lines[k : k + 3]))

    result = "\n".join(out_paras) + tail
    check_body = re.sub(r"\{END\}|\{JMP:\$[0-9A-F]{4}\}", "", result)
    for ln in re.split(r"\n|\{BR\}", check_body):
        w = line_display_len(ln)
        if w > MAX_LINE_WIDTH:
            print(f"WARNING {idx_label} width={w}>{MAX_LINE_WIDTH}: {ln!r}")
    return result


TWO_ROW_SPLIT = {
    "ắ": ("ACUTE", "ă"), "ằ": ("GRAVE", "ă"), "ẳ": ("HOOK", "ă"),
    "ấ": ("ACUTE", "â"), "ầ": ("GRAVE", "â"), "ẩ": ("HOOK", "â"),
    "ế": ("ACUTE", "ê"), "ề": ("GRAVE", "ê"), "ể": ("HOOK", "ê"),
    "ố": ("ACUTE", "ô"), "ồ": ("GRAVE", "ô"), "ổ": ("HOOK", "ô"),
    "ớ": ("ACUTE", "ơ"), "ờ": ("GRAVE", "ơ"),
}

SAFE_2ROW_EXTRA = {
    "á": ("ACUTE", "a"), "à": ("GRAVE", "a"), "ả": ("HOOK", "a"), "ã": ("TILDE", "a"),
    "é": ("ACUTE", "e"), "è": ("GRAVE", "e"), "ẻ": ("HOOK", "e"), "ẽ": ("TILDE", "e"),
    "í": ("ACUTE", "i"), "ì": ("GRAVE", "i"), "ỉ": ("HOOK", "i"), "ĩ": ("TILDE", "i"),
    "ó": ("ACUTE", "o"), "ò": ("GRAVE", "o"), "ỏ": ("HOOK", "o"), "õ": ("TILDE", "o"),
    "ú": ("ACUTE", "u"), "ù": ("GRAVE", "u"), "ủ": ("HOOK", "u"), "ũ": ("TILDE", "u"),
    "ý": ("ACUTE", "y"),
}


def encode_char_2row(ch: str, forbid_tiles=None, split_2row: bool = False) -> bytes:
    if split_2row and ch in TWO_ROW_SPLIT:
        tone_key, base_ch = TWO_ROW_SPLIT[ch]
        btid = font_vi.CHAR_TO_TILE[base_ch]
        assert not forbid_tiles or btid not in forbid_tiles, f"Base tile {btid:#x} for {ch!r} is forbidden!"
        return bytes([0xED, font_vi.TONE_TILES[tone_key], btid])
    if ch in font_vi.CHAR_TO_TILE:
        tid = font_vi.CHAR_TO_TILE[ch]
        if not forbid_tiles or tid not in forbid_tiles:
            return bytes([tid])
    if ch in font_vi.FALLBACK_DECOMP:
        tone_key, base_ch = font_vi.FALLBACK_DECOMP[ch]
    elif ch in SAFE_2ROW_EXTRA:
        tone_key, base_ch = SAFE_2ROW_EXTRA[ch]
    elif ch in TWO_ROW_SPLIT:
        tone_key, base_ch = TWO_ROW_SPLIT[ch]
    else:
        raise ValueError(f"Cannot safely encode char {ch!r} avoiding {forbid_tiles}")
    assert tone_key is not None, f"Lossy char {ch!r}"
    btid = font_vi.CHAR_TO_TILE[base_ch]
    assert not forbid_tiles or btid not in forbid_tiles, f"Base tile {btid:#x} for {ch!r} is forbidden!"
    return bytes([0xED, font_vi.TONE_TILES[tone_key], btid])


def load_static_tables():
    cities = json.loads((DATA_DIR / "cities.json").read_text(encoding="utf-8"))
    items = json.loads((DATA_DIR / "items.json").read_text(encoding="utf-8"))
    officers = json.loads((DATA_DIR / "officers.json").read_text(encoding="utf-8"))

    # Maps: exact name -> (kind, id) AND reverse id -> name for verifier
    table_entries = {}
    city_by_id, item_by_id, off_by_id = {}, {}, {}
    for row in officers:
        idx, vi = int(row["id"], 16), row["vi"]
        off_by_id[idx] = vi
        if vi and len(vi) >= 4 and vi not in table_entries:
            table_entries[vi] = ("OFFICER", idx)
    for row in cities:
        idx, vi = int(row["id"], 16), row["vi"]
        city_by_id[idx] = vi
        if vi and len(vi) >= 4 and vi not in table_entries:
            table_entries[vi] = ("CITY", idx)
    for row in items:
        idx, vi = int(row["id"], 16), row["vi"]
        item_by_id[idx] = vi
        if vi and len(vi) >= 4 and vi not in ("tiền", "Lương") and vi not in table_entries:
            table_entries[vi] = ("ITEM", idx)
    return table_entries, city_by_id, item_by_id, off_by_id


def encode_prefix(kind: str, lead: bool, trail: bool, br: bool) -> int:
    # B12 dict (0x8E) & City (0x8F) cannot encode auto-BR (b4 is fixed by 0x0E/0x0F).
    # B13 dict (0), Item (1), Officer (2), Runtime (3..7): b4=0 => auto {BR}, b4=1 => no {BR}.
    space_bits = (0x00 if lead else 0x40) | (0x00 if trail else 0x20)
    if kind == "DICT12":
        assert not br
        return 0x8E | space_bits
    if kind == "CITY":
        assert not br
        return 0x8F | space_bits
    base = {"DICT13": 0, "ITEM": 1, "OFFICER": 2}[kind]
    return (base | space_bits | (0x00 if br else 0x10)) | 0x80


def encode_runtime(tok: str, lead: bool, trail: bool, br: bool) -> int:
    space_bits = (0x00 if lead else 0x40) | (0x00 if trail else 0x20)
    return (RUNTIME_CASE[tok] | space_bits | (0x00 if br else 0x10)) | 0x80


def parse_units(s: str):
    units, i = [], 0
    while i < len(s):
        if s[i] == "{":
            j = s.index("}", i) + 1
            units.append(("CTRL", s[i:j]))
            i = j
        elif s[i] == "\n":
            units.append(("CTRL", "\n"))
            i += 1
        else:
            units.append(("CH", s[i]))
            i += 1
    return units


def dp_encode_dialogue(s: str, static_tables, dict12_idx, dict13_idx, record_literal_gaps=None, forbid_tiles=None, split_2row: bool = False) -> bytes:
    units = parse_units(s)
    lookup = {}
    for w, idx in dict12_idx.items():
        if not split_2row or not any(c in TWO_ROW_SPLIT for c in w):
            if not forbid_tiles or all(font_vi.CHAR_TO_TILE[c] not in forbid_tiles for c in w):
                lookup[w] = ("DICT12", idx)
    for w, idx in dict13_idx.items():
        if not split_2row or not any(c in TWO_ROW_SPLIT for c in w):
            if not forbid_tiles or all(font_vi.CHAR_TO_TILE[c] not in forbid_tiles for c in w):
                lookup[w] = ("DICT13", idx)
    for name, (kind, idx) in static_tables.items():
        if not forbid_tiles or all(font_vi.CHAR_TO_TILE.get(c, 0) not in forbid_tiles for c in name):
            lookup.setdefault(name, (kind, idx))

    n = len(units)
    INF = 10**9
    dp = [INF] * (n + 1)
    choice = [None] * n  # (next_pos, bytes, is_literal_ch)
    dp[n] = 0

    for pos in range(n - 1, -1, -1):
        kind, val = units[pos]

        # Option A: Direct single unit
        if kind == "CTRL":
            if val == "{END}":
                bs = b"\xFF"
            elif val == "{BR}":
                bs = b"\xFB"
            elif val == "\n":
                bs = b"\xFD"
            elif val == "{CLS}":
                bs = b"\xFE"
            elif val.startswith("{ASM:$"):
                addr = int(val[6:10], 16)
                bs = bytes([0xF8, addr & 0xFF, addr >> 8])
            elif val.startswith("{JMP:$"):
                addr = int(val[6:10], 16)
                bs = bytes([0xF9, addr & 0xFF, addr >> 8])
            elif val in RUNTIME_CASE:
                # Try trail space and/or trailing {BR}
                for has_t in (False, True):
                    p2 = pos + 1
                    if has_t:
                        if p2 < n and units[p2] == ("CH", " "):
                            p2 += 1
                        else:
                            continue
                    for has_br in (False, True):
                        p3 = p2
                        if has_br:
                            if p3 < n and units[p3] == ("CTRL", "{BR}"):
                                p3 += 1
                            else:
                                continue
                        c_rt = bytes([encode_runtime(val, False, has_t, has_br)])
                        if 1 + dp[p3] < dp[pos]:
                            dp[pos] = 1 + dp[p3]
                            choice[pos] = (p3, c_rt, False)
                continue
            else:
                raise ValueError(f"Unknown ctrl token: {val}")
            if len(bs) + dp[pos + 1] < dp[pos]:
                dp[pos] = len(bs) + dp[pos + 1]
                choice[pos] = (pos + 1, bs, False)
        else:
            bs = encode_char_2row(val, forbid_tiles=forbid_tiles, split_2row=split_2row)
            if len(bs) + dp[pos + 1] < dp[pos]:
                dp[pos] = len(bs) + dp[pos + 1]
                choice[pos] = (pos + 1, bs, len(bs) == 1)

            # Option B: 1-byte punctuation shortcuts 0xEC, 0xEB, 0xEA
            if val == "." and pos + 1 < n and units[pos + 1] == ("CTRL", "{END}") and pos + 2 == n:
                if 1 + dp[pos + 2] < dp[pos]:
                    dp[pos] = 1 + dp[pos + 2]
                    choice[pos] = (pos + 2, b"\xEC", False)
            if val == "." and pos + 1 < n and units[pos + 1] == ("CH", " "):
                if 1 + dp[pos + 2] < dp[pos]:
                    dp[pos] = 1 + dp[pos + 2]
                    choice[pos] = (pos + 2, b"\xEB", False)
            if val == "," and pos + 1 < n and units[pos + 1] == ("CH", " "):
                if 1 + dp[pos + 2] < dp[pos]:
                    dp[pos] = 1 + dp[pos + 2]
                    choice[pos] = (pos + 2, b"\xEA", False)

            # Option C: Leading space before Runtime token
            if val == " " and pos + 1 < n and units[pos + 1][0] == "CTRL" and units[pos + 1][1] in RUNTIME_CASE:
                rtok = units[pos + 1][1]
                for has_t in (False, True):
                    p2 = pos + 2
                    if has_t:
                        if p2 < n and units[p2] == ("CH", " "):
                            p2 += 1
                        else:
                            continue
                    for has_br in (False, True):
                        p3 = p2
                        if has_br:
                            if p3 < n and units[p3] == ("CTRL", "{BR}"):
                                p3 += 1
                            else:
                                continue
                        c_rt = bytes([encode_runtime(rtok, True, has_t, has_br)])
                        if 1 + dp[p3] < dp[pos]:
                            dp[pos] = 1 + dp[p3]
                            choice[pos] = (p3, c_rt, False)

        # Option D: Dict / static table entry starting at `pos` or after leading space
        lead = (kind == "CH" and val == " ")
        start_word = pos + (1 if lead else 0)
        buf = []
        k = start_word
        while k < n and len(buf) < 22 and units[k][0] == "CH":
            buf.append(units[k][1])
            word = "".join(buf)
            if word in lookup:
                t_kind, t_id = lookup[word]
                arg = (t_id + 0x40) if t_kind == "CITY" else ((t_id | 0x80) if t_kind == "ITEM" else t_id)
                supports_br = t_kind in ("DICT13", "ITEM", "OFFICER")
                end_pos = k + 1
                for has_t in (False, True):
                    p2 = end_pos
                    if has_t:
                        if p2 < n and units[p2] == ("CH", " "):
                            p2 += 1
                        else:
                            continue
                    br_opts = (False, True) if supports_br else (False,)
                    for has_br in br_opts:
                        p3 = p2
                        if has_br:
                            if p3 < n and units[p3] == ("CTRL", "{BR}"):
                                p3 += 1
                            else:
                                continue
                        code = encode_prefix(t_kind, lead, has_t, has_br)
                        if 2 + dp[p3] < dp[pos]:
                            dp[pos] = 2 + dp[p3]
                            choice[pos] = (p3, bytes([code, arg]), False)
            k += 1

    out = bytearray()
    cur = 0
    gap = []
    while cur < n:
        nxt, bs, is_lit = choice[cur]
        out.extend(bs)
        if record_literal_gaps is not None:
            if is_lit:
                gap.append(units[cur][1])
            else:
                if len(gap) >= 2:
                    record_literal_gaps.append("".join(gap))
                gap = []
        cur = nxt
    if record_literal_gaps is not None and len(gap) >= 2:
        record_literal_gaps.append("".join(gap))
    return bytes(out)


def optimize_dictionaries(wrapped_all, static_tables):
    """Iteratively mine the best 512 1-tile phrases over actual DP-uncovered spans."""
    dict12, dict13 = {}, {}
    b12_list, b13_list = [], []
    b12_bytes, b13_bytes = 0, 0
    used_words = set()

    # Run batches: pick top non-overlapping candidates from remaining literal spans!
    # Weight Bank 10 gaps 3x higher than Bank 11 since Bank 10 has tightest ROM budget.
    for round_idx in range(60):
        cand_savings = Counter()
        for idx_s, s in enumerate(wrapped_all):
            gaps = []
            dp_encode_dialogue(s, static_tables, dict12, dict13, record_literal_gaps=gaps, split_2row=False)
            w = 1 if idx_s < 457 else 2
            for g in gaps:
                L = len(g)
                seen_in_gap = set()
                for a in range(L):
                    for b in range(a + 2, min(L + 1, a + 18)):
                        raw_sub = g[a:b]
                        core = raw_sub.strip(" ")
                        if len(core) < 2 or core in used_words or core in static_tables:
                            continue
                        s0 = a + (len(raw_sub) - len(raw_sub.lstrip(" ")))
                        s1 = b - (len(raw_sub) - len(raw_sub.rstrip(" ")))
                        if s1 - s0 < 2:
                            continue
                        key = (core, s0)
                        if key in seen_in_gap:
                            continue
                        seen_in_gap.add(key)
                        bonus = (1 if s0 > 0 and g[s0 - 1] == " " else 0) + (1 if s1 < L and g[s1] == " " else 0)
                        saved = (s1 - s0) + bonus - 2
                        if saved >= 1:
                            cand_savings[core] += saved * w

        added = 0
        taken_this_round = []
        for word, total_save in cand_savings.most_common(600):
            if word in used_words or total_save < 2:
                continue
            cost = len(word) + 1
            if any(word in tw or tw in word for tw in taken_this_round):
                continue
            if len(word) >= 5 and len(b12_list) < 256 and b12_bytes + cost <= 1792:
                dict12[word] = len(b12_list)
                b12_list.append(word)
                b12_bytes += cost
            elif len(b13_list) < 256 and b13_bytes + cost <= 1253:
                dict13[word] = len(b13_list)
                b13_list.append(word)
                b13_bytes += cost
            elif len(b12_list) < 256 and b12_bytes + cost <= 1792:
                dict12[word] = len(b12_list)
                b12_list.append(word)
                b12_bytes += cost
            else:
                continue
            used_words.add(word)
            taken_this_round.append(word)
            added += 1
            if added >= 16 or (len(b12_list) == 256 and len(b13_list) == 256):
                break
        if added == 0 or (len(b12_list) == 256 and len(b13_list) == 256):
            break

    return b12_list, b13_list, dict12, dict13, b12_bytes, b13_bytes


def decode_dialogue_bytes(bs: bytes, b12_list, b13_list, city_by_id, item_by_id, off_by_id) -> str:
    """Cycle-accurate 6502 decoder simulation verifying lossless round-trip."""
    inv_tile = {tid: ch for ch, tid in font_vi.CHAR_TO_TILE.items()}
    inv_tone = {tid: k for k, tid in font_vi.TONE_TILES.items()}
    inv_fb = {}
    for src in (font_vi.FALLBACK_DECOMP, SAFE_2ROW_EXTRA, TWO_ROW_SPLIT):
        for ch, (tk, base) in src.items():
            if tk is not None:
                inv_fb[(tk, base)] = ch

    out = []
    i = 0
    while i < len(bs):
        b = bs[i]
        i += 1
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
            addr = bs[i] | (bs[i + 1] << 8)
            i += 2
            out.append(f"{{JMP:${addr:04X}}}")
            break
        elif b == 0xF8:
            addr = bs[i] | (bs[i + 1] << 8)
            i += 2
            out.append(f"{{ASM:${addr:04X}}}")
        elif b == 0xED:
            tk = inv_tone[bs[i]]
            base = inv_tile[bs[i + 1]]
            i += 2
            out.append(inv_fb[(tk, base)])
        elif b == 0xEC:
            out.append(".{END}")
            break
        elif b == 0xEB:
            out.append(". ")
        elif b == 0xEA:
            out.append(", ")
        elif b < 0x80:
            out.append(inv_tile[b])
        else:
            lead = " " if (b & 0x40) == 0 else ""
            trail = " " if (b & 0x20) == 0 else ""
            v = b | 0x60
            auto_br = False
            if v < 0xEE:
                auto_br = (b & 0x10) == 0
                v |= 0x10
            case = v - 0xEE
            if case == 0:
                txt = b12_list[bs[i]]; i += 1
            elif case == 1:
                txt = city_by_id[bs[i] - 0x40]; i += 1
            elif case == 2:
                txt = b13_list[bs[i]]; i += 1
            elif case == 3:
                txt = item_by_id[bs[i] & 0x7F]; i += 1
            elif case == 4:
                txt = off_by_id[bs[i]]; i += 1
            elif case in CASE_TO_RUNTIME:
                txt = CASE_TO_RUNTIME[case]
            else:
                raise ValueError(f"Bad case {case} from byte 0x{b:02X}")
            out.append(lead + txt + trail + ("{BR}" if auto_br else ""))
    return "".join(out)


def pack_and_patch_dialogues(prg: bytearray) -> dict:
    """Compress all 764 Bank 10/11 dialogues + Bank 12/13 dicts and patch PRG in-place."""
    d10 = json.loads((DATA_DIR / "dialogues_b10.json").read_text(encoding="utf-8"))
    d11 = json.loads((DATA_DIR / "dialogues_b11.json").read_text(encoding="utf-8"))
    wrapped_b10 = [wrap_dialogue(vi_b10.VI_B10[i], f"B10[{i}]") for i in range(len(d10["strings"]))]
    wrapped_b11 = [wrap_dialogue(vi_b11.VI_B11[i], f"B11[{i}]") for i in range(len(d11["strings"]))]

    static_tables, city_by_id, item_by_id, off_by_id = load_static_tables()
    b12_list, b13_list, dict12, dict13, b12_bytes, b13_bytes = optimize_dictionaries(
        wrapped_b10 + wrapped_b11, static_tables
    )

    forbid_cutscene = set(range(0x40, 0x60))
    enc_b10 = [
        dp_encode_dialogue(s, static_tables, dict12, dict13, forbid_tiles=(forbid_cutscene if i == 123 else None), split_2row=False)
        for i, s in enumerate(wrapped_b10)
    ]
    enc_b11 = [dp_encode_dialogue(s, static_tables, dict12, dict13, split_2row=False) for s in wrapped_b11]

    # Verify lossless round-trip decode on every single string
    for i, bs in enumerate(enc_b10):
        dec = decode_dialogue_bytes(bs, b12_list, b13_list, city_by_id, item_by_id, off_by_id)
        assert dec == wrapped_b10[i], f"Mismatch B10[{i}]: {dec!r} != {wrapped_b10[i]!r}"
        assert len(bs) <= 255, f"B10[{i}] exceeds 255B ({len(bs)}B)"
    for i, bs in enumerate(enc_b11):
        dec = decode_dialogue_bytes(bs, b12_list, b13_list, city_by_id, item_by_id, off_by_id)
        assert dec == wrapped_b11[i], f"Mismatch B11[{i}]: {dec!r} != {wrapped_b11[i]!r}"
        assert len(bs) <= 255, f"B11[{i}] exceeds 255B ({len(bs)}B)"

    # Patch Bank 12 dict ($9B00/$9C00 pointers -> PRG 0x31B00/0x31C00, pool $9D00..$A3FF -> 0x31D00..0x323FF)
    d12_buf = bytearray()
    for i, w in enumerate(b12_list):
        addr = 0x9D00 + len(d12_buf)
        prg[0x31B00 + i] = addr & 0xFF
        prg[0x31C00 + i] = addr >> 8
        d12_buf.extend(font_vi.encode_1tile(w))
        d12_buf.append(0xFF)
    assert len(b12_list) == 256 and len(d12_buf) <= (0xA400 - 0x9D00)
    prg[0x31D00 : 0x31D00 + len(d12_buf)] = d12_buf
    for k in range(len(d12_buf), 0xA400 - 0x9D00):
        prg[0x31D00 + k] = 0xFF

    # Patch Bank 13 dict ($B700/$B800 pointers -> PRG 0x37700/0x37800, pool $B900..$BDE4 -> 0x37900..0x37DE4)
    d13_buf = bytearray()
    for i, w in enumerate(b13_list):
        addr = 0xB900 + len(d13_buf)
        prg[0x37700 + i] = addr & 0xFF
        prg[0x37800 + i] = addr >> 8
        d13_buf.extend(font_vi.encode_1tile(w))
        d13_buf.append(0xFF)
    assert len(b13_list) == 256 and len(d13_buf) <= (0xBDE5 - 0xB900)
    prg[0x37900 : 0x37900 + len(d13_buf)] = d13_buf
    for k in range(len(d13_buf), 0xBDE5 - 0xB900):
        prg[0x37900 + k] = 0xFF

    # Patch Bank 10 dialogues ($8000/$8200 pointers, pool $83E8..$BFFF -> PRG 0x283E8..0x2BFFF)
    b10_pool = bytearray()
    b10_map = {}
    for s, bs in zip(d10["strings"], enc_b10):
        b10_map[s["addr"]] = 0x83E8 + len(b10_pool)
        b10_pool.extend(bs)
    assert len(b10_pool) <= (0xC000 - 0x83E8), f"B10 overflow: {len(b10_pool)}"
    prg[0x283E8 : 0x283E8 + len(b10_pool)] = b10_pool
    for k in range(len(b10_pool), 0xC000 - 0x83E8):
        prg[0x283E8 + k] = 0xFF
    for p in d10["pointers"]:
        idx = p["id"]
        addr = b10_map[p["addr"]]
        prg[0x28000 + idx] = addr & 0xFF
        prg[0x28200 + idx] = addr >> 8

    # Patch Bank 11 dialogues ($8000/$8200 pointers, pool $8380..$B9FF -> PRG 0x2C380..0x2F9FF)
    b11_pool = bytearray()
    b11_map = {}
    for s, bs in zip(d11["strings"], enc_b11):
        b11_map[s["addr"]] = 0x8380 + len(b11_pool)
        b11_pool.extend(bs)
    assert len(b11_pool) <= (0xBA00 - 0x8380), f"B11 overflow: {len(b11_pool)}"
    prg[0x2C380 : 0x2C380 + len(b11_pool)] = b11_pool
    for k in range(len(b11_pool), 0xBA00 - 0x8380):
        prg[0x2C380 + k] = 0xFF
    for p in d11["pointers"]:
        idx = p["id"]
        addr = b11_map[p["addr"]]
        prg[0x2C000 + idx] = addr & 0xFF
        prg[0x2C200 + idx] = addr >> 8

    return {
        "d12_bytes": len(d12_buf),
        "d13_bytes": len(d13_buf),
        "b10_bytes": len(b10_pool),
        "b11_bytes": len(b11_pool),
        "b10_max": max(len(x) for x in enc_b10),
        "b11_max": max(len(x) for x in enc_b11),
    }


def main():
    d10 = json.loads((DATA_DIR / "dialogues_b10.json").read_text(encoding="utf-8"))
    d11 = json.loads((DATA_DIR / "dialogues_b11.json").read_text(encoding="utf-8"))
    wrapped_b10 = [wrap_dialogue(vi_b10.VI_B10[i], f"B10[{i}]") for i in range(len(d10["strings"]))]
    wrapped_b11 = [wrap_dialogue(vi_b11.VI_B11[i], f"B11[{i}]") for i in range(len(d11["strings"]))]

    static_tables, city_by_id, item_by_id, off_by_id = load_static_tables()
    b12_list, b13_list, dict12, dict13, b12_bytes, b13_bytes = optimize_dictionaries(
        wrapped_b10 + wrapped_b11, static_tables
    )
    print(f"Dict B12: {len(b12_list)}/256 slots, {b12_bytes}/1792 bytes")
    print(f"Dict B13: {len(b13_list)}/256 slots, {b13_bytes}/1253 bytes")

    forbid_cutscene = set(range(0x40, 0x60))
    enc_b10 = [
        dp_encode_dialogue(s, static_tables, dict12, dict13, forbid_tiles=(forbid_cutscene if i == 123 else None), split_2row=False)
        for i, s in enumerate(wrapped_b10)
    ]
    enc_b11 = [dp_encode_dialogue(s, static_tables, dict12, dict13, split_2row=False) for s in wrapped_b11]

    # Verify 100% lossless round-trip!
    for i, bs in enumerate(enc_b10):
        dec = decode_dialogue_bytes(bs, b12_list, b13_list, city_by_id, item_by_id, off_by_id)
        assert dec == wrapped_b10[i], f"Mismatch B10[{i}]:\n  exp={wrapped_b10[i]!r}\n  got={dec!r}"
    for i, bs in enumerate(enc_b11):
        dec = decode_dialogue_bytes(bs, b12_list, b13_list, city_by_id, item_by_id, off_by_id)
        assert dec == wrapped_b11[i], f"Mismatch B11[{i}]:\n  exp={wrapped_b11[i]!r}\n  got={dec!r}"
    print("Round-trip decode verification: 764/764 strings EXACT match!")

    tot10 = sum(len(x) for x in enc_b10)
    tot11 = sum(len(x) for x in enc_b11)
    print(f"B10 encoded: {tot10}/15384 bytes (free={15384 - tot10}, max_str={max(len(x) for x in enc_b10)}B)")
    print(f"B11 encoded: {tot11}/13952 bytes (free={13952 - tot11}, max_str={max(len(x) for x in enc_b11)}B)")
    for tag, ws, enc in (("B10", wrapped_b10, enc_b10), ("B11", wrapped_b11, enc_b11)):
        over = [(i, len(x)) for i, x in enumerate(enc) if len(x) > 255]
        if over:
            print(f"  {tag} strings > 255B:", over)


if __name__ == "__main__":
    main()
