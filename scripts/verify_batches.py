"""End-to-end check using the real pipeline (no UI).

Creates a sample logo and sample product images of mixed shapes, processes
10 images (1 batch) and 25 images (10 + 10 + 5), and checks that the logo has
the same relative size and position on every output image.

Run from the project root:   python scripts/verify_batches.py
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops, ImageDraw  # noqa: E402

from image_processor import ImageSource, LogoSettings, load_logo, process_all  # noqa: E402

SAMPLES = ROOT / "sample_images"
SIZES = [(1200, 800), (800, 1200), (1000, 1000), (1600, 900), (700, 900)]


def make_logo(path: Path) -> None:
    """Transparent-background logo: orange rounded badge with a white bar."""
    logo = Image.new("RGBA", (600, 220), (0, 0, 0, 0))
    draw = ImageDraw.Draw(logo)
    draw.rounded_rectangle((10, 10, 590, 210), radius=40, fill=(230, 90, 20, 255))
    draw.rectangle((60, 90, 540, 130), fill=(255, 255, 255, 255))
    logo.save(path)


def make_products(folder: Path, count: int) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(count):
        size = SIZES[i % len(SIZES)]
        img = Image.new("RGB", size, (40 + i * 8 % 160, 90, 140))
        ImageDraw.Draw(img).ellipse(
            (size[0] * 0.2, size[1] * 0.2, size[0] * 0.8, size[1] * 0.8), fill=(240, 240, 235)
        )
        path = folder / f"product_{i + 1:02d}.png"   # PNG: lossless, exact diffing
        img.save(path)
        paths.append(path)
    return paths


def relative_box(original: Path, output: Path):
    with Image.open(original) as a, Image.open(output) as b:
        box = ImageChops.difference(a.convert("RGB"), b.convert("RGB")).getbbox()
        w, h = a.size
    return box[0] / w, box[1] / w, box[2] / w, (h - box[3]) / w, (w, h)


def run(count: int, logo, settings) -> None:
    folder = SAMPLES / f"{count}_images"
    out = SAMPLES / f"{count}_output"
    for d in (folder, out):
        shutil.rmtree(d, ignore_errors=True)
    products = make_products(folder, count)
    sources = [ImageSource(p) for p in products]

    seen = []
    report = process_all(sources, logo, settings, out, progress_callback=seen.append)

    sizes = [len(b.results) for b in report.batches]
    print(f"\n{count} images -> {report.total_batches} batch(es): {sizes}; "
          f"success={report.success_count} failed={report.failed_count}")

    # Compare logo width and distance from the right/bottom edge relative to image width.
    widths, rights, bottoms = [], [], []
    for src, res in zip(products, report.results):
        l, t, r, bottom_over_w, (w, h) = relative_box(src, res.output_path)
        widths.append(r - l)
        rights.append(1 - r)
        bottoms.append(bottom_over_w)
    for name, values in (("logo width / image width", widths),
                         ("right padding / image width", rights),
                         ("bottom padding / image width", bottoms)):
        print(f"  {name}: min={min(values):.4f} max={max(values):.4f}")
    # Rounding to whole pixels allows at most ~1.5 px of difference.
    assert max(widths) - min(widths) < 0.003, "logo size is not consistent"
    assert max(rights) - min(rights) < 0.003, "horizontal position is not consistent"
    assert max(bottoms) - min(bottoms) < 0.003, "vertical position is not consistent"
    assert report.failed_count == 0


if __name__ == "__main__":
    SAMPLES.mkdir(exist_ok=True)
    logo_path = SAMPLES / "sample_logo.png"
    make_logo(logo_path)
    shared_logo = load_logo(logo_path)
    run(10, shared_logo, LogoSettings())
    run(25, shared_logo, LogoSettings())
    print("\nOK: same logo size and position on every image. "
          f"Look at the results in {SAMPLES}")
