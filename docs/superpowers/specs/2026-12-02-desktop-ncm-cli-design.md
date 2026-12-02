# Desktop NCM Converter CLI Suite — Design Document

**Date:** 2026-12-02  
**Status:** Approved  
**Scope:** Project — three parallel, zero-dependency desktop CLI implementations (Node.js, Rust, Python) with identical usage and behavior.

---

## 1. Intent & Why

Build a thin, lean, easy-to-use and easy-to-understand desktop command-line tool that converts local NetEase Cloud Music (`*.ncm`) files into their embedded original audio format (`.mp3` or `.flac`), supporting batch conversion of all `.ncm` files under a folder directly into the same folder.

### Context on Existing Repository
The existing Android application under [`Easy163/`](../../../Easy163) (documented in [`README.md`](../../../README.md)) is a local-VPN HTTP proxy that intercepts `music.163.com` requests and redirects playback/downloads to third-party providers. It contains **no** `.ncm` file decoding code.

The desktop converter suite is therefore a clean-room `.ncm` file converter placed in a separate `desktop/` directory alongside `Easy163/`, leaving `Easy163/` completely untouched.

### Why Three Implementations
The user chose to build **all three** desktop CLI implementations — **Node.js**, **Rust**, and **Python** — with an **identical CLI interface and conversion semantics**, so:
- Each runtime option is immediately available depending on the target machine (zero-build script with Node.js or Python, or a standalone portable `.exe` with Rust).
- All three share the same small, clean architecture and can be cross-verified against each other for byte-for-byte identical outputs.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Batch folder conversion to the same folder:** Given a directory path, discover all `*.ncm` files (recursively by default) and write each converted file next to its source (e.g., `dir/sub/song.ncm` -> `dir/sub/song.mp3` or `dir/sub/song.flac`). Also accept one or more individual `.ncm` files or directories as positional arguments.
- **Identical usage across Node.js, Rust, and Python:** Same command syntax, flags, output formatting, exit codes, and edge-case handling.
- **Thin, lean, zero external dependencies** *(our call — see Section 4)*: Every implementation relies exclusively on its language's standard library so there is no `npm install`, no `pip install`/virtualenv setup, and no Cargo network download required to build or run.
- **Metadata and cover art restoration:** Preserve title (`musicName`), artists (`artist` joined by `/`), album (`album`), and embedded cover image (JPEG/PNG) in output MP3 (ID3v2.3) and FLAC (`VORBIS_COMMENT` + `PICTURE`) files.
- **Safe by default:** Never modify or delete source `.ncm` files, never overwrite existing `.mp3`/`.flac` files unless `--overwrite` is passed, and write via a sibling temporary file + atomic rename so failed or interrupted runs do not leave partial audio files behind.

### Non-Goals
- Porting `Easy163`'s Android VPN or HTTP request-hooking proxy.
- Audio transcoding/re-encoding (e.g., FLAC to MP3 via FFmpeg). `.ncm` containers already store MP3 or FLAC; conversion is lossless extraction + metadata restoration.
- GUI, system tray icon, or background folder-watcher daemon.
- Any edits to [`Easy163/`](../../../Easy163).

### Anti-Goals
- Heavy third-party dependency trees (`node_modules`, Cargo crate graphs, Python native-extension wheels).
- Divergent CLI flags, error messages, or edge-case behavior across the Node.js, Rust, and Python versions.
- Unreadable cleverness or over-engineered frameworks — each implementation should stay concise (~250–450 lines of straightforward code) so a reader can understand the full flow in minutes.

---

## 3. Approaches Considered & Decision

Grounded in toolchains already installed on the user's machine (Node.js v24.19.0, Rust 1.97.1 / Cargo, Python 3.14.7):

| Approach | Strengths | Trade-offs |
| --- | --- | --- |
| **1. Zero-dependency Node.js CLI** | Built-in `node:crypto` (AES-128-ECB), `Buffer` (Base64), `node:fs`; zero install, zero build step, ~250 lines of plain JS. | Requires Node.js installed to run; small self-contained tag writer instead of a full tagging library. |
| **2. Rust standalone binary CLI** | Compiles to one tiny portable native `.exe` (~200–350 KB) with zero runtime dependency and fastest batch throughput. | Requires one-time `cargo build --release`; slightly more code for JSON/AES if kept dependency-free. |
| **3. Python CLI** | Familiar, widely readable scripting syntax; runs directly with `python`. | Python stdlib lacks AES; either requires third-party `pycryptodome`/`mutagen` or a compact ~80-line pure-Python AES-128-ECB module (which is fast because AES only runs on ~300 bytes of header per file, not the audio payload). |

**Decision (user choice):** Build **all three** approaches while keeping their CLI usage and behavior identical.

**Our call (zero external dependencies across all three):**
- In `.ncm`, AES-128-ECB is only used on two tiny header blocks (~128 B key + ~300 B metadata; `< 1 ms` even in pure Python), while the megabyte audio payload uses a 256-byte RC4-derived XOR lookup table.
- Keeping **Node.js**, **Python**, and **Rust** all zero-dependency makes every implementation completely self-contained, instantly runnable/buildable offline, and easy to read end-to-end without managing `node_modules`, Python venvs/wheels (especially on Python 3.14), or crates.io downloads.

---

## 4. Constraints & Environment

- Target desktop OS: **Windows primary** (also POSIX-compatible in code so macOS/Linux work naturally).
- Windows console safety: stdout/stderr status output uses plain ASCII prefixes (`[OK]`, `[SKIP]`, `[WARN]`, `[ERR]`) while file paths and embedded tags preserve full UTF-8 / Unicode (including CJK song names and paths).
- Installed toolchains verified on this machine:
  - Node.js `v24.19.0`
  - Python `3.14.7` (no third-party crypto/tag packages installed)
  - Rust `rustc 1.97.1` / `cargo`
- Git workflow constraint: commit all work on a new feature branch (never directly to `master`).

---

## 5. Repository Layout *(our call)*

```text
desktop/
  README.md                 # Shared quickstart, flags reference, and build/run instructions
  node/
    ncm-convert.mjs         # CLI entry point (Node >= 18)
    ncm-convert.cmd         # Windows CMD wrapper: @node "%~dp0ncm-convert.mjs" %*
    lib/
      ncm.mjs               # NCM binary parser & AES/RC4 decryptor
      tags.mjs              # Minimal ID3v2.3 (MP3) & FLAC metadata/cover writer
  python/
    ncm_convert.py          # CLI entry point (Python >= 3.10)
    ncm-convert.cmd         # Windows CMD wrapper: @python "%~dp0ncm_convert.py" %*
    ncm_lib/
      __init__.py
      aes.py                # Minimal pure-Python AES-128-ECB decrypt
      ncm.py                # NCM binary parser & RC4 decryptor
      tags.py               # Minimal ID3v2.3 (MP3) & FLAC metadata/cover writer
  rust/
    Cargo.toml              # Package `ncm-convert`, edition 2021, zero dependencies
    src/
      main.rs               # CLI entry point
      aes.rs                # Minimal AES-128-ECB decrypt
      json.rs               # Minimal UTF-8 JSON parser for NCM metadata
      ncm.rs                # NCM binary parser & RC4 decryptor
      tags.rs               # Minimal ID3v2.3 (MP3) & FLAC metadata/cover writer
  tests/
    test_all.py             # Cross-implementation test harness (runs Node, Python, Rust CLIs)
```

---

## 6. Unified CLI Contract

All three tools expose the exact same interface:

```text
Usage:
  ncm-convert [options] <path> [path...]

Arguments:
  <path>            One or more .ncm files or folders containing .ncm files.
                    Converted files are written into the same folder as each .ncm file.

Options:
  -f, --overwrite   Overwrite existing output .mp3/.flac files instead of skipping
  --no-recursive    Do not scan subfolders when a folder path is given
  --no-tags         Write decrypted audio only; do not rewrite ID3/FLAC tags or cover art
  -h, --help        Show this help message and exit
  -V, --version     Show version (`ncm-convert 0.1.0`) and exit
```

### Argument & Path Rules
- Options may appear before, after, or mixed with positional `<path>` arguments; `--` ends option parsing so subsequent tokens are treated as literal paths.
- Directory scanning:
  - Recursive by default; disabled by `--no-recursive`.
  - Matches files whose extension is `.ncm` case-insensitively (`.ncm`, `.NCM`, etc.).
  - Ignores symlinks to directories during recursive traversal to prevent infinite loops.
  - Sorts discovered file paths lexicographically (case-normalized on Windows, standard codepoint order) for deterministic output across all three CLIs.
  - If a directory contains zero `.ncm` files (and no other paths failed/produced files), prints `No .ncm files found.` to stdout and exits `0`.
- Missing path or unreadable file:
  - Prints `[ERR]  <path>: <reason>` to stderr, increments `failed`, continues processing remaining inputs.
- Explicitly passed file without `.ncm` extension:
  - Still attempted; fails cleanly with `[ERR]  <path>: invalid NCM header` if it is not a valid NCM file.
- Invalid/unknown flag or zero positional paths (when neither `--help` nor `--version` is passed):
  - Prints error + short usage hint to stderr and exits with code `2`.

### Output Format (Identical Across All Three)
- **stdout**:
  - Converted: `[OK]   <input_path> -> <output_filename>`
  - Skipped: `[SKIP] <input_path> (<output_filename> already exists)`
  - Empty discovery (when total processed = 0 and failed = 0): `No .ncm files found.`
  - Final summary (whenever at least 1 item was attempted or failed):
    `Done: <converted> converted, <skipped> skipped, <failed> failed.`
- **stderr**:
  - Non-fatal warning (missing metadata or missing cover art): `[WARN] <input_path>: <reason>`
  - Failure: `[ERR]  <input_path>: <reason>`

### Exit Codes
- `0` — Zero failures (all discovered files converted or skipped, or no `.ncm` files found).
- `1` — One or more paths or files failed.
- `2` — Invalid CLI arguments / usage error.

### Safety & Atomicity
- Source `.ncm` files are opened read-only and never modified or deleted.
- Destination path is `<source_dir>/<source_stem>.<ext>` where `<ext>` is `mp3` or `flac`.
- Once `<ext>` is determined (from header + first decrypted audio chunk), if the destination file already exists and `--overwrite` is not set, log `[SKIP]` and stop without decrypting the rest of the file.
- Output is written to a sibling temporary file (`<source_stem>.<ext>.tmp.<pid>`) and renamed atomically over the destination on success (replacing existing file when `--overwrite` is set; on Windows, unlink destination right before rename if rename fails due to existing target). On any error, the temporary file is removed in a cleanup path.

---

## 7. NCM Binary Format & Decoding Specification

All multi-byte integers in the `.ncm` header are unsigned 32-bit little-endian (`uint32 LE`).

1. **Magic header (10 bytes):**
   - Bytes `0..8` must equal `43 54 45 4E 46 44 41 4D` (`"CTENFDAM"`). Otherwise fail with `invalid NCM header`.
   - Bytes `8..10` are skipped (2-byte gap).
2. **RC4 Key Block:**
   - Read `key_len` (`uint32 LE`). Must be `> 0`, a multiple of `16`, and within remaining file size (also sanity-capped at 1 MiB).
   - Read `key_len` bytes, XOR every byte with `0x64`.
   - Decrypt with **AES-128-ECB** using `CORE_KEY`:
     `68 7A 48 52 41 6D 73 6F 35 6B 49 6E 62 61 78 57` (`"hzHRAmso5kInbaxW"`).
   - Remove PKCS#7 padding (validate pad byte `1 <= pad <= 16` and all trailing `pad` bytes equal `pad`).
   - Verify decrypted key starts with `"neteasecloudmusic"` (17 bytes) and strip those 17 bytes to obtain `rc4_key` (must be non-empty).
   - Build 256-byte NCM S-box `box`:
     ```text
     box = [0, 1, ..., 255]
     c = 0; last_byte = 0; key_offset = 0
     for i in 0..256:
         swap = box[i]
         c = (swap + last_byte + rc4_key[key_offset]) & 0xFF
         key_offset = (key_offset + 1) % len(rc4_key)
         box[i] = box[c]
         box[c] = swap
         last_byte = c
     ```
   - Precompute 256-byte periodic stream lookup table `stream_key`:
     ```text
     for i in 0..256:
         j = (i + 1) & 0xFF
         stream_key[i] = box[(box[j] + box[(box[j] + j) & 0xFF]) & 0xFF]
     ```
3. **Metadata Block:**
   - Read `meta_len` (`uint32 LE`). Must fit within remaining file size.
   - If `meta_len == 0`: emit `[WARN] <path>: missing metadata` and proceed with `meta = None`.
   - If `meta_len > 0`:
     - Read `meta_len` bytes, XOR every byte with `0x63`.
     - Verify prefix `"163 key(Don't modify):"` (22 bytes) and strip it.
     - Base64-decode the remainder (ignoring any ASCII whitespace).
     - Decrypt with **AES-128-ECB** using `META_KEY`:
       `23 31 34 6C 6A 6B 5F 21 5C 5D 26 30 55 3C 27 28` (`"#14ljk_!\\]&0U<'("`).
     - PKCS#7 unpad, verify & strip `"music:"` (6 bytes), parse UTF-8 JSON object.
     - Extract:
       - `title`: string `"musicName"` (default `""`)
       - `artist`: array `"artist"` of `[name, id]` pairs -> join non-empty string `pair[0]` values with `"/"` (default `""`)
       - `album`: string `"album"` (default `""`)
       - `format`: lowercase string `"format"` if `"mp3"` or `"flac"` (default `""`)
     - If metadata decryption or JSON parsing fails, emit `[WARN] <path>: invalid metadata (continuing without tags)` and proceed with `meta = None`.
4. **CRC & Cover Image Block (handles both legacy and NetEase 3.x layouts):**
   - Skip **5 bytes** (4-byte CRC32 + 1-byte image version).
   - Read `cover_frame_len` (`uint32 LE`) and `image_len` (`uint32 LE`).
   - Validate `image_len <= remaining_file_size` and (when `cover_frame_len >= image_len`) `cover_frame_len <= remaining_file_size`.
   - If `image_len > 0`: read `image_len` bytes into `cover_data`. Determine MIME type: if `cover_data` starts with PNG signature `89 50 4E 47 0D 0A 1A 0A`, MIME is `"image/png"`; otherwise `"image/jpeg"`.
   - If `cover_frame_len > image_len`: skip `cover_frame_len - image_len` bytes so the stream is positioned exactly at the start of the encrypted audio payload.
   - When `image_len == 0`, silently omit cover-art tagging (no warning; warnings are reserved for missing/corrupt metadata or oversized FLAC covers).
5. **Audio Payload Decryption & Format Detection:**
   - Remaining bytes from current offset to EOF form the encrypted audio stream. If 0 bytes remain, fail with `empty audio payload`.
   - Decrypt in chunks whose size is a multiple of `256` (e.g., `65536` bytes): for each byte at offset `i` within the chunk, `buf[i] ^= stream_key[i & 0xFF]`.
   - Detect audio format from the first decrypted chunk:
     1. Starts with `fLaC` (`66 4C 61 43`) -> `flac`
     2. Starts with `ID3` (`49 44 33`) or MPEG frame sync (`buf[0] == 0xFF && (buf[1] & 0xE0) == 0xE0`) -> `mp3`
     3. Else if `meta.format` is `"flac"` or `"mp3"` -> use `meta.format`
     4. Else default to `"mp3"`.

---

## 8. Metadata & Cover Art Embedding Specification

Skipped completely if `--no-tags` is set, OR if `title`, `artist`, `album` are all empty AND `cover_data` is empty.

### MP3 (ID3v2.3)
- **Existing ID3v2 header handling:** If the decrypted MP3 starts with `"ID3"` and has at least 10 bytes (`version_major` in `2..=4`, valid 4-byte synchsafe size `S`), calculate `skip = 10 + S + ((flags & 0x10) ? 10 : 0)`. If `skip <= audio_len`, drop the existing leading ID3v2 block before prepending the new ID3v2.3 header (prevents duplicate stacked ID3 headers).
- **New ID3v2.3 header:**
  - Header: `"ID3"`, version `0x03 0x00`, flags `0x00`, 4-byte synchsafe total frame bytes size.
  - Text frames (written only if non-empty):
    - `TIT2` (title), `TPE1` (artist), `TALB` (album)
    - Encoding byte `0x01` (UTF-16 with BOM) + `0xFF 0xFE` + UTF-16LE encoded string (works reliably in Windows Explorer, macOS Finder, and all players).
    - Frame header: 4-byte ASCII ID + 4-byte **big-endian** (non-synchsafe, per ID3v2.3 spec) payload size + 2-byte zero flags (`0x00 0x00`).
  - Cover picture frame `APIC` (written only if `cover_data` is non-empty):
    - Payload: encoding `0x00` (ISO-8859-1) + ASCII MIME type (`"image/jpeg"` or `"image/png"`) + `0x00` + picture type `0x03` (Front Cover) + empty description `0x00` + raw `cover_data`.
    - Written in deterministic frame order: `TIT2`, `TPE1`, `TALB`, `APIC` (so all 3 CLIs produce byte-for-byte identical MP3 files).

### FLAC (`VORBIS_COMMENT` + `PICTURE`)
- Verify audio starts with `"fLaC"` (4 bytes). If not, skip tagging and write raw decrypted bytes.
- Parse existing metadata blocks starting at offset 4: each block has a 4-byte header (`last_flag = b[0] >> 7`, `block_type = b[0] & 0x7F`, `length = (b[1] << 16) | (b[2] << 8) | b[3]`) followed by `length` bytes, stopping after the block with `last_flag == 1`. Record `audio_offset` right after the last metadata block.
- Retain `STREAMINFO` (type `0`) first and all other blocks in original order, except:
  - Drop existing `VORBIS_COMMENT` (type `4`) if any of `title`, `artist`, `album` is non-empty.
  - Drop existing `PICTURE` (type `6`) if `cover_data` is non-empty.
- Append new `VORBIS_COMMENT` (type `4`) if any text metadata is non-empty:
  - Vendor string: `"ncm-convert"` (uint32 LE length + UTF-8 bytes).
  - Comment list: uint32 LE count, followed by uint32 LE length + UTF-8 `"KEY=VALUE"` entries in deterministic order: `TITLE=...`, `ARTIST=...`, `ALBUM=...` (only for non-empty values).
- Append new `PICTURE` (type `6`) if `cover_data` is non-empty (all integers uint32 **big-endian** per FLAC spec):
  - Picture type: `3` (Front Cover)
  - MIME length + ASCII MIME bytes
  - Description length (`0`)
  - Width (`0`), Height (`0`), Color depth (`0`), Indexed colors (`0`)
  - Picture data length + raw `cover_data`.
- Re-emit `"fLaC"`, all metadata blocks (with `last_flag = 0` on all blocks except `1` on the final block), and then the untouched FLAC audio frames from `audio_offset` onward.
- Guard: FLAC metadata block length is 24-bit (max `16,777,215` bytes). If a cover image exceeds `16 MiB - 64 B`, emit `[WARN] <path>: cover image too large for FLAC metadata block (skipped)` and omit `PICTURE`.

---

## 9. Verification & Cross-Implementation Testing

A shared test harness (`desktop/tests/test_all.py`) will:
1. Build the Rust binary (`cargo build --release` in `desktop/rust`).
2. Programmatically synthesize real, valid `.ncm` fixture files (encrypting with AES-128-ECB + NCM RC4):
   - MP3 with full CJK + ASCII metadata and PNG cover art (standard `cover_frame_len == image_len`).
   - FLAC with minimal valid `STREAMINFO` + frames, metadata, and JPEG cover art, using modern padding (`cover_frame_len > image_len`).
   - MP3 that already contains an existing ID3v2 header (verifying clean replacement without stacked headers).
   - Metadata-less `.ncm` (`meta_len == 0`) for both MP3 and FLAC (verifying magic-byte format detection and `[WARN]` handling).
   - Nested directory tree with mixed `.ncm`, `.NCM`, and non-`.ncm` files.
   - Corrupt `.ncm` file (bad magic / truncated key) to test error handling and exit code `1`.
3. Execute **all three CLIs** (`node`, `python`, and compiled `rust` binary) against identical temporary workspace copies for:
   - Recursive batch folder conversion (same-folder output)
   - Skip-existing behavior vs `-f / --overwrite`
   - `--no-recursive`
   - `--no-tags`
   - Single-file conversion, multiple positional paths, empty folder, missing path, `--help`, `--version`, invalid flag (exit code `2`)
4. Assert:
   - Identical exit codes and expected stdout/stderr status lines across all three CLIs.
   - **Byte-for-byte identical** output `.mp3` and `.flac` files across Node.js, Python, and Rust.
   - Parsed ID3v2.3 frames (`TIT2`, `TPE1`, `TALB`, `APIC`) and FLAC blocks (`VORBIS_COMMENT`, `PICTURE`) match the original fixture metadata and cover bytes exactly.

---

## 10. What's Left to the Builder

- Internal helper decomposition and code comments within each module.
- Exact `--help` prose layout (as long as all flags and usage syntax from Section 6 are documented).
- Streaming vs buffered tag-prepend implementation details (keeping memory usage modest and respecting atomic temp-file writes).
- Per-language unit tests (e.g., `cargo test` for Rust AES/JSON/NCM/tags, `node --test` for Node.js, `unittest` for Python) in addition to the shared `desktop/tests/test_all.py` parity suite.
