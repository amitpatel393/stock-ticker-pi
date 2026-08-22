"""Render views to PNG without a display.

Uses SDL's dummy video driver, so it works over SSH and in CI.

    python tools/screenshot.py --all
    python tools/screenshot.py --view desk --size 1280x720 --provider yahoo
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pygame  # noqa: E402

from ticker import config as cfgmod  # noqa: E402
from ticker.cache import SnapshotCache  # noqa: E402
from ticker.layout import VIEW_NAMES, build_scene  # noqa: E402
from ticker.poller import Poller  # noqa: E402
from ticker.render_pygame import FontBook, SceneRenderer  # noqa: E402
from ticker.viewstate import ViewState  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render ticker views to PNG")
    ap.add_argument("--view", choices=VIEW_NAMES, help="one view (default: all)")
    ap.add_argument("--all", action="store_true", help="render every view")
    ap.add_argument("--size", default="1920x1080")
    ap.add_argument("--out", default="assets", help="output directory")
    ap.add_argument("--provider", choices=("yahoo", "finnhub", "demo"), default="demo")
    ap.add_argument("--live", action="store_true",
                    help="fetch real data before rendering")
    ap.add_argument("--config", help="path to config.yaml")
    ap.add_argument("--suffix", default="", help="appended to each filename")
    args = ap.parse_args(argv)

    try:
        w, h = (int(v) for v in args.size.lower().split("x"))
    except ValueError:
        ap.error("--size must look like 1920x1080")

    cfgmod.load_dotenv()
    cfg = cfgmod.load(args.config)
    cfg.providers.primary = args.provider
    cfg.refresh.candles = 0
    # Freeze the animation so screenshots are byte-stable between runs.
    cfg.display.focus_rotate = 0
    cfg.display.rotate_views = 0

    cache = SnapshotCache()
    poller = Poller(cfg, cache)
    asyncio.run(poller.fetch_once())

    snap = cache.get()
    ok = sum(1 for q in snap.quotes.values() if q.ok)
    print(f"data: {ok}/{len(cfg.all_symbols())} symbols via {snap.provider}"
          + (f"  errors={snap.errors}" if snap.errors else ""))

    pygame.init()
    pygame.display.set_mode((1, 1))
    fonts = FontBook()
    print(f"fonts: {fonts.describe()}")

    views = list(VIEW_NAMES) if (args.all or not args.view) else [args.view]
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)

    surface = pygame.Surface((w, h))
    renderer = SceneRenderer(surface, fonts)

    for view in views:
        state = ViewState(cfg, view=view)
        state.note_prices(snap)
        scene = build_scene(view, snap, cfg, state)
        renderer.draw(scene)
        name = f"{view}{args.suffix}-{w}x{h}.png"
        path = outdir / name
        pygame.image.save(surface, str(path))
        print(f"  {path}  ({len(scene.ops)} ops)")

    pygame.quit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
