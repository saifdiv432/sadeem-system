# -*- coding: utf-8 -*-
"""Pure-Python ISO/IEC 18004 QR Code encoder (Versions 1-10, Byte mode, ECC L) and GTK widget."""

from __future__ import annotations

import math
from typing import Any

import cairo
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

# (data_codewords, ec_codewords_per_block, num_blocks_g1) for ECC Level L, versions 1..10
_QR_VER_L: dict[int, tuple[int, int, int, int, int]] = {
    # ver: (total_data_cw, ec_cw_per_block, g1_blocks, g1_data_cw, g2_blocks)
    1: (19, 7, 1, 19, 0),
    2: (34, 10, 1, 34, 0),
    3: (55, 15, 1, 55, 0),
    4: (80, 20, 1, 80, 0),
    5: (108, 26, 1, 108, 0),
    6: (136, 18, 2, 68, 0),
    7: (156, 20, 2, 78, 0),
    8: (194, 24, 2, 97, 0),
    9: (232, 30, 2, 116, 0),
    10: (274, 18, 2, 68, 2),  # 2 blocks of 68 + 2 blocks of 69 = 274
}

_ALIGNMENT_POSITIONS: dict[int, tuple[int, ...]] = {
    1: (),
    2: (6, 18),
    3: (6, 22),
    4: (6, 26),
    5: (6, 30),
    6: (6, 34),
    7: (6, 22, 38),
    8: (6, 24, 42),
    9: (6, 26, 46),
    10: (6, 28, 50),
}

# Precomputed GF(256) log/exp tables with primitive poly 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator(ec_len: int) -> list[int]:
    poly = [1]
    for i in range(ec_len):
        nxt = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coef in enumerate(poly):
            nxt[j] ^= coef
            nxt[j + 1] ^= _gf_mul(coef, root)
        poly = nxt
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator(ec_len)
    res = list(data) + [0] * ec_len
    for i in range(len(data)):
        coef = res[i]
        if coef != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], coef)
    return res[len(data):]


def _encode_data_codewords(payload_bytes: bytes, ver: int) -> list[int]:
    total_data_cw = _QR_VER_L[ver][0]
    bits: list[int] = []

    def _push(val: int, count: int) -> None:
        for shift in range(count - 1, -1, -1):
            bits.append((val >> shift) & 1)

    _push(0b0100, 4)  # Byte mode indicator
    cc_bits = 8 if ver < 10 else 16
    _push(len(payload_bytes), cc_bits)
    for b in payload_bytes:
        _push(b, 8)

    max_bits = total_data_cw * 8
    term_len = min(4, max_bits - len(bits))
    _push(0, term_len)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw: list[int] = []
    for i in range(0, len(bits), 8):
        val = 0
        for b in bits[i : i + 8]:
            val = (val << 1) | b
        cw.append(val)

    pad_cycle = (0xEC, 0x11)
    idx = 0
    while len(cw) < total_data_cw:
        cw.append(pad_cycle[idx & 1])
        idx += 1
    return cw


def _interleave_codewords(data_cw: list[int], ver: int) -> list[int]:
    _total, ec_len, g1_blocks, g1_len, g2_blocks = _QR_VER_L[ver]
    g2_len = g1_len + 1
    blocks: list[list[int]] = []
    ec_blocks: list[list[int]] = []
    pos = 0
    for _ in range(g1_blocks):
        blk = data_cw[pos : pos + g1_len]
        pos += g1_len
        blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_len))
    for _ in range(g2_blocks):
        blk = data_cw[pos : pos + g2_len]
        pos += g2_len
        blocks.append(blk)
        ec_blocks.append(_rs_remainder(blk, ec_len))

    out: list[int] = []
    max_d = max(len(b) for b in blocks)
    for i in range(max_d):
        for blk in blocks:
            if i < len(blk):
                out.append(blk[i])
    for i in range(ec_len):
        for ecb in ec_blocks:
            out.append(ecb[i])
    return out


def _bch_format_bits(ec_level_bits: int, mask_id: int) -> int:
    fmt = (ec_level_bits << 3) | mask_id
    d = fmt << 10
    poly = 0b10100110111
    for i in range(14, 9, -1):
        if (d >> i) & 1:
            d ^= poly << (i - 10)
    return ((fmt << 10) | d) ^ 0b101010000010010


def _bch_version_bits(ver: int) -> int:
    d = ver << 12
    poly = 0b1111100100101
    for i in range(17, 11, -1):
        if (d >> i) & 1:
            d ^= poly << (i - 12)
    return (ver << 12) | d


def _build_base_matrix(ver: int) -> tuple[list[list[int]], list[list[bool]]]:
    n = 17 + 4 * ver
    grid = [[0] * n for _ in range(n)]
    reserved = [[False] * n for _ in range(n)]

    def _set(r: int, c: int, val: int) -> None:
        if 0 <= r < n and 0 <= c < n:
            grid[r][c] = val
            reserved[r][c] = True

    # Finder patterns + 1-module white separator
    for tr, tc in ((0, 0), (0, n - 7), (n - 7, 0)):
        for r in range(tr - 1, tr + 8):
            for c in range(tc - 1, tc + 8):
                if not (0 <= r < n and 0 <= c < n):
                    continue
                rr, cc = r - tr, c - tc
                if 0 <= rr < 7 and 0 <= cc < 7:
                    on_border = rr in (0, 6) or cc in (0, 6)
                    in_center = 2 <= rr <= 4 and 2 <= cc <= 4
                    _set(r, c, 1 if (on_border or in_center) else 0)
                else:
                    _set(r, c, 0)

    # Alignment patterns
    centers = _ALIGNMENT_POSITIONS.get(ver, ())
    for ar in centers:
        for ac in centers:
            if reserved[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    _set(ar + dr, ac + dc, val)

    # Timing strips
    for i in range(8, n - 8):
        val = 1 if (i % 2 == 0) else 0
        if not reserved[6][i]:
            _set(6, i, val)
        if not reserved[i][6]:
            _set(i, 6, val)

    # Dark module
    _set(4 * ver + 9, 8, 1)

    # Reserve format info strips (filled after masking)
    for i in range(9):
        if i != 6:
            reserved[8][i] = True
            reserved[i][8] = True
    for i in range(8):
        reserved[8][n - 1 - i] = True
        reserved[n - 1 - i][8] = True

    # Version info for v >= 7
    if ver >= 7:
        vbits = _bch_version_bits(ver)
        for i in range(18):
            bit = (vbits >> i) & 1
            r = i // 3
            c = n - 11 + (i % 3)
            _set(r, c, bit)
            _set(c, r, bit)

    return grid, reserved


def _apply_format_bits(grid: list[list[int]], mask_id: int) -> None:
    n = len(grid)
    # EC Level L indicator is 0b01; ISO/IEC 18004 Fig. 25 places bit 14 (MSB) down to bit 0 (LSB)
    fmt = _bch_format_bits(0b01, mask_id)
    # Copy 1: top-left around finder pattern
    for i in range(6):
        grid[8][i] = (fmt >> (14 - i)) & 1
    grid[8][7] = (fmt >> 8) & 1
    grid[8][8] = (fmt >> 7) & 1
    grid[7][8] = (fmt >> 6) & 1
    for i in range(6):
        grid[5 - i][8] = (fmt >> (5 - i)) & 1

    # Copy 2: bottom-left vertical (bits 14..8) and top-right horizontal (bits 7..0)
    for i in range(7):
        grid[n - 1 - i][8] = (fmt >> (14 - i)) & 1
    for i in range(8):
        grid[8][n - 8 + i] = (fmt >> (7 - i)) & 1


def _mask_cond(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def _penalty(grid: list[list[int]]) -> int:
    n = len(grid)
    score = 0
    # Horizontal & vertical runs
    for r in range(n):
        run = 1
        for c in range(1, n):
            if grid[r][c] == grid[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(n):
        run = 1
        for r in range(1, n):
            if grid[r][c] == grid[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    # 2x2 blocks
    for r in range(n - 1):
        for c in range(n - 1):
            v = grid[r][c]
            if v == grid[r][c + 1] == grid[r + 1][c] == grid[r + 1][c + 1]:
                score += 3
    return score


def encode_qr_matrix(text: str) -> list[list[bool]]:
    """Encode arbitrary UTF-8 string into an ISO/IEC 18004 QR boolean matrix."""
    payload = text.encode("utf-8")
    ver = None
    for candidate in range(1, 11):
        # 4 bits mode + 8/16 bits count + data*8 <= total_data_cw*8
        cc = 8 if candidate < 10 else 16
        avail_bytes = (_QR_VER_L[candidate][0] * 8 - 4 - cc) // 8
        if len(payload) <= avail_bytes:
            ver = candidate
            break
    if ver is None:
        # Truncate gracefully on UTF-8 character boundaries while preserving WIFI ';;' terminator
        ver = 10
        if text.startswith("WIFI:") and text.endswith(";;"):
            body = payload[:-2][:269].decode("utf-8", errors="ignore").encode("utf-8")
            payload = body + b";;"
        else:
            payload = payload[:271].decode("utf-8", errors="ignore").encode("utf-8")

    data_cw = _encode_data_codewords(payload, ver)
    final_cw = _interleave_codewords(data_cw, ver)
    bitstream: list[int] = []
    for byte in final_cw:
        for s in range(7, -1, -1):
            bitstream.append((byte >> s) & 1)

    base, reserved = _build_base_matrix(ver)
    n = len(base)

    best_mask = 0
    best_score = math.inf
    best_grid: list[list[int]] = base

    for mask_id in range(8):
        cand = [row[:] for row in base]
        bit_idx = 0
        col = n - 1
        upward = True
        while col > 0:
            if col == 6:
                col -= 1
            rows = range(n - 1, -1, -1) if upward else range(n)
            for r in rows:
                for dc in (0, -1):
                    c = col + dc
                    if not reserved[r][c]:
                        b = bitstream[bit_idx] if bit_idx < len(bitstream) else 0
                        bit_idx += 1
                        if _mask_cond(mask_id, r, c):
                            b ^= 1
                        cand[r][c] = b
            col -= 2
            upward = not upward
        _apply_format_bits(cand, mask_id)
        sc = _penalty(cand)
        if sc < best_score:
            best_score = sc
            best_mask = mask_id
            best_grid = cand

    _apply_format_bits(best_grid, best_mask)
    return [[bool(cell) for cell in row] for row in best_grid]


def _escape_wifi_qr(val: str) -> str:
    return (
        (val or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace(":", "\\:")
        .replace('"', '\\"')
    )


def format_wifi_qr_payload(ssid: str, password: str = "", security: str = "WPA") -> str:
    """Build standard phone-scannable WIFI QR payload (`WIFI:T:WPA;S:<SSID>;P:<PASS>;;`)."""
    sec_upper = (security or "").upper()
    if not sec_upper or sec_upper in ("-", "NONE", "--", "OPEN", "NOPASS"):
        return f"WIFI:T:nopass;S:{_escape_wifi_qr(ssid)};;"
    sec_type = "WEP" if "WEP" in sec_upper else "WPA"
    return f"WIFI:T:{sec_type};S:{_escape_wifi_qr(ssid)};P:{_escape_wifi_qr(password)};;"


def build_qr_widget(payload: str, *, pixel_size: int = 232) -> Gtk.DrawingArea:
    """Render a high-contrast QR Code widget with crisp quiet zone."""
    matrix = encode_qr_matrix(payload)
    n = len(matrix)
    quiet = 3
    da = Gtk.DrawingArea()
    da.set_content_width(pixel_size)
    da.set_content_height(pixel_size)
    da.set_halign(Gtk.Align.CENTER)
    da.set_valign(Gtk.Align.CENTER)

    def _draw(_area: Gtk.DrawingArea, cr: cairo.Context, w: int, h: int) -> None:
        side = min(w, h)
        ox = (w - side) / 2.0
        oy = (h - side) / 2.0
        # Crisp rounded white card background for universal scanner readability
        r = 12.0
        cr.new_sub_path()
        cr.arc(ox + side - r, oy + r, r, -math.pi / 2.0, 0)
        cr.arc(ox + side - r, oy + side - r, r, 0, math.pi / 2.0)
        cr.arc(ox + r, oy + side - r, r, math.pi / 2.0, math.pi)
        cr.arc(ox + r, oy + r, r, math.pi, 3.0 * math.pi / 2.0)
        cr.close_path()
        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.fill()

        mod = side / float(n + 2 * quiet)
        cr.set_source_rgb(0.06, 0.06, 0.08)
        for ri, row in enumerate(matrix):
            for ci, dark in enumerate(row):
                if dark:
                    x = ox + (ci + quiet) * mod
                    y = oy + (ri + quiet) * mod
                    cr.rectangle(x, y, math.ceil(mod * 10) / 10.0, math.ceil(mod * 10) / 10.0)
        cr.fill()

    da.set_draw_func(_draw)
    return da
