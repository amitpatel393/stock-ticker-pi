"""Web preview and settings page.

    /            replays the same Scene the Pi is drawing, on a canvas
    /settings    edits config.yaml; the display reloads within a second

Serving this costs ~25 MB. Rendering a page in a browser costs ~300 MB, which
is why the browser runs on your phone and not on the Pi.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import config as cfgmod
from ..cache import SnapshotCache, default_cache_path
from ..layout import VIEW_NAMES, build_scene
from ..poller import Poller, provider_names
from ..theme import THEMES
from ..viewstate import ViewState

log = logging.getLogger("ticker.web")

HERE = Path(__file__).resolve().parent


def create_app(cfg: cfgmod.Config | None = None,
               cache: SnapshotCache | None = None,
               poller: Poller | None = None,
               start_poller: bool = True) -> FastAPI:
    cfgmod.load_dotenv()
    cfg = cfg or cfgmod.load()
    cache = cache or SnapshotCache(default_cache_path())
    poller = poller or Poller(cfg, cache)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if start_poller:
            poller.start()
            log.info("poller started; serving on %s:%s", cfg.web.host, cfg.web.port)
        try:
            yield
        finally:
            if start_poller:
                poller.stop()

    app = FastAPI(title="stock-ticker-pi", docs_url=None, redoc_url=None,
                  lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=str(HERE / "templates"))

    # One ViewState for the browser, separate from the display's own, so
    # scrolling through views on a phone doesn't yank the wall display around.
    state = ViewState(cfg)

    app.state.cfg = cfg
    app.state.cache = cache
    app.state.poller = poller
    app.state.view_state = state

    _cfg_seen = {"mtime": cfgmod.mtime(cfg.path), "checked": 0.0}

    def sync_config() -> bool:
        """Adopt config.yaml if something else changed it.

        The display, the CLI and hand edits all write this file. Without this
        a Save here would clobber whichever change came from elsewhere.
        """
        import time as _time
        now = _time.monotonic()
        if (now - _cfg_seen["checked"]) < 1.0:
            return False
        _cfg_seen["checked"] = now
        m = cfgmod.mtime(cfg.path)
        if not m or m == _cfg_seen["mtime"]:
            return False
        _cfg_seen["mtime"] = m
        if not cfgmod.reload_into(cfg):
            return False
        state.sync_view_from_config()
        log.info("config reloaded from disk: view=%s, %d symbols",
                 cfg.display.view, len(cfg.all_symbols()))
        return True

    def note_own_write(path) -> None:
        """Record a write we just made, so sync_config doesn't re-read it."""
        _cfg_seen["mtime"] = cfgmod.mtime(path)
        poller._config_mtime = _cfg_seen["mtime"]

    # ---- pages ------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request, view: str | None = None):
        return templates.TemplateResponse(request, "index.html", {
            "view": view if view in VIEW_NAMES else cfg.display.view,
            "views": VIEW_NAMES,
            "tape_speed": cfg.display.tape_speed,
        })

    @app.get("/settings", response_class=HTMLResponse)
    async def settings_page(request: Request):
        sync_config()
        cache.maybe_reload()
        snap = cache.get()
        return templates.TemplateResponse(request, "settings.html", {
            "cfg": cfg,
            "views": VIEW_NAMES,
            "providers": provider_names(),
            "snapshot": snap,
            "config_path": str(cfg.path or ""),
            "symbol_status": {
                s: ("ok" if (q := snap.quotes.get(s)) and q.ok
                    else ("stale" if q and q.price is not None else "error"))
                for s in cfg.all_symbols()
            },
        })

    # ---- data API ---------------------------------------------------------

    @app.get("/api/scene")
    async def api_scene(view: str | None = None, offset: float | None = None):
        sync_config()
        cache.maybe_reload()
        snap = cache.get()
        state.tick_view_rotation()
        v = view if view in VIEW_NAMES else state.view
        state.note_prices(snap)
        state.tick_focus(snap)
        scene = build_scene(v, snap, cfg, state)
        data = scene.to_dict()
        data["theme"] = THEMES[v].to_dict() if v in THEMES else {}
        data["meta"] = {
            "updated_at": snap.updated_at,
            "age": snap.age,
            "provider": snap.provider,
            "market_open": snap.market_open,
            "focus": state.focus_symbol(snap),
            "tape_speed": cfg.display.tape_speed,
        }
        return JSONResponse(data)

    @app.get("/api/snapshot")
    async def api_snapshot():
        return JSONResponse(cache.get().to_dict())

    @app.get("/api/config")
    async def api_config_get():
        sync_config()
        return JSONResponse(cfg.to_dict())

    @app.post("/api/config")
    async def api_config_post(request: Request):
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(400, "expected a JSON body")
        sync_config()
        result = _apply_config(cfg, payload, poller)
        note_own_write(cfg.path)
        return JSONResponse(result)

    @app.get("/api/view")
    async def api_view_get():
        sync_config()
        return {"view": cfg.display.view, "views": list(VIEW_NAMES)}

    @app.post("/api/view/{name}")
    async def api_view_set(name: str):
        """Switch the display's view without sending a whole config.

        Persisted, not held in memory: config.yaml is the only channel
        between the two services.
        """
        if name == "next":
            here = VIEW_NAMES.index(cfg.display.view) if cfg.display.view in VIEW_NAMES else -1
            name = VIEW_NAMES[(here + 1) % len(VIEW_NAMES)]
        if name not in VIEW_NAMES:
            raise HTTPException(
                400, f"unknown view {name!r}; expected one of {', '.join(VIEW_NAMES)}")

        cfg.display.view = name
        cfg.validated()
        path = cfg.save()
        note_own_write(path)
        state.set_view(name)
        state._cfg_view = name
        log.info("view switched to %s", name)
        return {"ok": True, "view": name}

    @app.post("/api/refresh")
    async def api_refresh():
        """Force one poll immediately rather than waiting for the next tick."""
        try:
            await asyncio.wait_for(poller.tick(), timeout=45)
        except asyncio.TimeoutError:
            raise HTTPException(504, "refresh timed out")
        except Exception as e:
            raise HTTPException(502, f"refresh failed: {e}")
        cache.maybe_reload()
        snap = cache.get()
        return {"ok": True, "provider": snap.provider,
                "symbols": sum(1 for q in snap.quotes.values() if q.ok),
                "errors": snap.errors}

    @app.get("/api/health")
    async def api_health():
        cache.maybe_reload()
        snap = cache.get()
        ok = sum(1 for q in snap.quotes.values() if q.ok)
        healthy = ok > 0 and snap.age < max(120, cfg.refresh.quotes * 4)
        return JSONResponse(
            {"ok": healthy, "symbols_ok": ok, "symbols_total": len(cfg.all_symbols()),
             "age": round(snap.age, 1), "provider": snap.provider,
             "errors": snap.errors},
            status_code=200 if healthy else 503,
        )

    return app


# ---------------------------------------------------------------------------

def _apply_config(cfg: cfgmod.Config, payload: dict, poller: Poller) -> dict:
    """Merge a partial config payload, validate, persist to disk."""
    def symbols(key: str) -> list[str] | None:
        if key not in payload:
            return None
        raw = payload[key]
        if isinstance(raw, str):
            raw = raw.replace(",", " ").split()
        if not isinstance(raw, list):
            raise HTTPException(400, f"{key} must be a list or a string")
        out, seen = [], set()
        for s in raw:
            u = str(s).strip().upper()
            if u and u not in seen:
                seen.add(u)
                out.append(u)
        return out

    wl = symbols("watchlist")
    if wl is not None:
        if not wl:
            raise HTTPException(400, "watchlist cannot be empty")
        cfg.watchlist = wl
    tp = symbols("tape")
    if tp is not None:
        cfg.tape = tp

    for section, fields in (
        ("display", ("view", "rotate_views", "focus_rotate", "tape_speed",
                     "fps", "fullscreen", "flash_ms")),
        ("refresh", ("quotes", "candles")),
        ("providers", ("primary", "fallback")),
    ):
        data = payload.get(section) or {}
        if not isinstance(data, dict):
            raise HTTPException(400, f"{section} must be an object")
        target = getattr(cfg, section)
        for f in fields:
            if f in data:
                current = getattr(target, f)
                value = data[f]
                try:
                    if isinstance(current, bool):
                        value = bool(value)
                    elif isinstance(current, int):
                        value = int(value)
                except (TypeError, ValueError):
                    raise HTTPException(400, f"{section}.{f} must be a number")
                setattr(target, f, value)

    cfg.validated()
    path = cfg.save()
    # Keep the poller from re-reading the file we just wrote as an external
    # edit; it already holds this exact object.
    poller._config_mtime = cfgmod.mtime(path)
    log.info("config saved: %d symbols, view=%s", len(cfg.all_symbols()),
             cfg.display.view)
    return {"ok": True, "saved_to": str(path), "config": cfg.to_dict()}


def main(argv: list[str] | None = None) -> int:
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(prog="ticker-web",
                                 description="Ticker web preview and settings")
    ap.add_argument("-c", "--config")
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-poll", action="store_true",
                    help="serve the cached snapshot without fetching")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cfgmod.load_dotenv()
    cfg = cfgmod.load(args.config)
    host = args.host or cfg.web.host
    port = args.port or cfg.web.port

    app = create_app(cfg, start_poller=not args.no_poll)
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
