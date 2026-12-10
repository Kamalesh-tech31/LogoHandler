"""Core image-processing logic.

Nothing in this module knows about Streamlit or the file system layout of the
app, so it can be reused from scripts, tests or another UI.

Placement model
---------------
Everything uses image width as the single reference so that the logo and its
padding look proportional and visually equal on all sides across every image
shape:

* logo width   = ``width_percent`` of the image width (aspect ratio preserved)
* x padding    = ``padding_x_percent`` of the image width
* y padding    = ``padding_y_percent`` of the image width
* auto-shrink  = if logo + background box + padding would extend past any edge,
                 the badge is scaled down to fit inside the image without cropping
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, Union

from PIL import Image, ImageOps

from .config import DEFAULT_LIMITS, DEFAULT_QUALITY, MAX_QUALITY, MIN_QUALITY, HostingLimits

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


class ImageLimitError(ValueError):
    """Raised when an input image exceeds configured size or pixel limits."""


@dataclass(frozen=True)
class LogoSettings:
    """Logo placement and output settings.

    The dataclass is frozen on purpose: one instance is shared by every image
    in a run, so no image can ever be processed with different settings.
    """

    position: str = "bottom_right"
    width_percent: float = 15.0          # % of image width
    opacity_percent: float = 85.0        # 0 (invisible) .. 100 (opaque)
    padding_x_percent: float = 3.0       # % of image width
    padding_y_percent: float = 3.0       # % of image width
    background_enabled: bool = False
    background_color: Tuple[int, int, int] = (255, 255, 255)
    background_opacity_percent: float = 80.0
    background_padding_percent: float = 10.0  # % of logo width, around logo
    quality: int = DEFAULT_QUALITY       # 1..100 for JPEG and WebP
    output_as_png: bool = False          # True -> save lossless PNG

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
        if (
            isinstance(self.quality, bool)
            or not isinstance(self.quality, int)
            or not MIN_QUALITY <= self.quality <= MAX_QUALITY
        ):
            raise ValueError(f"quality must be an integer between {MIN_QUALITY} and {MAX_QUALITY}")
        if not isinstance(self.output_as_png, bool):
            raise ValueError("output_as_png must be a bool")


@dataclass
class ProcessResult:
    """Outcome of processing one image."""

    source: Path
    output_path: Optional[Path]
    success: bool
    error: Optional[str] = None
    size: Optional[Tuple[int, int]] = None  # size of the saved image
    shrunk: bool = False                    # True if badge was auto-shrunk to fit


@dataclass(frozen=True)
class BadgePlacement:
    """Exact fitted badge dimensions and top-left canvas coordinates."""

    logo_w: int
    logo_h: int
    bg_pad: int
    badge_w: int
    badge_h: int
    x: int
    y: int
    shrunk: bool


# --------------------------------------------------------------------------
# Logo rendering and positioning
# --------------------------------------------------------------------------

def plan_badge_placement(
    logo_size: Tuple[int, int],
    image_size: Tuple[int, int],
    settings: LogoSettings,
) -> BadgePlacement:
    """Compute fitted logo/badge dimensions and uncropped coordinates.

    Both x and y edge paddings use ``image_width`` as their reference so corner
    margins match visually across landscape, square, and portrait images.
    If the badge plus padding exceeds the available canvas area, the badge is
    scaled down proportionally so it never clips.
    """
    lw, lh = logo_size
    img_w, img_h = image_size
    if lw <= 0 or lh <= 0:
        raise ValueError("logo dimensions must be positive")
    if img_w <= 0 or img_h <= 0:
        raise ValueError("image dimensions must be positive")

    desired_logo_w = max(1, round(img_w * settings.width_percent / 100))
    desired_logo_h = max(1, round(lh * desired_logo_w / lw))
    desired_bg_pad = (
        round(desired_logo_w * settings.background_padding_percent / 100)
        if settings.background_enabled
        else 0
    )
    desired_badge_w = desired_logo_w + 2 * desired_bg_pad
    desired_badge_h = desired_logo_h + 2 * desired_bg_pad

    if settings.position == "center":
        pad_x = 0
        pad_y = 0
        padding_clamped = False
    else:
        raw_pad_x = round(img_w * settings.padding_x_percent / 100)
        raw_pad_y = round(img_w * settings.padding_y_percent / 100)
        pad_x = min(raw_pad_x, max(0, img_w - 1))
        pad_y = min(raw_pad_y, max(0, img_h - 1))
        padding_clamped = (pad_x < raw_pad_x) or (pad_y < raw_pad_y)

    max_badge_w = max(1, img_w - pad_x)
    max_badge_h = max(1, img_h - pad_y)

    if desired_badge_w <= max_badge_w and desired_badge_h <= max_badge_h:
        logo_w = desired_logo_w
        logo_h = desired_logo_h
        bg_pad = desired_bg_pad
        shrunk = padding_clamped
    else:
        shrunk = True
        scale = min(max_badge_w / desired_badge_w, max_badge_h / desired_badge_h)
        logo_w = max(1, int(desired_logo_w * scale))
        logo_h = max(1, round(lh * logo_w / lw))
        bg_pad = (
            round(logo_w * settings.background_padding_percent / 100)
            if settings.background_enabled
            else 0
        )
        while logo_w > 1 and (
            logo_w + 2 * bg_pad > max_badge_w or logo_h + 2 * bg_pad > max_badge_h
        ):
            logo_w -= 1
            logo_h = max(1, round(lh * logo_w / lw))
            bg_pad = (
                round(logo_w * settings.background_padding_percent / 100)
                if settings.background_enabled
                else 0
            )
        if logo_w + 2 * bg_pad > max_badge_w or logo_h + 2 * bg_pad > max_badge_h:
            bg_pad = min(
                bg_pad,
                max(0, (max_badge_w - 1) // 2),
                max(0, (max_badge_h - 1) // 2),
            )
            logo_w = min(logo_w, max(1, max_badge_w - 2 * bg_pad))
            logo_h = min(logo_h, max(1, max_badge_h - 2 * bg_pad))

    badge_w = logo_w + 2 * bg_pad
    badge_h = logo_h + 2 * bg_pad

    pos = settings.position
    if pos == "center":
        x = (img_w - badge_w) // 2
        y = (img_h - badge_h) // 2
    else:
        x = pad_x if pos.endswith("left") else img_w - badge_w - pad_x
        y = pad_y if pos.startswith("top") else img_h - badge_h - pad_y

    return BadgePlacement(
        logo_w=logo_w,
        logo_h=logo_h,
        bg_pad=bg_pad,
        badge_w=badge_w,
        badge_h=badge_h,
        x=max(0, x),
        y=max(0, y),
        shrunk=shrunk,
    )


def _render_badge_for_plan(
    logo: Image.Image,
    plan: BadgePlacement,
    settings: LogoSettings,
) -> Image.Image:
    rgba_logo = logo if logo.mode == "RGBA" else logo.convert("RGBA")
    try:
        resized = rgba_logo.resize((plan.logo_w, plan.logo_h), Image.Resampling.LANCZOS)
    finally:
        if rgba_logo is not logo:
            rgba_logo.close()

    factor = settings.opacity_percent / 100
    alpha = resized.getchannel("A").point(lambda v: round(v * factor))
    resized.putalpha(alpha)

    if not settings.background_enabled:
        return resized

    bg_alpha = round(255 * settings.background_opacity_percent / 100)
    badge = Image.new(
        "RGBA",
        (plan.badge_w, plan.badge_h),
        (*settings.background_color, bg_alpha),
    )
    try:
        badge.alpha_composite(resized, (plan.bg_pad, plan.bg_pad))
    finally:
        resized.close()
    return badge


def render_logo_badge(
    logo: Image.Image,
    image_width: int,
    settings: LogoSettings,
    *,
    image_height: Optional[int] = None,
) -> Image.Image:
    """Return the RGBA overlay (logo plus optional background box)."""
    target_h = image_height if image_height is not None else max(image_width * 100, logo.height * 100)
    plan = plan_badge_placement(logo.size, (image_width, target_h), settings)
    return _render_badge_for_plan(logo, plan, settings)


def compute_position(
    image_size: Tuple[int, int],
    badge_size: Tuple[int, int],
    settings: LogoSettings,
) -> Tuple[int, int]:
    """Top-left pixel where the badge is pasted, for the chosen position."""
    img_w, img_h = image_size
    badge_w, badge_h = badge_size
    pad_x = round(img_w * settings.padding_x_percent / 100)
    pad_y = round(img_w * settings.padding_y_percent / 100)

    pos = settings.position
    if pos == "center":
        x, y = (img_w - badge_w) // 2, (img_h - badge_h) // 2
    else:
        x = pad_x if pos.endswith("left") else img_w - badge_w - pad_x
        y = pad_y if pos.startswith("top") else img_h - badge_h - pad_y
    return max(0, x), max(0, y)


def apply_logo_with_meta(
    image: Image.Image,
    logo: Image.Image,
    settings: LogoSettings,
) -> Tuple[Image.Image, bool]:
    """Composite ``logo`` onto ``image`` and return ``(rgba_image, shrunk)``."""
    settings.validate()
    base = image if image.mode == "RGBA" else image.convert("RGBA")
    plan = plan_badge_placement(logo.size, base.size, settings)
    badge = _render_badge_for_plan(logo, plan, settings)
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    try:
        layer.paste(badge, (plan.x, plan.y))
        composited = Image.alpha_composite(base, layer)
    finally:
        badge.close()
        layer.close()
        if base is not image:
            base.close()
    return composited, plan.shrunk


def apply_logo(
    image: Image.Image, logo: Image.Image, settings: LogoSettings
) -> Image.Image:
    """Composite ``logo`` onto ``image`` and return a new RGBA image."""
    composited, _ = apply_logo_with_meta(image, logo, settings)
    return composited


# --------------------------------------------------------------------------
# File based processing
# --------------------------------------------------------------------------

def output_suffix(name: PathLike, output_as_png: bool = False) -> str:
    """Suffix the output file will use: ``.png`` if lossless PNG requested, else original."""
    if output_as_png:
        return ".png"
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


def _open_upright(
    path: Path,
    limits: HostingLimits = DEFAULT_LIMITS,
) -> Tuple[Image.Image, bool, Optional[bytes], Optional[bytes]]:
    """Validate limits, open an image, load it, and apply EXIF orientation.

    Checks file size and pixel dimensions before decoding image pixels.
    Returns ``(image_rgba, had_alpha, exif_bytes, icc_profile)``.
    """
    byte_size = path.stat().st_size
    if byte_size > limits.max_image_bytes:
        max_mb = limits.max_image_bytes / (1024 * 1024)
        got_mb = byte_size / (1024 * 1024)
        raise ImageLimitError(
            f"File size ({got_mb:.1f} MB) exceeds the {max_mb:.0f} MB limit"
        )

    with Image.open(path) as opened:
        w, h = opened.size
        pixels = w * h
        if pixels > limits.max_image_pixels:
            max_mp = limits.max_image_pixels / 1_000_000
            raise ImageLimitError(
                f"Image dimensions ({w}x{h}, {pixels / 1_000_000:.1f} MP) "
                f"exceed the {max_mp:.0f} MP pixel limit"
            )
        opened.load()
        upright = ImageOps.exif_transpose(opened)

        exif = upright.getexif()
        exif.pop(_EXIF_ORIENTATION_TAG, None)  # pixels are already upright
        exif_bytes = exif.tobytes() if len(exif) else None
        icc = upright.info.get("icc_profile")

        norm = _normalise_mode(upright)
        had_alpha = _has_alpha(norm)
        rgba = norm.convert("RGBA")

        if norm is not upright and norm is not opened:
            norm.close()
        if upright is not opened and upright is not rgba:
            upright.close()

    return rgba, had_alpha, exif_bytes, icc


def _save(
    image_rgba: Image.Image,
    output_path: Path,
    had_alpha: bool,
    exif_bytes: Optional[bytes],
    icc: Optional[bytes],
    settings: LogoSettings,
) -> None:
    fmt = "PNG" if settings.output_as_png else _SUFFIX_TO_FORMAT.get(output_path.suffix.lower(), "PNG")
    extra: dict = {}
    if icc:
        extra["icc_profile"] = icc
    if exif_bytes:
        extra["exif"] = exif_bytes

    if fmt == "JPEG":
        flat = Image.new("RGB", image_rgba.size, (255, 255, 255))
        try:
            flat.paste(image_rgba, mask=image_rgba.getchannel("A"))
            flat.save(
                output_path,
                "JPEG",
                quality=settings.quality,
                optimize=True,
                **extra,
            )
        finally:
            flat.close()
    elif fmt == "WEBP":
        out = image_rgba if had_alpha else image_rgba.convert("RGB")
        try:
            out.save(
                output_path,
                "WEBP",
                quality=settings.quality,
                method=4,
                **extra,
            )
        finally:
            if out is not image_rgba:
                out.close()
    else:  # PNG
        out = image_rgba if had_alpha else image_rgba.convert("RGB")
        try:
            out.save(output_path, "PNG", optimize=True, **extra)
        finally:
            if out is not image_rgba:
                out.close()


def add_logo_to_image(
    image_path: PathLike,
    logo: Image.Image,
    settings: LogoSettings,
    output_path: PathLike,
    limits: HostingLimits = DEFAULT_LIMITS,
) -> ProcessResult:
    """Add ``logo`` to the image at ``image_path`` and save to ``output_path``.

    * The original file is only ever read, never modified; writing to the same
      path as the source is refused.
    * Pixel dimensions are preserved (apart from EXIF orientation rotation).
    * Intermediate PIL buffers are closed immediately after saving so memory
      usage stays flat across batches.
    * Invalid or over-limit images return a failed ``ProcessResult`` without
      leaving partial output files behind.
    """
    settings.validate()
    source = Path(image_path)
    target = Path(output_path)
    if target.resolve() == source.resolve():
        raise ValueError("output_path must differ from image_path; originals are never overwritten")

    image: Optional[Image.Image] = None
    result: Optional[Image.Image] = None
    try:
        image, had_alpha, exif_bytes, icc = _open_upright(source, limits=limits)
        result, shrunk = apply_logo_with_meta(image, logo, settings)
        out_size = result.size
        target.parent.mkdir(parents=True, exist_ok=True)
        _save(result, target, had_alpha, exif_bytes, icc, settings)
        return ProcessResult(source, target, True, size=out_size, shrunk=shrunk)
    except Exception as exc:  # noqa: BLE001 - one bad image must not stop a batch
        target.unlink(missing_ok=True)  # never leave a half-written file
        return ProcessResult(source, None, False, error=_describe_error(exc, limits))
    finally:
        if result is not None:
            result.close()
        if image is not None:
            image.close()


def _describe_error(exc: Exception, limits: HostingLimits = DEFAULT_LIMITS) -> str:
    if isinstance(exc, FileNotFoundError):
        return "File not found"
    if isinstance(exc, ImageLimitError):
        return str(exc)
    if isinstance(exc, Image.UnidentifiedImageError):
        return "Not a valid image file"
    if isinstance(exc, Image.DecompressionBombError):
        max_mp = limits.max_image_pixels / 1_000_000
        return f"Image exceeds the {max_mp:.0f} MP pixel limit"
    return f"{type(exc).__name__}: {exc}"
