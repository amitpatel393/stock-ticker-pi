"""Bisect a renderer crash.

A bus error kills the interpreter outright - no traceback. Every step flushes
immediately, so the last line printed names the operation that died.

    python tools/diagnose.py
    python tools/diagnose.py --dummy
"""

from __future__ import annotations

import argparse
import os
import platform
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

ap = argparse.ArgumentParser()
ap.add_argument("--dummy", action="store_true", help="use SDL's dummy driver")
ap.add_argument("--view", help="test only this view")
args = ap.parse_args()

if args.dummy:
    os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")


def step(msg: str) -> None:
    print(f"  ... {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"  OK  {msg}", flush=True)


print("=" * 62, flush=True)
print("ENVIRONMENT", flush=True)
print(f"  machine      : {platform.machine()}", flush=True)
print(f"  platform     : {platform.platform()}", flush=True)
print(f"  python       : {sys.version.split()[0]} ({platform.architecture()[0]})", flush=True)
try:
    print(f"  os-release   : "
          f"{[l for l in open('/etc/os-release') if l.startswith('PRETTY')][0].strip()}",
          flush=True)
except Exception:
    pass

step("import pygame")
import pygame  # noqa: E402
print(f"  pygame-ce    : {pygame.version.ver}", flush=True)
print(f"  SDL          : {'.'.join(str(v) for v in pygame.version.SDL)}", flush=True)

step("pygame.init")
pygame.init()
import pygame.freetype  # noqa: E402
pygame.freetype.init()
ok("init")

step("display.set_mode")
try:
    screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
except Exception as e:
    print(f"  fullscreen failed ({e}); trying 640x480 windowed", flush=True)
    screen = pygame.display.set_mode((640, 480))
w, h = screen.get_size()
print(f"  driver       : {pygame.display.get_driver()}", flush=True)
print(f"  mode         : {w}x{h} @ {screen.get_bitsize()}bpp", flush=True)
print(f"  masks        : {screen.get_masks()}", flush=True)

print("\nPRIMITIVES", flush=True)
step("fill")
screen.fill((0, 0, 0)); pygame.display.flip(); ok("fill")

step("draw.rect")
pygame.draw.rect(screen, (255, 176, 0), pygame.Rect(10, 10, 200, 60)); ok("rect")

step("draw.rect border_radius")
pygame.draw.rect(screen, (40, 40, 40), pygame.Rect(10, 90, 200, 60), border_radius=10)
ok("rounded rect")

step("draw.line / lines / aalines")
pygame.draw.line(screen, (255, 255, 255), (0, 0), (w - 1, h - 1), 3)
pts = [(x, 200 + (x % 37)) for x in range(0, min(w, 800), 7)]
pygame.draw.lines(screen, (33, 224, 101), False, pts, 3)
pygame.draw.aalines(screen, (33, 224, 101), False, pts)
ok("lines")

step("draw.circle")
pygame.draw.circle(screen, (255, 59, 48), (300, 300), 12); ok("circle")

step("SRCALPHA surface + polygon + blit  <-- chart gradient fill")
layer = pygame.Surface((640, 300), pygame.SRCALPHA)
poly = pts[:60] + [(pts[59][0], 300), (pts[0][0], 300)]
pygame.draw.polygon(layer, (33, 224, 101, 70), poly)
screen.blit(layer, (0, 400))
ok("alpha polygon blit")

step("odd-width SRCALPHA surfaces (alignment stress)")
for width in (1, 3, 7, 13, 31, 63, 127, 255, 511, 1023):
    s = pygame.Surface((width, 17), pygame.SRCALPHA)
    s.fill((10, 20, 30, 128))
    screen.blit(s, (width % 100, 500))
ok("odd-width blits")

step("subsurface blit (the suspect path)")
big = pygame.Surface((300, 100), pygame.SRCALPHA)
big.fill((99, 88, 77, 200))
for off in (1, 2, 3, 5, 7, 11):
    sub = big.subsurface(pygame.Rect(off, off, 100, 50))
    screen.blit(sub, (400 + off, 600))
ok("subsurface blits")

step("set_clip + blit")
screen.set_clip(pygame.Rect(0, 0, 400, 400))
screen.blit(layer, (0, 0))
screen.set_clip(None)
ok("clipped blit")

pygame.display.flip()

print("\nFONTS", flush=True)
from ticker.render_pygame.fonts import FontBook  # noqa: E402
fonts = FontBook()
print(f"  resolved     : {fonts.describe()}", flush=True)

for kind in ("mono", "sans"):
    for bold in (False, True):
        for size in (12, 20, 32, 66, 92, 152):
            step(f"render {kind} bold={bold} {size}px")
            surf = fonts.render("231.44 ▲▼", kind, size, (255, 255, 255), bold=bold)
            screen.blit(surf, (10, 10))
ok("plain text at every size")

for spacing in (0.03, 0.06, 0.09, 0.12):
    step(f"render letter-spaced spacing={spacing}")
    surf = fonts.render("52W HIGH", "mono", 16, (122, 82, 0), spacing=spacing)
    screen.blit(surf, (10, 60))
ok("letter-spaced text")

pygame.display.flip()

print("\nFULL SCENES", flush=True)
import asyncio  # noqa: E402
from ticker import config as cfgmod  # noqa: E402
from ticker.cache import SnapshotCache  # noqa: E402
from ticker.layout import VIEW_NAMES, build_scene  # noqa: E402
from ticker.poller import Poller  # noqa: E402
from ticker.render_pygame.renderer import SceneRenderer  # noqa: E402
from ticker.viewstate import ViewState  # noqa: E402

cfg = cfgmod.load()
cfg.providers.primary = "demo"
cfg.refresh.candles = 0
cache = SnapshotCache()
asyncio.run(Poller(cfg, cache).fetch_once())
snap = cache.get()
print(f"  data         : {sum(1 for q in snap.quotes.values() if q.ok)} symbols", flush=True)

renderer = SceneRenderer(screen, fonts)
print(f"  scale        : {renderer.scale:.4f}", flush=True)

views = [args.view] if args.view else list(VIEW_NAMES)
for view in views:
    state = ViewState(cfg, view=view)
    scene = build_scene(view, snap, cfg, state)
    print(f"\n  [{view}] {len(scene.ops)} ops", flush=True)
    for i, op in enumerate(scene.ops):
        step(f"{view} op {i:3d}/{len(scene.ops)}: {op['op']}")
        renderer._HANDLERS[op["op"]](renderer, op)
    pygame.display.flip()
    ok(f"{view} rendered completely")

print("\n60 FRAMES (animation / cache churn)", flush=True)
for view in views:
    state = ViewState(cfg, view=view)
    for frame in range(60):
        if frame % 10 == 0:
            step(f"{view} frame {frame}/60")
        renderer.draw(build_scene(view, snap, cfg, state))
        pygame.display.flip()
    ok(f"{view} survived 60 frames")

pygame.quit()
print("\n" + "=" * 62, flush=True)
print("ALL CHECKS PASSED - no alignment fault reproduced", flush=True)
