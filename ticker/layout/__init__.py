"""View registry: name -> scene builder.

Adding a view means adding a module with a `build(ctx) -> Scene` function, a
Theme in theme.py, and one line here. Both renderers pick it up automatically.
"""

from __future__ import annotations

from ..config import Config
from ..models import Snapshot
from ..scene import Scene
from ..theme import get as get_theme
from ..viewstate import ViewState
from . import board, desk, tape
from .common import Ctx

BUILDERS = {
    "tape": tape.build,
    "desk": desk.build,
    "board": board.build,
}

VIEW_NAMES = tuple(BUILDERS)


def build_scene(view: str, snap: Snapshot, cfg: Config, state: ViewState) -> Scene:
    """Render one frame's scene for `view`. Unknown views fall back to tape."""
    builder = BUILDERS.get(view) or BUILDERS["tape"]
    ctx = Ctx(snap=snap, cfg=cfg, theme=get_theme(view), state=state)
    return builder(ctx)


__all__ = ["BUILDERS", "VIEW_NAMES", "build_scene", "Ctx"]
