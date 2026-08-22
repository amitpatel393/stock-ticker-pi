"""Provider interface and shared helpers.

A provider turns a list of symbols into a dict of Quotes. It must not raise
for one bad symbol - record the failure on that Quote and return the rest.
"""

from __future__ import annotations

import datetime as dt
from typing import Protocol, runtime_checkable

import httpx

from ..models import Quote

# Yahoo answers a Linux/aarch64 UA with 429, which looks exactly like rate
# limiting. Desktop string, even though this runs on ARM.
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

try:  # zoneinfo needs the tzdata package on Windows
    from zoneinfo import ZoneInfo

    _NY = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - fall back to fixed EST offset
    _NY = dt.timezone(dt.timedelta(hours=-5))


@runtime_checkable
class Provider(Protocol):
    name: str

    async def fetch(self, symbols: list[str],
                    series_for: list[str] | None = None) -> dict[str, Quote]:
        """Quotes for every symbol; series only for those in `series_for`.

        Must not raise for one bad symbol - record it and return the rest.
        """
        ...

    async def aclose(self) -> None:
        ...


def make_client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/plain,*/*"},
        follow_redirects=True,
        limits=httpx.Limits(max_connections=12, max_keepalive_connections=6),
    )


def us_market_open(now: dt.datetime | None = None) -> bool:
    """True during regular NYSE/Nasdaq hours (09:30-16:00 ET, Mon-Fri).

    Ignores market holidays: being wrong a dozen days a year on a
    status label is cheaper than shipping and maintaining a holiday calendar.
    """
    n = (now or dt.datetime.now(dt.timezone.utc)).astimezone(_NY)
    if n.weekday() >= 5:
        return False
    minutes = n.hour * 60 + n.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


def market_clock(now: dt.datetime | None = None) -> str:
    n = (now or dt.datetime.now(dt.timezone.utc)).astimezone(_NY)
    return n.strftime("%H:%M:%S ET")
