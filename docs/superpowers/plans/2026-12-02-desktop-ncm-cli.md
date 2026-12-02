# Desktop NCM Converter CLI Suite Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver three thin, lean, zero-dependency desktop CLI tools (Node.js, Python, and Rust) under `desktop/` that batch-convert `*.ncm` files to `.mp3`/`.flac` in the same folder with identical CLI usage, behavior, and byte-for-byte identical outputs.

**Architecture:** Each language implementation is self-contained in its own subfolder (`desktop/node`, `desktop/python`, `desktop/rust`) and split into focused modules: NCM container parsing & AES-128-ECB/RC4 decryption, minimal ID3v2.3 & FLAC metadata/cover embedding, and the CLI/directory-walking entry point. A shared cross-implementation test harness (`desktop/tests/test_all.py`) synthesizes valid `.ncm` fixtures and verifies exact CLI and binary output parity across all three implementations.

**Tech Stack:** Node.js (`>= 18`, built-in `node:crypto`/`node:fs`/`node:test`), Python (`>= 3.10`, stdlib only + `unittest`), Rust (`edition 2021`, `std` only + `cargo test`), Windows `.cmd` wrappers.

**Spec:** [`docs/superpowers/specs/2026-12-02-desktop-ncm-cli-design.md`](../specs/2026-12-02-desktop-ncm-cli-design.md)

## Global Constraints

- Do not touch anything inside `Easy163/`.
- Zero external runtime or build dependencies across all three implementations (Node.js built-ins only; Python stdlib only; Rust `std` only with zero entries in `[dependencies]`).
- Exact unified CLI interface across all three: `ncm-convert [options] <path> [path...]` with `-f`/`--overwrite`, `--no-recursive`, `--no-tags`, `-h`/`--help`, `-V`/`--version` (`ncm-convert 0.1.0`), and `--` option terminator.
- Exact stdout/stderr format: `[OK]   <input_path> -> <output_filename>`, `[SKIP] <input_path> (<output_filename> already exists)`, `[WARN] <input_path>: <reason>`, `[ERR]  <input_path>: <reason>`, `No .ncm files found.`, and `Done: <converted> converted, <skipped> skipped, <failed> failed.`
- Exact exit codes: `0` (zero failures), `1` (one or more file/path failures), `2` (CLI argument usage error).
- Safe by default: never modify/delete `.ncm` sources, skip existing outputs unless `-f`/`--overwrite`, write via sibling temp file (`<stem>.<ext>.tmp.<pid>`) and atomically replace destination, clean up temp file on error.
- Deterministic tag frame/block ordering: MP3 ID3v2.3 UTF-16LE-with-BOM frames in order `TIT2`, `TPE1`, `TALB`, `APIC`; FLAC `VORBIS_COMMENT` (vendor `"ncm-convert"`, keys `TITLE`, `ARTIST`, `ALBUM`) then `PICTURE` (type `3`), producing byte-for-byte identical output files across Node.js, Python, and Rust.
- Never commit directly to `master`; commit all work on the feature branch (`feat/desktop-ncm-cli`).

## Review Focus

1. **CJK & Unicode filenames/metadata (including JSON `\uXXXX` escapes and astral emoji / surrogate pairs):** Output paths and embedded ID3v2.3 UTF-16LE / FLAC UTF-8 tags must preserve CJK characters and emoji cleanly without garbling or crashing. (Pinned in Tasks 1, 2, 3, and 4.)
2. **Modern NetEase 3.x cover padding (`cover_frame_len > image_len`), zero-length cover (`image_len == 0`), and malformed `cover_frame_len < image_len`:** Must skip `cover_frame_len - image_len` padding cleanly without unsigned underflow or corrupting the start of the audio stream. (Pinned in Tasks 1, 2, 3, and 4.)
3. **Headerless MP3 (`0xFF 0xFB` MPEG sync without `ID3`) and MP3 with pre-existing ID3v2 header:** Headerless MP3 must still detect as `.mp3` (not `.flac`), and existing ID3v2 headers must be stripped and replaced rather than stacked twice. (Pinned in Tasks 1, 2, 3, and 4.)
4. **Mixed valid/invalid batch inputs, paths with spaces, and `--` followed by a dash-prefixed filename:** A corrupt or missing path in a batch must log `[ERR]`, continue converting remaining valid files, print accurate summary counts, and exit `1`; `-- -weird.ncm` must be treated as a path, not an unknown flag. (Pinned in Tasks 1, 2, 3, and 4.)
5. **Windows `--overwrite` replacement and `.tmp.<pid>` cleanup on failure:** Overwriting an existing `.mp3`/`.flac` must succeed cleanly on Windows without `EEXIST`/`AccessDenied`, and failed conversions must leave zero `.tmp.*` files in the target folder. (Pinned in Tasks 1, 2, 3, and 4.)

---

### Task 1: Node.js Zero-Dependency CLI (`desktop/node/`)

**Files:**
- Create: `desktop/.gitignore`
- Create: `desktop/node/lib/ncm.mjs`
- Create: `desktop/node/lib/tags.mjs`
- Create: `desktop/node/ncm-convert.mjs`
- Create: `desktop/node/ncm-convert.cmd`
- Test: `desktop/node/test/ncm.test.mjs`

**Interfaces:**
- Consumes: Node.js built-ins only (`node:crypto`, `node:fs`, `node:path`, `node:process`).
- Produces:
  - `desktop/node/lib/ncm.mjs`:
    - `CORE_KEY`, `META_KEY`, `buildStreamKey(rc4Key: Buffer) -> Uint8Array(256)`
    - `parseNcmHeader(fd: number, fileSize: number) -> { streamKey: Uint8Array, meta: { title: string, artist: string, album: string, format: string } | null, cover: { data: Buffer, mime: string } | null, audioOffset: number, warnings: string[] }`
    - `detectFormat(firstChunk: Buffer, metaFormat: string) -> "mp3" | "flac"`
    - `convertNcmFile(inputPath: string, options: { overwrite: boolean, noTags: boolean }) -> { status: "ok" | "skip", outputPath: string, outputName: string, warnings: string[] }`
  - `desktop/node/lib/tags.mjs`:
    - `applyMp3Tags(audio: Buffer, meta: { title, artist, album } | null, cover: { data, mime } | null) -> Buffer`
    - `applyFlacTags(audio: Buffer, meta: { title, artist, album } | null, cover: { data, mime } | null) -> { buffer: Buffer, warning: string | null }`
  - `desktop/node/ncm-convert.mjs` & `desktop/node/ncm-convert.cmd`: executable CLI conforming to Spec Section 6.

- [ ] **Step 1: Create `desktop/.gitignore` and write the failing Node.js test suite**

Create `desktop/.gitignore` ignoring `rust/target/` and `python/**/__pycache__/`, `*.pyc`.
Create `desktop/node/test/ncm.test.mjs` using `node:test` and `node:assert/strict` with an inline synthetic `.ncm` builder helper (using `node:crypto` AES-128-ECB encrypt + NCM RC4 XOR) and tests covering:
- `test_mp3_with_cjk_metadata_and_png_cover`: converts an MP3 `.ncm` with CJK + astral emoji (`周杰伦 - 晴天 🎵`) and PNG cover; verifies ID3v2.3 header, `TIT2`/`TPE1`/`TALB` UTF-16LE BOM frames, `APIC` `image/png` payload, and intact MPEG payload.
- `test_mp3_existing_id3_replaced_and_headerless_mp3_detected`: verifies existing ID3v2 header is replaced (not stacked) and headerless `0xFF 0xFB` audio still outputs `.mp3`.
- `test_flac_with_modern_cover_padding_and_jpeg_cover`: builds FLAC `.ncm` with `cover_frame_len = image_len + 32` padding; verifies `fLaC` magic, `STREAMINFO` preserved, `VORBIS_COMMENT` (`TITLE`/`ARTIST`/`ALBUM`, vendor `"ncm-convert"`), `PICTURE` (`image/jpeg`), and exact audio frames.
- `test_missing_metadata_and_zero_cover`: `meta_len == 0` and `image_len == 0` produces warning `"missing metadata"`, detects format from audio magic, writes raw audio; also covers corrupt metadata JSON emitting `"invalid metadata (continuing without tags)"` and `applyFlacTags` returning a warning and omitting `PICTURE` when cover exceeds `16_777_215 - 64` bytes.
- `test_corrupt_header_and_malformed_cover_frame`: rejects bad magic (`invalid NCM header`), rejects `cover_frame_len < image_len` cleanly without crashing, and leaves zero `.tmp.*` files behind.
- `test_cli_batch_flags_and_edge_cases`: runs `node desktop/node/ncm-convert.mjs` via `child_process.spawnSync` covering recursive folder conversion into same folder, skip existing, `-f`/`--overwrite` on existing output, `--no-recursive`, `--no-tags`, `-- -dash.ncm` (path with leading dash), path with spaces, mixed valid + corrupt batch (exit `1` + summary counts), empty dir (`No .ncm files found.`, exit `0`), `-V`/`--version`, `-h`/`--help`, unknown flag (exit `2`).

- [ ] **Step 2: Run Node tests to verify they fail**

Run: `node --test desktop/node/test/ncm.test.mjs`
Expected: FAIL (`ERR_MODULE_NOT_FOUND` for `../lib/ncm.mjs`).

- [ ] **Step 3: Implement `desktop/node/lib/tags.mjs`**

Implement `applyMp3Tags(audio, meta, cover)` and `applyFlacTags(audio, meta, cover)` per Spec Section 8:
- ID3v2.3 helper: skip leading `ID3` (v2.2–2.4) tag using synchsafe size + optional footer flag `0x10`; encode text frames with encoding byte `0x01` + BOM `0xFF 0xFE` + `Buffer.from(str, 'utf16le')` and big-endian 4-byte frame sizes; encode `APIC` with `0x00` + ASCII MIME + `0x00` + `0x03` + `0x00` + cover bytes; emit in order `TIT2`, `TPE1`, `TALB`, `APIC`.
- FLAC helper: verify `fLaC`, parse metadata blocks until `last_flag`, keep non-replaced blocks (`STREAMINFO` first), replace `VORBIS_COMMENT` (type 4) when text present and `PICTURE` (type 6) when cover present, guard 24-bit block limit (`16_777_215` bytes -> warn & omit picture), set `last_flag = 1` only on final block.

- [ ] **Step 4: Implement `desktop/node/lib/ncm.mjs`**

Implement `buildStreamKey`, `parseNcmHeader`, `detectFormat`, and `convertNcmFile` per Spec Section 7:
- AES-128-ECB decryption via `crypto.createDecipheriv('aes-128-ecb', key, null)` with explicit PKCS#7 validation (`setAutoPadding(false)` so malformed padding throws a clear error consistently with Python/Rust).
- Handle `cover_frame_len` and `image_len` per Spec Section 7.4 (reject `cover_frame_len > 0 && cover_frame_len < image_len` or out-of-bounds lengths).
- Check destination existence right after format detection (from first decrypted chunk) so skipped files avoid decrypting/writing the full stream.
- Stream decrypt in 64 KiB (`65536`) chunks (multiple of 256), write to `<stem>.<ext>.tmp.<pid>`, replace destination atomically (`fs.renameSync`, with fallback `fs.unlinkSync` + `fs.renameSync` if Windows returns `EPERM`/`EEXIST`), and always remove temp file in `catch`/`finally` on error.

- [ ] **Step 5: Implement `desktop/node/ncm-convert.mjs` and `desktop/node/ncm-convert.cmd`**

Implement the CLI entry point conforming to Spec Section 6:
- Hand-written minimal argument parser supporting mixed option/positional ordering, `--` terminator, `-f`/`--overwrite`, `--no-recursive`, `--no-tags`, `-h`/`--help`, `-V`/`--version`.
- Recursive directory traversal ignoring directory symlinks (`lstatSync` / `Dirent.isSymbolicLink()`), case-insensitive `.ncm` matching, deterministic lexicographic sort.
- Exact stdout/stderr lines and exit codes (`0` / `1` / `2`).
- Create `desktop/node/ncm-convert.cmd` containing `@echo off` and `node "%~dp0ncm-convert.mjs" %*`.

- [ ] **Step 6: Run Node tests to verify they pass**

Run: `node --test desktop/node/test/ncm.test.mjs`
Expected: PASS (all tests green).

- [ ] **Step 7: Commit Task 1**

```bash
git add desktop/.gitignore desktop/node/
git commit -m "feat(desktop/node): add zero-dependency Node.js NCM converter CLI"
```

---

### Task 2: Python Zero-Dependency CLI (`desktop/python/`)

**Files:**
- Create: `desktop/python/ncm_lib/__init__.py`
- Create: `desktop/python/ncm_lib/aes.py`
- Create: `desktop/python/ncm_lib/ncm.py`
- Create: `desktop/python/ncm_lib/tags.py`
- Create: `desktop/python/ncm_convert.py`
- Create: `desktop/python/ncm-convert.cmd`
- Test: `desktop/python/test_ncm.py`

**Interfaces:**
- Consumes: Python 3.10+ stdlib only (`base64`, `json`, `os`, `pathlib`, `struct`, `sys`).
- Produces:
  - `desktop/python/ncm_lib/aes.py`:
    - `aes128_ecb_decrypt(data: bytes, key: bytes) -> bytes` (strict PKCS#7 unpadding)
    - `aes128_ecb_encrypt(data: bytes, key: bytes) -> bytes` (only if needed by tests; keep `aes.py` clean or put encrypt helper in test file)
  - `desktop/python/ncm_lib/ncm.py`:
    - `CORE_KEY`, `META_KEY`, `build_stream_key(rc4_key: bytes) -> bytes`
    - `convert_ncm_file(input_path: Path, overwrite: bool = False, no_tags: bool = False) -> tuple[str, Path, list[str]]` (returns `("ok"|"skip", output_path, warnings)`)
  - `desktop/python/ncm_lib/tags.py`:
    - `apply_mp3_tags(audio: bytes, meta: dict | None, cover: tuple[bytes, str] | None) -> bytes`
    - `apply_flac_tags(audio: bytes, meta: dict | None, cover: tuple[bytes, str] | None) -> tuple[bytes, str | None]`
  - `desktop/python/ncm_convert.py` & `desktop/python/ncm-convert.cmd`: executable CLI matching Spec Section 6 identically to Task 1.

- [ ] **Step 1: Write the failing Python test suite**

Create `desktop/python/test_ncm.py` using `unittest` with:
- `test_aes128_nist_vector`: verifies `aes128_ecb_decrypt` against the FIPS-197 AES-128 standard test vector (`key = 000102030405060708090a0b0c0d0e0f`, `ct = 69c4e0d86a7b0430d8cdb78070b4c55a` -> `pt = 00112233445566778899aabbccddeeff`, with PKCS#7 block).
- `test_mp3_cjk_metadata_and_png_cover`, `test_mp3_existing_id3_and_headerless`, `test_flac_modern_cover_padding_and_jpeg`, `test_missing_and_corrupt_metadata_plus_oversized_flac_cover`, `test_corrupt_and_malformed_cover_frame_no_tmp_left`: mirroring Task 1's fixture cases (including corrupt metadata warning and `apply_flac_tags` oversized cover warning, using a pure-Python AES encrypt test helper).
- `test_cli_batch_flags_and_edge_cases`: invokes `python desktop/python/ncm_convert.py` via `subprocess.run` checking recursive batch, skip vs `-f`/`--overwrite`, `--no-recursive`, `--no-tags`, `-- -dash.ncm`, spaces in path, mixed valid + corrupt batch (exit `1`), empty dir (exit `0`), `-V`, `-h`, invalid flag (exit `2`).

- [ ] **Step 2: Run Python tests to verify they fail**

Run: `python -m unittest desktop/python/test_ncm.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'ncm_lib'`).

- [ ] **Step 3: Implement `desktop/python/ncm_lib/aes.py` and `__init__.py`**

Implement FIPS-197 AES-128 key expansion + 10-round inverse cipher (`InvShiftRows`, `InvSubBytes`, `InvMixColumns`, `AddRoundKey`) using standard S-box/Inv-S-box tables and GF(2^8) multiplication, plus strict PKCS#7 unpadding in `aes128_ecb_decrypt(data, key)`.

- [ ] **Step 4: Implement `desktop/python/ncm_lib/tags.py`**

Implement `apply_mp3_tags` and `apply_flac_tags` matching the exact binary layout of Task 1 and Spec Section 8 (`utf-16-le` with BOM `0xFF 0xFE` for ID3v2.3 `TIT2`/`TPE1`/`TALB`; `APIC`; FLAC `VORBIS_COMMENT` vendor `"ncm-convert"` + `PICTURE` with 24-bit size guard).

- [ ] **Step 5: Implement `desktop/python/ncm_lib/ncm.py`**

Implement `build_stream_key`, header parsing, format detection, chunked XOR decryption (64 KiB chunks), skip-before-full-decrypt check, and atomic write via `<stem>.<ext>.tmp.<pid>` + `os.replace()` (which atomically replaces existing targets on Windows) with temp cleanup on exception.

- [ ] **Step 6: Implement `desktop/python/ncm_convert.py` and `desktop/python/ncm-convert.cmd`**

Implement the exact same CLI option parser, symlink-safe deterministic folder traversal, UTF-8 stdout/stderr handling (`sys.stdout.reconfigure(encoding="utf-8", errors="replace")` on Windows consoles), output format, and exit codes (`0`/`1`/`2`) as Task 1.
Create `desktop/python/ncm-convert.cmd` containing `@echo off` and `python "%~dp0ncm_convert.py" %*`.

- [ ] **Step 7: Run Python tests to verify they pass**

Run: `python -m unittest desktop/python/test_ncm.py -v`
Expected: PASS (all tests green).

- [ ] **Step 8: Commit Task 2**

```bash
git add desktop/python/
git commit -m "feat(desktop/python): add zero-dependency Python NCM converter CLI"
```

---

### Task 3: Rust Zero-Dependency Standalone CLI (`desktop/rust/`)

**Files:**
- Create: `desktop/rust/Cargo.toml`
- Create: `desktop/rust/src/aes.rs`
- Create: `desktop/rust/src/json.rs`
- Create: `desktop/rust/src/ncm.rs`
- Create: `desktop/rust/src/tags.rs`
- Create: `desktop/rust/src/main.rs`
- Test: unit tests in `src/aes.rs`, `src/json.rs`, `src/tags.rs`, `src/ncm.rs` and integration tests in `desktop/rust/tests/cli.rs`

**Interfaces:**
- Consumes: Rust `std` only (zero crates in `[dependencies]`).
- Produces:
  - `src/aes.rs`: `pub fn aes128_ecb_decrypt(data: &[u8], key: &[u8; 16]) -> Result<Vec<u8>, String>`
  - `src/json.rs`: `pub enum JsonValue { Null, Bool(bool), Number(f64), String(String), Array(Vec<JsonValue>), Object(Vec<(String, JsonValue)>) }` and `pub fn parse_json(input: &str) -> Result<JsonValue, String>` (full UTF-8 + `\uXXXX` including UTF-16 surrogate pair decoding)
  - `src/ncm.rs`: `pub struct NcmMeta { pub title: String, pub artist: String, pub album: String, pub format: String }`, `pub struct ConvertResult { pub status: ConvertStatus, pub output_path: PathBuf, pub output_name: String, pub warnings: Vec<String> }`, `pub fn build_stream_key(rc4_key: &[u8]) -> [u8; 256]`, `pub fn convert_ncm_file(input_path: &Path, overwrite: bool, no_tags: bool) -> Result<ConvertResult, String>`
  - `src/tags.rs`: `pub fn apply_mp3_tags(audio: &[u8], meta: Option<&NcmMeta>, cover: Option<(&[u8], &str)>) -> Vec<u8>`, `pub fn apply_flac_tags(audio: &[u8], meta: Option<&NcmMeta>, cover: Option<(&[u8], &str)>) -> (Vec<u8>, Option<String>)`
  - Compiled binary `desktop/rust/target/release/ncm-convert.exe` conforming identically to Spec Section 6.

- [ ] **Step 1: Scaffold `Cargo.toml` and write failing Rust unit & CLI tests**

Create `desktop/rust/Cargo.toml` (`name = "ncm-convert"`, `version = "0.1.0"`, `edition = "2021"`, empty `[dependencies]`, `[profile.release] lto = true, strip = true, opt-level = "z"` for a lean binary).
Create stub module files (`src/aes.rs`, `src/json.rs`, `src/ncm.rs`, `src/tags.rs`, `src/main.rs`) and `desktop/rust/tests/cli.rs` with failing tests for:
- FIPS-197 AES-128 decrypt test vector.
- JSON parser tests: nested arrays (`"artist":[["周杰伦",6452],["A/B",1]]`), `\uXXXX` escapes, UTF-16 surrogate pair emoji (`\uD83C\uDFB5` -> `"🎵"`), escaped quotes/backslashes, malformed JSON error.
- NCM conversion & CLI integration tests (`tests/cli.rs` using an inline AES-128 encrypt helper to build fixtures): CJK + emoji MP3 with PNG cover, existing ID3 replacement, headerless MP3, FLAC with `cover_frame_len > image_len` padding + JPEG cover, missing metadata + zero cover, corrupt metadata warning, `apply_flac_tags` oversized cover warning, corrupt header & `cover_frame_len < image_len` checked underflow safety, recursive batch, skip vs `-f`/`--overwrite`, `--no-recursive`, `--no-tags`, `-- -dash.ncm`, spaces in path, mixed valid/invalid batch (exit `1`), empty dir (exit `0`), `-V`, `-h`, unknown flag (exit `2`), and zero `.tmp.*` files left on failure.

- [ ] **Step 2: Run `cargo test` to verify tests fail**

Run: `cargo test --manifest-path desktop/rust/Cargo.toml`
Expected: FAIL (unimplemented stubs / assertion failures).

- [ ] **Step 3: Implement `src/aes.rs` and `src/json.rs`**

Implement FIPS-197 AES-128-ECB decryption with strict PKCS#7 unpadding in `src/aes.rs`, and the recursive-descent JSON parser (including surrogate-pair `\uXXXX` handling) in `src/json.rs`.

- [ ] **Step 4: Implement `src/tags.rs`**

Implement `apply_mp3_tags` (ID3v2.3 UTF-16LE with BOM via `str::encode_utf16()`, big-endian frame sizes, synchsafe tag size, existing ID3v2 skip, `TIT2`/`TPE1`/`TALB`/`APIC` order) and `apply_flac_tags` (`VORBIS_COMMENT` vendor `"ncm-convert"` + `PICTURE` type `3`, 24-bit length guard) matching Tasks 1 and 2 byte-for-byte.

- [ ] **Step 5: Implement `src/ncm.rs` and `src/main.rs`**

Implement minimal inline Base64 decoder (ignoring ASCII whitespace), NCM header/key/meta/cover parsing (using checked arithmetic on `cover_frame_len` and `image_len`), 64 KiB chunked RC4 stream decryption, format detection, skip-existing optimization, atomic temp-file write (with Windows `remove_file` + `rename` fallback when overwriting, and RAII/drop temp cleanup on error), symlink-safe sorted directory walking, and exact Spec Section 6 CLI parsing/output/exit codes.

- [ ] **Step 6: Run `cargo test` and `cargo build --release`**

Run: `cargo test --manifest-path desktop/rust/Cargo.toml` and `cargo build --release --manifest-path desktop/rust/Cargo.toml`
Expected: All tests PASS and `desktop/rust/target/release/ncm-convert.exe` builds cleanly with zero warnings.

- [ ] **Step 7: Commit Task 3**

```bash
git add desktop/rust/Cargo.toml desktop/rust/Cargo.lock desktop/rust/src/ desktop/rust/tests/
git commit -m "feat(desktop/rust): add zero-dependency Rust NCM converter CLI"
```
*(Note: `Cargo.lock` may not be generated when `[dependencies]` is empty; stage only files that exist.)*

---

### Task 4: Cross-Implementation Parity Suite & Unified Docs (`desktop/tests/`, `desktop/README.md`)

**Files:**
- Create: `desktop/tests/test_all.py`
- Create: `desktop/README.md`

**Interfaces:**
- Consumes:
  - `node desktop/node/ncm-convert.mjs` (and `desktop/node/ncm-convert.cmd`)
  - `python desktop/python/ncm_convert.py` (and `desktop/python/ncm-convert.cmd`)
  - `desktop/rust/target/release/ncm-convert.exe`
- Produces:
  - Executable cross-implementation parity test suite `desktop/tests/test_all.py`
  - Unified documentation `desktop/README.md`

- [ ] **Step 1: Write `desktop/tests/test_all.py` parity test suite**

Create `desktop/tests/test_all.py` (`unittest`) that:
1. Verifies the Rust release binary is built (building it if missing).
2. Generates a rich synthetic `.ncm` fixture set (reusing a self-contained pure-Python AES-128-ECB encryptor):
   - `周杰伦 - 晴天 🎵.ncm`: MP3 with CJK + astral emoji metadata (`\uD83C\uDFB5` JSON escape) and PNG cover (`cover_frame_len == image_len`).
   - `sub/lossless track.ncm`: FLAC with `STREAMINFO` + dummy frame, metadata, JPEG cover, and NetEase 3.x padding (`cover_frame_len = image_len + 48`).
   - `sub/existing_id3.NCM`: MP3 with pre-existing ID3v2.3 header (uppercase `.NCM` extension).
   - `sub/headerless.ncm`: Headerless MP3 (`0xFF 0xFB ...`) with `meta_len == 0` and `image_len == 0`.
   - `-leading-dash.ncm`: Valid MP3 `.ncm` whose filename starts with `-` (tested via `-- -leading-dash.ncm`).
   - `corrupt.ncm`: Invalid magic bytes (tested in mixed batch).
3. Runs **Node.js**, **Python**, and **Rust** CLIs against separate identical temp copies of the fixture workspace across all scenarios:
   - Recursive batch folder conversion (same-folder outputs)
   - Byte-for-byte comparison: asserts every `.mp3` and `.flac` produced by Node.js, Python, and Rust is **identical (`bytes_node == bytes_python == bytes_rust`)**!
   - Tag inspection: parses produced MP3 ID3v2.3 frames (`TIT2`, `TPE1`, `TALB`, `APIC`) and FLAC blocks (`VORBIS_COMMENT`, `PICTURE`) and asserts exact expected values.
   - Skip-existing vs `-f`/`--overwrite` (also verifies `--overwrite` replaces an existing pre-populated output file on Windows cleanly).
   - `--no-recursive` (only root-level `.ncm` converted, `sub/` untouched).
   - `--no-tags` (byte-for-byte identical raw audio across all 3 CLIs).
   - Mixed valid + corrupt batch (same exit code `1`, same `[OK]`/`[ERR]`/`Done:` counts, zero `.tmp.*` left behind).
   - `-- -leading-dash.ncm` (exit `0`, converted cleanly).
   - Empty folder (`No .ncm files found.`, exit `0`), `-h`/`--help` (exit `0`), `-V`/`--version` (`ncm-convert 0.1.0`, exit `0`), unknown flag (exit `2`).
   - Windows `.cmd` wrapper smoke check (`desktop/node/ncm-convert.cmd -V` and `desktop/python/ncm-convert.cmd -V`).

- [ ] **Step 2: Run the parity test suite against all three implementations**

Run: `python -m unittest desktop/tests/test_all.py -v`
Expected: PASS — all three implementations pass every CLI test and produce byte-for-byte identical MP3 and FLAC outputs. (If any subtle discrepancy surfaces between Node, Python, and Rust, fix it in the diverging implementation and re-run both its own tests and `test_all.py`.)

- [ ] **Step 3: Write `desktop/README.md`**

Create concise, easy-to-follow documentation covering:
- Overview (thin, zero-dependency NCM-to-MP3/FLAC desktop CLI in Node.js, Python, and Rust with identical usage; note that it is standalone from the Android VPN proxy in `../Easy163`).
- Quickstart commands for all three (Windows PowerShell/CMD examples, batch folder conversion to same folder, building the Rust `.exe`).
- Shared CLI options & exit codes table.
- How to run tests (`node --test`, `python -m unittest`, `cargo test`, and `python -m unittest desktop/tests/test_all.py`).

- [ ] **Step 4: Run full verification across all suites**

Run:
```powershell
node --test desktop/node/test/ncm.test.mjs
python -m unittest desktop/python/test_ncm.py -v
cargo test --manifest-path desktop/rust/Cargo.toml
python -m unittest desktop/tests/test_all.py -v
```
Expected: All four suites PASS with zero failures and clean `git status` (no untracked temp/target artifacts).

- [ ] **Step 5: Commit Task 4**

```bash
git add desktop/tests/test_all.py desktop/README.md
git commit -m "test(desktop): add cross-implementation parity suite and unified docs"
```
