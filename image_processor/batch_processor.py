"""Batch processing: split images into groups and stream outputs straight to disk.

Images are processed strictly one after another with ONE shared ``LogoSettings``
instance and ONE shared logo object, saving each result directly to disk without
retaining processed images in memory.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, TypeVar

from PIL import Image

from .config import ALLOWED_EXTENSIONS, DEFAULT_BATCH_SIZE, DEFAULT_LIMITS, HostingLimits
from .processor import (
    LogoSettings,
    PathLike,
    ProcessResult,
    add_logo_to_image,
    output_suffix,
)

BATCH_SIZE = DEFAULT_BATCH_SIZE
SUPPORTED_EXTENSIONS = ALLOWED_EXTENSIONS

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
    def total_count(self) -> int:
        return len(self.results)

    @property
    def success_count(self) -> int:
        return sum(b.success_count for b in self.batches)

    @property
    def failed_count(self) -> int:
        return sum(b.failed_count for b in self.batches)

    @property
    def shrunk_count(self) -> int:
        return sum(1 for r in self.results if r.success and r.shrunk)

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
    """Split ``items`` into consecutive batches (the last one may be smaller)."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    items = list(items)
    return [items[i : i + batch_size] for i in range(0, len(items), batch_size)]


def unique_output_path(
    output_dir: PathLike,
    filename: str,
    *,
    output_as_png: bool = False,
) -> Path:
    """Return a path in ``output_dir`` that does not exist yet.

    ``photo.jpg`` -> ``photo.jpg`` (or ``photo.png`` when ``output_as_png`` is True),
    then ``photo_1.jpg``, ``photo_2.jpg`` ...
    Existing files are never reused, so nothing is ever overwritten.
    """
    output_dir = Path(output_dir)
    name = Path(filename).name
    stem = Path(name).stem or "image"
    suffix = output_suffix(name, output_as_png=output_as_png)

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
    limits: HostingLimits = DEFAULT_LIMITS,
) -> BatchReport:
    """Process every image one at a time and save directly to ``output_dir``.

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
            target = unique_output_path(
                output_dir, source.name, output_as_png=settings.output_as_png
            )
            result = add_logo_to_image(
                source.path, logo, settings, target, limits=limits
            )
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
    """Pack the given files into an in-memory ZIP archive (for small helpers/tests)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in map(Path, paths):
            archive.write(path, arcname=path.name)
    return buffer.getvalue()


def build_zip_file(paths: Iterable[PathLike], zip_path: PathLike) -> Path:
    """Stream the given files directly into a ZIP archive on disk.

    Never buffers all images in an in-memory ``BytesIO``.
    """
    target = Path(zip_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_target = target.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(tmp_target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in map(Path, paths):
                if path.is_file():
                    archive.write(path, arcname=path.name)
        tmp_target.replace(target)
    except Exception:
        tmp_target.unlink(missing_ok=True)
        raise
    return target
