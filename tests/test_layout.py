"""Layout and rendering: the scenes must be well-formed and must not crash
on missing, broken or extreme data. These are the regressions that would
otherwise only show up as a blank wall display."""

import pygame
import pytest

from ticker.layout import VIEW_NAMES, build_scene
from ticker.models import Quote, Snapshot
from ticker.render_pygame import FontBook, SceneRenderer
from ticker.scene import DESIGN_H, DESIGN_W, mix, series_points
from ticker.viewstate import ViewState

KNOWN_OPS = {"rect", "line", "text", "path", "dot", "tape", "clip", "unclip"}


@pytest.fixture(scope="module", autouse=True)
def _pygame():
    pygame.init()
    pygame.display.set_mode((1, 1))
    yield
    pygame.quit()


@pytest.fixture(scope="module")
def fonts():
    return FontBook()


class TestSceneShape:
    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_builds_and_is_well_formed(self, view, snapshot, cfg, state):
        sc = build_scene(view, snapshot, cfg, state)
        assert sc.width == DESIGN_W and sc.height == DESIGN_H
        assert sc.view == view
        assert len(sc.ops) > 20
        assert all(op["op"] in KNOWN_OPS for op in sc.ops)

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_json_serialisable(self, view, snapshot, cfg, state):
        import json
        sc = build_scene(view, snapshot, cfg, state)
        blob = json.dumps(sc.to_dict())
        assert json.loads(blob)["view"] == view

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_geometry_stays_on_canvas(self, view, snapshot, cfg, state):
        """Nothing should be positioned far outside the design box. Text can
        legitimately sit at the right edge with align=right, so allow a
        margin rather than demanding strict containment."""
        sc = build_scene(view, snapshot, cfg, state)
        for op in sc.ops:
            if op["op"] == "rect":
                assert -2 <= op["x"] <= DESIGN_W + 2, op
                assert -2 <= op["y"] <= DESIGN_H + 2, op
                assert op["x"] + op["w"] <= DESIGN_W + 2, op
                assert op["y"] + op["h"] <= DESIGN_H + 2, op
            elif op["op"] in ("text", "dot"):
                assert -40 <= op["x"] <= DESIGN_W + 40, op
                assert -40 <= op["y"] <= DESIGN_H + 40, op

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_has_exactly_one_tape(self, view, snapshot, cfg, state):
        sc = build_scene(view, snapshot, cfg, state)
        tapes = [o for o in sc.ops if o["op"] == "tape"]
        assert len(tapes) == 1
        assert tapes[0]["items"]

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_clip_stack_balances(self, view, snapshot, cfg, state):
        sc = build_scene(view, snapshot, cfg, state)
        depth = 0
        for op in sc.ops:
            depth += op["op"] == "clip"
            depth -= op["op"] == "unclip"
            assert depth >= 0
        assert depth == 0


class TestResilience:
    """Every one of these has a plausible real cause: cold start, dead API,
    a delisted symbol, a stock that split, an index priced in the tens of
    thousands. None may raise."""

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_empty_snapshot(self, view, cfg, state, empty_snapshot):
        sc = build_scene(view, empty_snapshot, cfg, state)
        assert len(sc.ops) > 10

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_all_symbols_failed(self, view, cfg, state, broken_snapshot):
        sc = build_scene(view, broken_snapshot, cfg, state)
        assert len(sc.ops) > 10

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_single_symbol_watchlist(self, view, cfg, snapshot):
        cfg.watchlist = ["AAPL"]
        cfg.tape = []
        sc = build_scene(view, snapshot, cfg, ViewState(cfg))
        assert len(sc.ops) > 10

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_extreme_values(self, view, cfg):
        cfg.watchlist = ["HUGE", "TINY", "FLAT", "NOSER"]
        cfg.tape = ["HUGE"]
        snap = Snapshot(
            quotes={
                "HUGE": Quote(symbol="HUGE", name="A" * 90, price=1_234_567.89,
                              prev_close=1_000_000.0, volume=9.9e12,
                              market_cap=4.4e13, series=[1e6, 1.2e6] * 60),
                "TINY": Quote(symbol="TINY", price=0.00031, prev_close=0.00042,
                              series=[0.0003, 0.0004]),
                "FLAT": Quote(symbol="FLAT", price=10.0, prev_close=10.0,
                              series=[10.0] * 40),
                "NOSER": Quote(symbol="NOSER", price=5.0, prev_close=4.0, series=[]),
            },
            updated_at=1_700_000_000.0, provider="demo",
        )
        sc = build_scene(view, snap, cfg, ViewState(cfg))
        assert all(op["op"] in KNOWN_OPS for op in sc.ops)

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_watchlist_longer_than_the_grid(self, view, cfg, snapshot):
        cfg.watchlist = cfg.watchlist * 3          # 72 symbols
        sc = build_scene(view, snapshot, cfg, ViewState(cfg))
        assert all(op["op"] in KNOWN_OPS for op in sc.ops)


class TestRendering:
    @pytest.mark.parametrize("view", VIEW_NAMES)
    @pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (800, 600), (3840, 2160)])
    def test_renders_without_error(self, view, size, snapshot, cfg, state, fonts):
        surf = pygame.Surface(size)
        SceneRenderer(surf, fonts).draw(build_scene(view, snapshot, cfg, state))
        assert surf.get_size() == size

    @pytest.mark.parametrize("view", VIEW_NAMES)
    def test_output_has_real_ink(self, view, snapshot, cfg, state, fonts):
        """Guards against a scene that builds fine but paints nothing.

        Measured as the share of pixels differing from the background, not as
        a count of distinct colours on a sparse grid: tape is mostly black,
        so a coarse sample legitimately hits background everywhere and would
        fail a design that is working correctly.
        """
        surf = pygame.Surface((1920, 1080))
        sc = build_scene(view, snapshot, cfg, state)
        SceneRenderer(surf, fonts).draw(sc)

        bg = surf.get_at((0, 0))[:3]
        step = 6
        total = painted = 0
        colors = set()
        for x in range(0, 1920, step):
            for y in range(0, 1080, step):
                c = surf.get_at((x, y))[:3]
                total += 1
                if c != bg:
                    painted += 1
                    colors.add(c)

        share = painted / total
        assert share > 0.02, f"{view} painted only {share:.2%} of the frame"
        assert len(colors) > 20, f"{view} used only {len(colors)} colours"

    def test_scale_factor_matches_panel(self, fonts):
        for w, h, expect in ((1920, 1080, 1.0), (1280, 720, 1280 / 1920),
                             (3840, 2160, 2.0)):
            r = SceneRenderer(pygame.Surface((w, h)), fonts)
            assert abs(r.scale - expect) < 1e-9

    def test_letterboxes_a_non_16_9_panel(self, fonts):
        r = SceneRenderer(pygame.Surface((1600, 1200)), fonts)
        assert abs(r.scale - 1600 / 1920) < 1e-9      # width-limited
        assert r.off_y > 0 and abs(r.off_x) < 1e-9


class TestGlyphCache:
    def test_repeated_text_is_cached(self, fonts):
        before = fonts.stats["misses"]
        for _ in range(50):
            fonts.render("231.44", "mono", 32, (255, 255, 255))
        after = fonts.stats
        assert after["misses"] - before == 1
        assert after["hits"] >= 49

    def test_distinct_keys_are_separate(self, fonts):
        a = fonts.render("X", "mono", 20, (255, 0, 0))
        b = fonts.render("X", "mono", 20, (0, 255, 0))
        assert a is not b

    def test_trims_when_full(self):
        small = FontBook(max_entries=40)
        for i in range(300):
            small.render(f"v{i}", "mono", 16, (255, 255, 255))
        assert small.stats["entries"] <= 40


class TestSceneHelpers:
    def test_series_points_span_the_box(self):
        pts = series_points([1, 2, 3, 4], 10, 20, 100, 50)
        assert len(pts) == 4
        assert pts[0][0] == 10 and abs(pts[-1][0] - 110) < 1e-9
        assert all(20 <= y <= 70 for _, y in pts)

    def test_series_points_flat_series_is_centred(self):
        pts = series_points([5, 5, 5], 0, 0, 100, 40)
        assert all(abs(y - 20) < 1e-9 for _, y in pts)

    def test_series_points_handles_empty_and_single(self):
        assert series_points([], 0, 0, 10, 10) == []
        assert len(series_points([1], 0, 0, 10, 10)) == 2

    def test_mix_endpoints_and_midpoint(self):
        assert mix("#000000", "#ffffff", 0) == "#000000"
        assert mix("#000000", "#ffffff", 1) == "#ffffff"
        assert mix("#000000", "#ffffff", 0.5) == "#808080"

    def test_mix_clamps(self):
        assert mix("#000000", "#ffffff", 5) == "#ffffff"
        assert mix("#000000", "#ffffff", -3) == "#000000"
