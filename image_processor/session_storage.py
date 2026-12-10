"""Per-session temporary workspace management and stale-folder sweeping.

Every user session gets its own isolated directory tagged with both a unique
prefix and a hidden marker file so cleanup only ever deletes folders this
application created.
"""

from __future__ import annotations

import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Union

from .config import (
    SESSION_MARKER_FILE,
    SESSION_TEMP_PREFIX,
    STALE_SESSION_MAX_AGE_SECONDS,
    get_temp_root,
)

PathLike = Union[str, Path]


@dataclass(frozen=True)
class SessionPaths:
    """Directory layout for a single session's temporary files."""

    root: Path
    inputs_dir: Path
    preview_dir: Path
    output_dir: Path
    zip_dir: Path
    marker_file: Path


def is_app_session_dir(path: PathLike) -> bool:
    """Return True only for non-symlink directories created by this app."""
    candidate = Path(path)
    return (
        candidate.is_dir()
        and not candidate.is_symlink()
        and candidate.name.startswith(SESSION_TEMP_PREFIX)
        and (candidate / SESSION_MARKER_FILE).is_file()
    )


def create_session_dir(base_dir: Optional[PathLike] = None) -> SessionPaths:
    """Create a fresh, isolated temporary workspace for one user session."""
    base = Path(base_dir) if base_dir is not None else get_temp_root()
    base.mkdir(parents=True, exist_ok=True)

    root = base / f"{SESSION_TEMP_PREFIX}{uuid.uuid4().hex}"
    root.mkdir(parents=True, exist_ok=False)

    marker = root / SESSION_MARKER_FILE
    marker.write_text("bulk-image-logo-tool\n", encoding="utf-8")

    inputs_dir = root / "inputs"
    preview_dir = root / "preview"
    output_dir = root / "output"
    zip_dir = root / "zip"
    for subdir in (inputs_dir, preview_dir, output_dir, zip_dir):
        subdir.mkdir(parents=True, exist_ok=True)

    return SessionPaths(
        root=root,
        inputs_dir=inputs_dir,
        preview_dir=preview_dir,
        output_dir=output_dir,
        zip_dir=zip_dir,
        marker_file=marker,
    )


def touch_session_dir(session_root: PathLike) -> None:
    """Refresh the marker timestamp so active sessions are not swept as stale."""
    root = Path(session_root)
    if is_app_session_dir(root):
        os.utime(root / SESSION_MARKER_FILE, None)


def clear_directory_contents(folder: PathLike) -> None:
    """Remove all files/subfolders inside ``folder`` while keeping ``folder``."""
    target = Path(folder)
    if not target.is_dir():
        return
    for entry in target.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


def delete_session_dir(session_root: PathLike) -> bool:
    """Delete ``session_root`` only if it was created by this app."""
    root = Path(session_root)
    if not is_app_session_dir(root):
        return False
    shutil.rmtree(root, ignore_errors=False)
    return True


def sweep_stale_sessions(
    base_dir: Optional[PathLike] = None,
    max_age_seconds: float = STALE_SESSION_MAX_AGE_SECONDS,
    exclude: Optional[PathLike] = None,
) -> int:
    """Remove abandoned app session folders older than ``max_age_seconds``.

    Returns the number of deleted folders. Folders lacking both the app prefix
    and marker file are never touched.
    """
    base = Path(base_dir) if base_dir is not None else get_temp_root()
    if not base.is_dir():
        return 0

    exclude_resolved = Path(exclude).resolve() if exclude is not None else None
    now = time.time()
    removed = 0

    for entry in base.iterdir():
        if not is_app_session_dir(entry):
            continue
        if exclude_resolved is not None and entry.resolve() == exclude_resolved:
            continue
        try:
            marker_mtime = (entry / SESSION_MARKER_FILE).stat().st_mtime
        except OSError:
            continue
        if (now - marker_mtime) > max_age_seconds:
            shutil.rmtree(entry, ignore_errors=True)
            if not entry.exists():
                removed += 1

    return removed
