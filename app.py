"""Streamlit user interface for the public-hosted Bulk Product Image Logo Tool.

Run with:  streamlit run app.py

All image work happens in the ``image_processor`` package; this file only
manages the session UI, previews, progress display, and disk-backed downloads.
"""

from __future__ import annotations

import hashlib
import math
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Tuple

import streamlit as st
from PIL import Image, ImageOps

from image_processor import (
    DEFAULT_LIMITS,
    POSITION_LABELS,
    POSITIONS,
    BatchReport,
    ImageSource,
    LogoError,
    LogoSettings,
    ProgressEvent,
    SessionPaths,
    apply_logo_with_meta,
    build_zip_file,
    chunk_into_batches,
    clear_directory_contents,
    config,
    create_session_dir,
    delete_session_dir,
    load_logo,
    process_all,
    sweep_stale_sessions,
    touch_session_dir,
    validate_upload,
)

st.set_page_config(page_title="Bulk Logo Tool", layout="wide")

LIVE_PREVIEW_MAX_SIDE = 1000


# --------------------------------------------------------------------------
# Session temp workspace & startup sweep
# --------------------------------------------------------------------------

@st.cache_resource
def _startup_sweep_done() -> bool:
    """Sweep stale app-created session folders once when the server boots."""
    sweep_stale_sessions(max_age_seconds=DEFAULT_LIMITS.stale_session_max_age_seconds)
    return True


def _ensure_session_paths() -> SessionPaths:
    _startup_sweep_done()
    paths: Optional[SessionPaths] = st.session_state.get("session_paths")
    if paths is None or not paths.root.is_dir():
        sweep_stale_sessions(max_age_seconds=DEFAULT_LIMITS.stale_session_max_age_seconds)
        paths = create_session_dir()
        st.session_state["session_paths"] = paths
    else:
        touch_session_dir(paths.root)
    return paths


def _clear_preview_samples() -> None:
    samples = st.session_state.pop("preview_samples", None)
    if samples:
        for _, img, _ in samples:
            if img is not None:
                img.close()


def _reset_batch_state() -> None:
    _clear_preview_samples()
    gen = st.session_state.get("uploader_generation", 0)
    st.session_state.pop(f"image_files_{gen}", None)
    st.session_state["uploader_generation"] = gen + 1
    for key in (
        "session_paths",
        "staged_sources",
        "batch_files_signature",
        "batch_index",
        "batch_size_locked",
        "batch_stats",
        "batch_failures",
        "rejection_messages",
        "preview_changed_notice",
        "report",
        "report_signature",
        "report_run_id",
        "zip_path",
    ):
        st.session_state.pop(key, None)


def _reset_batches_keep_session(session_paths: SessionPaths) -> None:
    """Clear staged inputs, outputs, previews, and batch progress inside current session."""
    _clear_preview_samples()
    clear_directory_contents(session_paths.inputs_dir)
    clear_directory_contents(session_paths.preview_dir)
    clear_directory_contents(session_paths.output_dir)
    clear_directory_contents(session_paths.zip_dir)
    for key in (
        "staged_sources",
        "batch_files_signature",
        "batch_index",
        "batch_size_locked",
        "batch_stats",
        "batch_failures",
        "rejection_messages",
        "preview_changed_notice",
        "report",
        "report_signature",
        "report_run_id",
        "zip_path",
    ):
        st.session_state.pop(key, None)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def hex_to_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _mime_for_path(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        return "image/jpeg"
    if suffix == ".webp":
        return "image/webp"
    return "image/png"


def _settings_signature(settings: LogoSettings) -> Tuple[Any, ...]:
    return (
        settings.position,
        settings.width_percent,
        settings.opacity_percent,
        settings.padding_x_percent,
        settings.padding_y_percent,
        settings.background_enabled,
        settings.background_color,
        settings.background_opacity_percent,
        settings.background_padding_percent,
        settings.quality,
        settings.output_as_png,
    )


def _compute_signature(
    logo_sig: Optional[Tuple[str, bool]],
    settings: LogoSettings,
    files_sig: Tuple[Tuple[str, int, int], ...],
) -> Tuple[Any, ...]:
    return (logo_sig, _settings_signature(settings), files_sig)


def _load_session_logo(uploaded: Any, trim: bool) -> Optional[Tuple[Image.Image, Tuple[str, bool]]]:
    """Decode and validate the logo once per session (not cached globally)."""
    if uploaded is None:
        st.session_state.pop("logo_cache", None)
        return None

    limits = DEFAULT_LIMITS
    if uploaded.size > limits.max_logo_bytes:
        max_mb = limits.max_logo_bytes // (1024 * 1024)
        got_mb = uploaded.size / (1024 * 1024)
        st.error(
            f"Logo file size ({got_mb:.1f} MB) exceeds the {max_mb} MB limit."
        )
        st.session_state.pop("logo_cache", None)
        return None

    raw = uploaded.getvalue()
    digest = hashlib.sha256(raw).hexdigest()
    sig = (digest, trim)

    cached = st.session_state.get("logo_cache")
    if cached is not None and cached[0] == sig:
        return cached[1], sig

    try:
        uploaded.seek(0)
        logo = load_logo(uploaded, trim=trim, limits=limits)
    except LogoError as exc:
        st.error(str(exc))
        st.session_state.pop("logo_cache", None)
        return None

    st.session_state["logo_cache"] = (sig, logo)
    return logo, sig


def _stage_uploads_to_disk(
    files: list,
    session_paths: SessionPaths,
) -> None:
    """Validate limits, stream all valid uploads to disk, and release uploader memory."""
    limits = DEFAULT_LIMITS
    had_preview = st.session_state.get("preview_samples") is not None
    _reset_batches_keep_session(session_paths)
    if had_preview:
        st.session_state["preview_changed_notice"] = True

    rejections: List[str] = []
    staged: List[ImageSource] = []
    total_bytes = 0
    over_file_limit = 0
    over_size_limit = 0

    for idx, uploaded in enumerate(files):
        display_name = Path(uploaded.name).name
        error = validate_upload(display_name, uploaded.size, uploaded, limits=limits)
        if error is not None:
            rejections.append(error)
            continue

        if len(staged) >= limits.max_total_files:
            over_file_limit += 1
            continue

        if total_bytes + uploaded.size > limits.max_total_bytes:
            over_size_limit += 1
            continue

        temp_path = session_paths.inputs_dir / f"{idx:05d}_{display_name}"
        uploaded.seek(0)
        with temp_path.open("wb") as out_fh:
            shutil.copyfileobj(uploaded, out_fh, length=1024 * 1024)
        total_bytes += uploaded.size
        staged.append(ImageSource(temp_path, display_name))

    if over_file_limit:
        rejections.append(
            f"Skipped {over_file_limit} file(s): exceeds the {limits.max_total_files} max total files limit."
        )
    if over_size_limit:
        max_total_mb = limits.max_total_bytes // (1024 * 1024)
        rejections.append(
            f"Skipped {over_size_limit} file(s): exceeds the {max_total_mb} MB max total upload size limit."
        )

    st.session_state["rejection_messages"] = rejections
    st.session_state["staged_sources"] = staged
    st.session_state["batch_index"] = 0
    st.session_state["batch_files_signature"] = tuple(
        (s.name, s.path.stat().st_size, idx) for idx, s in enumerate(staged)
    )

    # Clear the uploader key so Streamlit drops UploadedFile buffers from RAM.
    gen = st.session_state.get("uploader_generation", 0)
    st.session_state.pop(f"image_files_{gen}", None)
    st.session_state["uploader_generation"] = gen + 1


def _render_reduced_disk_images(paths: List[Path], caption_prefix: str = "") -> None:
    """Open output images one at a time from disk and display at reduced size."""
    cols = st.columns(min(len(paths), config.PREVIEW_COUNT) or 1)
    for idx, path in enumerate(paths):
        with cols[idx % len(cols)]:
            try:
                with Image.open(path) as opened:
                    opened.load()
                    thumb = ImageOps.exif_transpose(opened).convert("RGB")
                try:
                    thumb.thumbnail(
                        (config.PREVIEW_THUMB_MAX_SIDE, config.PREVIEW_THUMB_MAX_SIDE),
                        Image.Resampling.LANCZOS,
                    )
                    caption = f"{caption_prefix}{path.name}" if caption_prefix else path.name
                    st.image(thumb, caption=caption)
                finally:
                    thumb.close()
            except Exception:  # noqa: BLE001
                st.caption(f"{path.name}: preview unavailable")


# --------------------------------------------------------------------------
# UI sections
# --------------------------------------------------------------------------

def sidebar_settings() -> Tuple[LogoSettings, bool, int]:
    """Draw batch and placement settings in the sidebar."""
    limits = DEFAULT_LIMITS
    defaults = LogoSettings()

    with st.sidebar:
        st.header("Batch settings")
        batch_locked = bool(st.session_state.get("batch_size_locked", False))
        batch_size = st.slider(
            "Batch size (max images per run)",
            limits.min_batch_size,
            limits.max_batch_size,
            limits.default_batch_size,
            disabled=batch_locked,
            help=(
                "Batches provide progress updates and preview/review checkpoints "
                "while keeping server memory bounded. Locked once the first batch is processed."
            ),
        )

        st.divider()
        st.header("Logo placement")
        position = st.selectbox(
            "Position",
            POSITIONS,
            index=POSITIONS.index(defaults.position),
            format_func=POSITION_LABELS.get,
        )
        width = st.slider(
            "Logo size (% of image width)", 1, 100, int(defaults.width_percent)
        )
        opacity = st.slider(
            "Logo opacity (%)", 0, 100, int(defaults.opacity_percent)
        )
        pad_x = st.slider(
            "Horizontal padding (% of image width)",
            0.0,
            25.0,
            defaults.padding_x_percent,
            0.5,
            disabled=position == "center",
        )
        pad_y = st.slider(
            "Vertical padding (% of image width)",
            0.0,
            25.0,
            defaults.padding_y_percent,
            0.5,
            disabled=position == "center",
            help="Measured as a percentage of image width so side and top/bottom padding stay visually equal.",
        )

        use_bg = st.checkbox("Add a background behind the logo")
        bg_color = defaults.background_color
        bg_opacity = defaults.background_opacity_percent
        bg_pad = defaults.background_padding_percent
        if use_bg:
            bg_color = hex_to_rgb(st.color_picker("Background colour", "#FFFFFF"))
            bg_opacity = st.slider(
                "Background opacity (%)", 0, 100, int(defaults.background_opacity_percent)
            )
            bg_pad = st.slider(
                "Background margin (% of logo width)",
                0,
                50,
                int(defaults.background_padding_percent),
            )

        st.divider()
        st.header("Output quality")
        output_as_png = st.checkbox(
            "Output as PNG (lossless)",
            value=defaults.output_as_png,
        )
        quality = st.slider(
            "JPEG / WebP quality",
            config.MIN_QUALITY,
            config.MAX_QUALITY,
            defaults.quality,
            disabled=output_as_png,
        )
        st.caption(
            "Quality vs file size: JPEG/WebP quality 95 keeps sharp detail in much smaller files; "
            "lower values shrink files further with minor compression artifacts. Lossless PNG avoids "
            "re-compression artifacts and preserves transparency, but creates much larger files."
        )

        st.divider()
        trim = st.checkbox(
            "Trim empty margins around the logo",
            value=True,
            help="Ignores transparent space inside the logo file so padding is measured from the visible logo.",
        )

    settings = LogoSettings(
        position=position,
        width_percent=width,
        opacity_percent=opacity,
        padding_x_percent=pad_x,
        padding_y_percent=pad_y,
        background_enabled=use_bg,
        background_color=bg_color,
        background_opacity_percent=bg_opacity,
        background_padding_percent=bg_pad,
        quality=quality,
        output_as_png=output_as_png,
    )
    return settings, trim, batch_size


def logo_section(trim: bool) -> Tuple[Optional[Image.Image], Optional[Tuple[str, bool]]]:
    st.subheader("1. Company logo")
    max_mb = DEFAULT_LIMITS.max_logo_bytes // (1024 * 1024)
    uploaded = st.file_uploader(
        f"Choose ONE logo (PNG, JPEG or WebP, max {max_mb} MB)",
        type=list(config.ALLOWED_LOGO_TYPES),
        key="logo_file",
    )
    loaded = _load_session_logo(uploaded, trim)
    if loaded is None:
        if uploaded is None:
            st.info("Upload your logo to begin. A PNG with a transparent background works best.")
        return None, None

    logo, logo_sig = loaded
    st.image(logo, width=240)
    return logo, logo_sig


def images_section(batch_size: int, session_paths: SessionPaths) -> None:
    st.subheader("2. Product images")
    limits = DEFAULT_LIMITS
    max_mb = limits.max_image_bytes // (1024 * 1024)
    max_mp = limits.max_image_pixels // 1_000_000
    max_total_mb = limits.max_total_bytes // (1024 * 1024)
    gen = st.session_state.get("uploader_generation", 0)
    files = st.file_uploader(
        f"Choose images (JPG, JPEG, PNG or WebP — max {max_mb} MB / {max_mp} MP each; "
        f"up to {limits.max_total_files} files / {max_total_mb} MB total)",
        type=list(config.ALLOWED_IMAGE_TYPES),
        accept_multiple_files=True,
        key=f"image_files_{gen}",
    )

    staged: List[ImageSource] = st.session_state.get("staged_sources", [])
    if files:
        if not staged:
            _stage_uploads_to_disk(files, session_paths)
            st.rerun()
        else:
            st.warning(
                "A run is already in progress. Confirm replacing the staged images with these "
                "new uploads and resetting all batches."
            )
            c_yes, c_no = st.columns(2)
            with c_yes:
                if st.button("Confirm replace images", key="confirm_replace_btn"):
                    _stage_uploads_to_disk(files, session_paths)
                    st.rerun()
            with c_no:
                if st.button("Keep current batch", key="cancel_replace_btn"):
                    st.session_state.pop(f"image_files_{gen}", None)
                    st.session_state["uploader_generation"] = gen + 1
                    st.rerun()

    if staged:
        batches = chunk_into_batches(staged, batch_size)
        total_batches = len(batches)
        batch_idx = min(st.session_state.get("batch_index", 0), total_batches - 1)
        st.session_state["batch_index"] = batch_idx
        start_num = sum(len(b) for b in batches[:batch_idx]) + 1
        end_num = start_num + len(batches[batch_idx]) - 1
        st.info(
            f"**{len(staged)} image(s)** staged across **{total_batches} batch(es)** — "
            f"**Batch {batch_idx + 1} of {total_batches} (images {start_num}-{end_num})**"
        )
    elif not files:
        st.info(
            f"Upload product images to split them into batches of {batch_size}."
        )

    for msg in st.session_state.get("rejection_messages", []):
        st.warning(msg)


def _prepare_live_previews(sources: List[ImageSource]) -> None:
    """Load at most 5 downscaled EXIF-upright RGBA copies into session_state."""
    _clear_preview_samples()
    st.session_state.pop("preview_changed_notice", None)

    preview_sources = sources[: config.PREVIEW_COUNT]
    if not preview_sources:
        return

    samples: List[Tuple[str, Optional[Image.Image], Optional[str]]] = []
    for source in preview_sources:
        try:
            with Image.open(source.path) as opened:
                opened.load()
                upright = ImageOps.exif_transpose(opened)
                try:
                    base = upright.convert("RGBA")
                finally:
                    if upright is not opened:
                        upright.close()
            base.thumbnail(
                (LIVE_PREVIEW_MAX_SIDE, LIVE_PREVIEW_MAX_SIDE),
                Image.Resampling.LANCZOS,
            )
            samples.append((source.name, base, None))
        except Image.UnidentifiedImageError:
            samples.append((source.name, None, "Not a valid image file"))
        except Exception as exc:  # noqa: BLE001
            samples.append((source.name, None, f"{type(exc).__name__}: {exc}"))

    st.session_state["preview_samples"] = samples


def _run_batch(
    sources: List[ImageSource],
    logo: Image.Image,
    settings: LogoSettings,
    session_paths: SessionPaths,
    signature: Tuple[Any, ...],
    batch_idx: int,
) -> None:
    _clear_preview_samples()
    clear_directory_contents(session_paths.preview_dir)
    clear_directory_contents(session_paths.zip_dir)
    st.session_state.pop("preview_changed_notice", None)
    st.session_state.pop("zip_path", None)

    if not sources:
        return

    progress = st.progress(0.0)
    status = st.empty()

    def on_progress(event: ProgressEvent) -> None:
        progress.progress(event.processed / event.total)
        status.markdown(
            f"Processing image {event.processed} of {event.total} "
            f"(**{event.last_result.source.name}**) — "
            f"{event.success} succeeded, {event.failed} failed"
        )

    report = process_all(
        sources,
        logo,
        settings,
        session_paths.output_dir,
        batch_size=len(sources),
        progress_callback=on_progress,
        limits=DEFAULT_LIMITS,
    )
    st.session_state["report"] = report
    st.session_state["report_signature"] = signature
    st.session_state["report_run_id"] = datetime.now().strftime("%Y%m%d%H%M%S%f")
    st.session_state["batch_size_locked"] = True

    batch_stats = dict(st.session_state.get("batch_stats", {}))
    batch_stats[batch_idx] = (report.total_count, report.success_count, report.failed_count)
    st.session_state["batch_stats"] = batch_stats

    batch_failures = dict(st.session_state.get("batch_failures", {}))
    batch_failures[batch_idx] = [
        {"Batch": batch_idx + 1, "File": f.source.name, "Error": f.error or "Unknown error"}
        for f in report.failures
    ]
    st.session_state["batch_failures"] = batch_failures


def preview_display_section(
    logo: Optional[Image.Image],
    settings: LogoSettings,
) -> None:
    if st.session_state.get("preview_changed_notice"):
        st.subheader("3. Preview (first 5)")
        st.info("Uploaded batch files changed. Click 'Preview first 5' again to preview them.")
        return

    samples = st.session_state.get("preview_samples")
    if not samples:
        return

    st.subheader("3. Preview (first 5)")
    if logo is None:
        st.info("Upload a company logo to render the live preview.")
        return

    rendered: List[Tuple[str, Image.Image]] = []
    failures: List[Tuple[str, str]] = []
    shrunk_count = 0

    for name, base, err in samples:
        if base is None:
            failures.append((name, err or "Preview unavailable"))
            continue
        composited, shrunk = apply_logo_with_meta(base, logo, settings)
        if shrunk:
            shrunk_count += 1
        rendered.append((name, composited))

    if shrunk_count > 0:
        st.info(
            f"{shrunk_count} preview image(s) had the logo auto-shrunk so it fits without clipping."
        )

    if rendered:
        cols = st.columns(min(len(rendered), config.PREVIEW_COUNT) or 1)
        for idx, (name, composited) in enumerate(rendered):
            with cols[idx % len(cols)]:
                try:
                    st.image(composited, caption=name)
                finally:
                    composited.close()

    for fname, err in failures:
        st.warning(f"Preview skipped '{fname}': {err}")


def results_section(
    report: BatchReport,
    session_paths: SessionPaths,
    current_sig: Tuple[Any, ...],
    batch_idx: int,
    total_batches: int,
) -> None:
    st.subheader(f"4. Results — Batch {batch_idx + 1} of {total_batches}")

    is_stale = st.session_state.get("report_signature") != current_sig
    if is_stale:
        clear_directory_contents(session_paths.zip_dir)
        st.session_state.pop("zip_path", None)
        st.warning(
            "Results are outdated because the logo, settings, or batch files changed. "
            "Click 'Process batch' to regenerate with the current configuration."
        )

    is_final_batch = batch_idx >= total_batches - 1
    if is_final_batch and not is_stale:
        st.success("All batches complete!")

    if report.failed_count == 0:
        st.success(f"Batch {batch_idx + 1} complete: all {report.success_count} image(s) succeeded.")
    else:
        st.warning(
            f"Batch {batch_idx + 1} complete: {report.success_count} succeeded, {report.failed_count} failed."
        )

    c1, c2, c3 = st.columns(3)
    c1.metric("Total", str(report.total_count))
    c2.metric("Succeeded", str(report.success_count))
    c3.metric("Failed", str(report.failed_count))

    batch_stats = st.session_state.get("batch_stats", {})
    run_processed = sum(t[0] for t in batch_stats.values())
    run_succeeded = sum(t[1] for t in batch_stats.values())
    run_failed = sum(t[2] for t in batch_stats.values())
    st.markdown(
        "**Combined report across all batches**"
        if is_final_batch
        else "**Running total across batches**"
    )
    r1, r2, r3 = st.columns(3)
    r1.metric("Run processed", str(run_processed))
    r2.metric("Run succeeded", str(run_succeeded))
    r3.metric("Run failed", str(run_failed))

    if report.shrunk_count > 0:
        st.info(
            f"{report.shrunk_count} image(s) had the logo auto-shrunk to fit without clipping."
        )

    if report.failures:
        st.markdown("**Failed images**")
        st.table(
            [{"File": f.source.name, "Error": f.error or "Unknown error"} for f in report.failures]
        )
    elif is_final_batch:
        all_failures = [
            row
            for idx in sorted(st.session_state.get("batch_failures", {}))
            for row in st.session_state["batch_failures"][idx]
        ]
        if all_failures:
            st.markdown("**All failed images across batches**")
            st.table(all_failures)

    output_paths = [p for p in report.output_paths if p.is_file()]
    if not output_paths:
        return

    st.markdown("**First 5 results**")
    _render_reduced_disk_images(output_paths[: config.PREVIEW_COUNT])

    if is_stale:
        return

    run_id = st.session_state.get("report_run_id", "batch")
    limits = DEFAULT_LIMITS

    with st.expander("Download images", expanded=False):
        total_files = len(output_paths)
        per_page = limits.downloads_per_page
        total_pages = max(1, math.ceil(total_files / per_page))
        if total_pages > 1:
            page_idx = st.selectbox(
                "Page",
                range(total_pages),
                format_func=lambda p: (
                    f"Page {p + 1} of {total_pages} "
                    f"(images {p * per_page + 1}-{min((p + 1) * per_page, total_files)})"
                ),
                key=f"download_page_{run_id}",
            )
        else:
            page_idx = 0

        start = page_idx * per_page
        end = start + per_page
        for offset, path in enumerate(output_paths[start:end]):
            with path.open("rb") as fh:
                st.download_button(
                    label=f"Download {path.name}",
                    data=fh,
                    file_name=path.name,
                    mime=_mime_for_path(path),
                    key=f"dl_img_{run_id}_{start + offset}",
                )

    st.subheader("Download as ZIP")
    zip_path: Optional[Path] = st.session_state.get("zip_path")
    if zip_path is None or not zip_path.is_file():
        if st.button("Prepare ZIP", key=f"prepare_zip_{run_id}"):
            target_zip = (
                session_paths.zip_dir
                / f"branded_batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
            )
            build_zip_file(output_paths, target_zip)
            st.session_state["zip_path"] = target_zip
            st.rerun()
    else:
        with zip_path.open("rb") as zf:
            st.download_button(
                label="Download ZIP",
                data=zf,
                file_name=zip_path.name,
                mime="application/zip",
                type="primary",
                key=f"download_zip_{run_id}",
            )


# --------------------------------------------------------------------------
# Main page
# --------------------------------------------------------------------------

def main() -> None:
    session_paths = _ensure_session_paths()
    st.title("Bulk Product Image Logo Tool")
    st.caption(
        "Add one logo to a batch of product images — identical relative sizing, "
        "safe disk-backed processing, no originals modified."
    )

    settings, trim, batch_size = sidebar_settings()
    logo, logo_sig = logo_section(trim)
    images_section(batch_size, session_paths)

    staged_sources: List[ImageSource] = st.session_state.get("staged_sources", [])
    batches = chunk_into_batches(staged_sources, batch_size) if staged_sources else []
    total_batches = len(batches)
    batch_idx = min(st.session_state.get("batch_index", 0), max(0, total_batches - 1))
    active_sources = batches[batch_idx] if batches else []

    all_sigs = st.session_state.get("batch_files_signature", ())
    start_offset = sum(len(b) for b in batches[:batch_idx])
    files_sig: Tuple[Any, ...] = (
        "staged",
        batch_idx,
        all_sigs[start_offset : start_offset + len(active_sources)],
    )

    current_sig = _compute_signature(logo_sig, settings, files_sig)
    can_act = logo is not None and bool(active_sources)
    current_batch_done = batch_idx in st.session_state.get("batch_stats", {})
    has_next_batch = total_batches > 1 and batch_idx < total_batches - 1

    cols = st.columns(4 if has_next_batch else 3)
    with cols[0]:
        preview_clicked = st.button("Preview first 5", disabled=not can_act)
    with cols[1]:
        process_clicked = st.button("Process batch", type="primary", disabled=not can_act)
    if has_next_batch:
        with cols[2]:
            next_clicked = st.button("Next batch", disabled=not current_batch_done)
        start_over_col = cols[3]
    else:
        next_clicked = False
        start_over_col = cols[2]
    with start_over_col:
        start_over_clicked = st.button(
            "Start over",
            disabled=not (
                bool(staged_sources)
                or st.session_state.get("preview_samples") is not None
                or st.session_state.get("report") is not None
            ),
        )

    if start_over_clicked:
        delete_session_dir(session_paths.root)
        _reset_batch_state()
        st.rerun()

    if next_clicked and has_next_batch:
        _clear_preview_samples()
        clear_directory_contents(session_paths.zip_dir)
        for key in ("preview_changed_notice", "report", "report_signature", "report_run_id", "zip_path"):
            st.session_state.pop(key, None)
        next_idx = batch_idx + 1
        st.session_state["batch_index"] = next_idx
        _prepare_live_previews(batches[next_idx])
        st.rerun()

    if preview_clicked and logo is not None and active_sources:
        _prepare_live_previews(active_sources)

    if process_clicked and logo is not None and active_sources:
        _run_batch(active_sources, logo, settings, session_paths, current_sig, batch_idx)
        st.rerun()

    preview_display_section(logo, settings)

    report: Optional[BatchReport] = st.session_state.get("report")
    if report is not None:
        results_section(report, session_paths, current_sig, batch_idx, total_batches)


main()
