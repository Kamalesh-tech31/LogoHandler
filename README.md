# Bulk Product Image Logo Tool

Add one company logo to a batch of product images in a single run. Every image
gets the same logo at the same relative size and position, so you no longer
have to edit pictures one by one. Your original files are never changed.

## Features

- **One company logo** (PNG with transparency, JPEG, or WebP, up to 5 MB),
  loaded once per session and reused across every image.
- **Public-hosting safe limits** centralized in
  [`image_processor/config.py`](image_processor/config.py):
  - Batch size slider: 5 to 25 images per batch (default 10).
  - Max image file size: 20 MB (aligned with `.streamlit/config.toml`).
  - Max image resolution: 40 MP (checked from headers before decoding pixels).
  - Max logo file size: 5 MB (and up to 40 MP).
  - Allowed formats: JPG, JPEG, PNG, WebP.
- **Isolated temporary workspaces**: every browser session writes uploads,
  previews, outputs, and ZIPs inside its own tagged temporary folder. Clicking
  **Start next batch** deletes that folder immediately, and stale folders older
  than a few hours are swept automatically at app startup.
- **One-batch workflow with memory-safe streaming**:
  - Uploaded images are shown by count only (no gallery of raw uploads),
    streamed to the session folder, and immediately released from the uploader.
  - **Preview first 5** processes only the first 5 images to disk so you can
    inspect and tweak settings before running the full batch.
  - **Process batch** processes images one at a time straight to disk, keeping
    server memory flat.
  - **Download images** (collapsible, 5 per page, reads bytes only for the
    visible page) and **Download as ZIP** (built on disk only when you click
    **Prepare ZIP**).
- **Consistent placement & anti-clipping**:
  - Horizontal and vertical edge paddings both use **image width** as their
    reference, so margins look visually equal on landscape, square, and
    portrait photos.
  - If the logo + padding + optional background box would exceed any image edge,
    the badge automatically shrinks proportionally so it is never cropped, and a
    notice reports how many images were shrunk.
- **Quality & metadata preservation**:
  - Configurable JPEG/WebP quality (default 95) and an **Output as PNG
    (lossless)** toggle.
  - EXIF metadata (with orientation applied and tag `0x0112` removed) and ICC
    colour profiles are preserved across JPEG, WebP, and PNG.

## Quality vs. file size trade-off

- **JPEG / WebP quality (default 95)**: keeps crisp product edges and smooth
  gradients while producing much smaller files that download quickly. Lowering
  quality shrinks files further at the cost of visible compression artifacts
  around text or sharp logo edges.
- **Output as PNG (lossless)**: avoids all re-compression artifacts and
  preserves alpha transparency, at the cost of significantly larger files and
  slower downloads — especially for photographic product shots.

## Why batches exist

Processing in batches of 5–25 images gives you **progress feedback and
review/preview checkpoints**, **not extra speed**. Images inside a batch are still
processed sequentially one at a time on the server so memory stays flat and
predictable for every user.

## Technology stack

Python, Pillow (image processing), Streamlit (UI), `pathlib`, `zipfile`, and
Pytest. No external APIs or databases required.

## Project structure

```
bulk-image-logo-tool/
├── app.py                              Streamlit user interface
├── requirements.txt
├── README.md
├── pytest.ini
├── .gitignore
├── .streamlit/config.toml              Upload size limit (20 MB), no stats
├── image_processor/
│   ├── __init__.py
│   ├── config.py                       All hosting, batch, and quality limits
│   ├── processor.py                    Placement, auto-shrink, metadata, saving
│   ├── logo_utils.py                   load_logo(), trim_transparent()
│   ├── batch_processor.py              Batching, unique filenames, disk ZIP
│   ├── session_storage.py              Isolated temp folders & stale sweep
│   └── validation.py                   Pre-load upload size & pixel checks
├── tests/
│   ├── conftest.py
│   ├── test_processor.py
│   ├── test_batch_processor.py
│   ├── test_config_and_session.py
│   └── test_app_ui.py                  Streamlit AppTest UI tests
└── scripts/verify_batches.py           End-to-end placement verification
```

The `image_processor` package has no dependency on Streamlit and can be used on
its own.

## Requirements

- Windows 10/11, macOS, or Linux
- Python 3.10 or newer (3.11–3.14 recommended)

## Setup & launch locally

```bash
cd bulk-image-logo-tool
python -m venv venv
# Windows PowerShell:
venv\Scripts\Activate.ps1
# macOS / Linux:
# source venv/bin/activate

python -m pip install --upgrade pip
pip install -r requirements.txt
streamlit run app.py
```

Open http://localhost:8501 in your browser. Press `Ctrl+C` in the terminal to stop.

## Deploying on Streamlit Community Cloud

1. Push the `bulk-image-logo-tool` folder (containing `app.py`,
   `requirements.txt`, `.streamlit/config.toml`, and `image_processor/`) to a
   GitHub repository.
2. Sign in to [share.streamlit.io](https://share.streamlit.io/) and click
   **Create app** (or **New app**).
3. Select your repository, branch, and set **Main file path** to `app.py` (or
   `bulk-image-logo-tool/app.py` if the repo holds the parent folder).
4. Keep `.streamlit/config.toml` committed so `server.maxUploadSize = 20` matches
   `MAX_IMAGE_SIZE_MB = 20` in `image_processor/config.py`.
5. Deploy! No secrets or environment variables are required. Each visitor gets
   an isolated temporary directory under the container's `/tmp`, which is
   deleted on **Start next batch** and swept automatically after
   `STALE_SESSION_MAX_AGE_HOURS` (4 hours by default).
6. To tune limits for your hosting tier, edit `image_processor/config.py` (and
   keep `server.maxUploadSize` in `.streamlit/config.toml` synced with
   `MAX_IMAGE_SIZE_MB`).

## How to use the app

1. **Adjust batch and placement settings** in the left sidebar (batch size 5–25,
   position, size, opacity, equal width-referenced padding, optional background
   box, JPEG/WebP quality or lossless PNG, and logo margin trimming).
2. **Upload your logo** in section 1 (up to 5 MB). Only the logo preview is shown.
3. **Upload product images** in section 2 (up to your chosen batch size; extra
   or over-limit files are blocked with a clear warning). Only the count is shown.
4. **Click *Preview first 5*** to write the batch to your session temp folder,
   clear the uploader RAM buffer, and preview the first 5 results. Tweak
   settings and click **Preview first 5** again to replace the preview.
5. **Click *Process batch*** to process all staged images one by one straight to
   disk with live progress.
6. **Review results & download**:
   - Inspect the first 5 output previews, the Total / Succeeded / Failed summary,
     and the failed-files table (if any).
   - Expand **Download images** to download individual files (paged 5 at a time).
   - Click **Prepare ZIP** under **Download as ZIP** to create the archive on
     disk and download it.
7. **Click *Start next batch*** to delete the temporary session folder, reset the
   uploader, and clear results while keeping your logo and sidebar settings.

## Run the automated tests

```bash
python -m pytest -v
```

Optional end-to-end check script:

```bash
python scripts/verify_batches.py
```
