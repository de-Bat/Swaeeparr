"""Jellyfin paths -> files inside Sweeparr's own mount of the media folder.

Duplicate copies are deleted by Sweeparr itself, one exact file at a time, never through
Jellyfin (Jellyfin deletes an item's whole folder). Every check here fails closed.
"""

import os
import stat
from pathlib import Path

from sweeparr.api.schemas import PathMapping

NOT_MOUNTED = "Media folder not mounted in Sweeparr — see README"


def _match(jellyfin_path: str, mappings: list[PathMapping]) -> tuple[PathMapping, str] | None:
    """Longest mapping whose prefix covers the path, with the remainder after it."""
    p = jellyfin_path.replace("\\", "/")
    best: tuple[PathMapping, str] | None = None
    for m in mappings:
        prefix = m.jellyfin_prefix
        if not prefix:
            continue
        if prefix == "/":
            rest = p[1:] if p.startswith("/") else None
        elif p == prefix or p.startswith(prefix + "/"):
            rest = p[len(prefix) :].lstrip("/")
        else:
            rest = None
        if rest is not None and (best is None or len(prefix) > len(best[0].jellyfin_prefix)):
            best = (m, rest)
    return best


def map_path(jellyfin_path: str, mappings: list[PathMapping]) -> Path | None:
    """The local path for a Jellyfin path (not resolved, not checked), or None if unmapped."""
    hit = _match(jellyfin_path, mappings)
    if hit is None:
        return None
    m, rest = hit
    return Path(m.local_prefix, *[part for part in rest.split("/") if part])


def check_mapping(m: PathMapping) -> str | None:
    """None if the mapping's local folder exists, is a directory and is writable."""
    root = Path(m.local_prefix)
    if not m.local_prefix or not root.exists():
        return "folder not found inside Sweeparr"
    if not root.is_dir():
        return "not a folder"
    if not os.access(root, os.W_OK):
        return "folder is not writable"
    return None


def safe_file_for_delete(
    jellyfin_path: str, expected_size: int, mappings: list[PathMapping]
) -> Path | str:
    """The local file to delete, or the reason it must not be deleted."""
    hit = _match(jellyfin_path, mappings)
    if hit is None:
        return NOT_MOUNTED
    m, _ = hit
    root = Path(m.local_prefix)
    if not root.is_dir():
        return NOT_MOUNTED
    local = map_path(jellyfin_path, mappings)
    assert local is not None
    resolved = local.resolve(strict=False)
    if resolved == root.resolve() or not resolved.is_relative_to(root.resolve()):
        return "path escapes media folder"
    try:
        st = os.lstat(local)
    except FileNotFoundError:
        return "file not found"
    except OSError as exc:
        return f"file not readable: {exc}"
    if not stat.S_ISREG(st.st_mode):  # lstat: a symlink or a directory is never deleted
        return "not a regular file"
    if st.st_size != expected_size:
        return f"size mismatch ({st.st_size} vs {expected_size})"
    return resolved
