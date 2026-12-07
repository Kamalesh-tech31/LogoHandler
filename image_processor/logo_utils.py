"""Helpers for loading the company logo once and reusing it."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Union

from PIL import Image, ImageOps

LOGO_FORMATS = {"PNG", "JPEG", "WEBP"}

LogoSource = Union[str, Path, BinaryIO]


class LogoError(ValueError):
    """The selected logo cannot be used."""


def trim_transparent(logo: Image.Image) -> Image.Image:
    """Crop fully transparent margins.

    Logos exported with empty space around them would otherwise sit further
    from the image edge than the padding setting suggests.
    """
    bbox = logo.getchannel("A").getbbox()
    if bbox is None:
        raise LogoError("The logo is completely transparent")
    return logo.crop(bbox)


def load_logo(source: LogoSource, trim: bool = True) -> Image.Image:
    """Load a PNG / JPEG / WebP logo as an in-memory RGBA image.

    The returned image is fully loaded (no open file handle), so the same
    object can safely be reused for every product image.
    """
    try:
        with Image.open(source) as opened:
            if opened.format not in LOGO_FORMATS:
                raise LogoError("Logo must be a PNG, JPEG or WebP file")
            opened.load()
            logo = ImageOps.exif_transpose(opened).convert("RGBA")
    except LogoError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise LogoError(f"Could not read the logo: {exc}") from exc

    return trim_transparent(logo) if trim else logo
