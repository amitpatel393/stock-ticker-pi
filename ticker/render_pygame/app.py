"""Display app. pygame on KMSDRM, no X and no Wayland.

The main thread owns pygame and never blocks on network I/O; the poller runs
its own asyncio loop on a background thread and only touches SnapshotCache. A
failing API can stall data but not the frame rate.

Keys:
    1 2 3       tape / desk / board
    TAB         next view
    LEFT RIGHT  step the focus panel
    SPACE       pause focus rotation
    R           force a refresh
    S           fps overlay
    F           toggle fullscreen
    Q / ESC     quit
"""

from __future__ import annotations

import argparse
import logging
import os
import platform
import sys
import time

log = logging.getLogger("ticker.display")


def _pick_sdl_driver() -> str | None:
    """KMSDRM on a bare Linux console, otherwise let SDL decide."""
    if os.environ.get("SDL_VIDEODRIVER"):
        return os.environ["SDL_VIDEODRIVER"]
    override = os.environ.get("TICKER_SDL_DRIVER")
    if override:
        os.environ["SDL_VIDEODRIVER"] = override
        return override
    if platform.system() == "Linux" and not os.environ.get("DISPLAY") \
            and not os.environ.get("WAYLAND_DISPLAY"):
        os.environ["SDL_VIDEODRIVER"] = "kmsdrm"
        return "kmsdrm"
    return None


_pick_sdl_driver()

import pygame  # noqa: E402  - must follow the driver choice

from .. import config as cfgmod  # noqa: E402
from ..cache import SnapshotCache, default_cache_path  # noqa: E402
from ..layout import build_scene  # noqa: E402
from ..poller import Poller  # noqa: E402
from ..scene import DESIGN_H, DESIGN_W  # noqa: E402
from ..viewstate import ViewState  # noqa: E402
from .fonts import FontBook  # noqa: E402
from .renderer import SceneRenderer  # noqa: E402


class DisplayApp:
    def __init__(self, cfg: cfgmod.Config, cache: SnapshotCache,
                 poller: Poller | None = None) -> None:
        self.cfg = cfg
        self.cache = cache
        self.poller = poller
        self.state = ViewState(cfg)
        self.running = False
        self._last_generation = -1
        self._fullscreen = cfg.display.fullscreen
        self._show_stats = False
        self._cfg_mtime = cfgmod.mtime(cfg.path)
        self._cfg_checked = 0.0

    # ---- setup ------------------------------------------------------------

    @staticmethod
    def _set_mode(size: tuple[int, int], flags: int) -> pygame.Surface:
        """Prefer vsync, but not at the cost of starting at all.

        Some KMSDRM configurations and every headless driver reject a vsync
        request; without the fallback the app would refuse to run there.
        """
        import warnings
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error")
                return pygame.display.set_mode(size, flags, vsync=1)
        except Exception:
            log.debug("vsync unavailable; falling back to unsynced flips")
            return pygame.display.set_mode(size, flags)

    def _init_display(self) -> None:
        pygame.display.init()
        pygame.freetype.init()

        d = self.cfg.display
        flags = pygame.FULLSCREEN if self._fullscreen else 0
        if d.width and d.height:
            size = (d.width, d.height)
        elif self._fullscreen:
            size = (0, 0)          # SDL picks the panel's native mode
        else:
            size = (1280, 720)

        self.screen = self._set_mode(size, flags)
        pygame.display.set_caption("stock-ticker-pi")
        if d.hide_cursor:
            try:
                pygame.mouse.set_visible(False)
            except Exception:
                pass

        self.fonts = FontBook()
        self.renderer = SceneRenderer(self.screen, self.fonts)
        w, h = self.screen.get_size()
        log.info("display %dx%d via %s, scale %.3f, fonts: %s",
                 w, h, pygame.display.get_driver(), self.renderer.scale,
                 self.fonts.describe())

    # ---- config watching --------------------------------------------------

    def _check_config(self) -> bool:
        """Adopt settings changed elsewhere - the web page, or an SSH edit.

        Own one-second cadence, not the data poll: a view switch has to feel
        immediate even when quotes refresh every 30s.
        """
        now = time.monotonic()
        if (now - self._cfg_checked) < 1.0:
            return False
        self._cfg_checked = now

        m = cfgmod.mtime(self.cfg.path)
        if not m or m == self._cfg_mtime:
            return False
        self._cfg_mtime = m
        if not cfgmod.reload_into(self.cfg):
            return False

        log.info("config reloaded: view=%s, %d symbols, refresh=%ds",
                 self.cfg.display.view, len(self.cfg.all_symbols()),
                 self.cfg.refresh.quotes)
        return True

    # ---- events -----------------------------------------------------------

    def _handle_events(self) -> None:
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                self.running = False
            elif e.type == pygame.VIDEORESIZE:
                self.renderer.set_surface(pygame.display.get_surface())
            elif e.type == pygame.KEYDOWN:
                self._on_key(e.key)

    def _on_key(self, key: int) -> None:
        snap = self.cache.get()
        if key in (pygame.K_q, pygame.K_ESCAPE):
            self.running = False
        elif key == pygame.K_1:
            self.state.set_view("tape")
        elif key == pygame.K_2:
            self.state.set_view("desk")
        elif key == pygame.K_3:
            self.state.set_view("board")
        elif key == pygame.K_TAB:
            self.state.next_view()
        elif key == pygame.K_RIGHT:
            self.state.advance_focus(1, snap)
        elif key == pygame.K_LEFT:
            self.state.advance_focus(-1, snap)
        elif key == pygame.K_SPACE:
            paused = self.state.toggle_focus_pause()
            log.info("focus rotation %s", "paused" if paused else "resumed")
        elif key == pygame.K_r:
            log.info("manual refresh requested")
            self._last_generation = -1
        elif key == pygame.K_s:
            self._show_stats = not self._show_stats
        elif key == pygame.K_f:
            self._toggle_fullscreen()

    def _toggle_fullscreen(self) -> None:
        self._fullscreen = not self._fullscreen
        try:
            pygame.display.toggle_fullscreen()
        except Exception:
            flags = pygame.FULLSCREEN if self._fullscreen else 0
            size = (0, 0) if self._fullscreen else (1280, 720)
            self.screen = pygame.display.set_mode(size, flags, vsync=1)
        self.renderer.set_surface(pygame.display.get_surface())

    # ---- loop -------------------------------------------------------------

    def run(self) -> int:
        self._init_display()
        clock = pygame.time.Clock()
        self.running = True
        fps = self.cfg.display.fps
        frames = 0
        t_stat = time.monotonic()

        if self.poller:
            self.poller.start()

        try:
            while self.running:
                self._handle_events()

                snap = self.cache.get()
                gen = self.cache.generation
                if gen != self._last_generation:
                    self.state.note_prices(snap)
                    self._last_generation = gen

                self._check_config()
                self.state.tick_view_rotation()
                self.state.tick_focus(snap)

                scene = build_scene(self.state.view, snap, self.cfg, self.state)
                self.renderer.draw(scene)

                if self._show_stats:
                    self._overlay_stats(clock)

                pygame.display.flip()
                clock.tick(fps)

                frames += 1
                if time.monotonic() - t_stat >= 60:
                    log.info("%.1f fps avg, glyph cache %s",
                             frames / (time.monotonic() - t_stat), self.fonts.stats)
                    frames, t_stat = 0, time.monotonic()
        except KeyboardInterrupt:
            log.info("interrupted")
        finally:
            if self.poller:
                self.poller.stop()
            pygame.quit()
        return 0

    def _overlay_stats(self, clock: pygame.time.Clock) -> None:
        st = self.fonts.stats
        txt = (f"{clock.get_fps():.1f} fps | view {self.state.view} | "
               f"glyphs {st['entries']} hit {st['hit_rate']:.0%} | "
               f"scale {self.renderer.scale:.3f}")
        surf = self.fonts.render(txt, "mono", 18, (255, 255, 255))
        bg = pygame.Surface((surf.get_width() + 16, surf.get_height() + 10))
        bg.fill((0, 0, 0))
        bg.set_alpha(190)
        self.screen.blit(bg, (8, 8))
        self.screen.blit(surf, (16, 13))


# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ticker-display",
                                 description="Stock ticker display (pygame/KMSDRM)")
    ap.add_argument("-c", "--config", help="path to config.yaml")
    ap.add_argument("--view", choices=("tape", "desk", "board"), help="override start view")
    ap.add_argument("--provider", choices=("yahoo", "finnhub", "demo"),
                    help="override the primary data provider")
    ap.add_argument("--windowed", action="store_true", help="run in a window")
    ap.add_argument("--size", help="window size, e.g. 1280x720")
    ap.add_argument("--no-poll", action="store_true",
                    help="render from the cached snapshot only")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cfgmod.load_dotenv()
    cfg = cfgmod.load(args.config)

    if args.view:
        cfg.display.view = args.view
    if args.provider:
        cfg.providers.primary = args.provider
    if args.windowed:
        cfg.display.fullscreen = False
    if args.size:
        try:
            w, h = args.size.lower().split("x")
            cfg.display.width, cfg.display.height = int(w), int(h)
            cfg.display.fullscreen = False
        except ValueError:
            ap.error("--size must look like 1280x720")

    cache = SnapshotCache(default_cache_path())
    poller = None if args.no_poll else Poller(cfg, cache)
    return DisplayApp(cfg, cache, poller).run()


if __name__ == "__main__":
    sys.exit(main())
