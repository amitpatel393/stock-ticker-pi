"""Palettes for the three views.

Read directly by the pygame renderer and emitted to the page by the web
server, so an accent changed here changes both.

    tape   amber on black, hairline rules, no fills. Built for density.
    desk   blue-charcoal, elevated cards, gradient chart fills.
    board  deep navy, saturated up/down blocks, broadcast-scale type.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass(frozen=True)
class Theme:
    name: str

    bg: str            # page ground
    panel: str         # card / elevated surface
    panel_edge: str    # card border
    band: str          # tape and status-bar ground
    rule: str          # hairline dividers

    fg: str            # primary text (prices)
    dim: str           # secondary text (company names, metadata)
    label: str         # small uppercase field labels
    accent: str        # chrome, symbols, the theme's signature colour

    up: str
    down: str
    flat: str

    flash_up: str      # tick-flash wash behind a rising row
    flash_down: str

    chart_fill_alpha: int = 0   # 0 disables the gradient area under charts
    radius: int = 0             # corner radius for panels
    body_font: str = "mono"     # "mono" | "sans" for labels and names
    price_font: str = "mono"    # always mono in practice - digits must align

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def move_color(self, direction: int) -> str:
        return {1: self.up, -1: self.down}.get(direction, self.flat)


TAPE = Theme(
    name="tape",
    bg="#000000",
    panel="#000000",
    panel_edge="#3d2a06",
    band="#000000",
    rule="#1f1503",
    fg="#ffffff",
    dim="#8a8a8a",
    label="#7a5200",
    accent="#ffb000",
    up="#21e065",
    down="#ff3b30",
    flat="#9a9a9a",
    flash_up="#0d2b16",
    flash_down="#2e0c0a",
    chart_fill_alpha=0,
    radius=0,
    body_font="mono",
)

DESK = Theme(
    name="desk",
    bg="#0d1117",
    panel="#161b22",
    panel_edge="#21262d",
    band="#010409",
    rule="#21262d",
    fg="#e6edf3",
    dim="#7d8590",
    label="#7d8590",
    accent="#4493f8",
    up="#2ea272",
    down="#e5484d",
    flat="#7d8590",
    flash_up="#10261c",
    flash_down="#2a1215",
    chart_fill_alpha=70,
    radius=10,
    body_font="sans",
)

BOARD = Theme(
    name="board",
    bg="#061024",
    panel="#0b1c3d",
    panel_edge="#15294f",
    band="#0b1c3d",
    rule="#15294f",
    fg="#ffffff",
    dim="#8aa2c8",
    label="#8aa2c8",
    accent="#ffc233",
    up="#00e884",
    down="#ff5257",
    flat="#8aa2c8",
    flash_up="#0a3a26",
    flash_down="#3d1417",
    chart_fill_alpha=64,
    radius=12,
    body_font="sans",
)

THEMES: dict[str, Theme] = {t.name: t for t in (TAPE, DESK, BOARD)}


def get(name: str) -> Theme:
    return THEMES.get(name, TAPE)
