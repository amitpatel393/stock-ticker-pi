"""BOARD view. Broadcast scale.

Six chips and one very large focus panel, with the tape promoted to hero. The
price is 152px tall. Fewest symbols on screen, so the focus panel leans hardest
on rotation. Reads at 10-20 feet.
"""

from __future__ import annotations

from ..models import arrow, fmt_big, fmt_change, fmt_pct, fmt_price
from ..scene import Scene
from .common import (Ctx, draw_chart, draw_status, flash_fill, focus_countdown,
                     tape_items)

W, H = 1920, 1080

TAPE_H = 118
STATUS_H = 74
PAD = 56

FOCUS_Y = TAPE_H
FOCUS_H = 490

CHIPS_Y = FOCUS_Y + FOCUS_H + 14        # 622
CHIPS_COLS, CHIPS_ROWS, CHIP_GAP = 3, 2, 18
CHIPS_H = H - STATUS_H - CHIPS_Y - 16   # 368
CHIP_W = (W - PAD * 2 - CHIP_GAP * (CHIPS_COLS - 1)) / CHIPS_COLS
CHIP_H = (CHIPS_H - CHIP_GAP * (CHIPS_ROWS - 1)) / CHIPS_ROWS

CHART_W = 900


def build(ctx: Ctx) -> Scene:
    th = ctx.theme
    sc = Scene(W, H, background=th.bg, view="board")

    sc.tape(0, 0, W, TAPE_H, items=tape_items(ctx),
            offset=ctx.state.tape_offset(), size=44, gap=76, label_gap=16,
            bg=th.band, label_color=th.accent, value_color=th.fg,
            font=th.body_font, bold=True)
    sc.rect(0, TAPE_H - 4, W, 4, fill=th.accent)

    _focus(sc, ctx)
    _chips(sc, ctx)

    draw_status(sc, ctx, H - STATUS_H, STATUS_H, size=28, pad=PAD, gap=44,
                bg=th.band, dot_r=7, upper=True)
    return sc


# ---------------------------------------------------------------------------

def _focus(sc: Scene, ctx: Ctx) -> None:
    th = ctx.theme
    sym = ctx.state.focus_symbol(ctx.snap)
    q = ctx.quote(sym)
    color = ctx.move_color(q)

    x, y = PAD, FOCUS_Y + 40

    sc.text(x, y, ctx.label(sym), size=118, fill=th.fg, font=th.body_font, bold=True)
    sc.text(x, y + 128, (q.name or "").upper()[:30], size=27, fill=th.dim,
            font=th.body_font, spacing=0.05)
    sc.text(x, y + 172, fmt_price(q.price), size=152, fill=th.fg, bold=True)

    # The change sits in a filled block: at this distance a coloured slab reads
    # before any glyph does.
    block_y = y + 344
    block_h = 74
    block_w = 470
    sc.rect(x, block_y, block_w, block_h, fill=color, radius=8)
    sc.text(x + block_w / 2, block_y + block_h / 2,
            f"{arrow(q.direction)} {fmt_change(q.change)}  {fmt_pct(q.change_pct)}",
            size=42, fill=th.bg, bold=True, align="center", valign="middle")

    # Right side: chart over a metadata row.
    cx = W - PAD - CHART_W
    cy = FOCUS_Y + 44
    ch = 330
    draw_chart(sc, ctx, q, cx, cy, CHART_W, ch,
               grid=True, grid_rows=2, grid_cols=0, line_w=5, endpoint=10)

    meta = [("HIGH", fmt_price(q.day_high)), ("LOW", fmt_price(q.day_low)),
            ("VOL", fmt_big(q.volume)), ("MKT CAP", fmt_big(q.market_cap))]
    my = cy + ch + 26
    col_w = CHART_W / len(meta)
    for i, (label, value) in enumerate(meta):
        mx = cx + i * col_w
        sc.text(mx, my, label, size=24, fill=th.dim, font=th.body_font, spacing=0.06)
        sc.text(mx, my + 32, value, size=32, fill=th.fg)

    focus_countdown(sc, ctx, cx, FOCUS_Y + FOCUS_H - 18, CHART_W, 4)


def _chips(sc: Scene, ctx: Ctx) -> None:
    focus = ctx.state.focus_symbol(ctx.snap)
    symbols = [s for s in ctx.cfg.watchlist if s != focus][:CHIPS_COLS * CHIPS_ROWS]

    for i, sym in enumerate(symbols):
        row, col = divmod(i, CHIPS_COLS)
        x = PAD + col * (CHIP_W + CHIP_GAP)
        y = CHIPS_Y + row * (CHIP_H + CHIP_GAP)
        _chip(sc, ctx, sym, x, y, CHIP_W, CHIP_H)


def _chip(sc: Scene, ctx: Ctx, sym: str, x: float, y: float,
          w: float, h: float) -> None:
    th = ctx.theme
    q = ctx.quote(sym)
    color = ctx.move_color(q)

    sc.rect(x, y, w, h, fill=flash_fill(ctx, sym, th.panel), radius=th.radius)
    # A thick leading edge carries direction on its own - visible well past
    # the distance at which the percentage stops being readable.
    sc.rect(x, y, 8, h, fill=color, radius=0)

    cy = y + h / 2
    sc.text(x + 30, cy, ctx.label(sym), size=42, fill=th.fg,
            font=th.body_font, bold=True, valign="middle")

    if not q.ok:
        sc.text(x + w - 26, cy, "--", size=44, fill=th.dim,
                align="right", valign="middle")
        return

    sc.text(x + w - 26, cy - 22, fmt_price(q.price), size=44,
            fill=th.dim if q.stale else th.fg, align="right", valign="middle")
    sc.text(x + w - 26, cy + 24, f"{arrow(q.direction)} {fmt_pct(q.change_pct)}",
            size=30, fill=color, align="right", valign="middle")
