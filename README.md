<div align="center">

<img src="assets/icon.png" width="120" alt="ArchiveX Logo"/>

# ArchiveX

**Intelligent file organizer with a dark, professional UI**

[![Python](https://img.shields.io/badge/Python-3.11-blue?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![CustomTkinter](https://img.shields.io/badge/UI-CustomTkinter-00c2ff?style=flat-square)](https://github.com/TomSchimansky/CustomTkinter)
[![Platform](https://img.shields.io/badge/Platform-Windows-0078d4?style=flat-square&logo=windows&logoColor=white)](https://microsoft.com/windows)
[![License](https://img.shields.io/badge/License-MIT-green?style=flat-square)](LICENSE)
[![Version](https://img.shields.io/badge/Version-1.0-success?style=flat-square)](https://github.com/Nezalya/archivex/releases)

*Move files from a source folder into their destination folders automatically, based on keyword rules you define — no scripting required.*

</div>

---

## Overview

ArchiveX is a desktop application for Windows that automates file organization. You define rules — each rule maps a keyword to a destination folder — and ArchiveX scans a source folder, matches each file against your rules, and moves it to the right place.

Built for speed: files are moved concurrently using a thread pool, and cross-disk operations use atomic copy+verify+delete to guarantee no data loss.

---

## Screenshots

![ArchiveX Screenshot](assets/screenshot.png)

---

## Features

- **Keyword rules** — each rule pairs a keyword with a specific destination folder; files whose names contain the keyword are moved there automatically
- **Rule management** — add, delete, and search rules from the UI; sort by creation date or destination name
- **Concurrent processing** — configurable number of parallel workers (1–8) for maximum throughput
- **Atomic file moves** — cross-disk transfers copy first, verify file integrity, then delete the source; your files are never lost on error
- **Folder support** — optionally move entire folders (not just individual files)
- **Extension filter** — process only specific file types (e.g. `.mp4`, `.mov`) or all types
- **Simulation mode** — preview exactly what would happen without moving anything
- **Real-time log** — color-coded output showing every move, skip, overwrite, or error as it happens
- **Log export** — optionally save the session log as a `.txt` file after each run
- **Persistent config** — rules, source folder, and settings are saved automatically between sessions
- **Standalone `.exe`** — no Python installation required on target machines

---

## How It Works

```
Source Folder
│
├── alala 2.mp4                   →   rule "alala"   →   C:\Users\jeyre\Downloads\Prueba\Videos\alala videos\
├── alala.mp4                     →   rule "alala"   →   C:\Users\jeyre\Downloads\Prueba\Videos\alala videos\
├── pdfVideos.mp4                 →   rule "pdf"     →   C:\Users\jeyre\Downloads\Prueba\Portable Document Format\
├── pepepe.mp4                    →   rule "pepepe"  →   C:\Users\jeyre\Downloads\Prueba\Videos\pepepe videos\
├── Portable Document Format/     →   no match       →   IGNORED (stays in place)
├── Videos/                       →   no match       →   IGNORED (stays in place)
└── ...
```

Each file name is checked against all rules (case-insensitive substring match). First match wins. Files with no match are logged as `IGNORED` and left untouched.

---

## File Move Logic

| Situation | Action |
|-----------|--------|
| File not in destination | Move (atomic) |
| File exists — same size | `OMITIDO` — skipped, not touched |
| File exists — different size | `SOBREESCRITO` — replaced atomically |
| No rule matches | `IGNORADO` — logged, stays in source |
| OS/IO error | `ERROR` — source file kept intact |

Cross-disk moves use `shutil.copy2()` → size verification → `tmp.replace(dst)` → `src.unlink()`. If any step fails, the source file is untouched.

---

## Installation

### Option A — Download the `.exe` (recommended)

1. Download `ArchiveX.exe` from [Releases](https://github.com/Nezalya/archivex/releases)
2. Place it anywhere and run it — no installation needed

### Option B — Run from source

**Requirements:** Python 3.11+

```bash
git clone https://github.com/Nezalya/archivex.git
cd archivex
pip install customtkinter
python archivex.py
```

### Option C — Build the `.exe` yourself

```bash
pip install customtkinter pyinstaller
pyinstaller archivex.spec
# Output: dist/ArchiveX.exe
```

---

## Configuration

Settings are saved automatically to `~/.archivex_config.json`. You can configure everything from the UI — no manual editing needed.

| Setting | Description |
|---------|-------------|
| Source folder | Folder to scan on each run |
| Rules | Keyword → destination folder mappings |
| Workers | Number of concurrent file operations (1–8) |
| Include folders | Move entire folders, not just files |
| Extensions | File types to process (empty = all types) |
| Simulation mode | Dry run — shows what would happen without moving |
| Save log | Export session log as `.txt` after each run |
| Font size | Small / Normal / Large for the log panel |

---

## Project Structure

```
archivex/
├── archivex.py           — main application
├── archivex.spec         — PyInstaller build spec
├── archivex.ico          — application icon
├── requirements.txt      — Python dependencies
├── assets/
│   ├── icon.png          — icon for README
│   └── screenshot.png    — screenshot for README
└── README.md
```

---

## Built With

- [Python 3.11](https://python.org) — core language
- [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) — modern dark UI framework
- [PyInstaller](https://pyinstaller.org) — standalone `.exe` packaging
- `ThreadPoolExecutor` — concurrent file processing
- `shutil` + `pathlib` — atomic file operations

---

## Author

**Jeyren.MPG**
[github.com/Nezalya](https://github.com/Nezalya)

---

<div align="center">
<sub>ArchiveX v1.0 — by Jeyren.MPG</sub>
</div>
