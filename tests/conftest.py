import os
import sys
from pathlib import Path

# Headless everything: these tests must run over SSH and in CI.
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from ticker import config as cfgmod  # noqa: E402
from ticker.cache import SnapshotCache  # noqa: E402
from ticker.models import Quote, Snapshot  # noqa: E402
from ticker.providers.demo import DemoProvider  # noqa: E402
from ticker.viewstate import ViewState  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    c = cfgmod.Config()
    c.path = tmp_path / "config.yaml"
    c.providers.primary = "demo"
    c.display.focus_rotate = 0      # deterministic scenes
    c.display.rotate_views = 0
    return c


@pytest.fixture
def snapshot(cfg):
    import asyncio
    quotes = asyncio.run(DemoProvider(drift_with_time=False).fetch(cfg.all_symbols()))
    return Snapshot(quotes=quotes, updated_at=1_700_000_000.0,
                    provider="demo", market_open=True)


@pytest.fixture
def state(cfg):
    return ViewState(cfg)


@pytest.fixture
def cache(tmp_path):
    return SnapshotCache(tmp_path / "snapshot.json")


@pytest.fixture
def empty_snapshot():
    return Snapshot()


@pytest.fixture
def broken_snapshot(cfg):
    """Every symbol failed - the display must still render something."""
    return Snapshot(
        quotes={s: Quote(symbol=s, error="boom") for s in cfg.all_symbols()},
        updated_at=1_700_000_000.0, provider="yahoo", market_open=False,
        errors=["yahoo unavailable"],
    )
