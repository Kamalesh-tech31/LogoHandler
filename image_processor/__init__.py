"""Bulk logo placement: reusable image-processing package."""

from .batch_processor import (
    BATCH_SIZE,
    SUPPORTED_EXTENSIONS,
    BatchReport,
    BatchResult,
    ImageSource,
    ProgressEvent,
    build_zip,
    chunk_into_batches,
    process_all,
    unique_output_path,
)
from .logo_utils import LogoError, load_logo, trim_transparent
from .processor import (
    POSITION_LABELS,
    POSITIONS,
    LogoSettings,
    ProcessResult,
    add_logo_to_image,
    apply_logo,
)

__all__ = [
    "BATCH_SIZE",
    "SUPPORTED_EXTENSIONS",
    "POSITION_LABELS",
    "POSITIONS",
    "BatchReport",
    "BatchResult",
    "ImageSource",
    "LogoError",
    "LogoSettings",
    "ProcessResult",
    "ProgressEvent",
    "add_logo_to_image",
    "apply_logo",
    "build_zip",
    "chunk_into_batches",
    "load_logo",
    "process_all",
    "trim_transparent",
    "unique_output_path",
]
