"""Duplicate movie copies: which copy to keep and which extra copies are safe to delete.

A group is every Copy of every movie Title sharing a TMDB id (IMDb id fallback): versions of one
Jellyfin item and separate Jellyfin items of the same movie alike.
Only untracked copies (files Radarr does not know about) are ever deletable, and only while
Radarr's own copy is the one kept. Missing or ambiguous data = keep.
"""

from typing import Literal

from sqlalchemy import select

from sweeparr.domain import CopyInfo, Res
from sweeparr.models import Copy, Title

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


# --- groups across Jellyfin items ------------------------------------------------------------


def group_key(t: Title) -> str:
    """Copies of titles with the same key are one movie."""
    if t.tmdb_id is not None:
        return f"tmdb:{t.tmdb_id}"
    if t.imdb_id:
        return f"imdb:{t.imdb_id}"
    return f"title:{t.id}"


def copy_groups(session) -> dict[str, list[Copy]]:
    """Every movie's copies grouped by group_key (copies in id order)."""
    titles = {t.id: t for t in session.scalars(select(Title).where(Title.kind == "movie"))}
    out: dict[str, list[Copy]] = {}
    for c in session.scalars(select(Copy).order_by(Copy.id)):
        t = titles.get(c.title_id)
        if t is not None:
            out.setdefault(group_key(t), []).append(c)
    return out


def group_of(session, t: Title) -> list[Copy]:
    return copy_groups(session).get(group_key(t), [])


def group_title(session, group: list[Copy]) -> Title | None:
    """The title a group is shown as: the one holding Radarr's file, else a Radarr-managed one,
    else the oldest."""
    titles = [session.get(Title, tid) for tid in sorted({c.title_id for c in group})]
    titles = [t for t in titles if t is not None]
    tracked = next((c.title_id for c in group if c.tracked), None)
    return (
        next((t for t in titles if t.id == tracked), None)
        or next((t for t in titles if t.radarr_id is not None), None)
        or (titles[0] if titles else None)
    )


def resolve_keeps(session) -> None:
    """Exactly one kept copy per group: the user's choice while it exists, else suggest_keep."""
    for group in copy_groups(session).values():
        user_kept = next((c for c in group if c.keep and c.keep_by_user), None)
        if user_kept is not None:
            for c in group:
                c.keep = c is user_kept
        else:
            suggested = suggest_keep(group)
            for c in group:
                c.keep, c.keep_by_user = c is suggested, False


# --- deleting a movie through Radarr while extra copies exist ---------------------------------


def radarr_freed_bytes(unit_size: int, group: list[Copy]) -> int:
    """What deleting the movie through Radarr frees: only Radarr's own file when copies exist."""
    tracked = next((c for c in group if c.tracked), None)
    if len(group) >= 2 and tracked is not None:
        return tracked.size_bytes
    return unit_size


def remaining_copies_warning(group: list[Copy]) -> str | None:
    """Warning for the copies Radarr's delete leaves behind, or None."""
    if len(group) < 2:
        return None
    if not any(c.tracked for c in group):
        paths = ", ".join(c.path for c in group)
        return (
            f"{len(group)} copies were in Jellyfin and Radarr's file was not identified; "
            f"some may remain: {paths} — remove them from Duplicates or manually"
        )
    extra = [c for c in group if not c.tracked]
    gb = f"{sum(c.size_bytes for c in extra) / 1e9:.1f}"
    noun = "copy remains" if len(extra) == 1 else "copies remain"
    paths = ", ".join(c.path for c in extra)
    return (
        f"{len(extra)} untracked {noun} ({gb} GB): {paths} — delete them from Duplicates "
        "before removing the movie, or remove them manually"
    )
