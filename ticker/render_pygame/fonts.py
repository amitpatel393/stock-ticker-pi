"""Font resolution and the glyph cache.

Re-rasterising text every frame is what makes a software renderer crawl on a
Pi, so every string is rendered once per (text, font, size, colour, weight)
and reused.

Fonts come from whatever the host has: DejaVu on Raspberry Pi OS, Consolas and
Segoe UI on Windows.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pygame
import pygame.freetype

log = logging.getLogger(__name__)

# Preference order, best first. Paths are tried before system font names.
MONO_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "C:/Windows/Fonts/consola.ttf",
    "C:/Windows/Fonts/CascadiaMono.ttf",
]
MONO_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "C:/Windows/Fonts/consolab.ttf",
]
SANS_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]
SANS_BOLD_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
SYSFONT_FALLBACK = {
    ("mono", False): "dejavusansmono,liberationmono,consolas,couriernew",
    ("mono", True): "dejavusansmono,liberationmono,consolas,couriernew",
    ("sans", False): "dejavusans,liberationsans,segoeui,arial",
    ("sans", True): "dejavusans,liberationsans,segoeui,arial",
}

_CANDIDATES = {
    ("mono", False): MONO_CANDIDATES,
    ("mono", True): MONO_BOLD_CANDIDATES,
    ("sans", False): SANS_CANDIDATES,
    ("sans", True): SANS_BOLD_CANDIDATES,
}


def _resolve_path(kind: str, bold: bool) -> str | None:
    override = os.environ.get(f"TICKER_FONT_{kind.upper()}{'_BOLD' if bold else ''}")
    if override and Path(override).exists():
        return override
    for p in _CANDIDATES[(kind, bold)]:
        if Path(p).exists():
            return p
    return None


class FontBook:
    """Caches font objects per (kind, bold, pixel size) and rendered strings."""

    def __init__(self, max_entries: int = 4000) -> None:
        if not pygame.freetype.get_init():
            pygame.freetype.init()
        self._fonts: dict[tuple[str, bool, int], pygame.freetype.Font] = {}
        self._paths: dict[tuple[str, bool], str | None] = {}
        self._surfaces: dict[tuple, pygame.Surface] = {}
        self._max = max_entries
        self._hits = 0
        self._misses = 0
        self._synth_bold: set[tuple[str, bool]] = set()

    # ---- fonts ------------------------------------------------------------

    def font(self, kind: str, bold: bool, px: int) -> pygame.freetype.Font:
        px = max(6, int(px))
        key = (kind, bold, px)
        f = self._fonts.get(key)
        if f is not None:
            return f

        pkey = (kind, bold)
        if pkey not in self._paths:
            self._paths[pkey] = _resolve_path(kind, bold)
            if self._paths[pkey] is None and bold:
                # No bold file - fall back to the regular face and let freetype
                # synthesise the weight.
                self._paths[pkey] = _resolve_path(kind, False)
                if self._paths[pkey]:
                    self._synth_bold.add(pkey)

        path = self._paths[pkey]
        if path:
            f = pygame.freetype.Font(path, px)
        else:
            try:
                f = pygame.freetype.SysFont(SYSFONT_FALLBACK[(kind, bold)], px, bold=bold)
            except Exception:
                f = pygame.freetype.Font(None, px)
            self._synth_bold.discard(pkey)

        if bold and pkey in self._synth_bold:
            f.strong = True
        f.antialiased = True
        f.kerning = True
        self._fonts[key] = f
        return f

    # ---- rendering --------------------------------------------------------

    def render(self, text: str, kind: str, px: int, color: tuple[int, int, int],
               bold: bool = False, spacing: float = 0.0) -> pygame.Surface:
        px = max(6, int(px))
        key = (text, kind, px, color, bold, round(spacing, 3))
        surf = self._surfaces.get(key)
        if surf is not None:
            self._hits += 1
            return surf

        self._misses += 1
        f = self.font(kind, bold, px)
        if spacing:
            surf = self._render_spaced(f, text, color, px * spacing)
        else:
            surf, _ = f.render(text, fgcolor=color)

        if len(self._surfaces) >= self._max:
            self._trim()
        self._surfaces[key] = surf
        return surf

    def _render_spaced(self, f: pygame.freetype.Font, text: str,
                       color: tuple[int, int, int], extra: float) -> pygame.Surface:
        """Letter-spaced text: freetype has no tracking, so place per glyph."""
        glyphs = []
        total = 0.0
        height = max(1, int(f.get_sized_height()))
        for ch in text:
            s, r = f.render(ch, fgcolor=color)
            adv = f.get_rect(ch).width or s.get_width()
            glyphs.append((s, r, adv))
            total += adv + extra
        out = pygame.Surface((max(1, int(total)), height * 2), pygame.SRCALPHA)
        x = 0.0
        baseline = height
        for s, r, adv in glyphs:
            out.blit(s, (int(x + r.x), int(baseline - r.y)))
            x += adv + extra

        # Blit into a new surface rather than subsurface(): a subsurface
        # points into the parent buffer at an arbitrary offset, which
        # SIGBUSes in SDL's blitter on 32-bit ARM.
        bounds = out.get_bounding_rect()
        if bounds.width <= 0 or bounds.height <= 0:
            return out
        trimmed = pygame.Surface((bounds.width, bounds.height), pygame.SRCALPHA)
        trimmed.blit(out, (0, 0), bounds)
        return trimmed

    def measure(self, text: str, kind: str, px: int, bold: bool = False,
                spacing: float = 0.0) -> int:
        px = max(6, int(px))
        f = self.font(kind, bold, px)
        w = f.get_rect(text).width if text else 0
        if spacing:
            w += int(px * spacing * max(0, len(text)))
        return w

    def ascent(self, kind: str, px: int, bold: bool = False) -> int:
        """Distance from the top of the em box to the baseline, in pixels."""
        f = self.font(kind, bold, max(6, int(px)))
        return int(f.get_sized_ascender())

    def line_height(self, kind: str, px: int, bold: bool = False) -> int:
        f = self.font(kind, bold, max(6, int(px)))
        return int(f.get_sized_height())

    # ---- housekeeping -----------------------------------------------------

    def _trim(self) -> None:
        """Drop the oldest half. Insertion-ordered dicts make this trivial."""
        keep = self._max // 2
        for k in list(self._surfaces)[:-keep]:
            self._surfaces.pop(k, None)
        log.debug("glyph cache trimmed to %d", len(self._surfaces))

    def clear(self) -> None:
        self._surfaces.clear()
        self._fonts.clear()

    @property
    def stats(self) -> dict:
        total = self._hits + self._misses
        return {
            "entries": len(self._surfaces),
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": (self._hits / total) if total else 0.0,
        }

    def describe(self) -> str:
        bits = []
        for kind in ("mono", "sans"):
            self.font(kind, False, 20)
            p = self._paths.get((kind, False))
            bits.append(f"{kind}={Path(p).name if p else 'system'}")
        return " ".join(bits)
