import math

from ticker.models import (Quote, Snapshot, fmt_big, fmt_change, fmt_pct,
                           fmt_price, arrow)


class TestQuoteDerived:
    def test_change_and_pct(self):
        q = Quote(symbol="X", price=110.0, prev_close=100.0)
        assert q.change == 10.0
        assert q.change_pct == 10.0
        assert q.direction == 1
        assert q.ok

    def test_negative(self):
        q = Quote(symbol="X", price=90.0, prev_close=100.0)
        assert q.change == -10.0
        assert q.direction == -1

    def test_missing_price_is_not_ok(self):
        q = Quote(symbol="X")
        assert q.change is None and q.change_pct is None
        assert q.direction == 0
        assert not q.ok

    def test_zero_prev_close_does_not_divide_by_zero(self):
        q = Quote(symbol="X", price=5.0, prev_close=0.0)
        assert q.change == 5.0
        assert q.change_pct is None

    def test_error_marks_not_ok(self):
        assert not Quote(symbol="X", price=1.0, error="nope").ok


class TestSanitise:
    def test_strips_nan_and_inf(self):
        q = Quote(symbol="X", price=float("nan"), prev_close=float("inf"),
                  volume=float("-inf"), series=[1.0, float("nan"), 3.0])
        q.sanitised()
        assert q.price is None and q.prev_close is None and q.volume is None
        assert q.series == [1.0, 3.0]

    def test_keeps_finite(self):
        q = Quote(symbol="X", price=1.5, series=[1.0, 2.0]).sanitised()
        assert q.price == 1.5 and q.series == [1.0, 2.0]


class TestSnapshot:
    def test_get_missing_returns_error_quote(self):
        s = Snapshot()
        q = s.get("NOPE")
        assert q.symbol == "NOPE" and not q.ok

    def test_present_filters_and_orders(self):
        s = Snapshot(quotes={
            "A": Quote(symbol="A", price=1.0, prev_close=1.0),
            "B": Quote(symbol="B", error="x"),
        })
        assert [q.symbol for q in s.present(["B", "A", "C"])] == ["A"]

    def test_round_trip(self):
        s = Snapshot(quotes={"A": Quote(symbol="A", price=1.0, prev_close=0.9,
                                        series=[1.0, 2.0])},
                     updated_at=123.0, provider="demo", market_open=True)
        back = Snapshot.from_dict(s.to_dict())
        assert back.provider == "demo" and back.market_open
        assert back.quotes["A"].series == [1.0, 2.0]
        assert back.quotes["A"].change_pct == s.quotes["A"].change_pct

    def test_age_is_infinite_when_never_updated(self):
        assert math.isinf(Snapshot().age)


class TestFormatting:
    def test_price_scales_by_magnitude(self):
        assert fmt_price(231.44) == "231.44"
        assert fmt_price(6124.4) == "6,124.40"
        assert fmt_price(94210.0) == "94,210"
        assert fmt_price(0.0821) == "0.0821"
        assert fmt_price(None) == "--.--"

    def test_change_always_signed(self):
        assert fmt_change(2.14) == "+2.14"
        assert fmt_change(-2.14) == "-2.14"
        assert fmt_pct(1.5) == "+1.50%"

    def test_big_numbers(self):
        assert fmt_big(41_200_000) == "41.2M"
        assert fmt_big(3_390_000_000_000) == "3.39T"
        assert fmt_big(950) == "950"
        assert fmt_big(None) == "--"

    def test_arrow(self):
        assert arrow(1) == "▲" and arrow(-1) == "▼" and arrow(0) == "▬"
