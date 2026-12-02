from __future__ import annotations

import base64
import json
import os
import struct
from pathlib import Path
from typing import BinaryIO

from .aes import aes128_ecb_decrypt
from .tags import apply_flac_tags, apply_mp3_tags

CORE_KEY = bytes([
    0x68, 0x7A, 0x48, 0x52, 0x41, 0x6D, 0x73, 0x6F,
    0x35, 0x6B, 0x49, 0x6E, 0x62, 0x61, 0x78, 0x57,
])

META_KEY = bytes([
    0x23, 0x31, 0x34, 0x6C, 0x6A, 0x6B, 0x5F, 0x21,
    0x5C, 0x5D, 0x26, 0x30, 0x55, 0x3C, 0x27, 0x28,
])

_NCM_MAGIC = b"CTENFDAM"
_KEY_PREFIX = b"neteasecloudmusic"
_META_XOR_PREFIX = b"163 key(Don't modify):"
_META_JSON_PREFIX = b"music:"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

_MAX_KEY_BLOCK_LEN = 1024 * 1024
_CHUNK_SIZE = 65536


def _read_exact(fh: BinaryIO, length: int) -> bytes:
    buf = fh.read(length)
    if len(buf) != length:
        raise ValueError("unexpected end of file")
    return buf


def _xor_bytes(data: bytes, mask: int) -> bytes:
    return bytes(b ^ mask for b in data)


def build_stream_key(rc4_key: bytes) -> bytes:
    if not rc4_key:
        raise ValueError("empty RC4 key")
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
    stream_key = bytearray(256)
    for i in range(256):
        j = (i + 1) & 0xFF
        stream_key[i] = box[(box[j] + box[(box[j] + j) & 0xFF]) & 0xFF]
    return bytes(stream_key)


def _decode_metadata(raw_meta: bytes) -> dict:
    xored = _xor_bytes(raw_meta, 0x63)
    if not xored.startswith(_META_XOR_PREFIX):
        raise ValueError("missing metadata prefix")
    b64_payload = b"".join(xored[len(_META_XOR_PREFIX) :].split())
    if not b64_payload or len(b64_payload) % 4 != 0:
        raise ValueError("invalid base64 metadata")
    enc_meta = base64.b64decode(b64_payload, validate=True)
    dec_meta = aes128_ecb_decrypt(enc_meta, META_KEY)
    if not dec_meta.startswith(_META_JSON_PREFIX):
        raise ValueError("missing music: prefix")
    parsed = json.loads(dec_meta[len(_META_JSON_PREFIX) :].decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("metadata JSON is not an object")

    title = parsed["musicName"] if isinstance(parsed.get("musicName"), str) else ""
    artist_names: list[str] = []
    raw_artists = parsed.get("artist")
    if isinstance(raw_artists, list):
        for pair in raw_artists:
            if isinstance(pair, list) and pair and isinstance(pair[0], str) and pair[0]:
                artist_names.append(pair[0])
    artist = "/".join(artist_names)
    album = parsed["album"] if isinstance(parsed.get("album"), str) else ""
    for val in (title, artist, album):
        val.encode("utf-8")
    fmt = ""
    raw_format = parsed.get("format")
    if isinstance(raw_format, str):
        lower = raw_format.lower()
        if lower in ("mp3", "flac"):
            fmt = lower

    return {"title": title, "artist": artist, "album": album, "format": fmt}


def parse_ncm_header(fh: BinaryIO, file_size: int) -> dict:
    if file_size < 10:
        raise ValueError("invalid NCM header")
    fh.seek(0)
    magic = _read_exact(fh, 8)
    if magic != _NCM_MAGIC:
        raise ValueError("invalid NCM header")
    fh.seek(10)  # 8-byte magic + 2-byte gap
    pos = 10

    # RC4 key block
    if pos + 4 > file_size:
        raise ValueError("truncated NCM key length")
    key_len = struct.unpack("<I", _read_exact(fh, 4))[0]
    pos += 4
    if (
        key_len == 0
        or key_len % 16 != 0
        or key_len > _MAX_KEY_BLOCK_LEN
        or pos + key_len > file_size
    ):
        raise ValueError("invalid NCM key block length")
    enc_key = _xor_bytes(_read_exact(fh, key_len), 0x64)
    pos += key_len
    dec_key = aes128_ecb_decrypt(enc_key, CORE_KEY)
    if len(dec_key) <= len(_KEY_PREFIX) or not dec_key.startswith(_KEY_PREFIX):
        raise ValueError("invalid NCM key prefix")
    stream_key = build_stream_key(dec_key[len(_KEY_PREFIX) :])

    # Metadata block
    if pos + 4 > file_size:
        raise ValueError("truncated NCM metadata length")
    meta_len = struct.unpack("<I", _read_exact(fh, 4))[0]
    pos += 4
    if pos + meta_len > file_size:
        raise ValueError("invalid NCM metadata length")

    warnings: list[str] = []
    meta: dict | None = None
    if meta_len == 0:
        warnings.append("missing metadata")
    else:
        raw_meta = _read_exact(fh, meta_len)
        pos += meta_len
        try:
            meta = _decode_metadata(raw_meta)
        except Exception:
            warnings.append("invalid metadata (continuing without tags)")
            meta = None

    # CRC (4B) + image version (1B) + cover_frame_len (4B) + image_len (4B)
    if pos + 13 > file_size:
        raise ValueError("truncated NCM cover frame header")
    fh.seek(pos + 5)
    pos += 5
    cover_frame_len, image_len = struct.unpack("<II", _read_exact(fh, 8))
    pos += 8
    remaining = file_size - pos

    if (
        (cover_frame_len > 0 and cover_frame_len < image_len)
        or image_len > remaining
        or (cover_frame_len >= image_len and cover_frame_len > remaining)
    ):
        raise ValueError("invalid cover image frame")

    cover: tuple[bytes, str] | None = None
    if image_len > 0:
        cover_data = _read_exact(fh, image_len)
        pos += image_len
        mime = "image/png" if cover_data.startswith(_PNG_MAGIC) else "image/jpeg"
        cover = (cover_data, mime)
    if cover_frame_len > image_len:
        pos += cover_frame_len - image_len
        fh.seek(pos)

    audio_offset = pos
    if audio_offset >= file_size:
        raise ValueError("empty audio payload")

    return {
        "stream_key": stream_key,
        "meta": meta,
        "cover": cover,
        "audio_offset": audio_offset,
        "warnings": warnings,
    }


def detect_format(first_chunk: bytes, meta_format: str = "") -> str:
    if first_chunk.startswith(b"fLaC"):
        return "flac"
    if first_chunk.startswith(b"ID3") or (
        len(first_chunk) >= 2 and first_chunk[0] == 0xFF and (first_chunk[1] & 0xE0) == 0xE0
    ):
        return "mp3"
    if meta_format in ("flac", "mp3"):
        return meta_format
    return "mp3"


def _decrypt_chunk(chunk: bytes, stream_key: bytes, stream_mod: int) -> tuple[bytes, int]:
    n = len(chunk)
    if n == 0:
        return b"", stream_mod
    rotated = stream_key[stream_mod:] + stream_key[:stream_mod]
    reps, rem = divmod(n, 256)
    mask = rotated * reps + rotated[:rem]
    decrypted = (
        int.from_bytes(chunk, "little") ^ int.from_bytes(mask, "little")
    ).to_bytes(n, "little")
    return decrypted, (stream_mod + n) & 0xFF


def _is_same_file(input_path: Path, output_path: Path) -> bool:
    try:
        if output_path.exists() and os.path.samefile(input_path, output_path):
            return True
    except OSError:
        pass
    in_resolved = os.path.normcase(os.path.realpath(input_path))
    out_resolved = os.path.normcase(os.path.realpath(output_path))
    return in_resolved == out_resolved


def convert_ncm_file(
    input_path: Path | str,
    overwrite: bool = False,
    no_tags: bool = False,
) -> tuple[str, Path, list[str]]:
    in_path = Path(input_path)
    tmp_path: Path | None = None

    try:
        with in_path.open("rb") as fh:
            file_size = os.fstat(fh.fileno()).st_size
            header = parse_ncm_header(fh, file_size)
            stream_key: bytes = header["stream_key"]
            meta: dict | None = header["meta"]
            cover: tuple[bytes, str] | None = header["cover"]
            audio_offset: int = header["audio_offset"]
            warnings: list[str] = header["warnings"]

            fh.seek(audio_offset)
            first_raw = fh.read(_CHUNK_SIZE)
            if not first_raw:
                raise ValueError("empty audio payload")
            first_chunk, stream_mod = _decrypt_chunk(first_raw, stream_key, 0)

            audio_format = detect_format(first_chunk, meta["format"] if meta else "")
            output_name = f"{in_path.stem}.{audio_format}"
            output_path = in_path.parent / output_name

            if _is_same_file(in_path, output_path):
                raise ValueError("refusing to overwrite input file")

            if not overwrite and output_path.exists():
                return "skip", output_path, warnings

            need_tags = not no_tags and (
                bool(meta and (meta.get("title") or meta.get("artist") or meta.get("album")))
                or bool(cover and cover[0])
            )

            tmp_path = in_path.parent / f"{output_name}.tmp.{os.getpid()}"
            with tmp_path.open("wb") as out_fh:
                if not need_tags:
                    out_fh.write(first_chunk)
                    while True:
                        raw_chunk = fh.read(_CHUNK_SIZE)
                        if not raw_chunk:
                            break
                        dec_chunk, stream_mod = _decrypt_chunk(raw_chunk, stream_key, stream_mod)
                        out_fh.write(dec_chunk)
                else:
                    chunks = [first_chunk]
                    while True:
                        raw_chunk = fh.read(_CHUNK_SIZE)
                        if not raw_chunk:
                            break
                        dec_chunk, stream_mod = _decrypt_chunk(raw_chunk, stream_key, stream_mod)
                        chunks.append(dec_chunk)
                    raw_audio = b"".join(chunks)
                    if audio_format == "flac":
                        final_audio, tag_warning = apply_flac_tags(raw_audio, meta, cover)
                        if tag_warning:
                            warnings.append(tag_warning)
                    else:
                        final_audio = apply_mp3_tags(raw_audio, meta, cover)
                    out_fh.write(final_audio)

        os.replace(tmp_path, output_path)
        tmp_path = None
        return "ok", output_path, warnings
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
