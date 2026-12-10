"""Pre-load validation helpers for uploaded image files."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Optional

from PIL import Image

from .config import DEFAULT_LIMITS, HostingLimits


def format_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def format_mp(pixels: int) -> str:
    return f"{pixels / 1_000_000:.1f} MP"


def validate_upload(
    filename: str,
    size_bytes: int,
    stream: BinaryIO,
    limits: HostingLimits = DEFAULT_LIMITS,
) -> Optional[str]:
    """Validate extension, byte size, format, and dimensions before decoding pixels.

    Returns ``None`` if valid (or if the payload is unreadable bytes within the
    byte limit so batch processing can report it in the failed-images table).
    Returns a human-readable rejection reason when a hosting limit is exceeded.
    """
    suffix = Path(filename).suffix.lower()
    if suffix not in limits.allowed_extensions:
        allowed = ", ".join(ext.lstrip(".") for ext in limits.allowed_extensions)
        return (
            f"Rejected '{Path(filename).name}': unsupported file type "
            f"'{suffix or '(none)'}' (allowed: {allowed})."
        )

    if size_bytes > limits.max_image_bytes:
        max_mb = limits.max_image_bytes // (1024 * 1024)
        return (
            f"Rejected '{Path(filename).name}': file size ({format_mb(size_bytes)}) "
            f"exceeds the {max_mb} MB limit."
        )

    pos = stream.tell()
    try:
        stream.seek(0)
        with Image.open(stream) as probe:
            fmt = probe.format
            width, height = probe.size
    except Image.DecompressionBombError:
        max_mp = limits.max_image_pixels // 1_000_000
        return (
            f"Rejected '{Path(filename).name}': image dimensions exceed the "
            f"{max_mp} MP pixel limit."
        )
    except Exception:  # noqa: BLE001 - let batch processor record corrupt files as failed
        return None
    finally:
        try:
            stream.seek(pos)
        except Exception:  # noqa: BLE001
            pass

    if fmt not in limits.allowed_formats:
        return (
            f"Rejected '{Path(filename).name}': unsupported image format "
            f"'{fmt}' (allowed: JPEG, PNG, WEBP)."
        )

    pixels = width * height
    if pixels > limits.max_image_pixels:
        max_mp = limits.max_image_pixels // 1_000_000
        return (
            f"Rejected '{Path(filename).name}': dimensions {width}x{height} "
            f"({format_mp(pixels)}) exceed the {max_mp} MP pixel limit."
        )

    return None
