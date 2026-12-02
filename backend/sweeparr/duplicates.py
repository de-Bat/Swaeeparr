"""Duplicate movie copies: which copy to keep and which extra copies are safe to delete.

Only untracked copies (files Radarr does not know about) are ever deletable, and only while
Radarr's own copy is the one kept. Missing or ambiguous data = keep.
"""

from typing import Literal

from sweeparr.domain import CopyInfo, Res
from sweeparr.models import Copy

GroupStatus = Literal["ok", "import_first", "no_tracked"]
UNKNOWN_RES = -1  # Copy.res when Jellyfin reported no video width: ranks below SD


def copy_res(ci: CopyInfo) -> int:
    return UNKNOWN_RES if ci.res is None else int(ci.res)


def res_name(res: int) -> str:
    return Res(res).name if res in iter(Res) else "Unknown"


def keep_rank(c: Copy) -> tuple:
    """Keep order: resolution (unknown lowest), then HDR/DV, then Hebrew subtitles, then larger size."""
    return (c.res, c.hdr, c.hebrew_subs, c.size_bytes)


def suggest_keep(copies: list[Copy]) -> Copy | None:
    """Best copy by keep_rank; ties go to the Radarr-tracked copy. None for no copies."""
    if not copies:
        return None
    return max(copies, key=lambda c: (keep_rank(c), bool(c.tracked)))


def kept_copy(group: list[Copy]) -> Copy | None:
    return next((c for c in group if c.keep), None)


def group_status(copies: list[Copy]) -> GroupStatus:
    if not any(c.tracked for c in copies):
        return "no_tracked"
    kept = kept_copy(copies)
    return "ok" if kept is not None and kept.tracked else "import_first"


def deletable(copy: Copy, group: list[Copy]) -> str | None:
    """None if `copy` may be deleted, else the reason it is kept."""
    if copy.keep:
        return "kept copy"
    if copy.tracked:
        return "managed by Radarr"
    status = group_status(group)
    if status == "no_tracked":
        return "Radarr's copy unknown"
    if status == "import_first":
        return "import the kept copy in Radarr first"
    return None
