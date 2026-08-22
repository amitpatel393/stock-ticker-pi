"""Provider contract tests. No network required.

The user-agent test looks trivial but guards a bug that cost real time:
Yahoo rejects a Linux/aarch64 UA outright and answers with 429, which is
indistinguishable from genuine rate limiting. Picking an ARM UA is the
natural thing to do when the deployment target is a Raspberry Pi, so this
records why that is wrong.
"""

import asyncio
import re

import pytest

from ticker.models import Quote
from ticker.providers.base import USER_AGENT, us_market_open
from ticker.providers.demo import DemoProvider
from ticker.providers.finnhub import FinnhubProvider
from ticker.providers.yahoo import YahooProvider, _extract_series, _quote_from_row


class TestUserAgent:
    def test_does_not_advertise_linux_or_arm(self):
        lowered = USER_AGENT.lower()
        for token in ("linux", "aarch64", "armv", "x11", "raspbian"):
            assert token not in lowered, (
                f"UA contains {token!r}; Yahoo answers those with 429, which "
                f"reads as rate limiting and silently demotes the provider"
            )

    def test_looks_like_a_desktop_browser(self):
        assert USER_AGENT.startswith("Mozilla/5.0")
        assert re.search(r"(Windows NT|Macintosh)", USER_AGENT)
        assert "Chrome/" in USER_AGENT or "Safari/" in USER_AGENT


class TestYahooParsing:
    def test_quote_from_row_maps_fields(self):
        q = _quote_from_row("AAPL", {
            "symbol": "AAPL", "shortName": "Apple Inc.",
            "regularMarketPrice": 305.93, "regularMarketPreviousClose": 305.26,
            "regularMarketOpen": 306.0, "regularMarketDayHigh": 307.49,
            "regularMarketDayLow": 304.3, "regularMarketVolume": 26_054_077,
            "fiftyTwoWeekHigh": 344.57, "fiftyTwoWeekLow": 223.78,
            "marketCap": 4_464_797_286_400, "trailingPE": 35.04, "currency": "USD",
        })
        assert q.price == 305.93 and q.prev_close == 305.26
        assert q.market_cap == 4_464_797_286_400 and q.pe == 35.04
        assert q.ok and abs(q.change - 0.67) < 1e-6

    def test_quote_from_row_tolerates_a_sparse_row(self):
        q = _quote_from_row("WEIRD", {"symbol": "WEIRD"})
        assert q.symbol == "WEIRD" and not q.ok

    def test_quote_from_row_strips_non_finite(self):
        q = _quote_from_row("X", {"regularMarketPrice": float("nan"),
                                  "marketCap": float("inf")})
        assert q.price is None and q.market_cap is None

    def test_extract_series_drops_nulls(self):
        result = {"indicators": {"quote": [{"close": [1.0, None, 3.0, None, 5.0]}]}}
        assert _extract_series(result) == [1.0, 3.0, 5.0]

    def test_extract_series_downsamples(self):
        result = {"indicators": {"quote": [{"close": list(range(1000))}]}}
        out = _extract_series(result, max_points=100)
        assert len(out) == 100
        assert out[0] == 0 and out[-1] <= 999

    def test_extract_series_handles_empty(self):
        assert _extract_series({}) == []
        assert _extract_series({"indicators": {"quote": [{}]}}) == []


class TestProviderContract:
    """Every provider must return one Quote per requested symbol and must
    never raise for a bad one - a single delisted ticker cannot be allowed
    to blank the whole display."""

    def test_demo_returns_one_quote_per_symbol(self):
        syms = ["AAPL", "NOTREAL", "^GSPC"]
        out = asyncio.run(DemoProvider().fetch(syms))
        assert set(out) == set(syms)
        assert all(isinstance(q, Quote) for q in out.values())

    def test_finnhub_without_key_fails_cleanly(self):
        p = FinnhubProvider(api_key="")
        out = asyncio.run(p.fetch(["AAPL", "MSFT"]))
        assert set(out) == {"AAPL", "MSFT"}
        assert all(not q.ok and "FINNHUB_KEY" in (q.error or "") for q in out.values())
        assert not p.available

    def test_finnhub_reports_availability_with_a_key(self):
        assert FinnhubProvider(api_key="abc123").available

    def test_yahoo_respects_a_quote_cooldown(self):
        """A refused handshake must not block the chart fallback."""
        y = YahooProvider()
        import time
        y._quote_cooldown_until = time.time() + 600
        assert asyncio.run(y._ensure_crumb()) is None
        asyncio.run(y.aclose())

    def test_series_for_none_means_no_series_requested(self):
        out = asyncio.run(DemoProvider().fetch(["AAPL"], series_for=None))
        # Demo always supplies one - it costs nothing and a half-populated
        # demo display would look broken.
        assert out["AAPL"].series


class TestMarketHours:
    def test_weekday_session(self):
        import datetime as dt
        from zoneinfo import ZoneInfo
        ny = ZoneInfo("America/New_York")
        wed = dt.datetime(2026, 8, 12, 12, 0, tzinfo=ny)
        assert us_market_open(wed)

    def test_before_and_after_the_bell(self):
        import datetime as dt
        from zoneinfo import ZoneInfo
        ny = ZoneInfo("America/New_York")
        assert not us_market_open(dt.datetime(2026, 8, 12, 9, 0, tzinfo=ny))
        assert not us_market_open(dt.datetime(2026, 8, 12, 16, 30, tzinfo=ny))
        assert us_market_open(dt.datetime(2026, 8, 12, 9, 30, tzinfo=ny))

    def test_weekend_is_closed(self):
        import datetime as dt
        from zoneinfo import ZoneInfo
        ny = ZoneInfo("America/New_York")
        assert not us_market_open(dt.datetime(2026, 8, 15, 12, 0, tzinfo=ny))
        assert not us_market_open(dt.datetime(2026, 8, 16, 12, 0, tzinfo=ny))


class TestNoSubsurfaceInRenderPath:
    """Regression guard for a SIGBUS on 32-bit ARM.

    `Surface.subsurface()` returns a view into the parent's pixel buffer at an
    arbitrary byte offset. Blitting that on armhf handed SDL's NEON blitters an
    unaligned pointer and killed the process with an unhandled alignment
    exception - the display ran ~2s, died, and systemd restarted it forever.
    On x86 and aarch64 it is harmless, so no functional test catches it; the
    only durable guard is to keep the call out of the render path.

    Trim by blitting into a freshly-allocated surface instead - an owned
    surface is always correctly aligned.
    """

    def test_font_and_renderer_avoid_subsurface(self):
        from pathlib import Path
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent / "ticker" / "render_pygame"
        for name in ("fonts.py", "renderer.py"):
            src = (root / name).read_text(encoding="utf-8")
            offenders = [
                (n, line.strip())
                for n, line in enumerate(src.splitlines(), 1)
                if ".subsurface(" in line and not line.lstrip().startswith("#")
            ]
            assert not offenders, (
                f"{name} calls subsurface() in the render path at "
                f"{offenders}; that causes an alignment fault (SIGBUS) on "
                f"32-bit ARM. Blit into a freshly allocated Surface instead."
            )


class TestTapeAllocatesNothing:
    """Regression guard for the second SIGBUS on 32-bit ARM.

    The tape used to composite into one wide offscreen SRCALPHA surface and
    blit that to screen. Alpha-into-alpha blits at those widths tripped an
    unaligned access inside SDL and killed the process. Drawing the cached
    glyph surfaces straight to the display surface uses the same blit path as
    all other text, and allocates nothing per frame.

    Like the subsurface guard, no functional test catches this on x86 or
    aarch64 - the only durable protection is keeping the allocation out.
    """

    def test_tape_path_creates_no_surfaces(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parent.parent / "ticker" /
               "render_pygame" / "renderer.py").read_text(encoding="utf-8")

        start = src.index("def _op_tape")
        end = src.index("_HANDLERS = {")
        tape_src = src[start:end]

        offenders = [
            (n, line.strip())
            for n, line in enumerate(tape_src.splitlines(), 1)
            if "pygame.Surface(" in line and not line.lstrip().startswith("#")
        ]
        assert not offenders, (
            f"the tape render path allocates a Surface at {offenders}; that "
            f"reintroduces the alpha-into-alpha blit that SIGBUSes on 32-bit "
            f"ARM. Blit cached glyphs directly to the display surface instead."
        )
