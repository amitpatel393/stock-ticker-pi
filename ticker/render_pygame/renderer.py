"""Scene -> pygame surface.

Walks the draw commands in 1920x1080 space and multiplies every coordinate by
one scale factor. That factor is the whole multi-resolution story.
"""

from __future__ import annotations

import pygame

from ..scene import DESIGN_H, DESIGN_W, Scene
from .fonts import FontBook


def hex_to_rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


class SceneRenderer:
    def __init__(self, surface: pygame.Surface, fonts: FontBook | None = None) -> None:
        self.surface = surface
        self.fonts = fonts or FontBook()
        self.scale = 1.0
        self._recompute_scale()
        self._tape_cache: dict[tuple, tuple[pygame.Surface, int]] = {}

    def set_surface(self, surface: pygame.Surface) -> None:
        self.surface = surface
        self._recompute_scale()
        self.fonts.clear()
        self._tape_cache.clear()

    def _recompute_scale(self) -> None:
        w, h = self.surface.get_size()
        # Fit the design box inside the panel; letterbox rather than distort.
        self.scale = min(w / DESIGN_W, h / DESIGN_H)
        self.off_x = (w - DESIGN_W * self.scale) / 2
        self.off_y = (h - DESIGN_H * self.scale) / 2

    # ---- coordinate helpers ----------------------------------------------

    def sx(self, v: float) -> int:
        return int(round(self.off_x + v * self.scale))

    def sy(self, v: float) -> int:
        return int(round(self.off_y + v * self.scale))

    def sl(self, v: float) -> int:
        """Scale a length (no origin offset), never below 1px."""
        return max(1, int(round(v * self.scale)))

    def sf(self, v: float) -> int:
        """Scale a font size."""
        return max(6, int(round(v * self.scale)))

    # ---- main -------------------------------------------------------------

    def draw(self, scene: Scene) -> None:
        surf = self.surface
        surf.fill(hex_to_rgb(scene.background))
        if self.off_x or self.off_y:
            # Letterbox bars stay the scene background, not the host's.
            pass

        for op in scene.ops:
            kind = op.get("op")
            handler = self._HANDLERS.get(kind)
            if handler:
                handler(self, op)
        surf.set_clip(None)

    # ---- ops --------------------------------------------------------------

    def _op_rect(self, op: dict) -> None:
        r = pygame.Rect(self.sx(op["x"]), self.sy(op["y"]),
                        self.sl(op["w"]), self.sl(op["h"]))
        radius = int(round(op.get("radius", 0) * self.scale))
        if op.get("fill"):
            pygame.draw.rect(self.surface, hex_to_rgb(op["fill"]), r,
                             border_radius=radius)
        if op.get("stroke"):
            pygame.draw.rect(self.surface, hex_to_rgb(op["stroke"]), r,
                             width=self.sl(op.get("sw", 1)), border_radius=radius)

    def _op_line(self, op: dict) -> None:
        pygame.draw.line(
            self.surface, hex_to_rgb(op["stroke"]),
            (self.sx(op["x1"]), self.sy(op["y1"])),
            (self.sx(op["x2"]), self.sy(op["y2"])),
            self.sl(op.get("sw", 1)),
        )

    def _op_dot(self, op: dict) -> None:
        pygame.draw.circle(self.surface, hex_to_rgb(op["fill"]),
                           (self.sx(op["x"]), self.sy(op["y"])),
                           max(1, self.sl(op["r"])))

    def _op_text(self, op: dict) -> None:
        px = self.sf(op["size"])
        surf = self.fonts.render(
            op["t"], op.get("font", "mono"), px, hex_to_rgb(op["fill"]),
            bold=bool(op.get("bold")), spacing=float(op.get("spacing", 0)),
        )
        alpha = int(op.get("alpha", 255))
        if alpha < 255:
            surf = surf.copy()
            surf.set_alpha(alpha)

        x, y = self.sx(op["x"]), self.sy(op["y"])
        align = op.get("align", "left")
        if align == "center":
            x -= surf.get_width() // 2
        elif align == "right":
            x -= surf.get_width()

        valign = op.get("valign", "top")
        if valign == "middle":
            y -= surf.get_height() // 2
        elif valign == "bottom":
            y -= surf.get_height()

        self.surface.blit(surf, (x, y))

    def _op_path(self, op: dict) -> None:
        pts = [(self.sx(px), self.sy(py)) for px, py in op["pts"]]
        if len(pts) < 2:
            return

        if op.get("fill") and op.get("fill_to_y") is not None:
            base = self.sy(op["fill_to_y"])
            poly = pts + [(pts[-1][0], base), (pts[0][0], base)]
            xs = [p[0] for p in poly]
            ys = [p[1] for p in poly]
            x0, y0 = min(xs), min(ys)
            w, h = max(1, max(xs) - x0), max(1, max(ys) - y0)
            layer = pygame.Surface((w, h), pygame.SRCALPHA)
            rgb = hex_to_rgb(op["fill"])
            pygame.draw.polygon(layer, (*rgb, int(op.get("fill_alpha", 60))),
                                [(px - x0, py - y0) for px, py in poly])
            self.surface.blit(layer, (x0, y0))

        if op.get("stroke"):
            color = hex_to_rgb(op["stroke"])
            width = self.sl(op.get("sw", 2))
            pygame.draw.lines(self.surface, color, False, pts, width)
            # A single AA pass over the top knocks the worst of the stair-
            # stepping off diagonal chart segments for very little cost.
            if width <= 3:
                try:
                    pygame.draw.aalines(self.surface, color, False, pts)
                except Exception:
                    pass

    def _op_clip(self, op: dict) -> None:
        self.surface.set_clip(pygame.Rect(
            self.sx(op["x"]), self.sy(op["y"]), self.sl(op["w"]), self.sl(op["h"])
        ))

    def _op_unclip(self, op: dict) -> None:
        self.surface.set_clip(None)

    # ---- tape -------------------------------------------------------------

    def _op_tape(self, op: dict) -> None:
        """Scrolling strip, drawn straight to the screen.

        Compositing into one wide offscreen SRCALPHA surface first was fewer
        blits, but alpha-into-alpha at those widths SIGBUSes on 32-bit ARM.
        Blitting cached glyphs under a clip rect allocates nothing per frame.
        """
        rect = pygame.Rect(self.sx(op["x"]), self.sy(op["y"]),
                           self.sl(op["w"]), self.sl(op["h"]))
        if op.get("bg"):
            pygame.draw.rect(self.surface, hex_to_rgb(op["bg"]), rect)

        pieces, unit, gap = self._tape_pieces(op)
        if not pieces or unit <= 0:
            return

        prev_clip = self.surface.get_clip()
        self.surface.set_clip(rect)

        offset = int(round(op.get("offset", 0) * self.scale)) % unit
        x = rect.x - offset
        while x < rect.right:
            for label, value, move, width, gap_px in pieces:
                if x + width > rect.x and x < rect.right:
                    cx = x
                    cy = rect.y + (rect.h - label.get_height()) // 2
                    self.surface.blit(label, (cx, cy))
                    cx += label.get_width() + gap_px
                    self.surface.blit(value, (cx, cy))
                    if move is not None:
                        cx += value.get_width() + gap_px
                        self.surface.blit(move, (cx, cy))
                x += width + gap
        self.surface.set_clip(prev_clip)

    def _tape_pieces(self, op: dict):
        """Glyph surfaces and widths per item, cached. Allocates nothing."""
        items = op.get("items") or []
        if not items:
            return [], 0, 0

        key = (
            tuple((i.get("label"), i.get("value"), i.get("move"), i.get("color"))
                  for i in items),
            round(op.get("size", 24), 2), op.get("font"), bool(op.get("bold")),
            op.get("label_color"), op.get("value_color"), round(op.get("gap", 58), 2),
            round(op.get("label_gap", 12), 2), round(self.scale, 4),
        )
        hit = self._tape_cache.get(key)
        if hit:
            return hit

        px = self.sf(op["size"])
        font = op.get("font", "mono")
        bold = bool(op.get("bold"))
        gap = self.sl(op.get("gap", 58))
        label_gap = self.sl(op.get("label_gap", 12))
        label_rgb = hex_to_rgb(op.get("label_color", "#888888"))
        value_rgb = hex_to_rgb(op.get("value_color", "#ffffff"))

        pieces = []
        unit = 0
        for it in items:
            label = self.fonts.render(str(it.get("label", "")), font, px,
                                      label_rgb, bold=bold)
            value = self.fonts.render(str(it.get("value", "")), font, px,
                                      value_rgb, bold=bold)
            move_txt = str(it.get("move", ""))
            move = (self.fonts.render(move_txt, font, px,
                                      hex_to_rgb(it.get("color", "#888888")),
                                      bold=bold)
                    if move_txt else None)
            width = label.get_width() + label_gap + value.get_width()
            if move is not None:
                width += label_gap + move.get_width()
            pieces.append((label, value, move, width, label_gap))
            unit += width + gap

        result = (pieces, unit, gap)
        if len(self._tape_cache) > 8:
            self._tape_cache.clear()
        self._tape_cache[key] = result
        return result

    _HANDLERS = {
        "rect": _op_rect,
        "line": _op_line,
        "text": _op_text,
        "path": _op_path,
        "dot": _op_dot,
        "tape": _op_tape,
        "clip": _op_clip,
        "unclip": _op_unclip,
    }


def render_to_surface(scene: Scene, size: tuple[int, int],
                      fonts: FontBook | None = None) -> pygame.Surface:
    """Render a scene to a standalone surface. Used by the screenshot tool."""
    surf = pygame.Surface(size)
    SceneRenderer(surf, fonts).draw(scene)
    return surf
