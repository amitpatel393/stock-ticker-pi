"""DESK view. TradingView-derived.

Focus card and 10 tiles, each with its own sparkline. Trades a third of TAPE's
coverage for depth per symbol. Reads at 6-10 feet.
"""

from __future__ import annotations

from ..models import fmt_big, fmt_change, fmt_num, fmt_pct, fmt_price
from ..scene import Scene
from .common import (Ctx, draw_chart, draw_range_track, draw_sparkline,
                     draw_status, flash_fill, focus_countdown, tape_items)

W, H = 1920, 1080

TAPE_H = 68
STATUS_H = 50
GAP = 20

BODY_Y = TAPE_H + GAP
BODY_H = H - TAPE_H - STATUS_H - GAP * 2      # 922

FOCUS_X, FOCUS_W = GAP, 1196
GRID_X = FOCUS_X + FOCUS_W + GAP              # 1236
GRID_W = W - GRID_X - GAP                     # 664

TILE_COLS, TILE_ROWS, TILE_GAP = 2, 5, 14
TILE_W = (GRID_W - TILE_GAP * (TILE_COLS - 1)) / TILE_COLS
TILE_H = (BODY_H - TILE_GAP * (TILE_ROWS - 1)) / TILE_ROWS

CARD_PAD_X, CARD_PAD_Y = 34, 30


def build(ctx: Ctx) -> Scene:
    th = ctx.theme
    sc = Scene(W, H, background=th.bg, view="desk")

    sc.tape(0, 0, W, TAPE_H, items=tape_items(ctx),
            offset=ctx.state.tape_offset(), size=23, gap=54, label_gap=11,
            bg=th.band, label_color=th.dim, value_color=th.fg,
            font=th.body_font, bold=True)
    sc.rect(0, TAPE_H - 1, W, 1, fill=th.panel_edge)

    _focus(sc, ctx)
    _grid(sc, ctx)

    draw_status(sc, ctx, H - STATUS_H, STATUS_H, size=19, pad=32, gap=28,
                bg=th.band, top_rule=None)
    sc.rect(0, H - STATUS_H, W, 1, fill=th.panel_edge)
    return sc


# ---------------------------------------------------------------------------

def _card(sc: Scene, ctx: Ctx, x: float, y: float, w: float, h: float,
          fill: str | None = None) -> None:
    th = ctx.theme
    sc.rect(x, y, w, h, fill=fill or th.panel, stroke=th.panel_edge,
            sw=1, radius=th.radius)


def _focus(sc: Scene, ctx: Ctx) -> None:
    th = ctx.theme
    sym = ctx.state.focus_symbol(ctx.snap)
    q = ctx.quote(sym)

    _card(sc, ctx, FOCUS_X, BODY_Y, FOCUS_W, BODY_H)

    lx = FOCUS_X + CARD_PAD_X
    rx = FOCUS_X + FOCUS_W - CARD_PAD_X
    y = BODY_Y + CARD_PAD_Y
    inner_w = FOCUS_W - CARD_PAD_X * 2

    sc.text(lx, y, ctx.label(sym), size=46, fill=th.fg, font=th.body_font, bold=True)
    sc.text(lx, y + 52, (q.name or "")[:44], size=19, fill=th.dim, font=th.body_font)

    color = ctx.move_color(q)
    sc.text(rx, y, fmt_price(q.price), size=74, fill=th.fg, bold=True, align="right")
    sc.text(rx, y + 84, f"{fmt_change(q.change)}   {fmt_pct(q.change_pct)}",
            size=28, fill=color, align="right")

    chart_y = y + 135
    chart_h = 560
    draw_chart(sc, ctx, q, lx, chart_y, inner_w, chart_h,
               grid=True, grid_rows=3, grid_cols=0, line_w=3, endpoint=6)

    rule_y = chart_y + chart_h + 30
    sc.rect(lx, rule_y, inner_w, 1, fill=th.panel_edge)

    _stats(sc, ctx, q, lx, rule_y + 24, inner_w)
    focus_countdown(sc, ctx, lx, BODY_Y + BODY_H - 16, inner_w, 3)


def _stats(sc: Scene, ctx: Ctx, q, x: float, y: float, w: float) -> None:
    th = ctx.theme
    cells = [
        ("OPEN", fmt_price(q.open)),
        ("VOLUME", fmt_big(q.volume)),
        ("MKT CAP", fmt_big(q.market_cap)),
        ("P/E", fmt_num(q.pe, 1) if q.pe else "--"),
    ]
    col_w = w / 4
    for i, (label, value) in enumerate(cells):
        cx = x + i * col_w
        sc.text(cx, y, label, size=15, fill=th.label, font=th.body_font, spacing=0.06)
        sc.text(cx, y + 21, value, size=25, fill=th.fg)

    # Two range tracks, side by side, under the stat row.
    ty = y + 78
    half = (w - 40) / 2
    for i, (label, lo, hi) in enumerate((
        ("DAY RANGE", q.day_low, q.day_high),
        ("52 WEEK", q.week52_low, q.week52_high),
    )):
        tx = x + i * (half + 40)
        sc.text(tx, ty, label, size=15, fill=th.label, font=th.body_font, spacing=0.06)
        draw_range_track(sc, ctx, tx, ty + 40, half, q.price, lo, hi)
        sc.text(tx, ty + 52, fmt_price(lo), size=17, fill=th.dim)
        sc.text(tx + half, ty + 52, fmt_price(hi), size=17, fill=th.dim, align="right")


def _grid(sc: Scene, ctx: Ctx) -> None:
    focus = ctx.state.focus_symbol(ctx.snap)
    symbols = [s for s in ctx.cfg.watchlist if s != focus][:TILE_COLS * TILE_ROWS]

    for i, sym in enumerate(symbols):
        row, col = divmod(i, TILE_COLS)
        x = GRID_X + col * (TILE_W + TILE_GAP)
        y = BODY_Y + row * (TILE_H + TILE_GAP)
        _tile(sc, ctx, sym, x, y, TILE_W, TILE_H)


def _tile(sc: Scene, ctx: Ctx, sym: str, x: float, y: float,
          w: float, h: float) -> None:
    th = ctx.theme
    q = ctx.quote(sym)

    _card(sc, ctx, x, y, w, h, fill=flash_fill(ctx, sym, th.panel))

    px, py = x + 20, y + 18
    sc.text(px, py, ctx.label(sym), size=24, fill=th.fg, font=th.body_font, bold=True)

    if not q.ok:
        sc.text(px, py + 34, "--", size=34, fill=th.dim)
        return

    color = ctx.move_color(q)
    sc.text(x + w - 20, py + 3, fmt_pct(q.change_pct), size=20,
            fill=color, align="right")
    sc.text(px, py + 32, fmt_price(q.price), size=34,
            fill=th.dim if q.stale else th.fg)

    spark_h = 44
    draw_sparkline(sc, ctx, q, px, y + h - spark_h - 16, w - 40, spark_h,
                   line_w=2.5, fill=True)
