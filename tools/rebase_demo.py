"""Refresh the demo provider's baseline prices from live quotes.

Paste the output over the dicts at the top of ticker/providers/demo.py.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ticker.config import DEFAULT_TAPE, DEFAULT_WATCHLIST  # noqa: E402
from ticker.providers.yahoo import YahooProvider  # noqa: E402

# Common symbols people add that aren't in the shipped defaults.
EXTRA = ["SPY", "QQQ", "DIA", "^RUT", "^TNX", "SI=F", "TSM", "LLY", "JNJ", "MA"]


def emit(name: str, pairs: list[tuple[str, str]]) -> None:
    print(f"{name} = {{")
    line = "   "
    for key, value in pairs:
        piece = f' "{key}": {value},'
        if len(line) + len(piece) > 76:
            print(line)
            line = "   "
        line += piece
    if line.strip():
        print(line)
    print("}\n")


async def main() -> int:
    symbols = list(dict.fromkeys(DEFAULT_WATCHLIST + DEFAULT_TAPE + EXTRA))
    provider = YahooProvider(timeout=25, concurrency=2)
    quotes = await provider.fetch(symbols, series_for=None)
    await provider.aclose()

    ok = {s: q for s, q in quotes.items() if q.ok}
    if not ok:
        print("no quotes returned - is the provider reachable?", file=sys.stderr)
        return 1

    import datetime as dt
    print(f"# sampled {len(ok)}/{len(symbols)} on "
          f"{dt.date.today().isoformat()} via tools/rebase_demo.py\n")

    emit("_BASE_PRICES", [
        (s, str(round(q.price, 2 if q.price < 1000 else 1))) for s, q in ok.items()
    ])
    emit("_NAMES", [(s, f'"{q.name}"') for s, q in ok.items()])

    missing = [s for s in symbols if s not in ok]
    if missing:
        print(f"# not fetched: {missing}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
