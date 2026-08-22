"""Render an animated GIF of a view.

Loops seamlessly: the tape is advanced by exactly one strip width across the
frame count, so the last frame joins the first. Prices are nudged between
frames so the tick flashes are visible.

    python tools/make_gif.py --all
    python tools/make_gif.py --view board --size 800x450 --frames 40
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pygame  # noqa: E402
from PIL import Image  # noqa: E402

from ticker import config as cfgmod  # noqa: E402
from ticker.cache import SnapshotCache  # noqa: E402
from ticker.layout import VIEW_NAMES, build_scene  # noqa: E402
from ticker.poller import Poller  # noqa: E402
from ticker.render_pygame import FontBook, SceneRenderer  # noqa: E402
from ticker.viewstate import ViewState  # noqa: E402


class FixedState(ViewState):
    """ViewState with the clock under our control, so frames are reproducible."""

    offset = 0.0
    _focus_override = 0

    def tape_offset(self) -> float:
        return self.offset

    def focus_symbol(self, snapshot):
        syms = self._focusable(snapshot)
        return syms[self._focus_override % len(syms)] if syms else "-"

    def focus_progress(self) -> float:
        return 0.0


def tape_unit(renderer: SceneRenderer, scene) -> float:
    """Width of one full tape cycle, in design pixels."""
    for op in scene.ops:
        if op["op"] == "tape":
            _, unit, _ = renderer._tape_pieces(op)
            return unit / max(renderer.scale, 1e-6)
    return 0.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render a view to an animated GIF")
    ap.add_argument("--view", choices=VIEW_NAMES)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--size", default="960x540")
    ap.add_argument("--frames", type=int, default=48)
    ap.add_argument("--ms", type=int, default=90, help="frame delay")
    ap.add_argument("--out", default="assets")
    ap.add_argument("--provider", default="demo", choices=("yahoo", "finnhub", "demo"))
    ap.add_argument("--colors", type=int, default=128)
    args = ap.parse_args(argv)

    w, h = (int(v) for v in args.size.lower().split("x"))

    cfgmod.load_dotenv()
    cfg = cfgmod.load()
    cfg.providers.primary = args.provider
    cfg.refresh.candles = 0
    cfg.display.focus_rotate = 0
    cfg.display.rotate_views = 0
    cfg.display.flash_ms = 900

    cache = SnapshotCache()
    asyncio.run(Poller(cfg, cache).fetch_once())
    snap = cache.get()
    live = [s for s, q in snap.quotes.items() if q.ok]
    print(f"data: {len(live)}/{len(cfg.all_symbols())} symbols via {snap.provider}")

    pygame.init()
    pygame.display.set_mode((1, 1))
    fonts = FontBook()
    surface = pygame.Surface((w, h))
    renderer = SceneRenderer(surface, fonts)

    views = list(VIEW_NAMES) if (args.all or not args.view) else [args.view]
    outdir = Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(7)

    for view in views:
        state = FixedState(cfg, view=view)
        unit = tape_unit(renderer, build_scene(view, snap, cfg, state))
        if unit <= 0:
            unit = 2000.0

        # Tick a handful of symbols partway through so flashes appear.
        tick_at = {int(args.frames * f): rnd.sample(live, min(3, len(live)))
                   for f in (0.25, 0.55, 0.8)}

        frames = []
        for i in range(args.frames):
            state.offset = unit * (i / args.frames)
            if i in tick_at:
                for sym in tick_at[i]:
                    q = snap.quotes[sym]
                    if q.price:
                        q.price = round(q.price * (1 + rnd.uniform(-0.004, 0.004)), 4)
                state.note_prices(snap)

            renderer.draw(build_scene(view, snap, cfg, state))
            raw = pygame.image.tobytes(surface, "RGB")
            frames.append(Image.frombytes("RGB", (w, h), raw)
                          .quantize(colors=args.colors, method=Image.MEDIANCUT))

        path = outdir / f"{view}.gif"
        frames[0].save(path, save_all=True, append_images=frames[1:],
                       duration=args.ms, loop=0, optimize=True, disposal=2)
        kb = path.stat().st_size / 1024
        print(f"  {path}  {args.frames} frames  {w}x{h}  {kb:,.0f} KB")

    pygame.quit()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
