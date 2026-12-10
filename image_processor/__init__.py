"""Bulk logo placement: reusable image-processing package."""

from . import config
from .batch_processor import (
    BATCH_SIZE,
    SUPPORTED_EXTENSIONS,
    BatchReport,
    BatchResult,
    ImageSource,
    ProgressEvent,
    build_zip,
    build_zip_file,
    chunk_into_batches,
    process_all,
    unique_output_path,
)
from .config import DEFAULT_LIMITS, HostingLimits
from .logo_utils import LogoError, load_logo, trim_transparent
from .processor import (
    POSITION_LABELS,
    POSITIONS,
    BadgePlacement,
    ImageLimitError,
    LogoSettings,
    ProcessResult,
    add_logo_to_image,
    apply_logo,
    apply_logo_with_meta,
    plan_badge_placement,
)
from .session_storage import (
    SessionPaths,
    clear_directory_contents,
    create_session_dir,
    delete_session_dir,
    is_app_session_dir,
    sweep_stale_sessions,
    touch_session_dir,
)
from .validation import validate_upload

__all__ = [
    "BATCH_SIZE",
    "DEFAULT_LIMITS",
    "SUPPORTED_EXTENSIONS",
    "POSITION_LABELS",
    "POSITIONS",
    "BadgePlacement",
    "BatchReport",
    "BatchResult",
    "HostingLimits",
    "ImageLimitError",
    "ImageSource",
    "LogoError",
    "LogoSettings",
    "ProcessResult",
    "ProgressEvent",
    "SessionPaths",
    "add_logo_to_image",
    "apply_logo",
    "apply_logo_with_meta",
    "build_zip",
    "build_zip_file",
    "chunk_into_batches",
    "clear_directory_contents",
    "config",
    "create_session_dir",
    "delete_session_dir",
    "is_app_session_dir",
    "load_logo",
    "plan_badge_placement",
    "process_all",
    "sweep_stale_sessions",
    "touch_session_dir",
    "trim_transparent",
    "unique_output_path",
    "validate_upload",
]
