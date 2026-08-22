"""Draw commands in 1920x1080 design space.

The contract between layout and rendering. Layouts turn a Snapshot into a
Scene; renderers turn a Scene into pixels. Neither knows about the other,
which is how one layout drives both pygame and canvas.

Commands are plain dicts, so a Scene is JSON-serialisable and ships over HTTP
unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Literal

DESIGN_W = 1920
DESIGN_H = 1080

Align = Literal["left", "center", "right"]
VAlign = Literal["top", "middle", "bottom"]
FontName = Literal["mono", "sans"]


@dataclass
class Scene:
    """An ordered list of draw commands. Later commands paint over earlier."""

    width: int = DESIGN_W
    height: int = DESIGN_H
    background: str = "#000000"
    view: str = ""
    ops: list[dict[str, Any]] = field(default_factory=list)

    # ---- primitives -------------------------------------------------------

    def rect(self, x: float, y: float, w: float, h: float, *,
             fill: str | None = None, stroke: str | None = None,
             sw: float = 1, radius: float = 0) -> "Scene":
        if fill is None and stroke is None:
            return self
        op: dict[str, Any] = {"op": "rect", "x": x, "y": y, "w": w, "h": h}
        if fill:
            op["fill"] = fill
        if stroke:
            op["stroke"] = stroke
            op["sw"] = sw
        if radius:
            op["radius"] = radius
        self.ops.append(op)
        return self

    def line(self, x1: float, y1: float, x2: float, y2: float, *,
             stroke: str, sw: float = 1) -> "Scene":
        self.ops.append({"op": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                         "stroke": stroke, "sw": sw})
        return self

    def text(self, x: float, y: float, s: str, *, size: float, fill: str,
             font: FontName = "mono", bold: bool = False,
             align: Align = "left", valign: VAlign = "top",
             spacing: float = 0.0, alpha: int = 255) -> "Scene":
        if s is None:
            return self
        op: dict[str, Any] = {"op": "text", "x": x, "y": y, "t": str(s),
                              "size": size, "fill": fill, "font": font}
        if bold:
            op["bold"] = True
        if align != "left":
            op["align"] = align
        if valign != "top":
            op["valign"] = valign
        if spacing:
            op["spacing"] = spacing
        if alpha < 255:
            op["alpha"] = alpha
        self.ops.append(op)
        return self

    def path(self, points: Iterable[tuple[float, float]], *,
             stroke: str | None = None, sw: float = 2,
             fill: str | None = None, fill_to_y: float | None = None,
             fill_alpha: int = 60) -> "Scene":
        pts = [[round(float(px), 2), round(float(py), 2)] for px, py in points]
        if len(pts) < 2:
            return self
        op: dict[str, Any] = {"op": "path", "pts": pts}
        if stroke:
            op["stroke"] = stroke
            op["sw"] = sw
        if fill and fill_to_y is not None:
            op["fill"] = fill
            op["fill_to_y"] = fill_to_y
            op["fill_alpha"] = fill_alpha
        self.ops.append(op)
        return self

    def dot(self, x: float, y: float, r: float, fill: str) -> "Scene":
        self.ops.append({"op": "dot", "x": x, "y": y, "r": r, "fill": fill})
        return self

    def tape(self, x: float, y: float, w: float, h: float, *,
             items: list[dict[str, Any]], offset: float, size: float,
             gap: float = 58, label_gap: float = 12,
             bg: str | None = None, label_color: str = "#888888",
             value_color: str = "#ffffff",
             font: FontName = "mono", bold: bool = False) -> "Scene":
        """A horizontally scrolling strip.

        One command rather than pre-positioned text: item widths need real
        font metrics, which only the renderer has. `offset` is in design px.
        """
        self.ops.append({
            "op": "tape", "x": x, "y": y, "w": w, "h": h,
            "items": items, "offset": offset, "size": size, "gap": gap,
            "label_gap": label_gap, "bg": bg, "label_color": label_color,
            "value_color": value_color, "font": font, "bold": bold,
        })
        return self

    def clip(self, x: float, y: float, w: float, h: float) -> "Scene":
        self.ops.append({"op": "clip", "x": x, "y": y, "w": w, "h": h})
        return self

    def unclip(self) -> "Scene":
        self.ops.append({"op": "unclip"})
        return self

    # ---- serialisation ----------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width, "height": self.height,
            "background": self.background, "view": self.view, "ops": self.ops,
        }


# ---------------------------------------------------------------------------
# geometry helpers shared by the layouts
# ---------------------------------------------------------------------------

def series_points(series: list[float], x: float, y: float, w: float, h: float,
                  pad: float = 0.08) -> list[tuple[float, float]]:
    """Map a value series onto a box, oldest at left. Y grows downward.

    `pad` keeps the line off the edges; a chart clipped at the frame reads as
    broken rather than as a strong move.
    """
    if not series:
        return []
    if len(series) == 1:
        return [(x, y + h / 2), (x + w, y + h / 2)]

    lo, hi = min(series), max(series)
    span = hi - lo
    if span <= 0:
        mid = y + h / 2
        return [(x + w * i / (len(series) - 1), mid) for i in range(len(series))]

    inner = h * (1 - 2 * pad)
    top = y + h * pad
    n = len(series) - 1
    return [
        (x + w * i / n, top + inner * (1.0 - (v - lo) / span))
        for i, v in enumerate(series)
    ]


def range_marker(value: float | None, lo: float | None, hi: float | None,
                 x: float, w: float) -> float | None:
    """X position of `value` along a lo..hi track spanning x..x+w."""
    if value is None or lo is None or hi is None or hi <= lo:
        return None
    frac = min(1.0, max(0.0, (value - lo) / (hi - lo)))
    return x + w * frac


def mix(color_a: str, color_b: str, t: float) -> str:
    """Linear blend between two #rrggbb colors. t=0 -> a, t=1 -> b."""
    t = min(1.0, max(0.0, t))
    a = _rgb(color_a)
    b = _rgb(color_b)
    return "#%02x%02x%02x" % tuple(
        int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3)
    )


def _rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
