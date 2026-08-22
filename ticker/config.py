"""Configuration: YAML on disk, validated dataclass in memory.

The API key never lives here - it comes from the environment (or a .env file)
so config.yaml stays safe to commit and share.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import yaml

VIEWS = ("tape", "desk", "board")

DEFAULT_WATCHLIST = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "META", "TSLA", "NVDA", "AVGO",
    "JPM", "V", "AMD", "NFLX", "COST", "DIS", "PLTR", "ORCL",
    "CRM", "ADBE", "INTC", "WMT", "XOM", "KO", "BA", "UNH",
]

DEFAULT_TAPE = ["^GSPC", "^IXIC", "^DJI", "^VIX", "BTC-USD", "ETH-USD", "GC=F", "CL=F"]

# Friendly names for symbols Yahoo reports awkwardly.
SYMBOL_ALIASES = {
    "^GSPC": "S&P 500", "^IXIC": "NASDAQ", "^DJI": "DOW", "^VIX": "VIX",
    "^RUT": "RUSSELL", "^FTSE": "FTSE 100", "^N225": "NIKKEI",
    "BTC-USD": "BTC", "ETH-USD": "ETH", "GC=F": "GOLD", "CL=F": "WTI",
    "SI=F": "SILVER", "^TNX": "10Y",
}

_lock = threading.RLock()


@dataclass
class DisplayCfg:
    view: str = "tape"
    rotate_views: int = 0          # seconds between auto view changes; 0 = off
    focus_rotate: int = 15         # seconds the hero panel holds one symbol
    tape_speed: int = 90           # pixels/second in 1920-space
    fps: int = 30
    fullscreen: bool = True
    width: int = 0                 # 0 = use the panel's native mode
    height: int = 0
    hide_cursor: bool = True
    flash_ms: int = 700            # tick-flash decay


@dataclass
class RefreshCfg:
    quotes: int = 20               # seconds between quote polls
    candles: int = 300             # seconds between intraday series refreshes
    http_timeout: int = 15
    max_concurrency: int = 6


@dataclass
class ProvidersCfg:
    primary: str = "yahoo"         # yahoo | finnhub | demo
    fallback: str = "demo"


@dataclass
class WebCfg:
    enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8000


@dataclass
class Config:
    display: DisplayCfg = field(default_factory=DisplayCfg)
    refresh: RefreshCfg = field(default_factory=RefreshCfg)
    providers: ProvidersCfg = field(default_factory=ProvidersCfg)
    web: WebCfg = field(default_factory=WebCfg)
    watchlist: list[str] = field(default_factory=lambda: list(DEFAULT_WATCHLIST))
    tape: list[str] = field(default_factory=lambda: list(DEFAULT_TAPE))
    path: Path | None = None

    # ---- symbols ----------------------------------------------------------

    def all_symbols(self) -> list[str]:
        """Every symbol we need data for, de-duplicated, watchlist first."""
        seen, out = set(), []
        for s in list(self.watchlist) + list(self.tape):
            u = s.strip().upper()
            if u and u not in seen:
                seen.add(u)
                out.append(u)
        return out

    def label_for(self, symbol: str) -> str:
        return SYMBOL_ALIASES.get(symbol.upper(), symbol.upper())

    # ---- persistence ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("path", None)
        return d

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Config":
        raw = raw or {}

        def sub(kls, key):
            data = raw.get(key) or {}
            allowed = {f for f in kls.__dataclass_fields__}
            return kls(**{k: v for k, v in data.items() if k in allowed})

        cfg = cls(
            display=sub(DisplayCfg, "display"),
            refresh=sub(RefreshCfg, "refresh"),
            providers=sub(ProvidersCfg, "providers"),
            web=sub(WebCfg, "web"),
            watchlist=[str(s).strip().upper() for s in (raw.get("watchlist") or DEFAULT_WATCHLIST) if str(s).strip()],
            tape=[str(s).strip().upper() for s in (raw.get("tape") or DEFAULT_TAPE) if str(s).strip()],
        )
        return cfg.validated()

    def validated(self) -> "Config":
        d = self.display
        if d.view not in VIEWS:
            d.view = "tape"
        d.fps = max(5, min(60, int(d.fps)))
        d.focus_rotate = max(0, int(d.focus_rotate))
        d.rotate_views = max(0, int(d.rotate_views))
        d.tape_speed = max(10, min(400, int(d.tape_speed)))
        d.flash_ms = max(0, min(5000, int(d.flash_ms)))

        r = self.refresh
        r.quotes = max(5, int(r.quotes))
        r.candles = max(30, int(r.candles))
        r.http_timeout = max(3, min(60, int(r.http_timeout)))
        r.max_concurrency = max(1, min(16, int(r.max_concurrency)))

        if self.providers.primary not in ("yahoo", "finnhub", "demo"):
            self.providers.primary = "yahoo"
        if self.providers.fallback not in ("yahoo", "finnhub", "demo", "none"):
            self.providers.fallback = "demo"

        self.web.port = max(1, min(65535, int(self.web.port)))

        # A view needs at least one symbol to render anything at all.
        if not self.watchlist:
            self.watchlist = list(DEFAULT_WATCHLIST)
        # Cap so a pasted list can't stall the poller for minutes.
        self.watchlist = self.watchlist[:60]
        self.tape = self.tape[:40]
        return self

    def save(self, path: Path | None = None) -> Path:
        target = Path(path or self.path or default_path())
        target.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_text(
                yaml.safe_dump(self.to_dict(), sort_keys=False, default_flow_style=False),
                encoding="utf-8",
            )
            tmp.replace(target)
        self.path = target
        return target


def default_path() -> Path:
    env = os.environ.get("TICKER_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "config.yaml"


def load(path: Path | None = None) -> Config:
    p = Path(path or default_path())
    if p.exists():
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        cfg = Config.from_dict(raw)
    else:
        cfg = Config()
    cfg.path = p
    return cfg


def mtime(path: Path | None) -> float:
    try:
        return Path(path).stat().st_mtime if path else 0.0
    except OSError:
        return 0.0


def reload_into(cfg: Config) -> bool:
    """Re-read config.yaml and update `cfg` in place.

    In place, not a new object: every component holds the same reference.
    """
    if not cfg.path or not Path(cfg.path).exists():
        return False
    try:
        raw = yaml.safe_load(Path(cfg.path).read_text(encoding="utf-8")) or {}
        fresh = Config.from_dict(raw)
    except Exception:
        return False
    with _lock:
        cfg.display = fresh.display
        cfg.refresh = fresh.refresh
        cfg.providers = fresh.providers
        cfg.web = fresh.web
        cfg.watchlist = fresh.watchlist
        cfg.tape = fresh.tape
    return True


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env reader - avoids a dependency for four lines of parsing."""
    p = Path(path or (Path(__file__).resolve().parent.parent / ".env"))
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v
