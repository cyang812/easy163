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

PYTHON_DIR = Path(__file__).resolve().parent
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from ncm_lib.aes import aes128_ecb_decrypt  # noqa: E402
from ncm_lib.ncm import (  # noqa: E402
    CORE_KEY,
    META_KEY,
    build_stream_key,
    convert_ncm_file,
    detect_format,
    parse_ncm_header,
)
from ncm_lib.tags import apply_flac_tags, apply_mp3_tags  # noqa: E402

CLI_PATH = PYTHON_DIR / "ncm_convert.py"

TEST_CORE_KEY = bytes([
    0x68, 0x7A, 0x48, 0x52, 0x41, 0x6D, 0x73, 0x6F,
    0x35, 0x6B, 0x49, 0x6E, 0x62, 0x61, 0x78, 0x57,
])
TEST_META_KEY = bytes([
    0x23, 0x31, 0x34, 0x6C, 0x6A, 0x6B, 0x5F, 0x21,
    0x5C, 0x5D, 0x26, 0x30, 0x55, 0x3C, 0x27, 0x28,
])

PNG_BYTES = bytes([
    0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,
    0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
    0xDE, 0xAD, 0xBE, 0xEF,
])
JPEG_BYTES = bytes([
    0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46,
    0x49, 0x46, 0x00, 0x01, 0xCA, 0xFE, 0xFF, 0xD9,
])

# Standard FIPS-197 AES S-box for test fixture encryption helper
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
        # SubBytes
        s = [_SBOX[b] for b in s]
        # ShiftRows (column-major state)
        s = [
            s[0], s[5], s[10], s[15],
            s[4], s[9], s[14], s[3],
            s[8], s[13], s[2], s[7],
            s[12], s[1], s[6], s[11],
        ]
        # MixColumns (rounds 1..9)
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
        # AddRoundKey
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


def _compute_test_stream_key(rc4_key: bytes) -> bytes:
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


def build_synthetic_ncm(
    *,
    rc4_key: bytes = b"0123456789abcdef-test-rc4-key",
    meta_obj: dict | None = None,
    use_default_meta: bool = True,
    raw_meta_bytes: bytes | None = None,
    cover_data: bytes = b"",
    cover_frame_len: int | None = None,
    audio_data: bytes = bytes([0xFF, 0xFB, 0x90, 0x64, 0x00, 0x11, 0x22, 0x33]),
    magic: bytes = b"CTENFDAM",
) -> bytes:
    if meta_obj is None and use_default_meta:
        meta_obj = {
            "musicName": "Test Song",
            "artist": [["Test Artist", 1]],
            "album": "Test Album",
            "format": "mp3",
        }

    parts = [magic, b"\x00\x00"]

    # Key block
    key_plain = b"neteasecloudmusic" + rc4_key
    key_enc = _xor_bytes(aes128_ecb_encrypt_pkcs7(key_plain, TEST_CORE_KEY), 0x64)
    parts.append(struct.pack("<I", len(key_enc)))
    parts.append(key_enc)

    # Meta block
    if raw_meta_bytes is not None:
        parts.append(struct.pack("<I", len(raw_meta_bytes)))
        parts.append(raw_meta_bytes)
    elif meta_obj is None:
        parts.append(struct.pack("<I", 0))
    else:
        meta_plain = ("music:" + json.dumps(meta_obj, ensure_ascii=False)).encode("utf-8")
        meta_b64 = base64.b64encode(aes128_ecb_encrypt_pkcs7(meta_plain, TEST_META_KEY))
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
    stream_key = _compute_test_stream_key(rc4_key)
    enc_audio = bytes(audio_data[i] ^ stream_key[i & 0xFF] for i in range(len(audio_data)))
    parts.append(enc_audio)
    return b"".join(parts)


def build_minimal_flac(
    audio_frames: bytes,
    extra_blocks: list[tuple[int, bytes]] | None = None,
) -> bytes:
    stream_info = b"\x11" * 34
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
    assert buf[:3] == b"ID3"
    assert buf[3] == 3 and buf[4] == 0 and buf[5] == 0
    synch_size = (buf[6] << 21) | (buf[7] << 14) | (buf[8] << 7) | buf[9]
    frames: list[tuple[str, bytes]] = []
    pos = 10
    end = 10 + synch_size
    while pos < end:
        frame_id = buf[pos : pos + 4].decode("ascii")
        size = struct.unpack(">I", buf[pos + 4 : pos + 8])[0]
        flags = struct.unpack(">H", buf[pos + 8 : pos + 10])[0]
        assert flags == 0
        body = buf[pos + 10 : pos + 10 + size]
        frames.append((frame_id, body))
        pos += 10 + size
    assert pos == end
    return frames, end


def parse_flac_blocks(buf: bytes) -> tuple[list[tuple[bool, int, bytes]], int]:
    assert buf[:4] == b"fLaC"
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
def workspace_temp_dir():
    tmp_dir = PYTHON_DIR / f".tmp-ncm-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=False)
    try:
        yield tmp_dir
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


class TestNcmPython(unittest.TestCase):
    def test_aes128_nist_vector(self) -> None:
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("00112233445566778899aabbccddeeff")
        nist_ct_block = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")

        # Verify test encrypt helper matches FIPS-197 Appendix C.1 verbatim
        round_keys = _expand_key_128(key)
        self.assertEqual(_aes128_encrypt_block(pt, round_keys), nist_ct_block)

        # Full PKCS#7 padded ciphertext: NIST ciphertext block + encrypted 16x0x10 pad block
        pad_block_ct = _aes128_encrypt_block(bytes([16] * 16), round_keys)
        self.assertEqual(aes128_ecb_decrypt(nist_ct_block + pad_block_ct, key), pt)

        # Partial block round-trip
        short_pt = b"hello"
        self.assertEqual(
            aes128_ecb_decrypt(aes128_ecb_encrypt_pkcs7(short_pt, key), key),
            short_pt,
        )

        # Invalid block length and invalid PKCS#7 padding must raise ValueError
        with self.assertRaises(ValueError):
            aes128_ecb_decrypt(b"short", key)
        bad_pad = _aes128_encrypt_block(b"A" * 15 + b"\x02", round_keys)
        with self.assertRaises(ValueError):
            aes128_ecb_decrypt(bad_pad, key)

    def test_mp3_cjk_metadata_and_png_cover(self) -> None:
        self.assertEqual(CORE_KEY, TEST_CORE_KEY)
        self.assertEqual(META_KEY, TEST_META_KEY)
        self.assertEqual(len(build_stream_key(b"abc")), 256)

        with workspace_temp_dir() as tmp_dir:
            body = bytes((i * 31 + 7) & 0xFF for i in range(70000))
            mpeg_payload = bytes([0xFF, 0xFB, 0x90, 0x64]) + body
            ncm_data = build_synthetic_ncm(
                meta_obj={
                    "musicName": "晴天 🎵",
                    "artist": [["周杰伦", 6452], ["费玉清", 2745]],
                    "album": "叶惠美 🎵",
                    "format": "mp3",
                },
                cover_data=PNG_BYTES,
                audio_data=mpeg_payload,
            )
            in_path = tmp_dir / "周杰伦 - 晴天 🎵.ncm"
            in_path.write_bytes(ncm_data)

            status, out_path, warnings = convert_ncm_file(in_path, overwrite=False, no_tags=False)
            self.assertEqual(status, "ok")
            self.assertEqual(out_path, tmp_dir / "周杰伦 - 晴天 🎵.mp3")
            self.assertEqual(warnings, [])

            out_buf = out_path.read_bytes()
            frames, audio_offset = parse_id3v23(out_buf)
            self.assertEqual([fid for fid, _ in frames], ["TIT2", "TPE1", "TALB", "APIC"])

            def decode_utf16_frame(frame_body: bytes) -> str:
                self.assertEqual(frame_body[:3], b"\x01\xFF\xFE")
                return frame_body[3:].decode("utf-16-le")

            self.assertEqual(decode_utf16_frame(frames[0][1]), "晴天 🎵")
            self.assertEqual(decode_utf16_frame(frames[1][1]), "周杰伦/费玉清")
            self.assertEqual(decode_utf16_frame(frames[2][1]), "叶惠美 🎵")

            apic = frames[3][1]
            self.assertEqual(apic[0], 0x00)
            mime_end = apic.index(0x00, 1)
            self.assertEqual(apic[1:mime_end].decode("ascii"), "image/png")
            self.assertEqual(apic[mime_end + 1], 0x03)
            self.assertEqual(apic[mime_end + 2], 0x00)
            self.assertEqual(apic[mime_end + 3 :], PNG_BYTES)

            self.assertEqual(out_buf[audio_offset:], mpeg_payload)

    def test_mp3_existing_id3_and_headerless(self) -> None:
        with workspace_temp_dir() as tmp_dir:
            # 1. Existing ID3v2.3 replaced without stacking
            old_body = b"OLD_TAG_PAYLOAD_1234"
            old_header = bytes([
                0x49, 0x44, 0x33, 0x03, 0x00, 0x00,
                0x00, 0x00, 0x00, len(old_body),
            ])
            mpeg_payload = bytes([0xFF, 0xFB, 0x90, 0x00, 0xDE, 0xAD, 0xBE, 0xEF])
            audio_with_old_id3 = old_header + old_body + mpeg_payload

            ncm_path = tmp_dir / "tagged.ncm"
            ncm_path.write_bytes(
                build_synthetic_ncm(
                    meta_obj={
                        "musicName": "New Title",
                        "artist": [["New Artist", 1]],
                        "album": "New Album",
                        "format": "mp3",
                    },
                    audio_data=audio_with_old_id3,
                )
            )
            status, out_path, _ = convert_ncm_file(ncm_path)
            self.assertEqual(status, "ok")
            out_buf = out_path.read_bytes()
            frames, audio_offset = parse_id3v23(out_buf)
            self.assertEqual([fid for fid, _ in frames], ["TIT2", "TPE1", "TALB"])
            self.assertNotEqual(out_buf[audio_offset : audio_offset + 3], b"ID3")
            self.assertEqual(out_buf[audio_offset:], mpeg_payload)

            # 2. Existing ID3v2.4 with footer flag (0x10) stripped cleanly
            footer = b"3DI\x04\x00\x10\x00\x00\x00\x04"
            v24_with_footer = (
                bytes([0x49, 0x44, 0x33, 0x04, 0x00, 0x10, 0x00, 0x00, 0x00, 0x04])
                + b"ABCD"
                + footer
                + mpeg_payload
            )
            replaced = apply_mp3_tags(
                v24_with_footer,
                {"title": "T", "artist": "", "album": ""},
                None,
            )
            _, audio_offset_24 = parse_id3v23(replaced)
            self.assertEqual(replaced[audio_offset_24:], mpeg_payload)

            # 3. Headerless MP3 (0xFF 0xFB) with empty metadata format detected as .mp3
            self.assertEqual(detect_format(bytes([0xFF, 0xFB, 0x90, 0x64]), ""), "mp3")
            headerless_path = tmp_dir / "headerless.ncm"
            headerless_path.write_bytes(
                build_synthetic_ncm(
                    meta_obj={"musicName": "", "artist": [], "album": "", "format": ""},
                    audio_data=mpeg_payload,
                )
            )
            status2, out_path2, _ = convert_ncm_file(headerless_path)
            self.assertEqual(status2, "ok")
            self.assertEqual(out_path2.name, "headerless.mp3")
            self.assertEqual(out_path2.read_bytes(), mpeg_payload)

    def test_flac_modern_cover_padding_and_jpeg(self) -> None:
        with workspace_temp_dir() as tmp_dir:
            flac_frames = bytes([0xFF, 0xF8, 0x69, 0x18, 0x01, 0x02, 0x03, 0x04])
            padding_block = (1, bytes(16))
            old_vorbis = (4, bytes([0x03, 0x00, 0x00, 0x00, 0x6F, 0x6C, 0x64, 0x00, 0x00, 0x00, 0x00]))
            flac_audio = build_minimal_flac(flac_frames, [padding_block, old_vorbis])

            ncm_path = tmp_dir / "lossless.ncm"
            ncm_path.write_bytes(
                build_synthetic_ncm(
                    meta_obj={
                        "musicName": "Flac Song",
                        "artist": [["Artist A", 1], ["Artist B", 2]],
                        "album": "Flac Album",
                        "format": "flac",
                    },
                    cover_data=JPEG_BYTES,
                    cover_frame_len=len(JPEG_BYTES) + 32,
                    audio_data=flac_audio,
                )
            )

            status, out_path, warnings = convert_ncm_file(ncm_path)
            self.assertEqual(status, "ok")
            self.assertEqual(out_path.name, "lossless.flac")
            self.assertEqual(warnings, [])

            out_buf = out_path.read_bytes()
            blocks, audio_offset = parse_flac_blocks(out_buf)
            self.assertEqual([btype for _, btype, _ in blocks], [0, 1, 4, 6])
            self.assertEqual([is_last for is_last, _, _ in blocks], [False, False, False, True])
            self.assertEqual(len(blocks[0][2]), 34)

            vendor, comments = parse_vorbis_comment(blocks[2][2])
            self.assertEqual(vendor, "ncm-convert")
            self.assertEqual(
                comments,
                ["TITLE=Flac Song", "ARTIST=Artist A/Artist B", "ALBUM=Flac Album"],
            )

            pic = parse_flac_picture(blocks[3][2])
            self.assertEqual(pic["pic_type"], 3)
            self.assertEqual(pic["mime"], "image/jpeg")
            self.assertEqual(pic["desc"], "")
            self.assertEqual(pic["width"], 0)
            self.assertEqual(pic["height"], 0)
            self.assertEqual(pic["depth"], 0)
            self.assertEqual(pic["colors"], 0)
            self.assertEqual(pic["img"], JPEG_BYTES)

            self.assertEqual(out_buf[audio_offset:], flac_frames)

    def test_missing_and_corrupt_metadata_plus_oversized_flac_cover(self) -> None:
        with workspace_temp_dir() as tmp_dir:
            # 1. meta_len == 0 and image_len == 0 -> warning "missing metadata", magic detects FLAC
            flac_frames = bytes([0xFF, 0xF8, 0xAA, 0xBB])
            flac_audio = build_minimal_flac(flac_frames)
            no_meta_path = tmp_dir / "nometa.ncm"
            no_meta_path.write_bytes(
                build_synthetic_ncm(
                    meta_obj=None,
                    use_default_meta=False,
                    cover_data=b"",
                    audio_data=flac_audio,
                )
            )
            status, out_path, warnings = convert_ncm_file(no_meta_path)
            self.assertEqual(status, "ok")
            self.assertEqual(out_path.name, "nometa.flac")
            self.assertEqual(warnings, ["missing metadata"])
            self.assertEqual(out_path.read_bytes(), flac_audio)

            # 2. Corrupt metadata JSON -> warning "invalid metadata (continuing without tags)"
            bad_meta_plain = b"music:{not valid json"
            bad_meta_b64 = base64.b64encode(aes128_ecb_encrypt_pkcs7(bad_meta_plain, TEST_META_KEY))
            bad_meta_raw = _xor_bytes(b"163 key(Don't modify):" + bad_meta_b64, 0x63)
            mpeg_payload = bytes([0xFF, 0xFB, 0x90, 0x64, 0x42, 0x43])
            bad_meta_path = tmp_dir / "badmeta.ncm"
            bad_meta_path.write_bytes(
                build_synthetic_ncm(
                    raw_meta_bytes=bad_meta_raw,
                    cover_data=b"",
                    audio_data=mpeg_payload,
                )
            )
            status_bad, out_bad, warnings_bad = convert_ncm_file(bad_meta_path)
            self.assertEqual(status_bad, "ok")
            self.assertEqual(out_bad.name, "badmeta.mp3")
            self.assertEqual(warnings_bad, ["invalid metadata (continuing without tags)"])
            self.assertEqual(out_bad.read_bytes(), mpeg_payload)

            # 3. apply_flac_tags oversized cover (> 16_777_215 - 64 bytes) -> warns and omits PICTURE
            huge_cover = b"\x22" * (16_777_215 - 63)
            tagged_buf, flac_warn = apply_flac_tags(
                flac_audio,
                {"title": "Big Cover Song", "artist": "Artist", "album": ""},
                (huge_cover, "image/jpeg"),
            )
            self.assertEqual(
                flac_warn,
                "cover image too large for FLAC metadata block (skipped)",
            )
            blocks, audio_offset = parse_flac_blocks(tagged_buf)
            self.assertEqual([btype for _, btype, _ in blocks], [0, 4])
            self.assertTrue(blocks[-1][0])
            self.assertEqual(tagged_buf[audio_offset:], flac_frames)

    def test_corrupt_and_malformed_cover_frame_no_tmp_left(self) -> None:
        with workspace_temp_dir() as tmp_dir:
            # 1. Bad magic
            bad_magic = tmp_dir / "badmagic.ncm"
            bad_magic.write_bytes(b"NOT_AN_NCM_FILE_AT_ALL")
            with self.assertRaisesRegex(ValueError, "invalid NCM header"):
                convert_ncm_file(bad_magic)

            # 2. cover_frame_len < image_len (when cover_frame_len > 0)
            bad_cover = tmp_dir / "badcover.ncm"
            bad_cover.write_bytes(
                build_synthetic_ncm(
                    cover_data=JPEG_BYTES,
                    cover_frame_len=4,
                )
            )
            with bad_cover.open("rb") as fh:
                with self.assertRaisesRegex(ValueError, "(?i)cover"):
                    parse_ncm_header(fh, bad_cover.stat().st_size)
            with self.assertRaisesRegex(ValueError, "(?i)cover"):
                convert_ncm_file(bad_cover)

            # 3. Ensure zero .tmp.* files left behind
            leftover = [p.name for p in tmp_dir.iterdir() if ".tmp." in p.name]
            self.assertEqual(leftover, [])

    def test_cli_batch_flags_and_edge_cases(self) -> None:
        def run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                [sys.executable, str(CLI_PATH), *args],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )

        with workspace_temp_dir() as tmp_dir:
            # -V / --version
            for flag in ("-V", "--version"):
                res = run_cli([flag], tmp_dir)
                self.assertEqual(res.returncode, 0)
                self.assertEqual(res.stdout.strip(), "ncm-convert 0.1.0")
                self.assertEqual(res.stderr, "")

            # -h / --help
            for flag in ("-h", "--help"):
                res = run_cli([flag], tmp_dir)
                self.assertEqual(res.returncode, 0)
                self.assertIn("Usage:", res.stdout)
                self.assertIn("--overwrite", res.stdout)
                self.assertIn("--no-recursive", res.stdout)
                self.assertIn("--no-tags", res.stdout)

            # Unknown flag -> exit 2
            unk = run_cli(["--bogus-flag", str(tmp_dir)], tmp_dir)
            self.assertEqual(unk.returncode, 2)
            self.assertRegex(unk.stderr, "(?i)unknown option")

            # Zero positional paths -> exit 2
            no_args = run_cli([], tmp_dir)
            self.assertEqual(no_args.returncode, 2)
            self.assertRegex(no_args.stderr, "(?i)usage:")

            # Empty directory -> "No .ncm files found.", exit 0
            empty_dir = tmp_dir / "empty"
            empty_dir.mkdir()
            empty_res = run_cli([str(empty_dir)], tmp_dir)
            self.assertEqual(empty_res.returncode, 0)
            self.assertEqual(empty_res.stdout.strip(), "No .ncm files found.")
            self.assertEqual(empty_res.stderr, "")

            # Nested folder tree with spaces, uppercase .NCM, non-ncm file
            batch_dir = tmp_dir / "my folder"
            sub_dir = batch_dir / "sub dir"
            sub_dir.mkdir(parents=True)

            mpeg_a = bytes([0xFF, 0xFB, 0x90, 0x64, 0x01, 0x02, 0x03, 0x04])
            mpeg_b = bytes([0xFF, 0xFB, 0x90, 0x64, 0x05, 0x06, 0x07, 0x08])

            file_top = batch_dir / "a song.ncm"
            file_sub = sub_dir / "b song.NCM"
            non_ncm = batch_dir / "readme.txt"
            file_top.write_bytes(
                build_synthetic_ncm(
                    meta_obj={"musicName": "Song A", "artist": [["Art A", 1]], "album": "Alb A", "format": "mp3"},
                    audio_data=mpeg_a,
                )
            )
            file_sub.write_bytes(
                build_synthetic_ncm(
                    meta_obj={"musicName": "Song B", "artist": [["Art B", 2]], "album": "Alb B", "format": "mp3"},
                    audio_data=mpeg_b,
                )
            )
            non_ncm.write_text("ignore me", encoding="utf-8")

            # --no-recursive converts only top-level
            no_rec = run_cli(["--no-recursive", str(batch_dir)], tmp_dir)
            self.assertEqual(no_rec.returncode, 0)
            self.assertTrue((batch_dir / "a song.mp3").exists())
            self.assertFalse((sub_dir / "b song.mp3").exists())
            self.assertIn("Done: 1 converted, 0 skipped, 0 failed.", no_rec.stdout)

            # Recursive run skips existing top-level and converts subfolder
            rec = run_cli([str(batch_dir)], tmp_dir)
            self.assertEqual(rec.returncode, 0)
            self.assertTrue((sub_dir / "b song.mp3").exists())
            self.assertRegex(rec.stdout, r"\[SKIP\].*a song\.mp3 already exists")
            self.assertRegex(rec.stdout, r"\[OK\].*b song\.mp3")
            self.assertIn("Done: 1 converted, 1 skipped, 0 failed.", rec.stdout)

            # -f + --no-tags (mixed option order)
            ovw = run_cli([str(file_top), "-f", "--no-tags"], tmp_dir)
            self.assertEqual(ovw.returncode, 0)
            self.assertRegex(ovw.stdout, r"\[OK\].*a song\.mp3")
            self.assertIn("Done: 1 converted, 0 skipped, 0 failed.", ovw.stdout)
            self.assertEqual((batch_dir / "a song.mp3").read_bytes(), mpeg_a)

            # --overwrite long flag
            ovw_long = run_cli(["--overwrite", str(file_top)], tmp_dir)
            self.assertEqual(ovw_long.returncode, 0)
            self.assertEqual((batch_dir / "a song.mp3").read_bytes()[:3], b"ID3")

            # Leading dash filename via `-- -dash.ncm`
            dash_dir = tmp_dir / "dash"
            dash_dir.mkdir()
            dash_file = dash_dir / "-dash.ncm"
            dash_file.write_bytes(
                build_synthetic_ncm(
                    meta_obj={"musicName": "Dash", "artist": [], "album": "", "format": "mp3"},
                    audio_data=mpeg_a,
                )
            )
            dash_res = run_cli(["--", "-dash.ncm"], dash_dir)
            self.assertEqual(dash_res.returncode, 0)
            self.assertTrue((dash_dir / "-dash.mp3").exists())

            # Mixed valid + corrupt + missing batch -> exit 1 + exact summary counts
            mixed_dir = tmp_dir / "mixed"
            mixed_dir.mkdir()
            good_path = mixed_dir / "good.ncm"
            bad_path = mixed_dir / "corrupt.ncm"
            missing_path = mixed_dir / "missing.ncm"
            good_path.write_bytes(
                build_synthetic_ncm(
                    meta_obj={"musicName": "Good", "artist": [], "album": "", "format": "mp3"},
                    audio_data=mpeg_a,
                )
            )
            bad_path.write_bytes(b"BAD_MAGIC")

            mix_res = run_cli([str(mixed_dir), str(missing_path)], tmp_dir)
            self.assertEqual(mix_res.returncode, 1)
            self.assertRegex(mix_res.stderr, r"\[ERR\]  .*corrupt\.ncm: invalid NCM header")
            self.assertRegex(mix_res.stderr, r"\[ERR\]  .*missing\.ncm:")
            self.assertIn("Done: 1 converted, 0 skipped, 2 failed.", mix_res.stdout)


if __name__ == "__main__":
    unittest.main()
