"""Offline provider - a deterministic random walk per symbol.

Makes `git clone && run` work with no key, no signup and no network, and keeps
the render tests reproducible: the walk is seeded from the symbol name.
"""

from __future__ import annotations

import math
import random
import time

from ..models import Quote

# Sampled from live quotes via tools/rebase_demo.py. These go stale; demo
# mode proves the renderer works offline, it is not a price source.
_BASE_PRICES = {
    "AAPL": 305.93, "MSFT": 495.4, "GOOGL": 345.9, "AMZN": 262.65,
    "META": 589.85, "TSLA": 342.27, "NVDA": 225.16, "AVGO": 392.99,
    "JPM": 362.84, "V": 364.15, "AMD": 514.39, "NFLX": 78.16, "COST": 961.1,
    "DIS": 106.85, "PLTR": 174.04, "ORCL": 150.52, "CRM": 196.21,
    "ADBE": 264.02, "INTC": 102.5, "WMT": 115.27, "XOM": 160.1, "KO": 87.71,
    "BA": 231.67, "UNH": 401.73, "^GSPC": 7785.8, "^IXIC": 26729.2,
    "^DJI": 53732.4, "^VIX": 14.25, "BTC-USD": 63038.2, "ETH-USD": 1882.1,
    "GC=F": 4432.0, "CL=F": 82.4, "SPY": 776.34, "QQQ": 731.07,
    "DIA": 536.8, "^RUT": 3068.4, "^TNX": 4.7, "SI=F": 64.83, "TSM": 426.35,
    "LLY": 1180.2, "JNJ": 260.35, "MA": 569.29,
}

_NAMES = {
    "AAPL": "Apple Inc.", "MSFT": "Microsoft Corporation",
    "GOOGL": "Alphabet Inc.", "AMZN": "Amazon.com, Inc.",
    "META": "Meta Platforms, Inc.", "TSLA": "Tesla, Inc.",
    "NVDA": "NVIDIA Corporation", "AVGO": "Broadcom Inc.",
    "JPM": "JP Morgan Chase & Co.", "V": "Visa Inc.",
    "AMD": "Advanced Micro Devices, Inc.", "NFLX": "Netflix, Inc.",
    "COST": "Costco Wholesale Corporation", "DIS": "Walt Disney Company (The)",
    "PLTR": "Palantir Technologies Inc.", "ORCL": "Oracle Corporation",
    "CRM": "Salesforce, Inc.", "ADBE": "Adobe Inc.",
    "INTC": "Intel Corporation", "WMT": "Walmart Inc.",
    "XOM": "ExxonMobil Holdings Corporation", "KO": "Coca-Cola Company (The)",
    "BA": "Boeing Company (The)", "UNH": "UnitedHealth Group Incorporated",
    "^GSPC": "S&P 500", "^IXIC": "NASDAQ Composite",
    "^DJI": "Dow Jones Industrial Average", "^VIX": "CBOE Volatility Index",
    "BTC-USD": "Bitcoin USD", "ETH-USD": "Ethereum USD",
    "GC=F": "Gold Futures", "CL=F": "Crude Oil WTI",
    "SPY": "SPDR S&P 500 ETF Trust", "QQQ": "Invesco QQQ Trust",
    "DIA": "SPDR Dow Jones Industrial ETF", "^RUT": "Russell 2000",
    "^TNX": "10-Year Treasury Yield", "SI=F": "Silver Futures",
    "TSM": "Taiwan Semiconductor", "LLY": "Eli Lilly and Company",
    "JNJ": "Johnson & Johnson", "MA": "Mastercard Incorporated",
}


def _seed_for(symbol: str) -> int:
    return sum((i + 1) * ord(c) for i, c in enumerate(symbol)) & 0xFFFFFFFF


class DemoProvider:
    name = "demo"

    def __init__(self, points: int = 78, drift_with_time: bool = True) -> None:
        self.points = points
        self.drift_with_time = drift_with_time

    async def aclose(self) -> None:
        return None

    async def fetch(self, symbols: list[str],
                    series_for: list[str] | None = None) -> dict[str, Quote]:
        # Generating a series costs nothing here, so always include one - the
        # demo display should never look half-populated.
        return {s: self._make(s, True) for s in symbols}

    def _make(self, symbol: str, want_series: bool) -> Quote:
        rnd = random.Random(_seed_for(symbol))
        base = _BASE_PRICES.get(symbol, 50.0 + rnd.random() * 400.0)
        vol = base * 0.012

        # A slow deterministic wobble so a running display visibly moves.
        phase = (time.time() / 45.0) if self.drift_with_time else 0.0
        series: list[float] = []
        p = base * (1.0 - rnd.uniform(-0.008, 0.018))
        for i in range(self.points):
            p += rnd.gauss(0, vol * 0.10) + math.sin((i / 9.0) + phase) * vol * 0.05
            series.append(round(p, 4))

        price = round(series[-1] + math.sin(phase * 1.7) * vol * 0.35, 4)
        prev = round(base * (1.0 - rnd.uniform(-0.015, 0.015)), 4)

        q = Quote(
            symbol=symbol,
            name=_NAMES.get(symbol, f"{symbol} Demo Corp."),
            price=price,
            prev_close=prev,
            open=series[0],
            day_high=round(max(series + [price]), 4),
            day_low=round(min(series + [price]), 4),
            volume=float(rnd.randint(2_000_000, 90_000_000)),
            week52_high=round(base * rnd.uniform(1.10, 1.45), 4),
            week52_low=round(base * rnd.uniform(0.55, 0.88), 4),
            market_cap=base * rnd.uniform(1e7, 2.4e10),
            pe=round(rnd.uniform(9.0, 68.0), 1),
            series=series if want_series else [],
        )
        return q.sanitised()
