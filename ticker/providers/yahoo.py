"""Yahoo Finance provider. No API key required.

Two endpoints, each used for what it is good at:

    /v7/finance/quote    all symbols in one request, plus market cap and P/E.
                         Needs a cookie + crumb handshake.
    /v8/finance/chart    one request per symbol, no auth, carries the
                         intraday series.

Firing 30+ chart requests every 20s gets the whole batch rate limited within a
minute, so quotes come from the batch endpoint and series are fetched sparingly
on the slow candle cadence.
"""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from ..models import Quote
from .base import USER_AGENT

log = logging.getLogger(__name__)

QUOTE_HOSTS = ("query1", "query2")
CRUMB_URL = "https://query1.finance.yahoo.com/v1/test/getcrumb"
COOKIE_SEEDS = ("https://fc.yahoo.com", "https://finance.yahoo.com/quote/AAPL")

# Yahoo tolerates long symbol lists, but keep batches modest so one bad
# symbol can't spoil a huge request.
BATCH_SIZE = 20


class YahooProvider:
    name = "yahoo"

    def __init__(self, timeout: float = 15.0, concurrency: int = 2) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/plain,*/*"},
            follow_redirects=True,
            limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
        )
        # Chart requests are the rate-limit risk; keep them few and spaced.
        self._sem = asyncio.Semaphore(max(1, min(3, concurrency)))
        self._crumb: str | None = None
        self._crumb_at = 0.0
        self._chart_cooldown_until = 0.0
        self._quote_cooldown_until = 0.0
        self._backoff = 0

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---- auth handshake ---------------------------------------------------

    async def _ensure_crumb(self, force: bool = False) -> str | None:
        """Cookie + crumb, cached for an hour. None means fall back to charts.

        Backs off exponentially on 429 - retrying just extends the penalty.
        """
        if not force and self._crumb and (time.time() - self._crumb_at) < 3600:
            return self._crumb
        if time.time() < self._quote_cooldown_until:
            return None
        try:
            for seed in COOKIE_SEEDS:
                try:
                    await self._client.get(seed)
                except Exception:
                    continue
                if self._client.cookies:
                    break
            r = await self._client.get(CRUMB_URL)
            text = (r.text or "").strip()
            if r.status_code == 200 and text and "<" not in text and len(text) < 40:
                self._crumb, self._crumb_at = text, time.time()
                self._backoff = 0
                log.debug("yahoo crumb acquired")
                return self._crumb
            if r.status_code == 429:
                self._backoff = min(self._backoff + 1, 6)
                wait = min(600, 15 * (2 ** self._backoff))
                self._quote_cooldown_until = time.time() + wait
                # 429 here can also mean a refused User-Agent, not throttling.
                log.warning(
                    "yahoo crumb refused with 429; pausing batch quotes for %ds. "
                    "If this happens on the very first request it is more likely "
                    "a rejected User-Agent than real throttling. "
                    "Falling back to the chart endpoint meanwhile.", wait)
            else:
                log.warning("yahoo crumb request returned %s", r.status_code)
        except Exception as e:
            log.warning("yahoo crumb handshake failed: %s", e)
        self._crumb = None
        return None

    # ---- public API -------------------------------------------------------

    async def fetch(self, symbols: list[str],
                    series_for: list[str] | None = None) -> dict[str, Quote]:
        """Quotes for every symbol; intraday series only for `series_for`.

        `series_for=None` means "no series this round" - pass an explicit list
        (possibly equal to `symbols`) when you want them.
        """
        quotes = await self._batch_quotes(symbols)

        # Crumb and chart are gated independently: the handshake can fail
        # while /v8/finance/chart still serves. Always try the fallback.
        if not any(q.ok for q in quotes.values()):
            log.info("yahoo batch quote unusable; falling back to chart endpoint")
            return await self._all_via_chart(symbols)

        wanted = [s for s in (series_for or []) if s in quotes and quotes[s].ok]
        if wanted and time.time() >= self._chart_cooldown_until:
            series = await self._series_many(wanted)
            for sym, pts in series.items():
                if pts:
                    quotes[sym].series = pts
        return quotes

    # ---- batched quotes ---------------------------------------------------

    async def _batch_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        out: dict[str, Quote] = {s: Quote(symbol=s, error="not fetched") for s in symbols}
        crumb = await self._ensure_crumb()
        if not crumb:
            return out

        for i in range(0, len(symbols), BATCH_SIZE):
            chunk = symbols[i:i + BATCH_SIZE]
            rows = await self._quote_request(chunk, crumb)
            if rows is None:
                # One retry with a fresh crumb, then give up on this chunk.
                crumb = await self._ensure_crumb(force=True)
                rows = await self._quote_request(chunk, crumb) if crumb else None
            for row in rows or []:
                sym = row.get("symbol")
                if sym in out:
                    out[sym] = _quote_from_row(sym, row)
        return out

    async def _quote_request(self, symbols: list[str], crumb: str | None) -> list[dict] | None:
        params = {"symbols": ",".join(symbols)}
        if crumb:
            params["crumb"] = crumb
        for host in QUOTE_HOSTS:
            try:
                r = await self._client.get(
                    f"https://{host}.finance.yahoo.com/v7/finance/quote", params=params
                )
                if r.status_code in (401, 403):
                    return None
                if r.status_code == 429:
                    await asyncio.sleep(1.0)
                    continue
                r.raise_for_status()
                return (r.json().get("quoteResponse") or {}).get("result") or []
            except Exception as e:
                log.debug("yahoo quote batch via %s failed: %s", host, e)
                continue
        return None

    # ---- intraday series --------------------------------------------------

    async def _series_many(self, symbols: list[str]) -> dict[str, list[float]]:
        results = await asyncio.gather(
            *(self._series_one(s) for s in symbols), return_exceptions=True
        )
        out: dict[str, list[float]] = {}
        throttled = 0
        for sym, res in zip(symbols, results):
            if isinstance(res, BaseException):
                out[sym] = []
            elif res is None:
                throttled += 1
                out[sym] = []
            else:
                out[sym] = res
        if throttled > len(symbols) // 2:
            # Yahoo is pushing back - stop asking for charts for a while.
            self._chart_cooldown_until = time.time() + 300
            log.warning("yahoo throttled %d/%d chart requests; "
                        "pausing series fetches for 5 min", throttled, len(symbols))
        return out

    async def _series_one(self, symbol: str) -> list[float] | None:
        params = {"range": "1d", "interval": "5m"}
        async with self._sem:
            # Deliberate spacing: cheap insurance against the 429 cliff.
            await asyncio.sleep(0.35)
            for host in QUOTE_HOSTS:
                try:
                    r = await self._client.get(
                        f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}",
                        params=params,
                    )
                    if r.status_code == 429:
                        continue
                    if r.status_code == 404:
                        return []
                    r.raise_for_status()
                    result = ((r.json().get("chart") or {}).get("result") or [None])[0]
                    return _extract_series(result) if result else []
                except Exception:
                    continue
        return None  # signals "throttled", distinct from "no data"

    async def _all_via_chart(self, symbols: list[str]) -> dict[str, Quote]:
        """Degraded path when the crumb handshake is unavailable."""
        out: dict[str, Quote] = {}
        for sym in symbols:
            async with self._sem:
                await asyncio.sleep(0.35)
                try:
                    r = await self._client.get(
                        f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}",
                        params={"range": "1d", "interval": "5m"},
                    )
                    if r.status_code != 200:
                        out[sym] = Quote(symbol=sym, error=f"http {r.status_code}")
                        continue
                    result = ((r.json().get("chart") or {}).get("result") or [None])[0]
                    if not result:
                        out[sym] = Quote(symbol=sym, error="empty result")
                        continue
                    m = result.get("meta") or {}
                    q = Quote(
                        symbol=sym,
                        name=str(m.get("shortName") or m.get("longName") or sym),
                        price=m.get("regularMarketPrice"),
                        prev_close=m.get("chartPreviousClose") or m.get("previousClose"),
                        day_high=m.get("regularMarketDayHigh"),
                        day_low=m.get("regularMarketDayLow"),
                        volume=m.get("regularMarketVolume"),
                        week52_high=m.get("fiftyTwoWeekHigh"),
                        week52_low=m.get("fiftyTwoWeekLow"),
                        currency=str(m.get("currency") or "USD"),
                        series=_extract_series(result),
                    )
                    if q.series and q.open is None:
                        q.open = q.series[0]
                    out[sym] = q.sanitised()
                except Exception as e:
                    out[sym] = Quote(symbol=sym, error=f"{type(e).__name__}")
        return out


# ---------------------------------------------------------------------------

def _quote_from_row(symbol: str, row: dict) -> Quote:
    q = Quote(
        symbol=symbol,
        name=str(row.get("shortName") or row.get("longName")
                 or row.get("displayName") or symbol),
        price=row.get("regularMarketPrice"),
        prev_close=row.get("regularMarketPreviousClose"),
        open=row.get("regularMarketOpen"),
        day_high=row.get("regularMarketDayHigh"),
        day_low=row.get("regularMarketDayLow"),
        volume=row.get("regularMarketVolume"),
        week52_high=row.get("fiftyTwoWeekHigh"),
        week52_low=row.get("fiftyTwoWeekLow"),
        market_cap=row.get("marketCap"),
        pe=row.get("trailingPE"),
        currency=str(row.get("currency") or "USD"),
    )
    return q.sanitised()


def _extract_series(result: dict, max_points: int = 240) -> list[float]:
    """Closes, oldest first, nulls dropped, downsampled to `max_points`."""
    ind = (result.get("indicators") or {}).get("quote") or [{}]
    closes = (ind[0] or {}).get("close") or []
    clean = [float(c) for c in closes if c is not None]
    if len(clean) <= max_points:
        return clean
    step = len(clean) / max_points
    return [clean[min(len(clean) - 1, int(i * step))] for i in range(max_points)]
