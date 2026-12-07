# Bulk Product Image Logo Tool

Add one company logo to many product images in a single run. Every image gets the
same logo at the same relative size and in the same position, so you no longer
have to edit pictures one by one. Images are processed in batches of 10
(35 images = 10 + 10 + 10 + 5). Your original files are never changed.

## Features

- One logo (PNG with transparency, JPEG or WebP), loaded once and reused for every image.
- Upload any number of JPG, JPEG, PNG or WebP product images; thumbnails and a
  "Batch 1 of 4" indicator are shown.
- Settings: position (top left, top right, bottom left, bottom right, centre),
  logo size (% of image width), opacity (0-100%), horizontal and vertical padding,
  optional background box behind the logo.
- Defaults: bottom right, 15% width, 85% opacity, 3% padding.
- Live preview on a sample image before processing.
- Progress bar, current batch, success and failed counts. One bad image never
  stops the run.
- Results saved in `output_images/`, plus a ZIP download and a gallery.
- EXIF rotation fixed, original format kept, original pixel size kept, logo
  aspect ratio never distorted, LANCZOS resizing.
- Duplicate file names are handled (`photo.jpg`, `photo_1.jpg`, `photo_2.jpg`).

## Technology stack

Python, Pillow (image processing), Streamlit (UI), pathlib (files), zipfile
(ZIP download), Pytest (tests). No API keys, no cloud services.

## Project structure

```
bulk-image-logo-tool/
├── app.py                      Streamlit user interface
├── requirements.txt
├── README.md
├── pytest.ini
├── .gitignore
├── .streamlit/config.toml      Upload size limit, no usage statistics
├── image_processor/
│   ├── __init__.py
│   ├── processor.py            add_logo_to_image(), placement maths, settings
│   ├── logo_utils.py           load_logo(), trim_transparent()
│   └── batch_processor.py      batching, unique file names, progress, ZIP
├── tests/
│   ├── conftest.py
│   ├── test_processor.py
│   └── test_batch_processor.py
├── scripts/verify_batches.py   End-to-end check with 10 and 25 sample images
└── output_images/              Results (one sub-folder per run)
```

The image-processing package has no dependency on Streamlit and can be used on
its own.

## Requirements

- Windows 10 or 11
- Python 3.10 or newer (3.11-3.13 recommended). Install it from https://www.python.org/downloads/
  and tick **Add python.exe to PATH** in the installer.

Check your version:

```
python --version
```

## Setup (Windows)

Open **Command Prompt** or **PowerShell**, then:

```
cd path\to\bulk-image-logo-tool
python -m venv venv
venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell refuses to run `activate`, run this once and try again:

```
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## Launch the application

```
venv\Scripts\activate
streamlit run app.py
```

Your browser opens at http://localhost:8501. Press `Ctrl+C` in the terminal to stop.

## How to use it

1. **Upload the logo.** In section 1, click *Browse files* and pick your logo. A
   preview appears. You only do this once.
2. **Select product images.** In section 2, click *Browse files* and select all
   your product images (hold `Ctrl` or `Shift` to select several, or drag them in).
   The page shows the total count and the batches, for example
   *Batch 2 of 4 (images 11-20)*. Use the drop-down to see thumbnails for each batch.
3. **Choose placement settings** in the left sidebar. The preview in section 3
   updates immediately; pick a different sample image from the drop-down to check
   portrait, landscape and square pictures.
4. **Click *Process images*.** The app works through the batches of 10 and shows
   the current batch, images processed, a progress bar, and the success and
   failed counts.
5. **Download.** Click *Download all processed images (ZIP)*. The same files are
   saved in `output_images\run_YYYYMMDD_HHMMSS\`. Each run gets its own folder, so
   earlier results are never overwritten. A gallery of the finished images is
   shown below the download button.

## How batch processing works

- The selected images are split into consecutive groups of 10; the last group
  holds the remainder.
- Images are processed one after another using a single immutable settings
  object and a single logo, so the settings cannot differ between images.
- Logo width is a percentage of each image's own width and padding is a
  percentage of each image's width/height, so the logo looks proportionally
  identical on small and large photos.
- If an image cannot be read (corrupt file, wrong format), it is listed under
  *Failed images* and the run continues.
- The preview uses a downscaled copy of the sample image for speed; the final
  files are processed at full resolution with the same percentages.

## Run the automated tests

```
venv\Scripts\activate
python -m pytest -v
```

Optional end-to-end check with generated sample images (10 images in 1 batch, and
25 images in batches of 10, 10 and 5; confirms identical logo size and position):

```
python scripts\verify_batches.py
```

Sample files are written to `sample_images\` so you can open and inspect them.

## Using the processing code without the UI

```python
from image_processor import ImageSource, LogoSettings, load_logo, process_all
from pathlib import Path

logo = load_logo("my_logo.png")
settings = LogoSettings(position="bottom_right", width_percent=15, opacity_percent=85)
sources = [ImageSource(p) for p in Path("photos").glob("*.jpg")]
report = process_all(sources, logo, settings, "output_images/my_run")
print(report.success_count, report.failed_count)
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `python` is not recognised | Reinstall Python and tick *Add python.exe to PATH*, or use `py -m venv venv` and `py -m pip ...`. |
| `streamlit` is not recognised | Activate the virtual environment first (`venv\Scripts\activate`), then run `python -m streamlit run app.py`. |
| PowerShell blocks `activate` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or use Command Prompt. |
| Browser does not open | Open http://localhost:8501 manually. If the port is busy: `streamlit run app.py --server.port 8502`. |
| Upload fails for very large files | Raise `maxUploadSize` (MB) in `.streamlit\config.toml`. |
| Logo has a lot of empty space around it | Keep *Trim empty margins around the logo* ticked in the sidebar. |
| Logo has a white box around it | The logo file has an opaque white background. Use a PNG with a transparent background. |
| An image is listed as failed | The file is damaged or not a real image. Re-export it and run again. |
| `ModuleNotFoundError: image_processor` | Run commands from the project folder (the one containing `app.py`). |
| Preview looks slightly softer than the result | The preview is downscaled; the saved images are full resolution. |
