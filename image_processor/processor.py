"""Core image-processing logic.

Nothing in this module knows about Streamlit or the file system layout of the
app, so it can be reused from scripts, tests or another UI.

Placement model
---------------
Everything is expressed as a percentage so that the logo looks proportionally
identical on images of different pixel sizes:

* logo width   = ``width_percent`` of the image width (aspect ratio preserved)
* x padding    = ``padding_x_percent`` of the image width
* y padding    = ``padding_y_percent`` of the image height
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, Union

from PIL import Image, ImageOps

PathLike = Union[str, Path]

# Valid position keys and their human readable labels (used by the UI).
POSITION_LABELS = {
    "top_left": "Top left",
    "top_right": "Top right",
    "bottom_left": "Bottom left",
    "bottom_right": "Bottom right",
    "center": "Centre",
}
POSITIONS = tuple(POSITION_LABELS)

# Output formats we write natively. Anything else is saved as PNG.
_SUFFIX_TO_FORMAT = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
}

_EXIF_ORIENTATION_TAG = 0x0112


@dataclass(frozen=True)
class LogoSettings:
    """Logo placement settings.

    The dataclass is frozen on purpose: one instance is shared by every image
    in a run, so no image can ever be processed with different settings.
    """

    position: str = "bottom_right"
    width_percent: float = 15.0          # % of image width
    opacity_percent: float = 85.0        # 0 (invisible) .. 100 (opaque)
    padding_x_percent: float = 3.0       # % of image width
    padding_y_percent: float = 3.0       # % of image height
    background_enabled: bool = False
    background_color: Tuple[int, int, int] = (255, 255, 255)
    background_opacity_percent: float = 80.0
    background_padding_percent: float = 10.0  # % of logo width, around logo

    def validate(self) -> None:
        """Raise ``ValueError`` if any setting is out of range."""
        if self.position not in POSITIONS:
            raise ValueError(
                f"Unknown position {self.position!r}; expected one of {POSITIONS}"
            )
        if not 0 < self.width_percent <= 100:
            raise ValueError("width_percent must be greater than 0 and at most 100")
        for name in (
            "opacity_percent",
            "background_opacity_percent",
        ):
            if not 0 <= getattr(self, name) <= 100:
                raise ValueError(f"{name} must be between 0 and 100")
        for name in (
            "padding_x_percent",
            "padding_y_percent",
            "background_padding_percent",
        ):
            if not 0 <= getattr(self, name) <= 50:
                raise ValueError(f"{name} must be between 0 and 50")
        color = self.background_color
        if len(color) != 3 or any(not 0 <= c <= 255 for c in color):
            raise ValueError("background_color must be an (R, G, B) tuple of 0-255")


@dataclass
class ProcessResult:
    """Outcome of processing one image."""

    source: Path
    output_path: Optional[Path]
    success: bool
    error: Optional[str] = None
    size: Optional[Tuple[int, int]] = None  # size of the saved image


# --------------------------------------------------------------------------
# Logo rendering and positioning
# --------------------------------------------------------------------------

def render_logo_badge(
    logo: Image.Image, image_width: int, settings: LogoSettings
) -> Image.Image:
    """Return the RGBA overlay (logo plus optional background box).

    The logo is resized with LANCZOS so that its width is
    ``settings.width_percent`` of ``image_width``; the height follows from the
    logo's own aspect ratio, so it is never stretched.
    """
    logo = logo.convert("RGBA")
    logo_w = max(1, round(image_width * settings.width_percent / 100))
    logo_h = max(1, round(logo.height * logo_w / logo.width))
    resized = logo.resize((logo_w, logo_h), Image.Resampling.LANCZOS)

    # Opacity: scale the alpha channel so existing transparency is preserved.
    factor = settings.opacity_percent / 100
    alpha = resized.getchannel("A").point(lambda v: round(v * factor))
    resized.putalpha(alpha)

    if not settings.background_enabled:
        return resized

    pad = round(logo_w * settings.background_padding_percent / 100)
    bg_alpha = round(255 * settings.background_opacity_percent / 100)
    badge = Image.new(
        "RGBA",
        (logo_w + 2 * pad, logo_h + 2 * pad),
        (*settings.background_color, bg_alpha),
    )
    badge.alpha_composite(resized, (pad, pad))
    return badge


def compute_position(
    image_size: Tuple[int, int],
    badge_size: Tuple[int, int],
    settings: LogoSettings,
) -> Tuple[int, int]:
    """Top-left pixel where the badge is pasted, for the chosen position."""
    img_w, img_h = image_size
    badge_w, badge_h = badge_size
    pad_x = round(img_w * settings.padding_x_percent / 100)
    pad_y = round(img_h * settings.padding_y_percent / 100)

    pos = settings.position
    if pos == "center":
        x, y = (img_w - badge_w) // 2, (img_h - badge_h) // 2
    else:
        x = pad_x if pos.endswith("left") else img_w - badge_w - pad_x
        y = pad_y if pos.startswith("top") else img_h - badge_h - pad_y
    return max(0, x), max(0, y)


def apply_logo(
    image: Image.Image, logo: Image.Image, settings: LogoSettings
) -> Image.Image:
    """Composite ``logo`` onto ``image`` and return a new RGBA image."""
    settings.validate()
    base = image.convert("RGBA")
    badge = render_logo_badge(logo, base.width, settings)
    x, y = compute_position(base.size, badge.size, settings)

    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    layer.paste(badge, (x, y))  # no mask: copy RGBA exactly, clipped to canvas
    return Image.alpha_composite(base, layer)


# --------------------------------------------------------------------------
# File based processing
# --------------------------------------------------------------------------

def output_suffix(name: PathLike) -> str:
    """Suffix the output file will use: the original one when we can write it."""
    suffix = Path(name).suffix.lower()
    return suffix if suffix in _SUFFIX_TO_FORMAT else ".png"


def _normalise_mode(img: Image.Image) -> Image.Image:
    """Bring unusual modes (16-bit greyscale etc.) into something RGBA-safe."""
    if img.mode in ("I;16", "I;16L", "I;16B", "I;16N"):
        return img.point(lambda v: v * (1 / 256)).convert("L")
    return img


def _has_alpha(img: Image.Image) -> bool:
    return "A" in img.getbands() or (
        img.mode == "P" and "transparency" in img.info
    )


def _open_upright(path: Path) -> Tuple[Image.Image, bool, Optional[Image.Exif], Optional[bytes]]:
    """Open an image, fully load it and apply EXIF orientation.

    Returns (image, had_alpha, exif, icc_profile).
    """
    with Image.open(path) as opened:
        opened.load()
        upright = ImageOps.exif_transpose(opened)
    upright = _normalise_mode(upright)
    had_alpha = _has_alpha(upright)
    exif = upright.getexif()
    exif.pop(_EXIF_ORIENTATION_TAG, None)  # pixels are already upright
    icc = upright.info.get("icc_profile")
    return upright.convert("RGBA"), had_alpha, (exif if len(exif) else None), icc


def _save(
    image_rgba: Image.Image,
    output_path: Path,
    had_alpha: bool,
    exif: Optional[Image.Exif],
    icc: Optional[bytes],
) -> None:
    fmt = _SUFFIX_TO_FORMAT.get(output_path.suffix.lower(), "PNG")
    extra: dict = {}
    if icc:
        extra["icc_profile"] = icc

    if fmt == "JPEG":
        # JPEG has no alpha: flatten onto white (only matters if the input had
        # transparency, e.g. a fallback conversion).
        flat = Image.new("RGB", image_rgba.size, (255, 255, 255))
        flat.paste(image_rgba, mask=image_rgba.getchannel("A"))
        if exif:
            extra["exif"] = exif
        flat.save(output_path, "JPEG", quality=95, optimize=True, **extra)
    elif fmt == "WEBP":
        out = image_rgba if had_alpha else image_rgba.convert("RGB")
        if exif:
            extra["exif"] = exif
        out.save(output_path, "WEBP", quality=95, method=4, **extra)
    else:  # PNG
        out = image_rgba if had_alpha else image_rgba.convert("RGB")
        out.save(output_path, "PNG", optimize=True, **extra)


def add_logo_to_image(
    image_path: PathLike,
    logo: Image.Image,
    settings: LogoSettings,
    output_path: PathLike,
) -> ProcessResult:
    """Add ``logo`` to the image at ``image_path`` and save to ``output_path``.

    * The original file is only ever read, never modified; writing to the same
      path as the source is refused.
    * Pixel dimensions are preserved (apart from the EXIF rotation that makes
      the picture upright).
    * Invalid or corrupted images do not raise: a ``ProcessResult`` with
      ``success=False`` and an error message is returned, and no partial output
      file is left behind.

    Raises ``ValueError`` for programming errors (bad settings, or an output
    path equal to the input path).
    """
    settings.validate()
    source = Path(image_path)
    target = Path(output_path)
    if target.resolve() == source.resolve():
        raise ValueError("output_path must differ from image_path; originals are never overwritten")

    try:
        image, had_alpha, exif, icc = _open_upright(source)
        result = apply_logo(image, logo, settings)
        target.parent.mkdir(parents=True, exist_ok=True)
        _save(result, target, had_alpha, exif, icc)
        return ProcessResult(source, target, True, size=result.size)
    except Exception as exc:  # noqa: BLE001 - one bad image must not stop a batch
        target.unlink(missing_ok=True)  # never leave a half-written file
        return ProcessResult(source, None, False, error=_describe_error(exc))


def _describe_error(exc: Exception) -> str:
    if isinstance(exc, FileNotFoundError):
        return "File not found"
    if isinstance(exc, Image.UnidentifiedImageError):
        return "Not a valid image file"
    if isinstance(exc, Image.DecompressionBombError):
        return "Image is too large to process safely"
    return f"{type(exc).__name__}: {exc}"
