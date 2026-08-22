"""Last-good snapshot store.

Swapped whole under a lock so the renderer never sees a half-applied update,
and mirrored to disk so a reboot shows the last known prices rather than an
empty screen.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

from .models import Snapshot

log = logging.getLogger(__name__)


class SnapshotCache:
    def __init__(self, path: Path | None = None) -> None:
        self._lock = threading.RLock()
        self._snap = Snapshot()
        self._path = Path(path) if path else None
        self._generation = 0
        self._file_mtime = 0.0
        self._last_check = 0.0
        if self._path:
            self._load()

    # ---- access -----------------------------------------------------------

    def get(self) -> Snapshot:
        with self._lock:
            return self._snap

    def maybe_reload(self, min_interval: float = 1.0) -> bool:
        """Adopt a snapshot another process wrote, if it is newer.

        Lets the web service run with --no-poll against the display's fetch
        loop. Stat-throttled so a busy endpoint doesn't hit disk per request.
        """
        if not self._path:
            return False
        now = time.time()
        if (now - self._last_check) < min_interval:
            return False
        self._last_check = now
        try:
            m = self._path.stat().st_mtime
        except OSError:
            return False
        if m == self._file_mtime:
            return False
        with self._lock:
            if m == self._file_mtime:
                return False
            try:
                data = json.loads(self._path.read_text(encoding="utf-8"))
                snap = Snapshot.from_dict(data)
            except Exception:
                return False        # mid-write; the next call will catch it
            if snap.updated_at < self._snap.updated_at:
                self._file_mtime = m
                return False        # ours is newer, keep it
            self._file_mtime = m
            self._snap = snap
            self._generation += 1
        return True

    @property
    def generation(self) -> int:
        """Increments on every successful update. Cheap change detection."""
        with self._lock:
            return self._generation

    def set(self, snap: Snapshot, persist: bool = True) -> None:
        with self._lock:
            self._snap = snap
            self._generation += 1
        if persist and self._path:
            self._save(snap)

    def merge(self, quotes: dict, provider: str, market_open: bool,
              errors: list[str] | None = None, persist: bool = True) -> Snapshot:
        """Overlay fresh quotes onto the previous snapshot.

        Symbols that failed this round keep their previous value and get marked
        stale, rather than vanishing from the display.
        """
        with self._lock:
            merged = dict(self._snap.quotes)
            for sym, q in quotes.items():
                if q.ok:
                    merged[sym] = q
                else:
                    prev = merged.get(sym)
                    if prev is not None and prev.ok:
                        prev.stale = True
                        prev.error = q.error
                    else:
                        merged[sym] = q
            snap = Snapshot(
                quotes=merged,
                updated_at=time.time(),
                provider=provider,
                market_open=market_open,
                errors=list(errors or []),
            )
        self.set(snap, persist=persist)
        return snap

    # ---- persistence ------------------------------------------------------

    def _load(self) -> None:
        try:
            if self._path and self._path.exists():
                data = json.loads(self._path.read_text(encoding="utf-8"))
                snap = Snapshot.from_dict(data)
                for q in snap.quotes.values():
                    q.stale = True
                self._snap = snap
                self._file_mtime = self._path.stat().st_mtime
                log.info("restored %d cached quotes from %s", len(snap.quotes), self._path)
        except Exception as e:
            log.warning("could not restore cache: %s", e)

    def _save(self, snap: Snapshot) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # Write-then-rename: a reader in the other process never sees a
            # half-written file, it sees the old one or the new one.
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(snap.to_dict()), encoding="utf-8")
            tmp.replace(self._path)
            self._file_mtime = self._path.stat().st_mtime
        except Exception as e:
            log.debug("cache write failed: %s", e)


def default_cache_path() -> Path:
    return Path(__file__).resolve().parent.parent / "var" / "snapshot.json"
