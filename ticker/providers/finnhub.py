"""Finnhub provider. Real-time US quotes, needs FINNHUB_KEY.

Quote and candle are separate endpoints and /stock/candle is premium-only on
the current free tier, so series are best-effort: if candles are refused the
quote still renders and sparklines stay empty.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from ..models import Quote
from .base import make_client

log = logging.getLogger(__name__)

BASE = "https://finnhub.io/api/v1"


class FinnhubProvider:
    name = "finnhub"

    def __init__(self, timeout: float = 15.0, concurrency: int = 6,
                 api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("FINNHUB_KEY", "")
        self._client = make_client(timeout)
        self._sem = asyncio.Semaphore(concurrency)
        self._profiles: dict[str, dict] = {}
        self._candles_supported = True

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def fetch(self, symbols: list[str],
                    series_for: list[str] | None = None) -> dict[str, Quote]:
        if not self.api_key:
            return {s: Quote(symbol=s, error="no FINNHUB_KEY") for s in symbols}
        wanted = set(series_for or ())
        results = await asyncio.gather(
            *(self._one(s, s in wanted) for s in symbols), return_exceptions=True
        )
        out: dict[str, Quote] = {}
        for sym, res in zip(symbols, results):
            out[sym] = (
                Quote(symbol=sym, error=f"{type(res).__name__}: {res}")
                if isinstance(res, BaseException) else res
            )
        return out

    async def _one(self, symbol: str, want_series: bool) -> Quote:
        async with self._sem:
            data = await self._get("/quote", {"symbol": symbol})
        if data is None:
            return Quote(symbol=symbol, error="unreachable")

        # Finnhub answers unknown symbols with an all-zero body rather than 404.
        if not data.get("c"):
            return Quote(symbol=symbol, error="unknown symbol")

        q = Quote(
            symbol=symbol,
            name=await self._name(symbol),
            price=data.get("c"),
            prev_close=data.get("pc"),
            open=data.get("o"),
            day_high=data.get("h"),
            day_low=data.get("l"),
        )

        if want_series and self._candles_supported:
            q.series = await self._series(symbol)

        return q.sanitised()

    async def _name(self, symbol: str) -> str:
        if symbol in self._profiles:
            return self._profiles[symbol].get("name") or symbol
        prof = await self._get("/stock/profile2", {"symbol": symbol}) or {}
        self._profiles[symbol] = prof
        return prof.get("name") or symbol

    async def _series(self, symbol: str) -> list[float]:
        now = int(time.time())
        params = {"symbol": symbol, "resolution": "5", "from": now - 86_400, "to": now}
        data = await self._get("/stock/candle", params, quiet=True)
        if data is None:
            return []
        if data.get("s") != "ok":
            return []
        return [float(c) for c in (data.get("c") or []) if c is not None]

    async def _get(self, path: str, params: dict, quiet: bool = False) -> dict | None:
        try:
            resp = await self._client.get(
                BASE + path, params={**params, "token": self.api_key}
            )
            if resp.status_code in (401, 403):
                if path == "/stock/candle":
                    # Premium endpoint on this plan - stop asking.
                    self._candles_supported = False
                elif not quiet:
                    log.warning("finnhub rejected the API key (%s)", resp.status_code)
                return None
            if resp.status_code == 429:
                log.warning("finnhub rate limit hit")
                return None
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            if not quiet:
                log.debug("finnhub %s failed: %s", path, e)
            return None
