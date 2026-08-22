import asyncio
import time

import pytest
import yaml

from ticker import config as cfgmod
from ticker.cache import SnapshotCache
from ticker.models import Quote, Snapshot
from ticker.providers.demo import DemoProvider
from ticker.viewstate import ViewState


class TestConfig:
    def test_defaults_are_valid(self):
        c = cfgmod.Config()
        assert c.display.view in cfgmod.VIEWS
        assert c.watchlist and c.tape

    def test_all_symbols_dedupes_preserving_order(self):
        c = cfgmod.Config()
        c.watchlist = ["AAPL", "MSFT", "aapl"]
        c.tape = ["MSFT", "^GSPC"]
        assert c.all_symbols() == ["AAPL", "MSFT", "^GSPC"]

    def test_validation_clamps(self):
        c = cfgmod.Config()
        c.display.fps = 999
        c.display.view = "nope"
        c.refresh.quotes = 1
        c.providers.primary = "bloomberg"
        c.validated()
        assert c.display.fps == 60
        assert c.display.view == "tape"
        assert c.refresh.quotes == 5
        assert c.providers.primary == "yahoo"

    def test_empty_watchlist_falls_back(self):
        c = cfgmod.Config()
        c.watchlist = []
        c.validated()
        assert c.watchlist

    def test_watchlist_is_capped(self):
        c = cfgmod.Config()
        c.watchlist = [f"S{i}" for i in range(500)]
        c.validated()
        assert len(c.watchlist) == 60

    def test_save_and_load_round_trip(self, tmp_path):
        c = cfgmod.Config()
        c.watchlist = ["NVDA", "AMD"]
        c.display.view = "board"
        c.display.focus_rotate = 42
        p = c.save(tmp_path / "c.yaml")
        back = cfgmod.load(p)
        assert back.watchlist == ["NVDA", "AMD"]
        assert back.display.view == "board"
        assert back.display.focus_rotate == 42

    def test_load_missing_file_gives_defaults(self, tmp_path):
        c = cfgmod.load(tmp_path / "absent.yaml")
        assert c.watchlist == cfgmod.DEFAULT_WATCHLIST

    def test_from_dict_ignores_unknown_keys(self):
        c = cfgmod.Config.from_dict({
            "display": {"view": "desk", "not_a_field": 1},
            "watchlist": ["aapl"],
        })
        assert c.display.view == "desk" and c.watchlist == ["AAPL"]

    def test_reload_into_mutates_in_place(self, tmp_path):
        p = tmp_path / "c.yaml"
        c = cfgmod.Config()
        c.save(p)
        c.path = p
        raw = yaml.safe_load(p.read_text())
        raw["watchlist"] = ["SPY"]
        raw["display"]["view"] = "board"
        p.write_text(yaml.safe_dump(raw))

        same_object = c
        assert cfgmod.reload_into(c)
        assert c is same_object            # renderers hold this reference
        assert c.watchlist == ["SPY"]
        assert c.display.view == "board"

    def test_label_aliases(self):
        c = cfgmod.Config()
        assert c.label_for("^GSPC") == "S&P 500"
        assert c.label_for("BTC-USD") == "BTC"
        assert c.label_for("AAPL") == "AAPL"


class TestCache:
    def test_set_and_get(self, tmp_path):
        c = SnapshotCache(tmp_path / "s.json")
        s = Snapshot(quotes={"A": Quote(symbol="A", price=1.0, prev_close=1.0)},
                     updated_at=time.time())
        c.set(s)
        assert c.get() is s
        assert c.generation == 1

    def test_persists_and_restores(self, tmp_path):
        p = tmp_path / "s.json"
        c1 = SnapshotCache(p)
        c1.set(Snapshot(quotes={"A": Quote(symbol="A", price=9.0, prev_close=8.0)},
                        updated_at=time.time(), provider="demo"))
        c2 = SnapshotCache(p)
        assert "A" in c2.get().quotes
        # Restored data is by definition not current.
        assert c2.get().quotes["A"].stale

    def test_merge_keeps_last_good_on_failure(self, tmp_path):
        c = SnapshotCache(tmp_path / "s.json")
        c.merge({"A": Quote(symbol="A", price=10.0, prev_close=9.0)},
                provider="yahoo", market_open=True)
        c.merge({"A": Quote(symbol="A", error="timeout")},
                provider="yahoo", market_open=True)
        q = c.get().quotes["A"]
        assert q.price == 10.0, "a failed poll must not blank a known price"
        assert q.stale and q.error == "timeout"

    def test_merge_adds_new_symbols(self, tmp_path):
        c = SnapshotCache(tmp_path / "s.json")
        c.merge({"A": Quote(symbol="A", price=1.0, prev_close=1.0)}, "demo", True)
        c.merge({"B": Quote(symbol="B", price=2.0, prev_close=2.0)}, "demo", True)
        assert set(c.get().quotes) == {"A", "B"}

    def test_maybe_reload_picks_up_another_process(self, tmp_path):
        """The web service running --no-poll depends on exactly this."""
        p = tmp_path / "s.json"
        writer = SnapshotCache(p)
        reader = SnapshotCache(p)

        writer.set(Snapshot(quotes={"A": Quote(symbol="A", price=5.0, prev_close=4.0)},
                            updated_at=time.time(), provider="yahoo"))
        reader._last_check = 0.0
        assert reader.maybe_reload(min_interval=0.0)
        assert reader.get().quotes["A"].price == 5.0

    def test_maybe_reload_ignores_older_data(self, tmp_path):
        p = tmp_path / "s.json"
        stale_writer = SnapshotCache(p)
        stale_writer.set(Snapshot(quotes={"A": Quote(symbol="A", price=1.0)},
                                  updated_at=100.0))
        reader = SnapshotCache(p)
        reader.set(Snapshot(quotes={"A": Quote(symbol="A", price=2.0)},
                            updated_at=999.0), persist=False)
        reader._file_mtime = 0.0
        reader.maybe_reload(min_interval=0.0)
        assert reader.get().quotes["A"].price == 2.0

    def test_corrupt_file_does_not_raise(self, tmp_path):
        p = tmp_path / "s.json"
        p.write_text("{not json at all")
        c = SnapshotCache(p)
        assert c.get().quotes == {}


class TestViewState:
    def test_view_switching(self, cfg):
        s = ViewState(cfg)
        s.set_view("desk")
        assert s.view == "desk"
        s.set_view("nonsense")
        assert s.view == "desk"
        s.next_view()
        assert s.view == "board"
        s.next_view()
        assert s.view == "tape"

    def test_follows_config_change(self, cfg):
        s = ViewState(cfg)
        assert s.view == "tape"
        cfg.display.view = "board"
        assert s.sync_view_from_config()
        assert s.view == "board"

    def test_manual_override_survives_until_config_changes(self, cfg):
        s = ViewState(cfg)
        s.set_view("desk")
        assert not s.sync_view_from_config()   # config still says tape
        assert s.view == "desk"
        cfg.display.view = "board"
        assert s.sync_view_from_config()
        assert s.view == "board"

    def test_focus_rotation_wraps(self, cfg, snapshot):
        cfg.watchlist = ["AAPL", "MSFT", "NVDA"]
        s = ViewState(cfg)
        first = s.focus_symbol(snapshot)
        s.advance_focus(1, snapshot)
        assert s.focus_symbol(snapshot) != first
        s.advance_focus(2, snapshot)
        assert s.focus_symbol(snapshot) == first

    def test_focus_pause(self, cfg, snapshot):
        cfg.display.focus_rotate = 1
        s = ViewState(cfg)
        assert s.toggle_focus_pause() is True
        assert s.focus_paused and s.focus_progress() == 0.0

    def test_flash_on_price_change(self, cfg):
        cfg.display.flash_ms = 5000
        s = ViewState(cfg)
        s.note_prices(Snapshot(quotes={"A": Quote(symbol="A", price=10.0)}))
        assert s.flash("A") is None, "first sighting is not a tick"
        s.note_prices(Snapshot(quotes={"A": Quote(symbol="A", price=11.0)}))
        f = s.flash("A")
        assert f and f[0] == 1 and 0 < f[1] <= 1.0

    def test_flash_direction_down(self, cfg):
        cfg.display.flash_ms = 5000
        s = ViewState(cfg)
        s.note_prices(Snapshot(quotes={"A": Quote(symbol="A", price=10.0)}))
        s.note_prices(Snapshot(quotes={"A": Quote(symbol="A", price=9.0)}))
        assert s.flash("A")[0] == -1

    def test_flash_disabled(self, cfg):
        cfg.display.flash_ms = 0
        s = ViewState(cfg)
        s.note_prices(Snapshot(quotes={"A": Quote(symbol="A", price=10.0)}))
        s.note_prices(Snapshot(quotes={"A": Quote(symbol="A", price=11.0)}))
        assert s.flash("A") is None


class TestDemoProvider:
    def test_deterministic(self):
        a = asyncio.run(DemoProvider(drift_with_time=False).fetch(["AAPL"]))
        b = asyncio.run(DemoProvider(drift_with_time=False).fetch(["AAPL"]))
        assert a["AAPL"].series == b["AAPL"].series

    def test_unknown_symbols_still_produce_data(self):
        q = asyncio.run(DemoProvider().fetch(["ZZZZ"]))["ZZZZ"]
        assert q.ok and q.series and q.name

    def test_all_fields_finite(self):
        for q in asyncio.run(DemoProvider().fetch(["AAPL", "^GSPC"])).values():
            assert q.price is not None and q.change_pct is not None
            assert all(isinstance(v, float) for v in q.series)
