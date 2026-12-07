"""Batch processing: split images into groups of 10 and process them.

Images are processed strictly one after another with ONE shared ``LogoSettings``
instance and ONE shared logo object, so every image gets identical treatment.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, TypeVar

from PIL import Image

from .processor import (
    LogoSettings,
    PathLike,
    ProcessResult,
    add_logo_to_image,
    output_suffix,
)

BATCH_SIZE = 10
SUPPORTED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")

T = TypeVar("T")


@dataclass(frozen=True)
class ImageSource:
    """An input image: where to read it and the name to use for the output."""

    path: Path
    name: str = ""

    def __post_init__(self) -> None:
        path = Path(self.path)
        object.__setattr__(self, "path", path)
        # Only the file name is ever used for output (no directory parts).
        object.__setattr__(self, "name", Path(self.name or path.name).name)


@dataclass
class BatchResult:
    batch_number: int          # 1-based
    results: List[ProcessResult] = field(default_factory=list)

    @property
    def success_count(self) -> int:
        return sum(r.success for r in self.results)

    @property
    def failed_count(self) -> int:
        return len(self.results) - self.success_count


@dataclass
class BatchReport:
    output_dir: Path
    batches: List[BatchResult] = field(default_factory=list)

    @property
    def total_batches(self) -> int:
        return len(self.batches)

    @property
    def results(self) -> List[ProcessResult]:
        return [r for b in self.batches for r in b.results]

    @property
    def success_count(self) -> int:
        return sum(b.success_count for b in self.batches)

    @property
    def failed_count(self) -> int:
        return sum(b.failed_count for b in self.batches)

    @property
    def output_paths(self) -> List[Path]:
        return [r.output_path for r in self.results if r.success and r.output_path]

    @property
    def failures(self) -> List[ProcessResult]:
        return [r for r in self.results if not r.success]


@dataclass(frozen=True)
class ProgressEvent:
    """Sent to the progress callback after every image."""

    batch_number: int
    total_batches: int
    processed: int
    total: int
    success: int
    failed: int
    last_result: ProcessResult


ProgressCallback = Callable[[ProgressEvent], None]


def chunk_into_batches(items: Sequence[T], batch_size: int = BATCH_SIZE) -> List[List[T]]:
    """Split ``items`` into consecutive batches (the last one may be smaller).

    35 items -> batches of 10, 10, 10, 5.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    items = list(items)
    return [items[i : i + batch_size] for i in range(0, len(items), batch_size)]


def unique_output_path(output_dir: PathLike, filename: str) -> Path:
    """Return a path in ``output_dir`` that does not exist yet.

    ``photo.jpg`` -> ``photo.jpg``, then ``photo_1.jpg``, ``photo_2.jpg`` ...
    The suffix is kept when it can be written, otherwise it becomes ``.png``.
    Existing files are never reused, so nothing is ever overwritten.
    """
    output_dir = Path(output_dir)
    name = Path(filename).name
    stem = Path(name).stem or "image"
    suffix = output_suffix(name)

    candidate = output_dir / f"{stem}{suffix}"
    counter = 1
    while candidate.exists():
        candidate = output_dir / f"{stem}_{counter}{suffix}"
        counter += 1
    return candidate


def process_all(
    sources: Iterable[ImageSource],
    logo: Image.Image,
    settings: LogoSettings,
    output_dir: PathLike,
    batch_size: int = BATCH_SIZE,
    progress_callback: Optional[ProgressCallback] = None,
) -> BatchReport:
    """Process every image in batches and return a full report.

    A failing image is recorded and skipped; the remaining images are still
    processed.
    """
    settings.validate()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    source_list = list(sources)
    batches = chunk_into_batches(source_list, batch_size)
    report = BatchReport(output_dir=output_dir)
    total = len(source_list)
    processed = success = failed = 0

    for batch_number, batch in enumerate(batches, start=1):
        batch_result = BatchResult(batch_number)
        report.batches.append(batch_result)

        for source in batch:
            target = unique_output_path(output_dir, source.name)
            result = add_logo_to_image(source.path, logo, settings, target)
            # Report the user-facing name, not the temporary upload path.
            result.source = Path(source.name)
            batch_result.results.append(result)

            processed += 1
            success += result.success
            failed += not result.success
            if progress_callback:
                progress_callback(
                    ProgressEvent(
                        batch_number, len(batches), processed, total,
                        success, failed, result,
                    )
                )
    return report


def build_zip(paths: Iterable[PathLike]) -> bytes:
    """Pack the given files into an in-memory ZIP archive."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in map(Path, paths):
            archive.write(path, arcname=path.name)
    return buffer.getvalue()
