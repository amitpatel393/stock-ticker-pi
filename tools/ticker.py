"""`ticker` - change settings from the command line.

Edits config.yaml through the same Config class the services use, so
validation, clamping and de-duplication are identical no matter which route a
change arrives by. Works whether or not the web service is running; the
display picks changes up within a second by watching the file's mtime.

  ticker show                     what is configured right now
  ticker list                     watchlist and tape symbols
  ticker add NVDA AMD             append to the watchlist
  ticker rm INTC BA               remove from the watchlist
  ticker set AAPL MSFT NVDA       replace the watchlist outright
  ticker tape add ^RUT            same verbs, applied to the tape strip
  ticker view board               tape | desk | board | next
  ticker refresh 30               seconds between quote polls
  ticker provider yahoo           yahoo | finnhub | demo
  ticker fps 24                   frame rate
  ticker rotate 20                focus panel dwell, 0 to pin it
  ticker get display.fps          read any single setting
  ticker set-opt display.fps 24   write any single setting
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ticker import config as cfgmod  # noqa: E402
from ticker.config import VIEWS  # noqa: E402

GREEN, RED, DIM, BOLD, OFF = "\033[32m", "\033[31m", "\033[2m", "\033[1m", "\033[0m"


def die(msg: str):
    print(f"{RED}error{OFF} {msg}", file=sys.stderr)
    raise SystemExit(2)


def norm(items: list[str]) -> list[str]:
    out: list[str] = []
    for raw in items:
        for part in raw.replace(",", " ").split():
            u = part.strip().upper()
            if u and u not in out:
                out.append(u)
    return out


def save(cfg: cfgmod.Config, what: str) -> None:
    cfg.validated()
    path = cfg.save()
    print(f"{GREEN}ok{OFF} {what}")
    print(f"{DIM}   saved to {path} - the display applies it within a second{OFF}")


def show(cfg: cfgmod.Config) -> None:
    d, r, p = cfg.display, cfg.refresh, cfg.providers
    cycling = f"  (auto-cycling every {d.rotate_views}s)" if d.rotate_views else ""
    print(f"{BOLD}view{OFF}       {d.view}{cycling}")
    focus = f"rotates every {d.focus_rotate}s" if d.focus_rotate else "pinned"
    print(f"{BOLD}focus{OFF}      {focus}")
    print(f"{BOLD}refresh{OFF}    quotes {r.quotes}s, charts {r.candles}s")
    print(f"{BOLD}provider{OFF}   {p.primary}  (fallback: {p.fallback})")
    print(f"{BOLD}display{OFF}    {d.fps} fps, tape {d.tape_speed}px/s, "
          f"flash {d.flash_ms}ms")
    print(f"{BOLD}watchlist{OFF}  {len(cfg.watchlist)} symbols")
    print(f"{BOLD}tape{OFF}       {len(cfg.tape)} symbols")
    print(f"{DIM}config     {cfg.path}{OFF}")


def listing(cfg: cfgmod.Config) -> None:
    print(f"{BOLD}watchlist{OFF} ({len(cfg.watchlist)})")
    print("  " + " ".join(cfg.watchlist))
    print(f"{BOLD}tape{OFF} ({len(cfg.tape)})")
    print("  " + " ".join(cfg.tape))


def edit_list(cfg: cfgmod.Config, field: str, verb: str, args: list[str]) -> None:
    current = list(getattr(cfg, field))
    items = norm(args)

    if verb in ("add", "+"):
        if not items:
            die(f"{verb} needs at least one symbol")
        added = [s for s in items if s not in current]
        if not added:
            print(f"{DIM}nothing to do - already present{OFF}")
            return
        setattr(cfg, field, current + added)
        save(cfg, f"added to {field}: {' '.join(added)}")

    elif verb in ("rm", "remove", "-"):
        if not items:
            die(f"{verb} needs at least one symbol")
        gone = [s for s in items if s in current]
        if not gone:
            print(f"{DIM}nothing to do - not in {field}{OFF}")
            return
        remaining = [s for s in current if s not in items]
        if field == "watchlist" and not remaining:
            die("that would empty the watchlist; the display needs one symbol")
        setattr(cfg, field, remaining)
        save(cfg, f"removed from {field}: {' '.join(gone)}")

    elif verb == "set":
        if not items:
            die("set needs at least one symbol")
        setattr(cfg, field, items)
        save(cfg, f"{field} is now: {' '.join(items)}")

    elif verb in ("list", "ls", ""):
        print(" ".join(getattr(cfg, field)))

    else:
        die(f"unknown action {verb!r}; expected add, rm, set or list")


def dotted(cfg: cfgmod.Config, path: str):
    section, _, field = path.partition(".")
    if not field or not hasattr(cfg, section):
        die(f"{path!r} should look like display.fps or refresh.quotes")
    target = getattr(cfg, section)
    if not hasattr(target, field):
        die(f"no such setting: {path}")
    return target, field


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0

    cfg = cfgmod.load()
    cmd, args = argv[0].lower(), argv[1:]

    if cmd in ("show", "status"):
        show(cfg)

    elif cmd in ("list", "ls"):
        listing(cfg)

    elif cmd in ("add", "rm", "remove", "set", "+", "-"):
        edit_list(cfg, "watchlist", cmd, args)

    elif cmd == "tape":
        edit_list(cfg, "tape", (args[0].lower() if args else "list"), args[1:])

    elif cmd == "view":
        if not args:
            print(cfg.display.view)
            return 0
        want = args[0].lower()
        if want == "next":
            here = VIEWS.index(cfg.display.view) if cfg.display.view in VIEWS else -1
            want = VIEWS[(here + 1) % len(VIEWS)]
        if want not in VIEWS:
            die(f"unknown view {want!r}; expected {', '.join(VIEWS)} or next")
        cfg.display.view = want
        save(cfg, f"view is now {want}")

    elif cmd in ("refresh", "interval"):
        if not args:
            print(cfg.refresh.quotes)
            return 0
        try:
            cfg.refresh.quotes = int(args[0])
        except ValueError:
            die("refresh takes a number of seconds")
        save(cfg, f"quotes refresh every {cfg.refresh.quotes}s")

    elif cmd == "provider":
        if not args:
            print(cfg.providers.primary)
            return 0
        asked = args[0].lower()
        cfg.providers.primary = asked
        cfg.validated()
        if cfg.providers.primary != asked:
            die(f"unknown provider {asked!r}; expected yahoo, finnhub or demo")
        save(cfg, f"provider is now {cfg.providers.primary}")

    elif cmd == "fps":
        if not args:
            print(cfg.display.fps)
            return 0
        cfg.display.fps = int(args[0])
        save(cfg, f"frame rate {cfg.display.fps} fps")

    elif cmd == "rotate":
        if not args:
            print(cfg.display.focus_rotate)
            return 0
        cfg.display.focus_rotate = int(args[0])
        state = (f"every {cfg.display.focus_rotate}s"
                 if cfg.display.focus_rotate else "pinned")
        save(cfg, f"focus rotation {state}")

    elif cmd == "get":
        if not args:
            die("get needs a setting, e.g. display.fps")
        target, field = dotted(cfg, args[0])
        print(getattr(target, field))

    elif cmd in ("set-opt", "opt"):
        if len(args) < 2:
            die("set-opt needs a setting and a value, e.g. display.fps 24")
        target, field = dotted(cfg, args[0])
        current, raw = getattr(target, field), args[1]
        try:
            if isinstance(current, bool):
                value = raw.lower() in ("1", "true", "yes", "on")
            elif isinstance(current, int):
                value = int(raw)
            else:
                value = raw
        except ValueError:
            die(f"{args[0]} expects a number")
        setattr(target, field, value)
        save(cfg, f"{args[0]} = {getattr(target, field)}")

    else:
        die(f"unknown command {cmd!r} - run 'ticker help'")

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
