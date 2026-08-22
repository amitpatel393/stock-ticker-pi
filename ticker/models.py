"""Core data types shared by every provider, renderer and the web API.

Everything here is plain-dataclass and JSON-serialisable so a Snapshot can be
cached to disk, served over HTTP and handed to a renderer without conversion.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, asdict
from typing import Any


def _fin(x: Any) -> float | None:
    """Coerce to a finite float, or None. Yahoo pads series with nulls/NaN."""
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


@dataclass
class Quote:
    """A single symbol's current state. Only `symbol` is guaranteed."""

    symbol: str
    name: str = ""
    price: float | None = None
    prev_close: float | None = None
    open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    volume: float | None = None
    week52_high: float | None = None
    week52_low: float | None = None
    market_cap: float | None = None
    pe: float | None = None
    currency: str = "USD"
    ts: float = field(default_factory=time.time)
    # Intraday closes, oldest first. Used for the focus chart and sparklines.
    series: list[float] = field(default_factory=list)
    stale: bool = False
    error: str | None = None

    # ---- derived ----------------------------------------------------------

    @property
    def change(self) -> float | None:
        if self.price is None or self.prev_close is None:
            return None
        return self.price - self.prev_close

    @property
    def change_pct(self) -> float | None:
        c = self.change
        if c is None or not self.prev_close:
            return None
        return c / self.prev_close * 100.0

    @property
    def direction(self) -> int:
        """+1 up, -1 down, 0 flat/unknown."""
        c = self.change
        if c is None or abs(c) < 1e-9:
            return 0
        return 1 if c > 0 else -1

    @property
    def ok(self) -> bool:
        return self.price is not None and self.error is None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["change"] = self.change
        d["change_pct"] = self.change_pct
        d["direction"] = self.direction
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Quote":
        allowed = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in allowed})

    def sanitised(self) -> "Quote":
        """Drop non-finite values that would crash the renderers."""
        for f in ("price", "prev_close", "open", "day_high", "day_low", "volume",
                  "week52_high", "week52_low", "market_cap", "pe"):
            setattr(self, f, _fin(getattr(self, f)))
        self.series = [v for v in (_fin(s) for s in self.series) if v is not None]
        return self


@dataclass
class Snapshot:
    """Everything the renderers need for one frame's worth of truth."""

    quotes: dict[str, Quote] = field(default_factory=dict)
    updated_at: float = 0.0
    provider: str = "-"
    market_open: bool = False
    errors: list[str] = field(default_factory=list)

    def get(self, symbol: str) -> Quote:
        return self.quotes.get(symbol) or Quote(symbol=symbol, error="no data")

    def present(self, symbols: list[str]) -> list[Quote]:
        """Quotes for `symbols`, in order, skipping ones that never loaded."""
        out = []
        for s in symbols:
            q = self.quotes.get(s)
            if q is not None and q.ok:
                out.append(q)
        return out

    @property
    def age(self) -> float:
        return max(0.0, time.time() - self.updated_at) if self.updated_at else float("inf")

    def to_dict(self) -> dict[str, Any]:
        return {
            "quotes": {k: v.to_dict() for k, v in self.quotes.items()},
            "updated_at": self.updated_at,
            "provider": self.provider,
            "market_open": self.market_open,
            "errors": self.errors,
            "age": self.age,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Snapshot":
        return cls(
            quotes={k: Quote.from_dict(v) for k, v in (d.get("quotes") or {}).items()},
            updated_at=float(d.get("updated_at") or 0.0),
            provider=str(d.get("provider") or "-"),
            market_open=bool(d.get("market_open")),
            errors=list(d.get("errors") or []),
        )


# ---------------------------------------------------------------------------
# formatting helpers - used by every layout so number style stays consistent
# ---------------------------------------------------------------------------

def fmt_price(v: float | None, hint: int = 2) -> str:
    if v is None:
        return "--.--"
    if v >= 10_000:
        return f"{v:,.0f}"
    if v >= 1000:
        return f"{v:,.2f}"
    if v < 1:
        return f"{v:.4f}"
    return f"{v:.{hint}f}"


def fmt_change(v: float | None) -> str:
    if v is None:
        return "--"
    return f"{v:+,.2f}"


def fmt_pct(v: float | None) -> str:
    if v is None:
        return "--"
    return f"{v:+.2f}%"


def fmt_big(v: float | None) -> str:
    """41200000 -> 41.2M, 3390000000000 -> 3.39T"""
    if v is None:
        return "--"
    a = abs(v)
    for cutoff, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= cutoff:
            x = v / cutoff
            return f"{x:.2f}{suffix}" if x < 10 else f"{x:.1f}{suffix}"
    return f"{v:,.0f}"


def fmt_num(v: float | None, places: int = 2) -> str:
    return "--" if v is None else f"{v:,.{places}f}"


def arrow(direction: int) -> str:
    return {1: "▲", -1: "▼"}.get(direction, "▬")
