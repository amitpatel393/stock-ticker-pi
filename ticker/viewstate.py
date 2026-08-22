"""Animation and rotation state, shared by both renderers.

Kept out of the layouts (which stay pure functions of state) and out of the
renderers, so the browser and the Pi rotate in step and flash for the same
duration.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from .config import VIEWS, Config
from .models import Snapshot


@dataclass
class ViewState:
    cfg: Config
    view: str = ""
    started: float = field(default_factory=time.monotonic)

    # symbol -> (direction, monotonic time the tick landed)
    flashes: dict[str, tuple[int, float]] = field(default_factory=dict)
    _last_prices: dict[str, float] = field(default_factory=dict)

    _focus_index: int = 0
    _focus_changed: float = field(default_factory=time.monotonic)
    _view_changed: float = field(default_factory=time.monotonic)
    _paused_focus: bool = False
    _cfg_view: str = ""

    def __post_init__(self) -> None:
        if not self.view:
            self.view = self.cfg.display.view
        self._cfg_view = self.cfg.display.view

    # ---- time -------------------------------------------------------------

    @property
    def t(self) -> float:
        return time.monotonic() - self.started

    def tape_offset(self) -> float:
        return self.t * self.cfg.display.tape_speed

    # ---- view rotation ----------------------------------------------------

    def set_view(self, view: str) -> None:
        if view in VIEWS and view != self.view:
            self.view = view
            self._view_changed = time.monotonic()

    def next_view(self, step: int = 1) -> None:
        i = (VIEWS.index(self.view) + step) % len(VIEWS) if self.view in VIEWS else 0
        self.set_view(VIEWS[i])

    def sync_view_from_config(self) -> bool:
        """Adopt the configured view when it changes underneath us.

        Compares against the last config value, not the current view, so a
        manual key press holds until config changes again.
        """
        want = self.cfg.display.view
        if want == self._cfg_view:
            return False
        self._cfg_view = want
        if want in VIEWS and want != self.view:
            self.view = want
            self._view_changed = time.monotonic()
            return True
        return False

    def tick_view_rotation(self) -> None:
        self.sync_view_from_config()
        every = self.cfg.display.rotate_views
        if every and (time.monotonic() - self._view_changed) >= every:
            self.next_view()

    # ---- focus rotation ---------------------------------------------------

    def focus_symbol(self, snapshot: Snapshot) -> str:
        syms = self._focusable(snapshot)
        if not syms:
            return self.cfg.watchlist[0] if self.cfg.watchlist else "-"
        return syms[self._focus_index % len(syms)]

    def _focusable(self, snapshot: Snapshot) -> list[str]:
        live = [s for s in self.cfg.watchlist if s in snapshot.quotes and snapshot.quotes[s].ok]
        return live or list(self.cfg.watchlist)

    def tick_focus(self, snapshot: Snapshot) -> None:
        every = self.cfg.display.focus_rotate
        if not every or self._paused_focus:
            return
        if (time.monotonic() - self._focus_changed) >= every:
            self.advance_focus(1, snapshot)

    def advance_focus(self, step: int, snapshot: Snapshot) -> None:
        n = len(self._focusable(snapshot)) or 1
        self._focus_index = (self._focus_index + step) % n
        self._focus_changed = time.monotonic()

    def focus_progress(self) -> float:
        """0..1 through the current focus dwell. Drives the countdown pip."""
        every = self.cfg.display.focus_rotate
        if not every or self._paused_focus:
            return 0.0
        return min(1.0, (time.monotonic() - self._focus_changed) / every)

    def toggle_focus_pause(self) -> bool:
        self._paused_focus = not self._paused_focus
        self._focus_changed = time.monotonic()
        return self._paused_focus

    @property
    def focus_paused(self) -> bool:
        return self._paused_focus

    # ---- tick flashes -----------------------------------------------------

    def note_prices(self, snapshot: Snapshot) -> None:
        """Record which symbols moved since the last snapshot, for the flash."""
        now = time.monotonic()
        for sym, q in snapshot.quotes.items():
            if q.price is None:
                continue
            prev = self._last_prices.get(sym)
            if prev is not None and abs(q.price - prev) > 1e-9:
                self.flashes[sym] = (1 if q.price > prev else -1, now)
            self._last_prices[sym] = q.price

        # Drop expired flashes so the dict can't grow unbounded.
        life = self.cfg.display.flash_ms / 1000.0
        if life > 0:
            self.flashes = {
                s: v for s, v in self.flashes.items() if (now - v[1]) < life
            }
        else:
            self.flashes.clear()

    def flash(self, symbol: str) -> tuple[int, float] | None:
        """(direction, strength 0..1) for a symbol's active flash, or None."""
        f = self.flashes.get(symbol)
        if not f:
            return None
        life = self.cfg.display.flash_ms / 1000.0
        if life <= 0:
            return None
        age = time.monotonic() - f[1]
        if age >= life:
            return None
        return f[0], 1.0 - (age / life)
