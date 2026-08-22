"""Fetch loop.

Runs on its own thread so the renderer never blocks on network I/O. Quotes
refresh often; intraday series rarely. If the primary provider returns nothing
usable, the fallback covers that round only and the primary is retried next
tick.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time

from . import config as cfgmod
from .cache import SnapshotCache
from .config import Config
from .providers.base import us_market_open
from .providers.demo import DemoProvider
from .providers.finnhub import FinnhubProvider
from .providers.yahoo import YahooProvider

log = logging.getLogger(__name__)


def build_provider(name: str, cfg: Config):
    if name == "finnhub":
        return FinnhubProvider(cfg.refresh.http_timeout, cfg.refresh.max_concurrency)
    if name == "demo":
        return DemoProvider()
    return YahooProvider(cfg.refresh.http_timeout, cfg.refresh.max_concurrency)


def provider_names() -> tuple[str, ...]:
    return ("yahoo", "finnhub", "demo")


class Poller:
    def __init__(self, cfg: Config, cache: SnapshotCache) -> None:
        self.cfg = cfg
        self.cache = cache
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = threading.Event()
        self._last_series = 0.0
        self._providers: dict[str, object] = {}
        self._config_mtime = 0.0

    # ---- lifecycle --------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="poller", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._loop:
            self._loop.call_soon_threadsafe(lambda: None)
        if self._thread:
            self._thread.join(timeout=timeout)

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self.loop())
        except Exception:
            log.exception("poller crashed")
        finally:
            try:
                self._loop.run_until_complete(self._close_all())
            except Exception:
                pass
            self._loop.close()

    async def _close_all(self) -> None:
        for p in self._providers.values():
            try:
                await p.aclose()  # type: ignore[attr-defined]
            except Exception:
                pass

    def _provider(self, name: str):
        if name not in self._providers:
            self._providers[name] = build_provider(name, self.cfg)
        return self._providers[name]

    # ---- work -------------------------------------------------------------

    async def loop(self) -> None:
        while not self._stop.is_set():
            started = time.time()
            try:
                await self.tick()
            except Exception:
                log.exception("poll tick failed")
            elapsed = time.time() - started
            delay = max(1.0, self.cfg.refresh.quotes - elapsed)
            # Sleep in slices so stop() is responsive.
            deadline = time.time() + delay
            while time.time() < deadline and not self._stop.is_set():
                await asyncio.sleep(min(0.25, deadline - time.time()))

    def _reload_config_if_changed(self) -> bool:
        """Pick up edits made through the web settings page, or by hand."""
        m = cfgmod.mtime(self.cfg.path)
        if m and m != self._config_mtime:
            first = self._config_mtime == 0.0
            self._config_mtime = m
            if not first and cfgmod.reload_into(self.cfg):
                log.info("config reloaded: %d symbols, view=%s, provider=%s",
                         len(self.cfg.all_symbols()), self.cfg.display.view,
                         self.cfg.providers.primary)
                # Providers cache clients and keys; rebuild them on next use.
                self._providers.clear()
                self._last_series = 0.0
                return True
        return False

    async def tick(self) -> None:
        self._reload_config_if_changed()

        symbols = self.cfg.all_symbols()
        if not symbols:
            return

        want_series = (time.time() - self._last_series) >= self.cfg.refresh.candles
        series_for = symbols if want_series else None
        errors: list[str] = []

        primary = self.cfg.providers.primary
        quotes = await self._fetch(primary, symbols, series_for, errors)
        used = primary

        good = sum(1 for q in quotes.values() if q.ok)
        fallback = self.cfg.providers.fallback
        if good == 0 and fallback and fallback != "none" and fallback != primary:
            log.warning("primary provider %r returned nothing; using %r", primary, fallback)
            errors.append(f"{primary} unavailable")
            quotes = await self._fetch(fallback, symbols, series_for, errors)
            used = fallback
            good = sum(1 for q in quotes.values() if q.ok)

        if want_series and good:
            self._last_series = time.time()

        # Carry series forward on quote-only rounds, or sparklines blink out.
        prev = self.cache.get()
        for sym, q in quotes.items():
            if not q.series:
                old = prev.quotes.get(sym)
                if old is not None and old.series:
                    q.series = old.series

        self.cache.merge(
            quotes, provider=used, market_open=us_market_open(), errors=errors
        )
        log.info("poll ok: %d/%d symbols via %s%s",
                 good, len(symbols), used, " (+series)" if want_series else "")

    async def _fetch(self, name: str, symbols: list[str],
                     series_for: list[str] | None, errors: list[str]) -> dict:
        try:
            return await self._provider(name).fetch(symbols, series_for)  # type: ignore[attr-defined]
        except Exception as e:
            log.exception("provider %s blew up", name)
            errors.append(f"{name}: {e}")
            return {}

    async def fetch_once(self) -> None:
        """Single synchronous-ish poll, for tests and the web server's warmup."""
        await self.tick()
        await self._close_all()
        self._providers.clear()
