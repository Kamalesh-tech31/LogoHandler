"""Centralized hosting, validation, and processing limits for the app.

All limits live here so public-hosting constraints are easy to adjust in one place.
Keep ``.streamlit/config.toml`` ``server.maxUploadSize`` aligned with
``MAX_IMAGE_SIZE_MB``.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import FrozenSet, Tuple

# Supported image types
ALLOWED_IMAGE_TYPES: Tuple[str, ...] = ("jpg", "jpeg", "png", "webp")
ALLOWED_LOGO_TYPES: Tuple[str, ...] = ("png", "jpg", "jpeg", "webp")
ALLOWED_EXTENSIONS: Tuple[str, ...] = tuple(f".{ext}" for ext in ALLOWED_IMAGE_TYPES)
ALLOWED_FORMATS: FrozenSet[str] = frozenset({"JPEG", "PNG", "WEBP"})

# Batch & pagination settings
MIN_BATCH_SIZE: int = 5
MAX_BATCH_SIZE: int = 25
DEFAULT_BATCH_SIZE: int = 10
PREVIEW_COUNT: int = 5
PREVIEW_THUMB_MAX_SIDE: int = 800
DOWNLOADS_PER_PAGE: int = 5

# Upload & memory-protection limits
MAX_IMAGE_SIZE_MB: int = 20
MAX_IMAGE_SIZE_BYTES: int = MAX_IMAGE_SIZE_MB * 1024 * 1024
MAX_IMAGE_PIXELS: int = 40_000_000  # 40 MP

MAX_LOGO_SIZE_MB: int = 5
MAX_LOGO_SIZE_BYTES: int = MAX_LOGO_SIZE_MB * 1024 * 1024
MAX_LOGO_PIXELS: int = 40_000_000   # 40 MP

MAX_TOTAL_FILES: int = 200
MAX_TOTAL_SIZE_MB: int = 1000
MAX_TOTAL_SIZE_BYTES: int = MAX_TOTAL_SIZE_MB * 1024 * 1024

# Output quality defaults
DEFAULT_QUALITY: int = 95
MIN_QUALITY: int = 1
MAX_QUALITY: int = 100

# Isolated session temp storage & stale-folder cleanup
SESSION_TEMP_PREFIX: str = "bulk_logo_session_"
SESSION_MARKER_FILE: str = ".bulk_logo_tool_session"
TEMP_SUBDIR_NAME: str = "bulk_logo_tool_sessions"
STALE_SESSION_MAX_AGE_HOURS: float = 4.0
STALE_SESSION_MAX_AGE_SECONDS: float = STALE_SESSION_MAX_AGE_HOURS * 3600.0


def get_temp_root() -> Path:
    """Return the root folder holding per-session temporary directories."""
    override = os.environ.get("BULK_LOGO_TEMP_ROOT")
    if override:
        return Path(override)
    return Path(tempfile.gettempdir()) / TEMP_SUBDIR_NAME


@dataclass(frozen=True)
class HostingLimits:
    """Immutable bundle of hosting and validation limits."""

    min_batch_size: int = MIN_BATCH_SIZE
    max_batch_size: int = MAX_BATCH_SIZE
    default_batch_size: int = DEFAULT_BATCH_SIZE
    max_image_bytes: int = MAX_IMAGE_SIZE_BYTES
    max_image_pixels: int = MAX_IMAGE_PIXELS
    max_logo_bytes: int = MAX_LOGO_SIZE_BYTES
    max_logo_pixels: int = MAX_LOGO_PIXELS
    max_total_files: int = MAX_TOTAL_FILES
    max_total_bytes: int = MAX_TOTAL_SIZE_BYTES
    allowed_extensions: Tuple[str, ...] = ALLOWED_EXTENSIONS
    allowed_formats: FrozenSet[str] = ALLOWED_FORMATS
    preview_count: int = PREVIEW_COUNT
    downloads_per_page: int = DOWNLOADS_PER_PAGE
    stale_session_max_age_seconds: float = STALE_SESSION_MAX_AGE_SECONDS

    def max_files_for_batch(self, chosen_batch_size: int) -> int:
        return max(self.min_batch_size, min(self.max_batch_size, int(chosen_batch_size)))


DEFAULT_LIMITS = HostingLimits()
