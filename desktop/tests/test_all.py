"""Cross-implementation parity test suite for Node.js, Python, and Rust NCM CLIs.

Uses Python standard library only. Verifies identical CLI behavior, tag output,
error handling, temp-file cleanup, and byte-for-byte identical MP3/FLAC outputs
across all three implementations.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import struct
import subprocess
import sys
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
DESKTOP_DIR = TESTS_DIR.parent
NODE_CLI = DESKTOP_DIR / "node" / "ncm-convert.mjs"
NODE_CMD = DESKTOP_DIR / "node" / "ncm-convert.cmd"
PYTHON_CLI = DESKTOP_DIR / "python" / "ncm_convert.py"
PYTHON_CMD = DESKTOP_DIR / "python" / "ncm-convert.cmd"
RUST_MANIFEST = DESKTOP_DIR / "rust" / "Cargo.toml"
RUST_BIN = DESKTOP_DIR / "rust" / "target" / "release" / (
    "ncm-convert.exe" if sys.platform == "win32" else "ncm-convert"
)

CORE_KEY = bytes([
    0x68, 0x7A, 0x48, 0x52, 0x41, 0x6D, 0x73, 0x6F,
    0x35, 0x6B, 0x49, 0x6E, 0x62, 0x61, 0x78, 0x57,
])
META_KEY = bytes([
    0x23, 0x31, 0x34, 0x6C, 0x6A, 0x6B, 0x5F, 0x21,
    0x5C, 0x5D, 0x26, 0x30, 0x55, 0x3C, 0x27, 0x28,
])

PNG_BYTES = bytes([
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,
    0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    0xDE, 0xAD, 0xBE, 0xEF, 0x11, 0x22, 0x33, 0x44,
])
JPEG_BYTES = bytes([
    0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46,
    0x49, 0x46, 0x00, 0x01, 0xCA, 0xFE, 0xBA, 0xBE,
    0xFF, 0xD9,
])

# Standard FIPS-197 AES S-box and Rcon for self-contained fixture generation
_SBOX = (
    0x63, 0x7C, 0x77, 0x7B, 0xF2, 0x6B, 0x6F, 0xC5, 0x30, 0x01, 0x67, 0x2B, 0xFE, 0xD7, 0xAB, 0x76,
    0xCA, 0x82, 0xC9, 0x7D, 0xFA, 0x59, 0x47, 0xF0, 0xAD, 0xD4, 0xA2, 0xAF, 0x9C, 0xA4, 0x72, 0xC0,
    0xB7, 0xFD, 0x93, 0x26, 0x36, 0x3F, 0xF7, 0xCC, 0x34, 0xA5, 0xE5, 0xF1, 0x71, 0xD8, 0x31, 0x15,
    0x04, 0xC7, 0x23, 0xC3, 0x18, 0x96, 0x05, 0x9A, 0x07, 0x12, 0x80, 0xE2, 0xEB, 0x27, 0xB2, 0x75,
    0x09, 0x83, 0x2C, 0x1A, 0x1B, 0x6E, 0x5A, 0xA0, 0x52, 0x3B, 0xD6, 0xB3, 0x29, 0xE3, 0x2F, 0x84,
    0x53, 0xD1, 0x00, 0xED, 0x20, 0xFC, 0xB1, 0x5B, 0x6A, 0xCB, 0xBE, 0x39, 0x4A, 0x4C, 0x58, 0xCF,
    0xD0, 0xEF, 0xAA, 0xFB, 0x43, 0x4D, 0x33, 0x85, 0x45, 0xF9, 0x02, 0x7F, 0x50, 0x3C, 0x9F, 0xA8,
    0x51, 0xA3, 0x40, 0x8F, 0x92, 0x9D, 0x38, 0xF5, 0xBC, 0xB6, 0xDA, 0x21, 0x10, 0xFF, 0xF3, 0xD2,
    0xCD, 0x0C, 0x13, 0xEC, 0x5F, 0x97, 0x44, 0x17, 0xC4, 0xA7, 0x7E, 0x3D, 0x64, 0x5D, 0x19, 0x73,
    0x60, 0x81, 0x4F, 0xDC, 0x22, 0x2A, 0x90, 0x88, 0x46, 0xEE, 0xB8, 0x14, 0xDE, 0x5E, 0x0B, 0xDB,
    0xE0, 0x32, 0x3A, 0x0A, 0x49, 0x06, 0x24, 0x5C, 0xC2, 0xD3, 0xAC, 0x62, 0x91, 0x95, 0xE4, 0x79,
    0xE7, 0xC8, 0x37, 0x6D, 0x8D, 0xD5, 0x4E, 0xA9, 0x6C, 0x56, 0xF4, 0xEA, 0x65, 0x7A, 0xAE, 0x08,
    0xBA, 0x78, 0x25, 0x2E, 0x1C, 0xA6, 0xB4, 0xC6, 0xE8, 0xDD, 0x74, 0x1F, 0x4B, 0xBD, 0x8B, 0x8A,
    0x70, 0x3E, 0xB5, 0x66, 0x48, 0x03, 0xF6, 0x0E, 0x61, 0x35, 0x57, 0xB9, 0x86, 0xC1, 0x1D, 0x9E,
    0xE1, 0xF8, 0x98, 0x11, 0x69, 0xD9, 0x8E, 0x94, 0x9B, 0x1E, 0x87, 0xE9, 0xCE, 0x55, 0x28, 0xDF,
    0x8C, 0xA1, 0x89, 0x0D, 0xBF, 0xE6, 0x42, 0x68, 0x41, 0x99, 0x2D, 0x0F, 0xB0, 0x54, 0xBB, 0x16,
)
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36)


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if (a & 0x80) else (a << 1)


def _expand_key_128(key: bytes) -> list[bytes]:
    words = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    for i in range(4, 44):
        temp = words[i - 1][:]
        if i % 4 == 0:
            temp = [_SBOX[b] for b in (temp[1], temp[2], temp[3], temp[0])]
            temp[0] ^= _RCON[i // 4 - 1]
        words.append([a ^ b for a, b in zip(words[i - 4], temp)])
    return [
        bytes(b for w in words[r * 4 : (r + 1) * 4] for b in w)
        for r in range(11)
    ]


def _aes128_encrypt_block(block: bytes, round_keys: list[bytes]) -> bytes:
    s = [a ^ b for a, b in zip(block, round_keys[0])]
    for r in range(1, 11):
        s = [_SBOX[b] for b in s]
        s = [
            s[0], s[5], s[10], s[15],
            s[4], s[9], s[14], s[3],
            s[8], s[13], s[2], s[7],
            s[12], s[1], s[6], s[11],
        ]
        if r < 10:
            mixed = [0] * 16
            for col in range(4):
                i = col * 4
                a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
                t = a0 ^ a1 ^ a2 ^ a3
                mixed[i] = a0 ^ t ^ _xtime(a0 ^ a1)
                mixed[i + 1] = a1 ^ t ^ _xtime(a1 ^ a2)
                mixed[i + 2] = a2 ^ t ^ _xtime(a2 ^ a3)
                mixed[i + 3] = a3 ^ t ^ _xtime(a3 ^ a0)
            s = mixed
        rk = round_keys[r]
        s = [a ^ b for a, b in zip(s, rk)]
    return bytes(s)


def aes128_ecb_encrypt_pkcs7(plaintext: bytes, key: bytes) -> bytes:
    pad_len = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes([pad_len]) * pad_len
    round_keys = _expand_key_128(key)
    return b"".join(
        _aes128_encrypt_block(padded[i : i + 16], round_keys)
        for i in range(0, len(padded), 16)
    )


def _xor_bytes(data: bytes, mask: int) -> bytes:
    return bytes(b ^ mask for b in data)


def _compute_stream_key(rc4_key: bytes) -> bytes:
    box = list(range(256))
    c = 0
    last_byte = 0
    key_offset = 0
    key_len = len(rc4_key)
    for i in range(256):
        swap = box[i]
        c = (swap + last_byte + rc4_key[key_offset]) & 0xFF
        key_offset = (key_offset + 1) % key_len
        box[i] = box[c]
        box[c] = swap
        last_byte = c
    return bytes(
        box[(box[(i + 1) & 0xFF] + box[(box[(i + 1) & 0xFF] + ((i + 1) & 0xFF)) & 0xFF]) & 0xFF]
        for i in range(256)
    )


def build_ncm(
    *,
    rc4_key: bytes = b"0123456789abcdef-parity-key",
    meta_json: str | None = None,
    meta_obj: dict | None = None,
    raw_meta_plain: bytes | None = None,
    cover_data: bytes = b"",
    cover_frame_len: int | None = None,
    audio_data: bytes = bytes([0xFF, 0xFB, 0x90, 0x64, 0x10, 0x20, 0x30, 0x40]),
    magic: bytes = b"CTENFDAM",
) -> bytes:
    parts = [magic, b"\x00\x00"]

    # RC4 key block
    key_plain = b"neteasecloudmusic" + rc4_key
    key_enc = _xor_bytes(aes128_ecb_encrypt_pkcs7(key_plain, CORE_KEY), 0x64)
    parts.append(struct.pack("<I", len(key_enc)))
    parts.append(key_enc)

    # Metadata block
    if raw_meta_plain is not None:
        meta_plain = raw_meta_plain
    else:
        if meta_json is None and meta_obj is not None:
            meta_json = json.dumps(meta_obj, ensure_ascii=False)
        meta_plain = None if meta_json is None else ("music:" + meta_json).encode("utf-8")

    if meta_plain is None:
        parts.append(struct.pack("<I", 0))
    else:
        meta_b64 = base64.b64encode(aes128_ecb_encrypt_pkcs7(meta_plain, META_KEY))
        meta_raw = _xor_bytes(b"163 key(Don't modify):" + meta_b64, 0x63)
        parts.append(struct.pack("<I", len(meta_raw)))
        parts.append(meta_raw)

    # 5-byte CRC + image version gap
    parts.append(bytes([0x12, 0x34, 0x56, 0x78, 0x00]))

    # Cover frame
    frame_len = len(cover_data) if cover_frame_len is None else cover_frame_len
    parts.append(struct.pack("<II", frame_len, len(cover_data)))
    parts.append(cover_data)
    if frame_len > len(cover_data):
        parts.append(b"\xAA" * (frame_len - len(cover_data)))

    # Encrypted audio payload
    stream_key = _compute_stream_key(rc4_key)
    enc_audio = bytes(audio_data[i] ^ stream_key[i & 0xFF] for i in range(len(audio_data)))
    parts.append(enc_audio)
    return b"".join(parts)


def build_minimal_id3v23(title: str, artist: str) -> bytes:
    def text_frame(fid: str, text: str) -> bytes:
        body = b"\x01\xFF\xFE" + text.encode("utf-16-le")
        return fid.encode("ascii") + struct.pack(">IH", len(body), 0) + body

    frames = text_frame("TIT2", title) + text_frame("TPE1", artist)
    size = len(frames)
    synch = bytes([
        (size >> 21) & 0x7F,
        (size >> 14) & 0x7F,
        (size >> 7) & 0x7F,
        size & 0x7F,
    ])
    return b"ID3\x03\x00\x00" + synch + frames


def build_minimal_flac(
    audio_frames: bytes,
    extra_blocks: list[tuple[int, bytes]] | None = None,
) -> bytes:
    stream_info = bytes((i * 7 + 3) & 0xFF for i in range(34))
    blocks = [(0, stream_info)] + (extra_blocks or [])
    parts = [b"fLaC"]
    for idx, (btype, data) in enumerate(blocks):
        is_last = 0x80 if idx == len(blocks) - 1 else 0x00
        hdr = bytes([
            is_last | (btype & 0x7F),
            (len(data) >> 16) & 0xFF,
            (len(data) >> 8) & 0xFF,
            len(data) & 0xFF,
        ])
        parts.extend([hdr, data])
    parts.append(audio_frames)
    return b"".join(parts)


def parse_id3v23(buf: bytes) -> tuple[list[tuple[str, bytes]], int]:
    assert buf[:3] == b"ID3", f"missing ID3 header: {buf[:8]!r}"
    assert buf[3] == 3 and buf[4] == 0 and buf[5] == 0, f"unexpected ID3 header: {buf[:6]!r}"
    synch_size = (buf[6] << 21) | (buf[7] << 14) | (buf[8] << 7) | buf[9]
    frames: list[tuple[str, bytes]] = []
    pos = 10
    end = 10 + synch_size
    while pos < end:
        fid = buf[pos : pos + 4].decode("ascii")
        size = struct.unpack(">I", buf[pos + 4 : pos + 8])[0]
        flags = struct.unpack(">H", buf[pos + 8 : pos + 10])[0]
        assert flags == 0
        body = buf[pos + 10 : pos + 10 + size]
        frames.append((fid, body))
        pos += 10 + size
    assert pos == end
    return frames, end


def decode_id3_utf16_text(body: bytes) -> str:
    assert body[:3] == b"\x01\xFF\xFE", f"expected UTF-16LE BOM frame, got {body[:6]!r}"
    return body[3:].decode("utf-16-le")


def parse_id3_apic(body: bytes) -> dict:
    assert body[0] == 0, f"expected ISO-8859-1 encoding byte, got {body[0]}"
    nul1 = body.index(0, 1)
    mime = body[1:nul1].decode("ascii")
    pic_type = body[nul1 + 1]
    nul2 = body.index(0, nul1 + 2)
    desc = body[nul1 + 2 : nul2].decode("latin1")
    img = body[nul2 + 1 :]
    return {"mime": mime, "pic_type": pic_type, "desc": desc, "img": img}


def parse_flac_blocks(buf: bytes) -> tuple[list[tuple[bool, int, bytes]], int]:
    assert buf[:4] == b"fLaC", f"missing fLaC header: {buf[:8]!r}"
    blocks: list[tuple[bool, int, bytes]] = []
    pos = 4
    while True:
        b0 = buf[pos]
        is_last = (b0 & 0x80) != 0
        btype = b0 & 0x7F
        blen = (buf[pos + 1] << 16) | (buf[pos + 2] << 8) | buf[pos + 3]
        data = buf[pos + 4 : pos + 4 + blen]
        blocks.append((is_last, btype, data))
        pos += 4 + blen
        if is_last:
            break
    return blocks, pos


def parse_vorbis_comment(data: bytes) -> tuple[str, list[str]]:
    pos = 0
    vendor_len = struct.unpack("<I", data[pos : pos + 4])[0]
    pos += 4
    vendor = data[pos : pos + vendor_len].decode("utf-8")
    pos += vendor_len
    count = struct.unpack("<I", data[pos : pos + 4])[0]
    pos += 4
    comments = []
    for _ in range(count):
        clen = struct.unpack("<I", data[pos : pos + 4])[0]
        pos += 4
        comments.append(data[pos : pos + clen].decode("utf-8"))
        pos += clen
    assert pos == len(data)
    return vendor, comments


def parse_flac_picture(data: bytes) -> dict:
    pos = 0
    pic_type, mime_len = struct.unpack(">II", data[pos : pos + 8])
    pos += 8
    mime = data[pos : pos + mime_len].decode("ascii")
    pos += mime_len
    desc_len = struct.unpack(">I", data[pos : pos + 4])[0]
    pos += 4
    desc = data[pos : pos + desc_len].decode("utf-8")
    pos += desc_len
    width, height, depth, colors, img_len = struct.unpack(">IIIII", data[pos : pos + 20])
    pos += 20
    img = data[pos : pos + img_len]
    pos += img_len
    assert pos == len(data)
    return {
        "pic_type": pic_type,
        "mime": mime,
        "desc": desc,
        "width": width,
        "height": height,
        "depth": depth,
        "colors": colors,
        "img": img,
    }


@contextmanager
def workspace_temp_dir(prefix: str = ".tmp-parity"):
    tmp_dir = TESTS_DIR / f"{prefix}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=False)
    try:
        yield tmp_dir
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run_cli(
    impl: str,
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: float | None = None,
) -> tuple[int, str, str]:
    if impl == "node":
        cmd = ["node", str(NODE_CLI), *args]
    elif impl == "python":
        cmd = [sys.executable, str(PYTHON_CLI), *args]
    elif impl == "rust":
        cmd = [str(RUST_BIN), *args]
    else:
        raise ValueError(f"unknown impl: {impl}")

    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    return (
        proc.returncode,
        proc.stdout.decode("utf-8"),
        proc.stderr.decode("utf-8"),
    )


def find_temp_artifacts(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if ".tmp." in p.name]


class TestCrossImplementationParity(unittest.TestCase):
    IMPLS = ("node", "python", "rust")

    @classmethod
    def setUpClass(cls) -> None:
        # Always run fast incremental release build so Rust edits are never tested against a stale binary
        proc = subprocess.run(
            ["cargo", "build", "--release", "--quiet", "--manifest-path", str(RUST_MANIFEST)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Failed to build Rust CLI:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
            )
        assert RUST_BIN.exists(), f"Rust binary not found at {RUST_BIN}"

        # Pre-generate deterministic audio payloads & fixtures in memory
        cls.cjk_mp3_audio = bytes([0xFF, 0xFB, 0x90, 0x64]) + bytes(
            (i * 31 + 7) & 0xFF for i in range(70000)
        )
        # Explicit UTF-16 surrogate pair escape \uD83C\uDFB5 alongside raw UTF-8 CJK
        cjk_meta_json = (
            '{"musicName":"晴天 \\uD83C\\uDFB5",'
            '"artist":[["周杰伦",6452]],'
            '"album":"叶惠美",'
            '"format":"mp3"}'
        )
        cls.fixture_cjk_mp3 = build_ncm(
            rc4_key=b"cjk-mp3-rc4-key-01",
            meta_json=cjk_meta_json,
            cover_data=PNG_BYTES,
            cover_frame_len=len(PNG_BYTES),
            audio_data=cls.cjk_mp3_audio,
        )

        cls.flac_audio_frames = bytes([0xFF, 0xF8, 0x69, 0x0C]) + bytes(
            (i * 19 + 5) & 0xFF for i in range(68000)
        )
        cls.flac_seektable = b"\x00\x01\x02\x03" * 9  # 36 bytes
        cls.flac_raw = build_minimal_flac(
            cls.flac_audio_frames,
            extra_blocks=[
                (3, cls.flac_seektable),
                (4, struct.pack("<I", 3) + b"old" + struct.pack("<I", 0)),
                (6, b"\x00" * 32),
            ],
        )
        cls.fixture_flac = build_ncm(
            rc4_key=b"flac-padded-rc4-key-02",
            meta_obj={
                "musicName": "夜曲",
                "artist": [["周杰伦", 6452], ["方文山", 999]],
                "album": "十一月的萧邦",
                "format": "flac",
            },
            cover_data=JPEG_BYTES,
            cover_frame_len=len(JPEG_BYTES) + 48,  # NetEase 3.x padding
            audio_data=cls.flac_raw,
        )

        cls.existing_id3_mpeg = bytes([0xFF, 0xFB, 0xB0, 0x00]) + bytes(
            (i * 13 + 11) & 0xFF for i in range(2048)
        )
        cls.existing_id3_raw = (
            build_minimal_id3v23("Stale Title", "Stale Artist") + cls.existing_id3_mpeg
        )
        cls.fixture_existing_id3 = build_ncm(
            rc4_key=b"existing-id3-rc4-key-03",
            meta_obj={
                "musicName": "Replaced Title",
                "artist": [["Artist A", 1], ["Artist B", 2]],
                "album": "Clean Album",
                "format": "mp3",
            },
            cover_data=PNG_BYTES,
            cover_frame_len=len(PNG_BYTES),
            audio_data=cls.existing_id3_raw,
        )

        cls.headerless_raw = bytes([0xFF, 0xFB, 0x90, 0x44]) + bytes(
            (i * 23 + 3) & 0xFF for i in range(1024)
        )
        cls.fixture_headerless = build_ncm(
            rc4_key=b"headerless-rc4-key-04",
            meta_obj=None,
            cover_data=b"",
            cover_frame_len=0,
            audio_data=cls.headerless_raw,
        )

        cls.dash_raw = bytes([0xFF, 0xFB, 0x90, 0x64]) + bytes(
            (i * 5 + 9) & 0xFF for i in range(512)
        )
        cls.fixture_leading_dash = build_ncm(
            rc4_key=b"leading-dash-rc4-key-05",
            meta_obj={
                "musicName": "Dash Song",
                "artist": [["Dash Artist", 7]],
                "album": "Dash Album",
                "format": "mp3",
            },
            cover_data=JPEG_BYTES,
            cover_frame_len=len(JPEG_BYTES),
            audio_data=cls.dash_raw,
        )

        cls.fixture_corrupt = b"BADMAGIC\x00\x00\x10\x00\x00\x00" + b"\x00" * 16

    def test_metadata_less_flac_and_multiple_positional_paths(self) -> None:
        """Metadata-less FLAC magic detection + mixing file and folder paths with trailing options."""
        flac_frames = bytes([0xFF, 0xF8, 0x69, 0x0C]) + bytes(
            (i * 11 + 4) & 0xFF for i in range(1024)
        )
        raw_flac = build_minimal_flac(flac_frames)
        meta_less_flac = build_ncm(
            rc4_key=b"metaless-flac-key-06",
            meta_obj=None,
            cover_data=b"",
            cover_frame_len=0,
            audio_data=raw_flac,
        )

        with workspace_temp_dir() as tmp:
            flac_outputs: dict[str, bytes] = {}
            mp3_outputs: dict[str, bytes] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                folder = work / "album"
                folder.mkdir(parents=True)
                single_file = work / "solo.ncm"
                single_file.write_bytes(meta_less_flac)
                (folder / "track.ncm").write_bytes(self.fixture_cjk_mp3)

                # Pass both an explicit file and a folder, with option placed after paths
                rc, out, err = run_cli(
                    impl,
                    [str(single_file), str(folder), "--no-recursive"],
                )
                self.assertEqual(rc, 0, f"{impl} failed: stdout={out!r} stderr={err!r}")
                self.assertEqual(
                    err.splitlines(),
                    [f"[WARN] {single_file}: missing metadata"],
                )
                self.assertIn(f"[OK]   {single_file} -> solo.flac", out.splitlines())
                self.assertIn(f"[OK]   {folder / 'track.ncm'} -> track.mp3", out.splitlines())
                self.assertIn("Done: 2 converted, 0 skipped, 0 failed.", out.splitlines())

                flac_outputs[impl] = (work / "solo.flac").read_bytes()
                mp3_outputs[impl] = (folder / "track.mp3").read_bytes()
                self.assertEqual(flac_outputs[impl], raw_flac)

            self.assertEqual(flac_outputs["node"], flac_outputs["python"])
            self.assertEqual(flac_outputs["node"], flac_outputs["rust"])
            self.assertEqual(mp3_outputs["node"], mp3_outputs["python"])
            self.assertEqual(mp3_outputs["node"], mp3_outputs["rust"])

    def _populate_valid_tree(self, root: Path) -> None:
        (root / "sub").mkdir(parents=True, exist_ok=True)
        (root / "周杰伦 - 晴天 🎵.ncm").write_bytes(self.fixture_cjk_mp3)
        (root / "sub" / "lossless track.ncm").write_bytes(self.fixture_flac)
        (root / "sub" / "existing_id3.NCM").write_bytes(self.fixture_existing_id3)
        (root / "sub" / "headerless.ncm").write_bytes(self.fixture_headerless)
        (root / "notes.txt").write_text("do not touch\n", encoding="utf-8")

    def test_recursive_batch_byte_parity_and_tags(self) -> None:
        with workspace_temp_dir() as tmp:
            expected_outputs = [
                Path("周杰伦 - 晴天 🎵.mp3"),
                Path("sub") / "lossless track.flac",
                Path("sub") / "existing_id3.mp3",
                Path("sub") / "headerless.mp3",
            ]
            outputs_by_impl: dict[str, dict[Path, bytes]] = {}
            stdout_lines_by_impl: dict[str, list[str]] = {}
            stderr_lines_by_impl: dict[str, list[str]] = {}

            for impl in self.IMPLS:
                work = tmp / impl
                self._populate_valid_tree(work)
                rc, out, err = run_cli(impl, [str(work)])
                self.assertEqual(rc, 0, f"{impl} failed: stdout={out!r} stderr={err!r}")
                self.assertEqual(find_temp_artifacts(work), [], f"{impl} left temp files")

                # Normalize workspace prefix to compare exact CLI lines across all 3 impls
                norm_out = [line.replace(str(work), "<ROOT>") for line in out.splitlines()]
                norm_err = [line.replace(str(work), "<ROOT>") for line in err.splitlines()]
                stdout_lines_by_impl[impl] = norm_out
                stderr_lines_by_impl[impl] = norm_err

                self.assertIn("Done: 4 converted, 0 skipped, 0 failed.", norm_out)
                self.assertEqual(
                    norm_err,
                    [f"[WARN] <ROOT>{os.sep}sub{os.sep}headerless.ncm: missing metadata"],
                )

                # Non-.ncm file and source .ncm files untouched
                self.assertEqual((work / "notes.txt").read_text(encoding="utf-8"), "do not touch\n")
                self.assertEqual((work / "周杰伦 - 晴天 🎵.ncm").read_bytes(), self.fixture_cjk_mp3)

                impl_bytes: dict[Path, bytes] = {}
                for rel in expected_outputs:
                    out_file = work / rel
                    self.assertTrue(out_file.is_file(), f"{impl} missing {rel}")
                    impl_bytes[rel] = out_file.read_bytes()
                outputs_by_impl[impl] = impl_bytes

            # Identical stdout/stderr lines and deterministic order across all 3 CLIs
            self.assertEqual(stdout_lines_by_impl["node"], stdout_lines_by_impl["python"])
            self.assertEqual(stdout_lines_by_impl["node"], stdout_lines_by_impl["rust"])
            self.assertEqual(stderr_lines_by_impl["node"], stderr_lines_by_impl["python"])
            self.assertEqual(stderr_lines_by_impl["node"], stderr_lines_by_impl["rust"])

            # Byte-for-byte identical outputs across Node.js, Python, and Rust
            for rel in expected_outputs:
                b_node = outputs_by_impl["node"][rel]
                b_py = outputs_by_impl["python"][rel]
                b_rs = outputs_by_impl["rust"][rel]
                self.assertEqual(b_node, b_py, f"node vs python mismatch on {rel}")
                self.assertEqual(b_node, b_rs, f"node vs rust mismatch on {rel}")

            # Inspect MP3 ID3v2.3 tags (CJK + astral emoji via \uD83C\uDFB5 + PNG cover)
            cjk_mp3 = outputs_by_impl["node"][Path("周杰伦 - 晴天 🎵.mp3")]
            frames, audio_start = parse_id3v23(cjk_mp3)
            self.assertEqual([fid for fid, _ in frames], ["TIT2", "TPE1", "TALB", "APIC"])
            self.assertEqual(decode_id3_utf16_text(frames[0][1]), "晴天 🎵")
            self.assertEqual(decode_id3_utf16_text(frames[1][1]), "周杰伦")
            self.assertEqual(decode_id3_utf16_text(frames[2][1]), "叶惠美")
            apic = parse_id3_apic(frames[3][1])
            self.assertEqual(apic, {"mime": "image/png", "pic_type": 3, "desc": "", "img": PNG_BYTES})
            self.assertEqual(cjk_mp3[audio_start:], self.cjk_mp3_audio)

            # Inspect FLAC blocks (STREAMINFO, retained SEEKTABLE, VORBIS_COMMENT, PICTURE)
            flac_out = outputs_by_impl["node"][Path("sub") / "lossless track.flac"]
            blocks, flac_audio_pos = parse_flac_blocks(flac_out)
            self.assertEqual([btype for _, btype, _ in blocks], [0, 3, 4, 6])
            self.assertEqual([is_last for is_last, _, _ in blocks], [False, False, False, True])
            self.assertEqual(blocks[1][2], self.flac_seektable)
            vendor, comments = parse_vorbis_comment(blocks[2][2])
            self.assertEqual(vendor, "ncm-convert")
            self.assertEqual(
                comments,
                ["TITLE=夜曲", "ARTIST=周杰伦/方文山", "ALBUM=十一月的萧邦"],
            )
            pic = parse_flac_picture(blocks[3][2])
            self.assertEqual(
                pic,
                {
                    "pic_type": 3,
                    "mime": "image/jpeg",
                    "desc": "",
                    "width": 0,
                    "height": 0,
                    "depth": 0,
                    "colors": 0,
                    "img": JPEG_BYTES,
                },
            )
            self.assertEqual(flac_out[flac_audio_pos:], self.flac_audio_frames)

            # Inspect existing_id3.mp3: old ID3 replaced cleanly without stacking
            replaced_mp3 = outputs_by_impl["node"][Path("sub") / "existing_id3.mp3"]
            r_frames, r_audio_start = parse_id3v23(replaced_mp3)
            self.assertEqual([fid for fid, _ in r_frames], ["TIT2", "TPE1", "TALB", "APIC"])
            self.assertEqual(decode_id3_utf16_text(r_frames[0][1]), "Replaced Title")
            self.assertEqual(decode_id3_utf16_text(r_frames[1][1]), "Artist A/Artist B")
            self.assertEqual(decode_id3_utf16_text(r_frames[2][1]), "Clean Album")
            self.assertEqual(replaced_mp3[r_audio_start:], self.existing_id3_mpeg)
            self.assertFalse(replaced_mp3[r_audio_start:].startswith(b"ID3"))

            # Inspect headerless.mp3: raw audio unchanged (no tags, no cover)
            headerless_mp3 = outputs_by_impl["node"][Path("sub") / "headerless.mp3"]
            self.assertEqual(headerless_mp3, self.headerless_raw)

    def test_skip_existing_and_overwrite(self) -> None:
        with workspace_temp_dir() as tmp:
            sentinel = b"STALE-PREPOPULATED-OUTPUT"
            overwritten_bytes: dict[str, bytes] = {}

            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                ncm_path = work / "song.ncm"
                mp3_path = work / "song.mp3"
                ncm_path.write_bytes(self.fixture_cjk_mp3)
                mp3_path.write_bytes(sentinel)

                # Without -f: must skip and keep sentinel untouched
                rc1, out1, err1 = run_cli(impl, [str(ncm_path)])
                self.assertEqual(rc1, 0)
                self.assertEqual(err1, "")
                self.assertIn(f"[SKIP] {ncm_path} (song.mp3 already exists)", out1.splitlines())
                self.assertIn("Done: 0 converted, 1 skipped, 0 failed.", out1.splitlines())
                self.assertEqual(mp3_path.read_bytes(), sentinel)

                # With -f: must cleanly replace pre-existing file on Windows
                rc2, out2, err2 = run_cli(impl, ["-f", str(ncm_path)])
                self.assertEqual(rc2, 0, f"{impl} -f failed: {err2!r}")
                self.assertEqual(err2, "")
                self.assertIn(f"[OK]   {ncm_path} -> song.mp3", out2.splitlines())
                self.assertIn("Done: 1 converted, 0 skipped, 0 failed.", out2.splitlines())
                self.assertEqual(find_temp_artifacts(work), [])

                # Also verify --overwrite long flag replaces sentinel again
                mp3_path.write_bytes(sentinel)
                rc3, out3, err3 = run_cli(impl, ["--overwrite", str(ncm_path)])
                self.assertEqual(rc3, 0, f"{impl} --overwrite failed: {err3!r}")
                self.assertEqual(err3, "")
                self.assertIn("Done: 1 converted, 0 skipped, 0 failed.", out3.splitlines())
                overwritten_bytes[impl] = mp3_path.read_bytes()
                self.assertNotEqual(overwritten_bytes[impl], sentinel)

            self.assertEqual(overwritten_bytes["node"], overwritten_bytes["python"])
            self.assertEqual(overwritten_bytes["node"], overwritten_bytes["rust"])

    def test_no_recursive(self) -> None:
        with workspace_temp_dir() as tmp:
            root_bytes: dict[str, bytes] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                self._populate_valid_tree(work)
                rc, out, err = run_cli(impl, ["--no-recursive", str(work)])
                self.assertEqual(rc, 0, f"{impl} failed: {err!r}")
                self.assertEqual(err, "")
                self.assertIn("Done: 1 converted, 0 skipped, 0 failed.", out.splitlines())
                self.assertTrue((work / "周杰伦 - 晴天 🎵.mp3").is_file())
                self.assertFalse((work / "sub" / "lossless track.flac").exists())
                self.assertFalse((work / "sub" / "existing_id3.mp3").exists())
                self.assertFalse((work / "sub" / "headerless.mp3").exists())
                root_bytes[impl] = (work / "周杰伦 - 晴天 🎵.mp3").read_bytes()

            self.assertEqual(root_bytes["node"], root_bytes["python"])
            self.assertEqual(root_bytes["node"], root_bytes["rust"])

    def test_no_tags_raw_audio_parity(self) -> None:
        with workspace_temp_dir() as tmp:
            expected_raw = {
                Path("周杰伦 - 晴天 🎵.mp3"): self.cjk_mp3_audio,
                Path("sub") / "lossless track.flac": self.flac_raw,
                Path("sub") / "existing_id3.mp3": self.existing_id3_raw,
                Path("sub") / "headerless.mp3": self.headerless_raw,
            }
            outputs: dict[str, dict[Path, bytes]] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                self._populate_valid_tree(work)
                rc, out, err = run_cli(impl, ["--no-tags", str(work)])
                self.assertEqual(rc, 0, f"{impl} failed: {err!r}")
                self.assertIn("Done: 4 converted, 0 skipped, 0 failed.", out.splitlines())
                outputs[impl] = {rel: (work / rel).read_bytes() for rel in expected_raw}
                for rel, raw in expected_raw.items():
                    self.assertEqual(outputs[impl][rel], raw, f"{impl} raw mismatch on {rel}")

            for rel in expected_raw:
                self.assertEqual(outputs["node"][rel], outputs["python"][rel])
                self.assertEqual(outputs["node"][rel], outputs["rust"][rel])

    def test_mixed_valid_and_corrupt_batch(self) -> None:
        with workspace_temp_dir() as tmp:
            valid_outputs: dict[str, bytes] = {}
            stdout_by_impl: dict[str, list[str]] = {}
            stderr_by_impl: dict[str, list[str]] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                (work / "a_good.ncm").write_bytes(self.fixture_cjk_mp3)
                (work / "corrupt.ncm").write_bytes(self.fixture_corrupt)

                rc, out, err = run_cli(impl, [str(work)])
                self.assertEqual(rc, 1, f"{impl} expected exit 1, got {rc}")
                out_lines = out.splitlines()
                err_lines = err.splitlines()
                self.assertIn(f"[OK]   {work / 'a_good.ncm'} -> a_good.mp3", out_lines)
                self.assertIn("Done: 1 converted, 0 skipped, 1 failed.", out_lines)
                self.assertEqual(len(err_lines), 1)
                self.assertEqual(
                    err_lines[0],
                    f"[ERR]  {work / 'corrupt.ncm'}: invalid NCM header",
                )
                self.assertFalse((work / "corrupt.mp3").exists())
                self.assertFalse((work / "corrupt.flac").exists())
                self.assertEqual(find_temp_artifacts(work), [], f"{impl} left temp files")
                valid_outputs[impl] = (work / "a_good.mp3").read_bytes()
                stdout_by_impl[impl] = [line.replace(str(work), "<ROOT>") for line in out_lines]
                stderr_by_impl[impl] = [line.replace(str(work), "<ROOT>") for line in err_lines]

            self.assertEqual(stdout_by_impl["node"], stdout_by_impl["python"])
            self.assertEqual(stdout_by_impl["node"], stdout_by_impl["rust"])
            self.assertEqual(stderr_by_impl["node"], stderr_by_impl["python"])
            self.assertEqual(stderr_by_impl["node"], stderr_by_impl["rust"])
            self.assertEqual(valid_outputs["node"], valid_outputs["python"])
            self.assertEqual(valid_outputs["node"], valid_outputs["rust"])

    def test_leading_dash_filename_with_double_dash(self) -> None:
        with workspace_temp_dir() as tmp:
            outputs: dict[str, bytes] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                (work / "-leading-dash.ncm").write_bytes(self.fixture_leading_dash)

                rc, out, err = run_cli(impl, ["--", "-leading-dash.ncm"], cwd=work)
                self.assertEqual(rc, 0, f"{impl} failed: stdout={out!r} stderr={err!r}")
                self.assertEqual(err, "")
                self.assertIn("[OK]   -leading-dash.ncm -> -leading-dash.mp3", out.splitlines())
                self.assertIn("Done: 1 converted, 0 skipped, 0 failed.", out.splitlines())
                outputs[impl] = (work / "-leading-dash.mp3").read_bytes()

            self.assertEqual(outputs["node"], outputs["python"])
            self.assertEqual(outputs["node"], outputs["rust"])

    def test_legacy_cover_frame_zero_len_with_image(self) -> None:
        """Legacy layout: cover_frame_len == 0 while image_len > 0."""
        legacy_mp3_audio = bytes([0xFF, 0xFB, 0x90, 0x64]) + bytes(
            (i * 17 + 1) & 0xFF for i in range(1024)
        )
        legacy_mp3_ncm = build_ncm(
            rc4_key=b"legacy-cover-mp3-key",
            meta_obj={
                "musicName": "Legacy Cover MP3",
                "artist": [["Legacy Artist", 10]],
                "album": "Legacy Album",
                "format": "mp3",
            },
            cover_data=PNG_BYTES,
            cover_frame_len=0,
            audio_data=legacy_mp3_audio,
        )
        legacy_flac_frames = bytes([0xFF, 0xF8, 0x69, 0x0C]) + bytes(
            (i * 29 + 2) & 0xFF for i in range(1024)
        )
        legacy_flac_ncm = build_ncm(
            rc4_key=b"legacy-cover-flac-key",
            meta_obj={
                "musicName": "Legacy Cover FLAC",
                "artist": [["Legacy Artist", 10]],
                "album": "Legacy Album",
                "format": "flac",
            },
            cover_data=JPEG_BYTES,
            cover_frame_len=0,
            audio_data=build_minimal_flac(legacy_flac_frames),
        )

        with workspace_temp_dir() as tmp:
            mp3_by_impl: dict[str, bytes] = {}
            flac_by_impl: dict[str, bytes] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                (work / "legacy_mp3.ncm").write_bytes(legacy_mp3_ncm)
                (work / "legacy_flac.ncm").write_bytes(legacy_flac_ncm)

                rc, out, err = run_cli(impl, [str(work)])
                self.assertEqual(rc, 0, f"{impl} failed: stdout={out!r} stderr={err!r}")
                self.assertEqual(err, "")
                self.assertIn("Done: 2 converted, 0 skipped, 0 failed.", out.splitlines())
                mp3_by_impl[impl] = (work / "legacy_mp3.mp3").read_bytes()
                flac_by_impl[impl] = (work / "legacy_flac.flac").read_bytes()

            self.assertEqual(mp3_by_impl["node"], mp3_by_impl["python"])
            self.assertEqual(mp3_by_impl["node"], mp3_by_impl["rust"])
            self.assertEqual(flac_by_impl["node"], flac_by_impl["python"])
            self.assertEqual(flac_by_impl["node"], flac_by_impl["rust"])

            frames, start = parse_id3v23(mp3_by_impl["node"])
            self.assertEqual([fid for fid, _ in frames], ["TIT2", "TPE1", "TALB", "APIC"])
            self.assertEqual(parse_id3_apic(frames[3][1])["img"], PNG_BYTES)
            self.assertEqual(mp3_by_impl["node"][start:], legacy_mp3_audio)

            blocks, fstart = parse_flac_blocks(flac_by_impl["node"])
            self.assertEqual([bt for _, bt, _ in blocks], [0, 4, 6])
            self.assertEqual(parse_flac_picture(blocks[2][2])["img"], JPEG_BYTES)
            self.assertEqual(flac_by_impl["node"][fstart:], legacy_flac_frames)

    def test_post_temp_file_error_cleanup_when_destination_is_directory(self) -> None:
        """Existing directory at <stem>.mp3 fails --overwrite replacement and leaves zero .tmp.* files."""
        with workspace_temp_dir() as tmp:
            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                ncm_path = work / "blocked.ncm"
                ncm_path.write_bytes(self.fixture_cjk_mp3)

                dest_dir = work / "blocked.mp3"
                dest_dir.mkdir()
                (dest_dir / "keep.txt").write_text("must survive", encoding="utf-8")

                rc, out, err = run_cli(impl, ["--overwrite", str(ncm_path)])
                self.assertEqual(rc, 1, f"{impl} expected exit 1, got {rc} (out={out!r} err={err!r})")
                self.assertIn("Done: 0 converted, 0 skipped, 1 failed.", out.splitlines())
                self.assertTrue(
                    any(line.startswith(f"[ERR]  {ncm_path}:") for line in err.splitlines()),
                    f"{impl} missing [ERR] line: {err!r}",
                )
                self.assertTrue(dest_dir.is_dir(), f"{impl} removed destination directory")
                self.assertEqual((dest_dir / "keep.txt").read_text(encoding="utf-8"), "must survive")
                self.assertEqual(
                    find_temp_artifacts(work),
                    [],
                    f"{impl} leaked temp files after rename failure: {find_temp_artifacts(work)}",
                )

    def test_empty_folder_help_version_and_cli_errors(self) -> None:
        with workspace_temp_dir() as tmp:
            empty_dir = tmp / "empty"
            empty_dir.mkdir()
            missing_path = tmp / "does_not_exist.ncm"

            for impl in self.IMPLS:
                # Empty folder
                rc, out, err = run_cli(impl, [str(empty_dir)])
                self.assertEqual(rc, 0, f"{impl} empty dir failed: {err!r}")
                self.assertEqual(out.splitlines(), ["No .ncm files found."])
                self.assertEqual(err, "")

                # -h / --help
                for flag in ("-h", "--help"):
                    rc, out, err = run_cli(impl, [flag])
                    self.assertEqual(rc, 0, f"{impl} {flag} failed")
                    self.assertEqual(err, "")
                    self.assertIn("Usage:", out)
                    self.assertIn("--overwrite", out)
                    self.assertIn("--no-recursive", out)
                    self.assertIn("--no-tags", out)

                # -V / --version
                for flag in ("-V", "--version"):
                    rc, out, err = run_cli(impl, [flag])
                    self.assertEqual(rc, 0, f"{impl} {flag} failed")
                    self.assertEqual(out.splitlines(), ["ncm-convert 0.1.0"])
                    self.assertEqual(err, "")

                # Unknown flag -> exit 2
                rc, out, err = run_cli(impl, ["--unknown-flag", str(empty_dir)])
                self.assertEqual(rc, 2, f"{impl} unknown flag expected exit 2, got {rc}")
                self.assertEqual(out, "")
                self.assertIn("Usage:", err)

                # Missing required path -> exit 2
                rc, out, err = run_cli(impl, [])
                self.assertEqual(rc, 2, f"{impl} no args expected exit 2, got {rc}")
                self.assertEqual(out, "")
                self.assertIn("Usage:", err)

                # Non-existent path -> exit 1
                rc, out, err = run_cli(impl, [str(missing_path)])
                self.assertEqual(rc, 1, f"{impl} missing path expected exit 1, got {rc}")
                self.assertIn("Done: 0 converted, 0 skipped, 1 failed.", out.splitlines())
                self.assertTrue(
                    any(line.startswith(f"[ERR]  {missing_path}:") for line in err.splitlines()),
                    f"{impl} missing [ERR] for non-existent path: {err!r}",
                )

    def test_unpaired_surrogate_and_invalid_utf8_metadata_parity(self) -> None:
        """Unpaired UTF-16 surrogates and invalid UTF-8 in metadata warn and emit identical raw audio."""
        raw_audio = bytes([0xFF, 0xFB, 0x90, 0x64]) + bytes((i * 23 + 9) & 0xFF for i in range(4096))
        surrogate_ncm = build_ncm(
            rc4_key=b"unpaired-surrogate-key-01",
            meta_json='{"musicName":"Bad \\uD83C Title","artist":[["Artist",1]],"album":"Album","format":"mp3"}',
            cover_data=b"",
            audio_data=raw_audio,
        )
        invalid_utf8_ncm = build_ncm(
            rc4_key=b"invalid-utf8-meta-key-02",
            raw_meta_plain=b'music:{"musicName":"\xff\xfe","format":"mp3"}',
            cover_data=b"",
            audio_data=raw_audio,
        )

        with workspace_temp_dir() as tmp:
            surrogate_out: dict[str, bytes] = {}
            utf8_out: dict[str, bytes] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                surr_in = work / "surrogate.ncm"
                utf8_in = work / "bad_utf8.ncm"
                surr_in.write_bytes(surrogate_ncm)
                utf8_in.write_bytes(invalid_utf8_ncm)

                rc, out, err = run_cli(impl, [str(surr_in), str(utf8_in)])
                self.assertEqual(rc, 0, f"{impl} failed: stdout={out!r} stderr={err!r}")
                self.assertIn("Done: 2 converted, 0 skipped, 0 failed.", out.splitlines())
                err_lines = err.splitlines()
                self.assertIn(
                    f"[WARN] {surr_in}: invalid metadata (continuing without tags)",
                    err_lines,
                    f"{impl} missing unpaired surrogate warning: {err!r}",
                )
                self.assertIn(
                    f"[WARN] {utf8_in}: invalid metadata (continuing without tags)",
                    err_lines,
                    f"{impl} missing invalid UTF-8 warning: {err!r}",
                )

                surrogate_out[impl] = (work / "surrogate.mp3").read_bytes()
                utf8_out[impl] = (work / "bad_utf8.mp3").read_bytes()
                self.assertEqual(surrogate_out[impl], raw_audio, f"{impl} surrogate output mismatch")
                self.assertEqual(utf8_out[impl], raw_audio, f"{impl} invalid UTF-8 output mismatch")

            self.assertEqual(surrogate_out["node"], surrogate_out["python"])
            self.assertEqual(surrogate_out["node"], surrogate_out["rust"])
            self.assertEqual(utf8_out["node"], utf8_out["python"])
            self.assertEqual(utf8_out["node"], utf8_out["rust"])

    def test_same_path_input_output_refuses_overwrite(self) -> None:
        """Running -f on a valid NCM file already named .mp3 fails cleanly and preserves the file."""
        with workspace_temp_dir() as tmp:
            for impl in self.IMPLS:
                work = tmp / impl
                work.mkdir(parents=True)
                same_path = work / "same_name.mp3"
                same_path.write_bytes(self.fixture_cjk_mp3)

                for args in (["-f", str(same_path)], [str(same_path)]):
                    rc, out, err = run_cli(impl, args)
                    self.assertEqual(rc, 1, f"{impl} {args} expected exit 1, got {rc}")
                    self.assertIn("Done: 0 converted, 0 skipped, 1 failed.", out.splitlines())
                    self.assertIn(
                        f"[ERR]  {same_path}: refusing to overwrite input file",
                        err.splitlines(),
                        f"{impl} {args} unexpected stderr: {err!r}",
                    )
                    self.assertEqual(
                        same_path.read_bytes(),
                        self.fixture_cjk_mp3,
                        f"{impl} {args} modified source file!",
                    )
                    self.assertEqual(
                        find_temp_artifacts(work),
                        [],
                        f"{impl} {args} leaked temp files: {find_temp_artifacts(work)}",
                    )

    @unittest.skipUnless(sys.platform == "win32", "Windows NTFS directory junction test")
    def test_windows_ntfs_directory_junction_skipped(self) -> None:
        """All three CLIs skip recursive Windows NTFS directory junctions without looping or failing."""
        with workspace_temp_dir() as tmp:
            outputs_by_impl: dict[str, dict[str, bytes]] = {}
            for impl in self.IMPLS:
                work = tmp / impl
                sub = work / "sub"
                sub.mkdir(parents=True)
                (work / "top.ncm").write_bytes(self.fixture_cjk_mp3)
                (sub / "nested.ncm").write_bytes(self.fixture_flac)
                junction = sub / "loop_to_parent"

                mk = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(junction), str(work)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(
                    mk.returncode,
                    0,
                    f"mklink /J failed: stdout={mk.stdout!r} stderr={mk.stderr!r}",
                )
                try:
                    rc, out, err = run_cli(impl, [str(work)], timeout=30)
                    self.assertEqual(rc, 0, f"{impl} failed: stdout={out!r} stderr={err!r}")
                    self.assertEqual(err, "", f"{impl} unexpected stderr: {err!r}")
                    self.assertIn("Done: 2 converted, 0 skipped, 0 failed.", out.splitlines())
                    outputs_by_impl[impl] = {
                        "top": (work / "top.mp3").read_bytes(),
                        "nested": (sub / "nested.flac").read_bytes(),
                    }
                finally:
                    if junction.exists() or os.path.lexists(junction):
                        try:
                            os.rmdir(junction)
                        except OSError:
                            subprocess.run(
                                ["cmd", "/c", "rmdir", str(junction)],
                                capture_output=True,
                                check=False,
                            )

            self.assertEqual(outputs_by_impl["node"], outputs_by_impl["python"])
            self.assertEqual(outputs_by_impl["node"], outputs_by_impl["rust"])

    @unittest.skipUnless(sys.platform == "win32", "Windows .cmd wrapper test")
    def test_windows_cmd_wrappers_smoke(self) -> None:
        for wrapper in (NODE_CMD, PYTHON_CMD):
            proc = subprocess.run(
                ["cmd", "/c", str(wrapper), "-V"],
                capture_output=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"{wrapper.name} failed: stderr={proc.stderr.decode('utf-8', 'replace')!r}",
            )
            self.assertEqual(proc.stdout.decode("utf-8").splitlines(), ["ncm-convert 0.1.0"])


if __name__ == "__main__":
    unittest.main()
