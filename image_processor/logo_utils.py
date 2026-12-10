"""Helpers for loading and validating the company logo once and reusing it."""

from __future__ import annotations

import io
from pathlib import Path
from typing import BinaryIO, Union

from PIL import Image, ImageOps

from .config import DEFAULT_LIMITS, HostingLimits

LOGO_FORMATS = {"PNG", "JPEG", "WEBP"}

LogoSource = Union[str, Path, BinaryIO]


class LogoError(ValueError):
    """The selected logo cannot be used."""


def _source_byte_size(source: LogoSource) -> int | None:
    if isinstance(source, (str, Path)):
        return Path(source).stat().st_size
    if hasattr(source, "seekable") and source.seekable():
        pos = source.tell()
        source.seek(0, io.SEEK_END)
        size = source.tell()
        source.seek(pos)
        return size
    return None


def trim_transparent(logo: Image.Image) -> Image.Image:
    """Crop fully transparent margins.

    Logos exported with empty space around them would otherwise sit further
    from the image edge than the padding setting suggests.
    """
    bbox = logo.getchannel("A").getbbox()
    if bbox is None:
        raise LogoError("The logo is completely transparent")
    return logo.crop(bbox)


def load_logo(
    source: LogoSource,
    trim: bool = True,
    limits: HostingLimits = DEFAULT_LIMITS,
) -> Image.Image:
    """Load a PNG / JPEG / WebP logo as an in-memory RGBA image.

    Checks file size and pixel dimensions before decoding pixels so oversized
    uploads are rejected safely. The returned image is fully loaded (no open
    file handle), so the same object can safely be reused for every image.
    """
    try:
        byte_size = _source_byte_size(source)
        if byte_size is not None and byte_size > limits.max_logo_bytes:
            max_mb = limits.max_logo_bytes / (1024 * 1024)
            got_mb = byte_size / (1024 * 1024)
            raise LogoError(
                f"Logo file size ({got_mb:.1f} MB) exceeds the {max_mb:.0f} MB limit"
            )

        with Image.open(source) as opened:
            if opened.format not in limits.allowed_formats:
                raise LogoError("Logo must be a PNG, JPEG or WebP file")
            w, h = opened.size
            if w * h > limits.max_logo_pixels:
                max_mp = limits.max_logo_pixels / 1_000_000
                raise LogoError(
                    f"Logo dimensions ({w}x{h}, {w * h / 1_000_000:.1f} MP) "
                    f"exceed the {max_mp:.0f} MP limit"
                )
            opened.load()
            transposed = ImageOps.exif_transpose(opened)
            try:
                logo = transposed.convert("RGBA")
            finally:
                if transposed is not opened:
                    transposed.close()
    except LogoError:
        raise
    except Image.DecompressionBombError as exc:
        max_mp = limits.max_logo_pixels / 1_000_000
        raise LogoError(
            f"Logo exceeds the {max_mp:.0f} MP pixel limit"
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise LogoError(f"Could not read the logo: {exc}") from exc

    if not trim:
        return logo
    try:
        return trim_transparent(logo)
    finally:
        logo.close()
