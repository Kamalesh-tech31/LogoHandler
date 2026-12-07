"""Streamlit user interface for the bulk logo placement tool.

Run with:  streamlit run app.py

All image work happens in the ``image_processor`` package; this file only
collects the inputs, shows previews and progress, and offers the download.
"""

from __future__ import annotations

import io
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import streamlit as st
from PIL import Image, ImageOps

from image_processor import (
    BATCH_SIZE,
    POSITION_LABELS,
    POSITIONS,
    BatchReport,
    ImageSource,
    LogoError,
    LogoSettings,
    ProgressEvent,
    apply_logo,
    build_zip,
    chunk_into_batches,
    load_logo,
    process_all,
)

PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_ROOT = PROJECT_ROOT / "output_images"
IMAGE_TYPES = ["jpg", "jpeg", "png", "webp"]
LOGO_TYPES = ["png", "jpg", "jpeg", "webp"]
PREVIEW_MAX_SIDE = 1400   # preview is downscaled for speed; placement is % based
THUMB_SIDE = 220
THUMB_COLUMNS = 5

st.set_page_config(page_title="Bulk Logo Tool", layout="wide")


# --------------------------------------------------------------------------
# Cached helpers (keyed on file bytes so reruns are cheap)
# --------------------------------------------------------------------------

@st.cache_data(show_spinner=False, max_entries=8)
def cached_logo(data: bytes, trim: bool) -> Image.Image:
    """Decode the logo once; reused for the preview and every processed image."""
    return load_logo(io.BytesIO(data), trim=trim)


@st.cache_data(show_spinner=False, max_entries=512)
def cached_thumbnail(data: bytes) -> Optional[Image.Image]:
    """Small upright thumbnail, or None if the file is not a readable image."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            thumb = ImageOps.exif_transpose(img).convert("RGB")
        thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.Resampling.LANCZOS)
        return thumb
    except Exception:  # noqa: BLE001 - shown as "invalid" in the UI
        return None


@st.cache_data(show_spinner=False, max_entries=16)
def cached_preview_base(data: bytes) -> Image.Image:
    """Upright, downscaled copy of the sample image used for the live preview."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        base = ImageOps.exif_transpose(img).convert("RGBA")
    base.thumbnail((PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE), Image.Resampling.LANCZOS)
    return base


def hex_to_rgb(value: str) -> Tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


# --------------------------------------------------------------------------
# UI sections
# --------------------------------------------------------------------------

def sidebar_settings() -> Tuple[LogoSettings, bool]:
    """Draw the placement settings and return them as one immutable object."""
    defaults = LogoSettings()
    with st.sidebar:
        st.header("Logo placement")
        position = st.selectbox(
            "Position",
            POSITIONS,
            index=POSITIONS.index(defaults.position),
            format_func=POSITION_LABELS.get,
        )
        width = st.slider("Logo size (% of image width)", 1, 100, int(defaults.width_percent))
        opacity = st.slider("Logo opacity (%)", 0, 100, int(defaults.opacity_percent))
        pad_x = st.slider(
            "Horizontal padding (% of image width)", 0.0, 25.0, defaults.padding_x_percent, 0.5,
            disabled=position == "center",
        )
        pad_y = st.slider(
            "Vertical padding (% of image height)", 0.0, 25.0, defaults.padding_y_percent, 0.5,
            disabled=position == "center",
        )

        use_bg = st.checkbox("Add a background behind the logo")
        bg_color, bg_opacity, bg_pad = defaults.background_color, defaults.background_opacity_percent, defaults.background_padding_percent
        if use_bg:
            bg_color = hex_to_rgb(st.color_picker("Background colour", "#FFFFFF"))
            bg_opacity = st.slider("Background opacity (%)", 0, 100, int(defaults.background_opacity_percent))
            bg_pad = st.slider("Background margin (% of logo width)", 0, 50, int(defaults.background_padding_percent))

        st.divider()
        trim = st.checkbox(
            "Trim empty margins around the logo",
            value=True,
            help="Ignores transparent space inside the logo file so the padding is measured from the visible logo.",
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
    )
    return settings, trim


def logo_section(trim: bool) -> Optional[Image.Image]:
    st.subheader("1. Company logo")
    uploaded = st.file_uploader("Choose ONE logo (PNG, JPEG or WebP)", type=LOGO_TYPES, key="logo_file")
    if uploaded is None:
        st.info("Upload your logo to begin. A PNG with a transparent background works best.")
        return None
    try:
        logo = cached_logo(uploaded.getvalue(), trim)
    except LogoError as exc:
        st.error(str(exc))
        return None
    st.image(logo, caption=f"{uploaded.name} ({logo.width} x {logo.height} px)", width=240)
    return logo


def images_section() -> list:
    st.subheader("2. Product images")
    files = st.file_uploader(
        "Choose product images (JPG, JPEG, PNG or WebP)",
        type=IMAGE_TYPES,
        accept_multiple_files=True,
        key="image_files",
    )
    if not files:
        st.info("Select as many product images as you like; they are processed in batches of 10.")
        return []

    batches = chunk_into_batches(files, BATCH_SIZE)
    st.markdown(f"**{len(files)} images selected - {len(batches)} batch(es)**")

    labels = []
    start = 1
    for number, batch in enumerate(batches, start=1):
        end = start + len(batch) - 1
        labels.append(f"Batch {number} of {len(batches)}  (images {start}-{end})")
        start = end + 1

    chosen = st.selectbox("Show thumbnails for", range(len(batches)), format_func=lambda i: labels[i])
    columns = st.columns(THUMB_COLUMNS)
    for index, uploaded in enumerate(batches[chosen]):
        with columns[index % THUMB_COLUMNS]:
            thumb = cached_thumbnail(uploaded.getvalue())
            if thumb is None:
                st.warning(f"{uploaded.name}: not a valid image")
            else:
                st.image(thumb, caption=uploaded.name)
    return files


def preview_section(files: list, logo: Image.Image, settings: LogoSettings) -> None:
    st.subheader("3. Preview")
    names = [f.name for f in files]
    index = st.selectbox("Sample image", range(len(files)), format_func=lambda i: names[i])
    try:
        base = cached_preview_base(files[index].getvalue())
        preview = apply_logo(base, logo, settings)
    except Exception as exc:  # noqa: BLE001
        st.warning(f"Cannot preview this image: {exc}")
        return
    st.image(preview, caption="Preview - change the settings in the sidebar; the same settings are used for every image.")


def run_processing(files: list, logo: Image.Image, settings: LogoSettings) -> BatchReport:
    """Save uploads to a temp folder, process them in batches, show progress."""
    run_dir = OUTPUT_ROOT / datetime.now().strftime("run_%Y%m%d_%H%M%S")
    progress = st.progress(0.0)
    status = st.empty()

    def on_progress(event: ProgressEvent) -> None:
        progress.progress(event.processed / event.total)
        status.markdown(
            f"**Batch {event.batch_number} of {event.total_batches}** - "
            f"{event.processed}/{event.total} images processed - "
            f"{event.success} succeeded, {event.failed} failed"
        )

    with tempfile.TemporaryDirectory() as tmp:
        sources: List[ImageSource] = []
        for i, uploaded in enumerate(files):
            display_name = Path(uploaded.name).name
            temp_path = Path(tmp) / f"{i:05d}_{display_name}"
            temp_path.write_bytes(uploaded.getvalue())
            sources.append(ImageSource(temp_path, display_name))
        report = process_all(sources, logo, settings, run_dir, BATCH_SIZE, on_progress)

    return report


def results_section(report: BatchReport, zip_bytes: Optional[bytes]) -> None:
    st.subheader("4. Results")
    if report.failed_count == 0:
        st.success(f"Processing complete: all {report.success_count} images were branded.")
    else:
        st.warning(
            f"Processing complete: {report.success_count} succeeded, {report.failed_count} failed."
        )

    c1, c2, c3 = st.columns(3)
    c1.metric("Batches", report.total_batches)
    c2.metric("Succeeded", report.success_count)
    c3.metric("Failed", report.failed_count)

    if report.failures:
        with st.expander(f"Failed images ({report.failed_count})", expanded=True):
            for failure in report.failures:
                st.write(f"- **{failure.source.name}**: {failure.error}")

    if zip_bytes:
        st.download_button(
            "Download all processed images (ZIP)",
            data=zip_bytes,
            file_name=f"{report.output_dir.name}.zip",
            mime="application/zip",
            type="primary",
        )
        st.caption(f"Images are also saved in: {report.output_dir}")

    st.markdown("**Gallery**")
    paths = report.output_paths
    columns = st.columns(THUMB_COLUMNS)
    for index, path in enumerate(paths):
        with columns[index % THUMB_COLUMNS]:
            try:
                with Image.open(path) as img:
                    img.load()
                    thumb = img.convert("RGB")
                thumb.thumbnail((THUMB_SIDE, THUMB_SIDE), Image.Resampling.LANCZOS)
                st.image(thumb, caption=path.name)
            except Exception:  # noqa: BLE001
                st.caption(f"{path.name}: preview unavailable")


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------

def main() -> None:
    st.title("Bulk Product Image Logo Tool")
    st.caption("One logo, many product images - same size, same spot, processed in batches of 10.")

    settings, trim = sidebar_settings()
    logo = logo_section(trim)
    files = images_section()

    if logo is not None and files:
        preview_section(files, logo, settings)

    st.subheader("Process")
    ready = logo is not None and bool(files)
    if st.button("Process images", type="primary", disabled=not ready):
        report = run_processing(files, logo, settings)
        st.session_state["report"] = report
        st.session_state["zip_bytes"] = build_zip(report.output_paths) if report.output_paths else None

    report = st.session_state.get("report")
    if report is not None:
        results_section(report, st.session_state.get("zip_bytes"))


main()
