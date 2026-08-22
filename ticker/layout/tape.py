"""TAPE view. Maximum density, Bloomberg-derived.

Focus panel, 24 quote rows and the scrolling strip: about 30 symbols at once.
Monospaced throughout, hairlines instead of cards, because at this row count
panel chrome becomes noise. Reads at 3-6 feet.
"""

from __future__ import annotations

from ..models import arrow, fmt_big, fmt_change, fmt_num, fmt_pct, fmt_price
from ..scene import Scene
from .common import (Ctx, draw_chart, draw_status, flash_fill, focus_countdown,
                     tape_items)

W, H = 1920, 1080

TAPE_H = 74
STATUS_H = 44
BODY_Y = TAPE_H
BODY_H = H - TAPE_H - STATUS_H          # 962

FOCUS_W = 1180
RAIL_X = FOCUS_W + 1
RAIL_W = W - RAIL_X                     # 739
ROWS = 12                               # per column, two columns = 24 rows

PAD_X, PAD_Y = 34, 30


def build(ctx: Ctx) -> Scene:
    th = ctx.theme
    sc = Scene(W, H, background=th.bg, view="tape")

    _tape(sc, ctx)
    _focus(sc, ctx)
    _rail(sc, ctx)

    draw_status(sc, ctx, H - STATUS_H, STATUS_H, size=20, pad=26, gap=30,
                bg=th.band, top_rule=th.accent, upper=True)
    return sc


# ---------------------------------------------------------------------------

def _tape(sc: Scene, ctx: Ctx) -> None:
    th = ctx.theme
    sc.tape(0, 0, W, TAPE_H, items=tape_items(ctx),
            offset=ctx.state.tape_offset(), size=27, gap=58, label_gap=12,
            bg=th.band, label_color=th.accent, value_color=th.fg, font="mono")
    sc.rect(0, TAPE_H - 2, W, 2, fill=th.accent)


def _focus(sc: Scene, ctx: Ctx) -> None:
    th = ctx.theme
    sym = ctx.state.focus_symbol(ctx.snap)
    q = ctx.quote(sym)

    sc.rect(FOCUS_W, BODY_Y, 1, BODY_H, fill=th.panel_edge)

    x, y = PAD_X, BODY_Y + PAD_Y
    sc.text(x, y, ctx.label(sym), size=66, fill=th.accent, bold=True, spacing=0.03)
    y += 66 + 9
    sc.text(x, y, (q.name or "").upper()[:46], size=20, fill=th.dim, spacing=0.09)

    y += 20 + 20
    sc.text(x, y, fmt_price(q.price), size=92, fill=th.fg, bold=True)
    # Right-aligned: a five-figure quote collides with a fixed offset.
    right = FOCUS_W - PAD_X
    sc.text(right, y + 30, f"{arrow(q.direction)} {fmt_change(q.change)}",
            size=40, fill=ctx.move_color(q), align="right", valign="middle")
    sc.text(right, y + 74, fmt_pct(q.change_pct),
            size=32, fill=ctx.move_color(q), align="right", valign="middle")

    chart_y = y + 92 + 24
    chart_h = 360
    draw_chart(sc, ctx, q, x, chart_y, FOCUS_W - PAD_X * 2, chart_h,
               grid=True, grid_rows=3, grid_cols=3, line_w=3, endpoint=7)

    _stats(sc, ctx, q, x, chart_y + chart_h + 30, FOCUS_W - PAD_X * 2)

    focus_countdown(sc, ctx, x, BODY_Y + BODY_H - 14, FOCUS_W - PAD_X * 2, 3)


def _stats(sc: Scene, ctx: Ctx, q, x: float, y: float, w: float) -> None:
    th = ctx.theme
    cells = [
        ("OPEN", fmt_price(q.open)),
        ("HIGH", fmt_price(q.day_high)),
        ("LOW", fmt_price(q.day_low)),
        ("VOL", fmt_big(q.volume)),
        ("52W HIGH", fmt_price(q.week52_high)),
        ("52W LOW", fmt_price(q.week52_low)),
        ("MKT CAP", fmt_big(q.market_cap)),
        ("P/E", fmt_num(q.pe, 1) if q.pe else "--"),
    ]
    cols, col_w, row_h = 4, w / 4, 62
    for i, (label, value) in enumerate(cells):
        cx = x + (i % cols) * col_w
        cy = y + (i // cols) * row_h
        sc.text(cx, cy, label, size=16, fill=th.label, spacing=0.12)
        sc.text(cx, cy + 22, value, size=23, fill=th.fg)


def _rail(sc: Scene, ctx: Ctx) -> None:
    th = ctx.theme
    focus = ctx.state.focus_symbol(ctx.snap)
    symbols = [s for s in ctx.cfg.watchlist if s != focus][:ROWS * 2]

    col_w = (RAIL_W - 1) / 2
    row_h = BODY_H / ROWS
    sc.rect(RAIL_X + col_w, BODY_Y, 1, BODY_H, fill=th.panel_edge)

    for i, sym in enumerate(symbols):
        col, row = divmod(i, ROWS)
        # column 0 top-to-bottom, then column 1
        x0 = RAIL_X + col * (col_w + 1)
        y0 = BODY_Y + row * row_h
        _row(sc, ctx, sym, x0, y0, col_w, row_h)


def _row(sc: Scene, ctx: Ctx, sym: str, x: float, y: float,
         w: float, h: float) -> None:
    th = ctx.theme
    q = ctx.quote(sym)

    bg = flash_fill(ctx, sym, th.bg)
    if bg != th.bg:
        sc.rect(x, y, w, h, fill=bg)
    sc.line(x, y + h, x + w, y + h, stroke=th.rule, sw=1)

    cy = y + h / 2
    sc.text(x + 14, cy, ctx.label(sym), size=25, fill=th.accent,
            valign="middle", spacing=0.03)

    if not q.ok:
        sc.text(x + w - 14, cy, "--", size=25, fill=th.dim,
                align="right", valign="middle")
        return

    color = ctx.move_color(q)
    sc.text(x + w - 14, cy, fmt_pct(q.change_pct), size=21, fill=color,
            align="right", valign="middle")
    sc.text(x + w - 122, cy, fmt_price(q.price), size=27,
            fill=th.dim if q.stale else th.fg, align="right", valign="middle")
