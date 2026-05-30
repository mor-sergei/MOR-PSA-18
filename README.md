# photo-sort-app

A Python utility that organizes photos and videos from a messy source folder into a clean, chronologically-sorted destination. Available as a command-line tool and as a graphical Windows UI.

## Features

- **Copy or Move** — copy files (source untouched, default) or move them; controlled per-run
- **EXIF-based sorting** — reads camera Make/Model and DateTimeOriginal to sort photos by actual capture date
- **Flexible scan modes** — scan everything, photos only, videos only, or force-treat all images as camera photos
- **Chronological renaming** — camera photos are renamed to `YYYYMMDD_HHMMSS_NNNN.ext` (sequence number breaks ties within the same second)
- **Smart deduplication** — in Move mode, groups files by filename + size, keeps the copy with camera EXIF data, removes the rest
- **Destination duplicate skipping** — in Copy mode, if a file already exists at the destination it is skipped with a log message; source is never modified
- **Dry-run mode** — preview every action without touching any files
- **Graphical UI** — `--windows` launches a tkinter GUI with the same options as the CLI

## Output Structure

```
<destination>/
├── 2023/
│   ├── Jan/
│   │   ├── 20230115_143022_0001.jpg
│   │   └── 20230115_143022_0002.jpg
│   └── Dec/
│       └── 20231224_183045_0001.heic
├── pictures/          # non-camera images (PNG, GIF, BMP, etc.) — original name kept
└── video/             # video files — original name kept
    └── 2023/          # (only when --video flag is used)
        └── Mar/
```

## Requirements

- Python 3
- [Pillow](https://pillow.readthedocs.io/) — auto-installed on first run if missing

## Installation

```bash
git clone https://github.com/your-username/photo-sort-app.git
cd photo-sort-app
```

No manual dependency installation needed — Pillow is installed automatically on first run.

## Usage

Running without arguments prints help and exits.

```bash
python python/sort_photos.py --path SOURCE-FOLDER --destination DESTINATION-FOLDER [flags]
```

### Arguments

| Argument | Description |
|---|---|
| `--path SOURCE-FOLDER` | Source folder to scan **(required)** |
| `--destination DESTINATION-FOLDER` | Destination folder for sorted output **(required)** |
| `--copy` | Copy files to destination; source is never modified **(default)** |
| `--move` | Move files to destination; source duplicates are deleted |
| `--photo` | Scan photo formats only (JPG, HEIC, RAW, NEF, CR2, DNG, ARW, ORF, RW2, TIFF) |
| `--video` | Scan video formats only; sort into `video/<year>/<Mon>/` with chronological renaming |
| `--force-photo` | Treat all image files as camera photos (uses EXIF date or file modification date) |
| `--dry-run` | Preview all actions without moving, copying, or deleting any files |
| `--windows` | Launch the graphical UI (no other arguments required) |

`--photo`, `--video`, and `--force-photo` are mutually exclusive.  
`--copy` and `--move` are mutually exclusive.

### Examples

```bash
# Launch the graphical UI
python python/sort_photos.py --windows

# Preview what would happen — no files are changed
python python/sort_photos.py --path "D:/Photos" --destination "D:/Sorted" --dry-run

# Copy everything (default): camera photos by EXIF, other images to /pictures/, videos to /video/
python python/sort_photos.py --path "D:/Photos" --destination "D:/Sorted"

# Move instead of copy
python python/sort_photos.py --path "D:/Photos" --destination "D:/Sorted" --move

# Process photo formats only
python python/sort_photos.py --path "D:/Photos" --destination "D:/Sorted" --photo

# Process video files only, sorted chronologically by modification date
python python/sort_photos.py --path "D:/Photos" --destination "D:/Sorted" --video

# Treat all images as camera photos (useful for screenshots, downloads, etc.)
python python/sort_photos.py --path "D:/Photos" --destination "D:/Sorted" --force-photo
```

## Graphical UI (`--windows`)

```bash
python python/sort_photos.py --windows
```

The GUI exposes all the same options as the CLI:

| Section | Controls |
|---|---|
| **Folders** | Source and Destination text fields with Browse buttons (native folder picker) |
| **Scan mode** | Radio buttons: All files / Photos only / Videos only / Force photo |
| **Method** | Radio buttons: Copy (default) / Move |
| **Options** | Dry run checkbox (checked by default) |
| **Actions** | Start button — runs the sort in a background thread; Stop button — interrupts after the current file finishes |
| **Output** | Scrollable read-only log area; all progress and results stream in real time |

## Copy vs Move

| | Copy (default) | Move |
|---|---|---|
| Source files | Never deleted or modified | Moved to destination; duplicates deleted |
| Deduplication | Skipped — all source files are processed | Runs first: keeps EXIF winner, deletes rest |
| Duplicate at destination | Skipped with log: `The file X is duplicate, skipping...` | Skipped silently (name conflict) |

## Supported Formats

| Category | Extensions |
|---|---|
| Camera photos | `jpg`, `jpeg`, `heic`, `raw`, `nef`, `cr2`, `dng`, `arw`, `orf`, `rw2`, `tiff`, `tif` |
| Other images | `png`, `gif`, `bmp`, `webp`, `svg`, `ico` |
| Videos | `mp4`, `mov`, `avi`, `mkv`, `wmv`, `flv`, `m4v`, `3gp`, `3g2`, `mts`, `m2ts`, `ts`, `vob`, `mpg`, `mpeg`, `webm`, and more |

## How It Works

1. **Scan** — recursively walks the source folder; skips the destination and any folders it previously created (`pictures/`, `video/`, `duplicates/`, year folders)
2. **Deduplicate** *(Move mode only)* — groups files by `(filename, size)`; within each group, the copy with camera EXIF is kept and the rest are deleted from source
3. **Classify** — each file is categorised based on its extension, EXIF presence, and active flags
4. **Copy / Move** — camera photos are renamed chronologically into `<year>/<Mon>/`; other images and videos go flat into `pictures/` or `video/` (or sorted if `--video` is active)

## License

See [LICENSE](LICENSE).
