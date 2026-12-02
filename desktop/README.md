# Desktop NCM Converter CLI

Thin, zero-dependency command-line tools for converting NetEase Cloud Music (`.ncm`) files into their original `.mp3` or `.flac` audio with metadata and cover art restored.

Three parallel implementations — **Node.js**, **Python**, and **Rust** — share the exact same CLI syntax, flags, output format, exit codes, and produce byte-for-byte identical `.mp3` and `.flac` files.

> **Note:** This desktop suite is standalone and separate from the Android local-VPN proxy in [`../Easy163`](../Easy163).

## Key Features

- **Zero external dependencies:** Uses only each language's standard library (no `npm install`, no `pip install`, no Cargo crates).
- **Same-folder batch conversion:** Pass a folder path to recursively find all `.ncm` files (case-insensitive) and write each `.mp3`/`.flac` next to its source `.ncm` file.
- **Metadata & cover art restoration:** Writes ID3v2.3 tags (`TIT2`, `TPE1`, `TALB`, `APIC`) for MP3 and `VORBIS_COMMENT` + `PICTURE` blocks for FLAC.
- **Safe by default:** Never modifies or deletes source `.ncm` files, skips existing outputs unless `-f`/`--overwrite` is passed, and writes via a sibling temporary file with atomic replacement.

## Quickstart (Windows PowerShell / CMD)

Run from the repository root (or invoke the scripts/binary directly from anywhere):

### Node.js (Node >= 18)

```powershell
# Convert all .ncm files under a folder (recursive, output in same folders)
node desktop/node/ncm-convert.mjs "D:\Music\CloudMusic"

# Or use the Windows CMD wrapper
desktop\node\ncm-convert.cmd "D:\Music\CloudMusic"
```

### Python (Python >= 3.10)

```powershell
# Convert all .ncm files under a folder (recursive, output in same folders)
python desktop/python/ncm_convert.py "D:\Music\CloudMusic"

# Or use the Windows CMD wrapper
desktop\python\ncm-convert.cmd "D:\Music\CloudMusic"
```

### Rust (Standalone Portable `.exe`)

Build once (zero crates downloaded):

```powershell
cargo build --release --manifest-path desktop/rust/Cargo.toml
```

Run the compiled binary (`desktop\rust\target\release\ncm-convert.exe`):

```powershell
# Convert all .ncm files under a folder (recursive, output in same folders)
desktop\rust\target\release\ncm-convert.exe "D:\Music\CloudMusic"
```

### More Examples

```powershell
# Convert specific files and folders together, overwriting existing outputs
desktop\rust\target\release\ncm-convert.exe -f "D:\Music\song.ncm" "D:\Music\Album"

# Convert only the top-level folder (skip subfolders)
node desktop/node/ncm-convert.mjs --no-recursive "D:\Music\CloudMusic"

# Extract decrypted audio only without rewriting ID3/FLAC tags or cover art
python desktop/python/ncm_convert.py --no-tags "D:\Music\CloudMusic"

# Convert a filename starting with `-` using `--`
# (In PowerShell, quote `"--"` so PowerShell passes it through to the CLI)
desktop\rust\target\release\ncm-convert.exe "--" -track.ncm
```

## Shared CLI Reference

```text
Usage:
  ncm-convert [options] <path> [path...]
```

### Options

| Option | Description |
| --- | --- |
| `-f`, `--overwrite` | Overwrite existing output `.mp3`/`.flac` files instead of skipping |
| `--no-recursive` | Do not scan subfolders when a folder path is given |
| `--no-tags` | Write decrypted audio only; do not rewrite ID3/FLAC tags or cover art |
| `-h`, `--help` | Show help message and exit |
| `-V`, `--version` | Show version (`ncm-convert 0.1.0`) and exit |
| `--` | Stop parsing options; treat all remaining arguments as literal paths |

Options may appear before, after, or mixed with `<path>` arguments.

### Output Format

- **stdout:**
  - `[OK]   <input_path> -> <output_filename>`
  - `[SKIP] <input_path> (<output_filename> already exists)`
  - `No .ncm files found.` (when a folder contains no `.ncm` files and no errors occurred)
  - `Done: <converted> converted, <skipped> skipped, <failed> failed.`
- **stderr:**
  - `[WARN] <input_path>: <reason>` (non-fatal warning, e.g., missing metadata)
  - `[ERR]  <input_path>: <reason>` (per-file or missing-path failure)

### Exit Codes

| Code | Meaning |
| --- | --- |
| `0` | Success (all discovered files converted or skipped, or no `.ncm` files found) |
| `1` | One or more paths or files failed |
| `2` | Invalid CLI arguments or usage error |

## Running Tests

Run each implementation's unit tests plus `desktop/tests/test_all.py` (which verifies byte-for-byte parity across all three CLIs) from the repository root:

```powershell
node --test desktop/node/test/ncm.test.mjs
python -m unittest desktop/python/test_ncm.py -v
cargo test --manifest-path desktop/rust/Cargo.toml
python -m unittest desktop/tests/test_all.py -v
```
