#!/usr/bin/env python3
"""
Photo & Video Sorter Script
=============================
Requirements:
  Python 3 — Pillow is auto-installed on first run via:
    pip install Pillow --user --upgrade --no-cache-dir
  (--user avoids permission issues on Windows and Linux;
   --upgrade ensures a fresh install; --no-cache-dir skips a corrupt cache)

1. Recursively scans all FILES in the source folder (folders are never moved).
2. Deduplicates by filename + size: keeps the copy with camera EXIF, deletes rest.
3. Sorts survivors:
     - Camera photos (EXIF Make/Model present)
         -> <dest>/<year>/<Mon>/
         -> renamed to YYYYMMDD_HHMMSS_0001.ext (oldest = lowest number)
     - Other images (no camera EXIF, PNG, GIF, etc.) -> <dest>/pictures/  (name kept)
     - Video files (default)                          -> <dest>/video/     (name kept)
     - Video files (--video flag, video files only scanned)
         -> <dest>/video/<year>/<Mon>/
         -> renamed to YYYYMMDD_HHMMSS_0001.ext (date from file modification time)
     - All images with --force-photo flag
         -> treated as camera photos regardless of EXIF
         -> <dest>/<year>/<Mon>/, renamed chronologically

Flags summary:
  (none)          scan all files; photos by EXIF, rest to /pictures/ or /video/
  --photo         scan photo formats only (JPG/HEIC/RAW etc.)
  --video         scan video formats only, sort into /video/<year>/<Mon>/
  --force-photo   treat every image as a camera photo (EXIF date or modified date)
  --copy          copy files to destination; source is never modified (default)
  --move          move files; source duplicates are deleted
  --dry-run       preview all actions without moving or deleting any files
  --windows       launch a graphical (tkinter) UI instead of running CLI
  --version / -v  print application version and exit

Usage:
  python sort_photos.py --path "D:/Photos" --destination "D:/Sorted" --dry-run
  python sort_photos.py --path "D:/Photos" --photo --dry-run
  python sort_photos.py --path "D:/Photos" --video --dry-run
  python sort_photos.py --path "D:/Photos" --force-photo --dry-run
  python sort_photos.py --windows
  
Copyright (c) 2024 Sergei Mor (Sergii Chebotkin)

This work is licensed under the Creative Commons Attribution-NonCommercial 4.0
International License. To view a copy of this license, visit
https://creativecommons.org/licenses/by-nc/4.0/
"""

import os
import re
import sys
import shutil
import argparse
from collections import defaultdict
from datetime import datetime
from pathlib import Path

# -- Install Pillow if needed -------------------------------------------------
try:
    from PIL import Image
    from PIL.ExifTags import TAGS
except ImportError:
    print("Pillow not found -- installing...")
    os.system(f'"{sys.executable}" -m pip install Pillow --user --upgrade --no-cache-dir -q')
    from PIL import Image
    from PIL.ExifTags import TAGS

# -- Configuration ------------------------------------------------------------
VERSION_ID = "1.0.0"

PHOTO_EXTENSIONS = {
    ".jpg", ".jpeg", ".heic", ".raw", ".nef", ".cr2",
    ".dng", ".arw", ".orf", ".rw2", ".tiff", ".tif"
}

ALL_IMAGE_EXTENSIONS = PHOTO_EXTENSIONS | {".png", ".gif", ".bmp", ".webp", ".svg", ".ico"}

VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".flv",
    ".m4v", ".3gp", ".3g2", ".mts", ".m2ts", ".ts",
    ".vob", ".mpg", ".mpeg", ".m2v", ".asf", ".rm",
    ".rmvb", ".divx", ".xvid", ".webm", ".f4v"
}

ALL_EXTENSIONS = ALL_IMAGE_EXTENSIONS | VIDEO_EXTENSIONS

MONTH_NAMES = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr",
    5: "May", 6: "Jun", 7: "Jul", 8: "Aug",
    9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"
}

OUTPUT_FOLDER_NAMES = {"pictures", "video", "duplicates"}

# Pattern matching files already renamed by this script: YYYYMMDD_HHMMSS_NNNN.ext
RENAMED_PATTERN = re.compile(r"^\d{8}_\d{6}_(\d{4})\.")


# -- Output-folder guard ------------------------------------------------------
def is_output_folder(path: Path, dest: Path) -> bool:
    """True if path is (or is inside) an output folder created by this script."""
    try:
        dest_resolved = dest.resolve()
        rel = path.resolve().relative_to(dest_resolved)
    except ValueError:
        return False

    parts = rel.parts
    if not parts:
        return False

    top = parts[0]
    if top in OUTPUT_FOLDER_NAMES:
        return True

    # Year folders: direct child of dest AND exactly 4 digits
    if len(top) == 4 and top.isdigit():
        year_dir = dest_resolved / top
        try:
            resolved = path.resolve()
            if resolved == year_dir:
                return True
            resolved.relative_to(year_dir)
            return True
        except ValueError:
            pass

    return False


def should_skip(path: Path, source: Path, dest: Path) -> bool:
    """True if path should be excluded from scanning."""
    try:
        resolved        = path.resolve()
        source_resolved = source.resolve()
        dest_resolved   = dest.resolve()
    except Exception:
        resolved        = path
        source_resolved = source
        dest_resolved   = dest

    if resolved == dest_resolved and dest_resolved != source_resolved:
        return True

    return is_output_folder(resolved, dest_resolved)


# -- EXIF helpers -------------------------------------------------------------
def get_exif(filepath: Path):
    try:
        img = Image.open(filepath)
        raw = img._getexif()
        if not raw:
            return None
        return {TAGS.get(tag, tag): value for tag, value in raw.items()}
    except Exception:
        return None


def has_camera_exif(exif) -> bool:
    if not exif:
        return False
    return bool(exif.get("Make") or exif.get("Model"))


def get_exif_date(exif):
    if not exif:
        return None
    for key in ("DateTimeOriginal", "DateTime", "DateTimeDigitized"):
        raw = exif.get(key)
        if raw:
            try:
                return datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                continue
    return None


def get_modified_date(filepath: Path) -> datetime:
    return datetime.fromtimestamp(filepath.stat().st_mtime)


# -- Sequence numbering -------------------------------------------------------
def get_next_seq(dst_dir: Path) -> int:
    """Return the next available sequence number in dst_dir (max existing + 1)."""
    max_seq = 0
    if dst_dir.exists():
        for f in dst_dir.iterdir():
            if f.is_file():
                m = RENAMED_PATTERN.match(f.name)
                if m:
                    max_seq = max(max_seq, int(m.group(1)))
    return max_seq + 1


def build_sorted_name(dt: datetime, seq: int, ext: str) -> str:
    """YYYYMMDD_HHMMSS_NNNN.ext"""
    return dt.strftime("%Y%m%d_%H%M%S") + "_" + str(seq).zfill(4) + ext.lower()


# -- File operations ----------------------------------------------------------
def move_renamed(src: Path, dst_dir: Path, dt: datetime, seq: int, dry_run: bool,
                 use_copy: bool = False):
    """Move or copy file with a new chronological name. Returns (new_filename, seq_used)."""
    ext = src.suffix.lower()
    new_name = build_sorted_name(dt, seq, ext)
    dst = dst_dir / new_name

    while dst.exists():
        seq += 1
        new_name = build_sorted_name(dt, seq, ext)
        dst = dst_dir / new_name

    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
        if use_copy:
            shutil.copy2(str(src), str(dst))
        else:
            shutil.move(str(src), str(dst))

    return new_name, seq


def safe_move(src: Path, dst_dir: Path, dry_run: bool, use_copy: bool = False) -> str:
    """Move or copy src keeping original filename. Returns 'moved', 'copied', or 'skipped'."""
    dst = dst_dir / src.name
    if dst.exists():
        return "skipped"
    if not dry_run:
        dst_dir.mkdir(parents=True, exist_ok=True)
        if use_copy:
            shutil.copy2(str(src), str(dst))
        else:
            shutil.move(str(src), str(dst))
    return "copied" if use_copy else "moved"


# -- Scanner ------------------------------------------------------------------
def collect_files(source: Path, dest: Path, photo_only: bool = False, video_only: bool = False):
    """
    Recursively collect FILES only (folders are never added).
      --photo        -> PHOTO_EXTENSIONS only
      --video        -> VIDEO_EXTENSIONS only
      --force-photo  -> ALL_IMAGE_EXTENSIONS (videos excluded, handled separately)
      default        -> ALL_EXTENSIONS
    """
    if photo_only:
        extensions = PHOTO_EXTENSIONS
    elif video_only:
        extensions = VIDEO_EXTENSIONS
    else:
        extensions = ALL_EXTENSIONS

    files = []
    protected = []

    for root, dirs, filenames in os.walk(source):
        root_path = Path(root)

        if should_skip(root_path, source, dest):
            dirs.clear()
            continue

        safe_dirs = []
        for d in dirs:
            sub = root_path / d
            if should_skip(sub, source, dest):
                protected.append(sub)
            else:
                safe_dirs.append(d)
        dirs[:] = safe_dirs

        for fname in filenames:
            fpath = root_path / fname
            if fpath.is_file() and fpath.suffix.lower() in extensions:
                files.append(fpath)

    if protected:
        print("Protected (skipped) output folders:")
        for p in protected:
            print("  [SKIP-DIR] " + str(p))
        print()

    return files


# -- Deduplication ------------------------------------------------------------
def pick_original(candidates: list) -> tuple:
    """Keep copy with camera EXIF. Fallback: keep first."""
    for candidate in candidates:
        exif = get_exif(candidate)
        if has_camera_exif(exif):
            return candidate, [c for c in candidates if c != candidate]
    return candidates[0], candidates[1:]


def deduplicate(files: list, dry_run: bool):
    """Group by (filename, size), delete duplicates. Returns (survivors, count_deleted)."""
    groups = defaultdict(list)
    for fpath in files:
        try:
            key = (fpath.name.lower(), fpath.stat().st_size)
            groups[key].append(fpath)
        except OSError:
            groups[("__error__", id(fpath))].append(fpath)

    to_keep = []
    deleted_count = 0
    log = []

    for candidates in groups.values():
        if len(candidates) == 1:
            to_keep.append(candidates[0])
            continue

        original, dupes = pick_original(candidates)
        to_keep.append(original)
        log.append("  [DUP-KEEP]   " + str(original))

        for dupe in dupes:
            log.append("  [DUP-DELETE] " + str(dupe))
            deleted_count += 1
            if not dry_run:
                try:
                    dupe.unlink()
                except Exception as e:
                    log.append("    WARNING: could not delete " + str(dupe) + " -- " + str(e))

    if deleted_count > 0:
        print("Duplicate resolution (" + str(deleted_count) + " deleted):")
        for line in log:
            print(line)
        print()

    return to_keep, deleted_count


# -- Main ---------------------------------------------------------------------
def sort_photos(source: Path, dest: Path, dry_run: bool = False,
                photo_only: bool = False, video_sort: bool = False,
                force_photo: bool = False, stop_event=None,
                use_copy: bool = True):
    label = "[DRY RUN] " if dry_run else ""
    method = "COPY" if use_copy else "MOVE"

    print(label + "Photo & Video Sorter")
    print(label + "  Source      : " + str(source))
    print(label + "  Destination : " + str(dest))
    print(label + "  Method      : " + method)

    if force_photo:
        print(label + "  Scan mode   : all images forced as photos (--force-photo)")
    elif photo_only:
        print(label + "  Scan mode   : photo files only (--photo)")
    elif video_sort:
        print(label + "  Scan mode   : video files only, sorted by date (--video)")
    else:
        print(label + "  Scan mode   : all images and videos")
    print()

    # Step 1: collect files
    print("Scanning for files...")
    all_files = collect_files(source, dest, photo_only=(photo_only or force_photo), video_only=video_sort)
    if video_sort:
        label2 = "video file(s)"
    elif photo_only:
        label2 = "photo file(s)"
    elif force_photo:
        label2 = "image file(s)"
    else:
        label2 = "file(s)"
    print("Found " + str(len(all_files)) + " " + label2 + ".\n")

    if not all_files:
        print("Nothing to do.")
        return

    # Step 2: deduplicate (Move mode only — Copy mode never deletes from source)
    if use_copy:
        files, removed = all_files, 0
    else:
        print("Checking for duplicates (filename + size)...")
        files, removed = deduplicate(all_files, dry_run)
        if removed == 0:
            print("No duplicates found.\n")
        else:
            print(str(removed) + " duplicate(s) permanently deleted.\n")

    # Step 3: classify files
    sorted_items = []   # (fpath, datetime, dst_dir) -- renamed chronologically
    flat_items   = []   # (fpath, dst_dir)            -- original name kept

    for fpath in files:
        ext = fpath.suffix.lower()

        if video_sort:
            # --video: only video files, all sorted into /video/year/Mon/
            dt = get_modified_date(fpath)
            year  = str(dt.year)
            month = MONTH_NAMES[dt.month]
            sorted_items.append((fpath, dt, dest / "video" / year / month))

        elif ext in ALL_IMAGE_EXTENSIONS:
            if force_photo:
                # --force-photo: every image is treated as a camera photo
                # use EXIF date when available, otherwise fall back to modified date
                exif = get_exif(fpath)
                dt = get_exif_date(exif) or get_modified_date(fpath)
            elif ext in PHOTO_EXTENSIONS:
                exif = get_exif(fpath)
                if not has_camera_exif(exif):
                    flat_items.append((fpath, dest / "pictures"))
                    continue
                dt = get_exif_date(exif) or get_modified_date(fpath)
            else:
                # Non-photo image format (PNG, GIF, etc.) without --force-photo
                flat_items.append((fpath, dest / "pictures"))
                continue

            year  = str(dt.year)
            month = MONTH_NAMES[dt.month]
            sorted_items.append((fpath, dt, dest / year / month))

        elif ext in VIDEO_EXTENSIONS:
            flat_items.append((fpath, dest / "video"))

        else:
            flat_items.append((fpath, dest / "pictures"))

    # Sort renamed items oldest-first before assigning sequence numbers
    sorted_items.sort(key=lambda x: x[1])

    print("Sorting " + str(len(sorted_items)) + " dated file(s) + "
          + str(len(flat_items)) + " flat file(s)...\n")

    stats = {"photo": 0, "video_sorted": 0, "picture": 0, "video_flat": 0, "skipped": 0, "error": 0}
    log_lines = []
    folder_seq = {}

    # -- Renamed items --
    for fpath, dt, dst_dir in sorted_items:
        if stop_event and stop_event.is_set():
            print("\n[Stopped by user]")
            break
        if dst_dir not in folder_seq:
            folder_seq[dst_dir] = get_next_seq(dst_dir)

        seq = folder_seq[dst_dir]
        try:
            new_name, seq_used = move_renamed(fpath, dst_dir, dt, seq, dry_run, use_copy)
            folder_seq[dst_dir] = seq_used + 1

            if fpath.suffix.lower() in VIDEO_EXTENSIONS:
                stats["video_sorted"] += 1
                tag = "VIDEO"
            else:
                stats["photo"] += 1
                tag = "PHOTO"

            log_lines.append(
                "  [" + tag + "]   " + fpath.name + "  ->  " + str(dst_dir) + "/" + new_name
            )
        except Exception as e:
            stats["error"] += 1
            log_lines.append("  [ERROR]   " + fpath.name + "  -- " + str(e))

    # -- Flat items --
    for fpath, dst_dir in flat_items:
        if stop_event and stop_event.is_set():
            print("[Stopped by user]")
            break
        try:
            result = safe_move(fpath, dst_dir, dry_run, use_copy)
            if result in ("moved", "copied"):
                if fpath.suffix.lower() in VIDEO_EXTENSIONS:
                    stats["video_flat"] += 1
                    tag = "VIDEO"
                else:
                    stats["picture"] += 1
                    tag = "PICTURE"
                log_lines.append("  [" + tag + "]   " + fpath.name + "  ->  " + str(dst_dir))
            else:
                stats["skipped"] += 1
                if use_copy:
                    log_lines.append("  [SKIP]    The file " + fpath.name + " is duplicate, skipping...")
                else:
                    log_lines.append("  [SKIP]    " + fpath.name + "  (already exists in " + str(dst_dir) + ")")
        except Exception as e:
            stats["error"] += 1
            log_lines.append("  [ERROR]   " + fpath.name + "  -- " + str(e))

    for line in log_lines:
        print(line)

    sep = "-" * 50
    print("\n" + sep)
    print(label + "Results:")
    print("  Duplicates deleted      : " + str(removed))
    print("  Photos sorted by date   : " + str(stats["photo"]))
    if video_sort:
        print("  Videos sorted by date   : " + str(stats["video_sorted"]))
    else:
        print("  Videos moved (flat)     : " + str(stats["video_flat"]))
    print("  Moved to /pictures/     : " + str(stats["picture"]))
    print("  Skipped (name conflict) : " + str(stats["skipped"]))
    print("  Errors                  : " + str(stats["error"]))
    print(sep + "\n")

    if dry_run:
        print("This was a dry run -- no files were moved or deleted.")
        print("Run without --dry-run to apply changes.")


# -- GUI (launched with --windows) --------------------------------------------
def launch_gui():
    import queue as _queue
    import threading
    import tkinter as tk
    from tkinter import ttk, filedialog, scrolledtext

    class _Writer:
        """Routes write() calls into a thread-safe queue so the GUI thread can drain it."""
        def __init__(self, q):
            self.q = q
        def write(self, text):
            self.q.put(text)
        def flush(self):
            pass

    class App:
        def __init__(self, root):
            self.root = root
            root.title("Photo & Video Sorter")
            root.minsize(750, 580)
            root.columnconfigure(0, weight=1)
            root.rowconfigure(5, weight=1)

            self._q = _queue.Queue()
            self._stop = threading.Event()
            self._build()
            self._poll()

        # ------------------------------------------------------------------ UI
        def _build(self):
            P = {"padx": 8, "pady": 4}

            # Folder inputs
            ff = ttk.LabelFrame(self.root, text="Folders")
            ff.grid(row=0, column=0, sticky="ew", **P)
            ff.columnconfigure(1, weight=1)

            ttk.Label(ff, text="Source:").grid(row=0, column=0, sticky="w", **P)
            self._src = tk.StringVar(value="")
            ttk.Entry(ff, textvariable=self._src).grid(row=0, column=1, sticky="ew", **P)
            ttk.Button(ff, text="Browse…",
                       command=lambda: self._browse(self._src, "Select source folder")
                       ).grid(row=0, column=2, **P)

            ttk.Label(ff, text="Destination:").grid(row=1, column=0, sticky="w", **P)
            self._dst = tk.StringVar(value=str(Path.cwd()))
            ttk.Entry(ff, textvariable=self._dst).grid(row=1, column=1, sticky="ew", **P)
            ttk.Button(ff, text="Browse…",
                       command=lambda: self._browse(self._dst, "Select destination folder")
                       ).grid(row=1, column=2, **P)

            # Scan-mode radio buttons (mutually exclusive)
            mf = ttk.LabelFrame(self.root, text="Scan mode")
            mf.grid(row=1, column=0, sticky="ew", **P)

            self._mode = tk.StringVar(value="all")
            for i, (label, val) in enumerate([
                ("All files  (photos by EXIF, rest to /pictures/ or /video/)", "all"),
                ("Photos only  (JPG, HEIC, RAW …)",                           "photo"),
                ("Videos only  (sorted by date into /video/<year>/<Mon>/)",    "video"),
                ("Force photo  (every image treated as camera photo)",         "force"),
            ]):
                ttk.Radiobutton(mf, text=label, variable=self._mode, value=val).grid(
                    row=i, column=0, sticky="w", padx=12, pady=2)

            # Method (Copy / Move)
            mthf = ttk.LabelFrame(self.root, text="Method")
            mthf.grid(row=2, column=0, sticky="ew", **P)

            self._method = tk.StringVar(value="copy")
            ttk.Radiobutton(mthf, text="Copy  (source files are never deleted)",
                            variable=self._method, value="copy").grid(
                row=0, column=0, sticky="w", padx=12, pady=2)
            ttk.Radiobutton(mthf, text="Move  (source files are moved to destination)",
                            variable=self._method, value="move").grid(
                row=1, column=0, sticky="w", padx=12, pady=2)

            # Options
            of = ttk.Frame(self.root)
            of.grid(row=3, column=0, sticky="w", **P)
            self._dry = tk.BooleanVar(value=True)
            ttk.Checkbutton(of,
                            text="Dry run  (preview only — no files are moved or deleted)",
                            variable=self._dry).pack(side="left")

            # Start / Stop buttons
            bf = ttk.Frame(self.root)
            bf.grid(row=4, column=0, sticky="ew", **P)
            self._btn_start = ttk.Button(bf, text="Start", command=self._start, width=14)
            self._btn_start.pack(side="left", padx=4)
            self._btn_stop = ttk.Button(bf, text="Stop", command=self._stop_sort,
                                        width=14, state="disabled")
            self._btn_stop.pack(side="left", padx=4)

            # Scrollable read-only output
            lf = ttk.LabelFrame(self.root, text="Output")
            lf.grid(row=5, column=0, sticky="nsew", **P)
            lf.rowconfigure(0, weight=1)
            lf.columnconfigure(0, weight=1)

            self._txt = scrolledtext.ScrolledText(
                lf, state="disabled", wrap="word",
                bg="#1e1e1e", fg="#d4d4d4",
                font=("Consolas", 10), relief="flat",
            )
            self._txt.grid(row=0, column=0, sticky="nsew", padx=2, pady=2)

        # --------------------------------------------------------------- actions
        def _browse(self, var, title):
            path = filedialog.askdirectory(title=title)
            if path:
                var.set(path)

        def _start(self):
            src_str = self._src.get().strip()
            dst_str = self._dst.get().strip()

            if not src_str:
                self._append("Error: source folder is required.\n")
                return
            src = Path(src_str)
            if not src.exists() or not src.is_dir():
                self._append(f"Error: source folder does not exist: {src}\n")
                return

            dst = Path(dst_str) if dst_str else Path.cwd()
            if dst_str and (not dst.exists() or not dst.is_dir()):
                self._append(f"Error: destination folder does not exist: {dst}\n")
                return

            self._stop.clear()
            self._btn_start.config(state="disabled")
            self._btn_stop.config(state="normal")
            self._txt.config(state="normal")
            self._txt.delete("1.0", "end")
            self._txt.config(state="disabled")

            threading.Thread(
                target=self._worker,
                args=(src, dst, self._dry.get(), self._mode.get(),
                      self._method.get() == "copy"),
                daemon=True,
            ).start()

        def _stop_sort(self):
            self._stop.set()
            self._append("\n[Stop requested — finishing current file…]\n")
            self._btn_stop.config(state="disabled")

        def _worker(self, src, dst, dry, mode, use_copy):
            old_out, old_err = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = _Writer(self._q)
            try:
                sort_photos(
                    source=src, dest=dst, dry_run=dry,
                    photo_only=(mode == "photo"),
                    video_sort=(mode == "video"),
                    force_photo=(mode == "force"),
                    stop_event=self._stop,
                    use_copy=use_copy,
                )
            except Exception as e:
                self._q.put(f"\n[Unhandled error] {e}\n")
            finally:
                sys.stdout = old_out
                sys.stderr = old_err
                self._q.put(None)   # sentinel: sort finished

        # ---------------------------------------------------------- output helpers
        def _append(self, text):
            self._txt.config(state="normal")
            self._txt.insert("end", text)
            self._txt.see("end")
            self._txt.config(state="disabled")

        def _poll(self):
            """Drain the output queue every 50 ms on the GUI thread."""
            try:
                while True:
                    item = self._q.get_nowait()
                    if item is None:
                        self._btn_start.config(state="normal")
                        self._btn_stop.config(state="disabled")
                    else:
                        self._append(item)
            except _queue.Empty:
                pass
            self.root.after(50, self._poll)

    root = tk.Tk()
    root.geometry("960x640")
    App(root)
    root.mainloop()


# -- Entry point --------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Sort photos and videos into year/month folder structure."
    )
    parser.add_argument(
        "--path",
        type=str,
        default=None,
        metavar="SOURCE-FOLDER",
        help="Folder to scan (default: built-in source)"
    )
    parser.add_argument(
        "--destination",
        type=str,
        default=None,
        metavar="DESTINATION-FOLDER",
        help="Output folder (default: current working directory)"
    )
    parser.add_argument(
        "--photo",
        action="store_true",
        help="Scan photo formats only (JPG/HEIC/RAW etc.)"
    )
    parser.add_argument(
        "--video",
        action="store_true",
        help="Scan video files only and sort by date into /video/<year>/<Mon>/"
    )
    parser.add_argument(
        "--force-photo",
        action="store_true",
        dest="force_photo",
        help="Treat every image file as a camera photo (EXIF date or modified date) and sort into /year/Mon/"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview actions without moving or deleting any files"
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy files to destination (source is never modified). Default."
    )
    parser.add_argument(
        "--move",
        action="store_true",
        help="Move files to destination (source duplicates are deleted)."
    )
    parser.add_argument(
        "--windows",
        action="store_true",
        help="Launch the graphical tkinter UI"
    )
    parser.add_argument(
        "--version", "-v",
        action="version",
        version=f"Application version: {VERSION_ID}"
    )
    if len(sys.argv) == 1:
        parser.print_help()
        sys.exit(0)

    args = parser.parse_args()

    if args.windows:
        launch_gui()
        sys.exit(0)

    # Validate mutually exclusive flags
    active_modes = sum([args.photo, args.video, args.force_photo])
    if active_modes > 1:
        print("Error: --photo, --video, and --force-photo cannot be combined.")
        sys.exit(1)

    if args.copy and args.move:
        print("Error: --copy and --move cannot be combined.")
        sys.exit(1)

    # --move opts in to destructive mode; everything else defaults to copy
    use_copy = not args.move

    if not args.path:
        parser.error("--path SOURCE-FOLDER is required")
    source = Path(args.path)
    if not source.exists():
        print("Error: source path does not exist: " + str(source))
        sys.exit(1)
    if not source.is_dir():
        print("Error: source path is not a folder: " + str(source))
        sys.exit(1)

    if not args.destination:
        parser.error("--destination DESTINATION-FOLDER is required")
    dest = Path(args.destination)
    if not dest.exists():
        print("Error: destination path does not exist: " + str(dest))
        sys.exit(1)
    if not dest.is_dir():
        print("Error: destination path is not a folder: " + str(dest))
        sys.exit(1)

    sort_photos(source=source, dest=dest, dry_run=args.dry_run,
                photo_only=args.photo, video_sort=args.video,
                force_photo=args.force_photo, use_copy=use_copy)
