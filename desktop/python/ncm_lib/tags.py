from __future__ import annotations

import struct

MAX_ID3_TAG_SIZE = 0x0FFFFFFF
MAX_FLAC_BLOCK_LEN = 0xFFFFFF
MAX_FLAC_COVER_BYTES = 16 * 1024 * 1024 - 64
FLAC_VENDOR = b"ncm-convert"


def _has_text_metadata(meta: dict | None) -> bool:
    return bool(meta and (meta.get("title") or meta.get("artist") or meta.get("album")))


def _has_cover_data(cover: tuple[bytes, str] | None) -> bool:
    return bool(cover and cover[0])


def _encode_synchsafe32(value: int) -> bytes:
    return bytes([
        (value >> 21) & 0x7F,
        (value >> 14) & 0x7F,
        (value >> 7) & 0x7F,
        value & 0x7F,
    ])


def _strip_leading_id3v2(audio: bytes) -> bytes:
    if len(audio) < 10 or audio[:3] != b"ID3":
        return audio
    version_major = audio[3]
    if version_major < 2 or version_major > 4:
        return audio
    if (audio[6] & 0x80) or (audio[7] & 0x80) or (audio[8] & 0x80) or (audio[9] & 0x80):
        return audio
    tag_size = (audio[6] << 21) | (audio[7] << 14) | (audio[8] << 7) | audio[9]
    has_footer = (audio[5] & 0x10) != 0
    skip = 10 + tag_size + (10 if has_footer else 0)
    return audio[skip:] if skip <= len(audio) else audio


def _build_id3_frame(frame_id: bytes, body: bytes) -> bytes:
    return frame_id + struct.pack(">IH", len(body), 0) + body


def _build_id3_text_frame(frame_id: bytes, value: str) -> bytes:
    body = b"\x01\xFF\xFE" + value.encode("utf-16-le")
    return _build_id3_frame(frame_id, body)


def _build_id3_apic_frame(cover: tuple[bytes, str]) -> bytes:
    cover_data, mime = cover
    body = b"\x00" + mime.encode("ascii") + b"\x00\x03\x00" + cover_data
    return _build_id3_frame(b"APIC", body)


def apply_mp3_tags(
    audio: bytes,
    meta: dict | None,
    cover: tuple[bytes, str] | None,
) -> bytes:
    want_text = _has_text_metadata(meta)
    want_cover = _has_cover_data(cover)
    if not want_text and not want_cover:
        return audio

    frames: list[bytes] = []
    total_len = 0
    if meta:
        if meta.get("title"):
            frame = _build_id3_text_frame(b"TIT2", meta["title"])
            frames.append(frame)
            total_len += len(frame)
        if meta.get("artist"):
            frame = _build_id3_text_frame(b"TPE1", meta["artist"])
            frames.append(frame)
            total_len += len(frame)
        if meta.get("album"):
            frame = _build_id3_text_frame(b"TALB", meta["album"])
            frames.append(frame)
            total_len += len(frame)
    if want_cover and cover is not None:
        apic_frame_len = 14 + len(cover[1].encode("ascii")) + len(cover[0])
        if total_len + apic_frame_len <= MAX_ID3_TAG_SIZE:
            frame = _build_id3_apic_frame(cover)
            frames.append(frame)
            total_len += len(frame)

    if not frames or total_len > MAX_ID3_TAG_SIZE:
        return audio

    frames_buf = b"".join(frames)
    header = b"ID3\x03\x00\x00" + _encode_synchsafe32(len(frames_buf))
    payload = _strip_leading_id3v2(audio)
    return header + frames_buf + payload


def _build_vorbis_comment_block(meta: dict) -> bytes:
    entries: list[bytes] = []
    if meta.get("title"):
        entries.append(f"TITLE={meta['title']}".encode("utf-8"))
    if meta.get("artist"):
        entries.append(f"ARTIST={meta['artist']}".encode("utf-8"))
    if meta.get("album"):
        entries.append(f"ALBUM={meta['album']}".encode("utf-8"))

    parts = [
        struct.pack("<I", len(FLAC_VENDOR)),
        FLAC_VENDOR,
        struct.pack("<I", len(entries)),
    ]
    for entry in entries:
        parts.append(struct.pack("<I", len(entry)))
        parts.append(entry)
    return b"".join(parts)


def _build_flac_picture_block(cover: tuple[bytes, str]) -> bytes:
    cover_data, mime = cover
    mime_bytes = mime.encode("ascii")
    return b"".join([
        struct.pack(">II", 3, len(mime_bytes)),
        mime_bytes,
        struct.pack(">IIIIII", 0, 0, 0, 0, 0, len(cover_data)),
        cover_data,
    ])


def apply_flac_tags(
    audio: bytes,
    meta: dict | None,
    cover: tuple[bytes, str] | None,
) -> tuple[bytes, str | None]:
    if len(audio) < 4 or audio[:4] != b"fLaC":
        return audio, None

    want_text = _has_text_metadata(meta)
    want_cover = _has_cover_data(cover)
    if not want_text and not want_cover:
        return audio, None

    warning: str | None = None
    picture_data: bytes | None = None
    if want_cover and cover is not None:
        if len(cover[0]) > MAX_FLAC_COVER_BYTES:
            warning = "cover image too large for FLAC metadata block (skipped)"
        else:
            candidate = _build_flac_picture_block(cover)
            if len(candidate) > MAX_FLAC_BLOCK_LEN:
                warning = "cover image too large for FLAC metadata block (skipped)"
            else:
                picture_data = candidate

    include_cover = picture_data is not None
    if not want_text and not include_cover:
        return audio, warning

    # Parse existing metadata blocks
    existing_blocks: list[tuple[int, bytes]] = []
    pos = 4
    saw_last = False
    while pos + 4 <= len(audio):
        header_byte = audio[pos]
        is_last = (header_byte & 0x80) != 0
        block_type = header_byte & 0x7F
        block_len = (audio[pos + 1] << 16) | (audio[pos + 2] << 8) | audio[pos + 3]
        pos += 4
        if pos + block_len > len(audio):
            return audio, warning
        existing_blocks.append((block_type, audio[pos : pos + block_len]))
        pos += block_len
        if is_last:
            saw_last = True
            break
    if not saw_last:
        return audio, warning
    audio_offset = pos

    stream_info_blocks: list[tuple[int, bytes]] = []
    other_blocks: list[tuple[int, bytes]] = []
    for block_type, block_data in existing_blocks:
        if want_text and block_type == 4:
            continue
        if include_cover and block_type == 6:
            continue
        if block_type == 0:
            stream_info_blocks.append((block_type, block_data))
        else:
            other_blocks.append((block_type, block_data))

    final_blocks = stream_info_blocks + other_blocks
    if want_text and meta is not None:
        vorbis_data = _build_vorbis_comment_block(meta)
        if len(vorbis_data) <= MAX_FLAC_BLOCK_LEN:
            final_blocks.append((4, vorbis_data))
    if include_cover and picture_data is not None:
        final_blocks.append((6, picture_data))

    parts = [b"fLaC"]
    last_idx = len(final_blocks) - 1
    for idx, (block_type, block_data) in enumerate(final_blocks):
        is_last_flag = 0x80 if idx == last_idx else 0x00
        blen = len(block_data)
        hdr = bytes([
            is_last_flag | (block_type & 0x7F),
            (blen >> 16) & 0xFF,
            (blen >> 8) & 0xFF,
            blen & 0xFF,
        ])
        parts.append(hdr)
        parts.append(block_data)
    parts.append(audio[audio_offset:])

    return b"".join(parts), warning
