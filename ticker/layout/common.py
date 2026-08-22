"""Shared layout pieces: tape, charts, sparklines, status bar.

Layouts are pure - (Snapshot, Config, Theme, ViewState) -> Scene - which is
what keeps the render tests reproducible.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from ..config import Config
from ..models import Quote, Snapshot, arrow, fmt_pct, fmt_price
from ..providers.base import market_clock
from ..scene import Scene, mix, series_points
from ..theme import Theme
from ..viewstate import ViewState


@dataclass
class Ctx:
    """Everything a layout needs, bundled so signatures stay short."""

    snap: Snapshot
    cfg: Config
    theme: Theme
    state: ViewState

    def quote(self, symbol: str) -> Quote:
        return self.snap.get(symbol)

    def label(self, symbol: str) -> str:
        return self.cfg.label_for(symbol)

    def move_color(self, q: Quote) -> str:
        return self.theme.move_color(q.direction)


# ---------------------------------------------------------------------------
# tape
# ---------------------------------------------------------------------------

def tape_items(ctx: Ctx, with_pct: bool = True) -> list[dict]:
    """Scrolling strip content. Falls back to the watchlist if `tape` is empty."""
    symbols = ctx.cfg.tape or ctx.cfg.watchlist[:10]
    items = []
    for sym in symbols:
        q = ctx.quote(sym)
        if not q.ok:
            continue
        move = f"{arrow(q.direction)}{abs(q.change_pct or 0):.2f}%" if with_pct else ""
        items.append({
            "label": ctx.label(sym),
            "value": fmt_price(q.price),
            "move": move,
            "color": ctx.move_color(q),
        })
    if not items:
        items = [{"label": "NO DATA", "value": "--", "move": "", "color": ctx.theme.dim}]
    return items


# ---------------------------------------------------------------------------
# charts
# ---------------------------------------------------------------------------

def draw_chart(scene: Scene, ctx: Ctx, q: Quote, x: float, y: float,
               w: float, h: float, *, grid: bool = True, line_w: float = 3,
               grid_rows: int = 3, grid_cols: int = 0, endpoint: float = 7) -> None:
    """The focus panel's intraday chart, with optional grid and end dot."""
    th = ctx.theme
    if grid:
        for i in range(1, grid_rows + 1):
            gy = y + h * i / (grid_rows + 1)
            scene.line(x, gy, x + w, gy, stroke=th.rule, sw=1)
        for i in range(1, grid_cols + 1):
            gx = x + w * i / (grid_cols + 1)
            scene.line(gx, y, gx, y + h, stroke=th.rule, sw=1)

    pts = series_points(q.series, x, y, w, h)
    if not pts:
        scene.text(x + w / 2, y + h / 2, "NO CHART DATA", size=24, fill=th.dim,
                   font=th.body_font, align="center", valign="middle")
        return

    color = ctx.move_color(q)
    scene.path(pts, stroke=color, sw=line_w,
               fill=color if th.chart_fill_alpha else None,
               fill_to_y=y + h, fill_alpha=th.chart_fill_alpha)
    if endpoint:
        scene.dot(pts[-1][0], pts[-1][1], endpoint, color)


def draw_sparkline(scene: Scene, ctx: Ctx, q: Quote, x: float, y: float,
                   w: float, h: float, *, line_w: float = 2.5,
                   fill: bool = False) -> None:
    pts = series_points(q.series, x, y, w, h, pad=0.12)
    if len(pts) < 2:
        return
    color = ctx.move_color(q)
    scene.path(pts, stroke=color, sw=line_w,
               fill=color if (fill and ctx.theme.chart_fill_alpha) else None,
               fill_to_y=y + h, fill_alpha=max(30, ctx.theme.chart_fill_alpha - 25))


def draw_range_track(scene: Scene, ctx: Ctx, x: float, y: float, w: float,
                     value: float | None, lo: float | None, hi: float | None,
                     *, track_h: float = 4, knob_r: float = 7) -> None:
    """A lo -- * -- hi track. Used for day range and 52-week range."""
    th = ctx.theme
    scene.rect(x, y - track_h / 2, w, track_h, fill=th.rule)
    if value is None or lo is None or hi is None or hi <= lo:
        return
    frac = min(1.0, max(0.0, (value - lo) / (hi - lo)))
    scene.dot(x + w * frac, y, knob_r, th.accent)


# ---------------------------------------------------------------------------
# flash
# ---------------------------------------------------------------------------

def flash_fill(ctx: Ctx, symbol: str, base: str) -> str:
    """Blend a tick-flash wash over `base`, decaying to nothing."""
    f = ctx.state.flash(symbol)
    if not f:
        return base
    direction, strength = f
    target = ctx.theme.flash_up if direction > 0 else ctx.theme.flash_down
    return mix(base, target, strength)


# ---------------------------------------------------------------------------
# status bar
# ---------------------------------------------------------------------------

def status_fields(ctx: Ctx) -> list[tuple[str, str | None]]:
    """(text, colour-override) pairs, left to right. Colour None = theme dim."""
    snap = ctx.snap
    th = ctx.theme

    if snap.updated_at <= 0:
        age_txt, age_col = "connecting...", th.down
    else:
        secs = int(snap.age)
        if secs < 90:
            age_txt, age_col = f"updated {secs}s ago", None
        elif secs < 3600:
            age_txt, age_col = f"updated {secs // 60}m ago", th.accent
        else:
            age_txt, age_col = f"stale {secs // 3600}h", th.down

    fields: list[tuple[str, str | None]] = [
        ("MARKET OPEN" if snap.market_open else "MARKET CLOSED",
         th.up if snap.market_open else None),
        (snap.provider, None),
        (age_txt, age_col),
    ]
    if snap.errors:
        fields.append((snap.errors[0][:40], th.down))
    if ctx.state.focus_paused:
        fields.append(("PAUSED", th.accent))
    return fields


def draw_status(scene: Scene, ctx: Ctx, y: float, h: float, *,
                size: float = 20, pad: float = 26, gap: float = 30,
                bg: str | None = None, top_rule: str | None = None,
                dot_r: float = 5.5, bold: bool = False,
                upper: bool = False) -> None:
    th = ctx.theme
    if bg:
        scene.rect(0, y, scene.width, h, fill=bg)
    if top_rule:
        scene.rect(0, y, scene.width, 2, fill=top_rule)

    cy = y + h / 2
    x = pad

    scene.dot(x + dot_r, cy, dot_r, th.up if ctx.snap.market_open else th.down)
    x += dot_r * 2 + 12

    # Character-width estimate is fine here: the status bar is mono, and the
    # fields are short enough that a few pixels of drift never collides.
    adv = size * 0.58
    for text, color in status_fields(ctx):
        t = text.upper() if upper else text
        scene.text(x, cy, t, size=size, fill=color or th.dim,
                   font="mono", align="left", valign="middle", bold=bold)
        x += len(t) * adv + gap

    clock = market_clock()
    scene.text(scene.width - pad, cy, clock, size=size, fill=th.fg,
               font="mono", align="right", valign="middle", bold=bold)


def focus_countdown(scene: Scene, ctx: Ctx, x: float, y: float, w: float,
                    h: float = 3) -> None:
    """A thin progress bar showing time until the focus panel rotates."""
    p = ctx.state.focus_progress()
    if p <= 0:
        return
    scene.rect(x, y, w, h, fill=ctx.theme.rule)
    scene.rect(x, y, w * p, h, fill=ctx.theme.accent)
