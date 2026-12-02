use crate::ncm::NcmMeta;

const MAX_ID3_TAG_SIZE: usize = 0x0FFF_FFFF;
const MAX_FLAC_BLOCK_LEN: usize = 0x00FF_FFFF;
const MAX_FLAC_COVER_BYTES: usize = 16 * 1024 * 1024 - 64;
const FLAC_VENDOR: &[u8] = b"ncm-convert";

fn has_text_metadata(meta: Option<&NcmMeta>) -> bool {
    meta.map_or(false, |m| {
        !m.title.is_empty() || !m.artist.is_empty() || !m.album.is_empty()
    })
}

fn has_cover_data(cover: Option<(&[u8], &str)>) -> bool {
    cover.map_or(false, |(data, _)| !data.is_empty())
}

fn encode_synchsafe32(value: usize) -> [u8; 4] {
    [
        ((value >> 21) & 0x7F) as u8,
        ((value >> 14) & 0x7F) as u8,
        ((value >> 7) & 0x7F) as u8,
        (value & 0x7F) as u8,
    ]
}

fn strip_leading_id3v2(audio: &[u8]) -> &[u8] {
    if audio.len() < 10 || &audio[..3] != b"ID3" {
        return audio;
    }
    let version_major = audio[3];
    if !(2..=4).contains(&version_major) {
        return audio;
    }
    if (audio[6] & 0x80) != 0
        || (audio[7] & 0x80) != 0
        || (audio[8] & 0x80) != 0
        || (audio[9] & 0x80) != 0
    {
        return audio;
    }
    let tag_size = ((audio[6] as usize) << 21)
        | ((audio[7] as usize) << 14)
        | ((audio[8] as usize) << 7)
        | (audio[9] as usize);
    let has_footer = (audio[5] & 0x10) != 0;
    let skip = 10 + tag_size + if has_footer { 10 } else { 0 };
    if skip <= audio.len() {
        &audio[skip..]
    } else {
        audio
    }
}

fn append_id3_frame(out: &mut Vec<u8>, frame_id: &[u8; 4], body: &[u8]) {
    out.extend_from_slice(frame_id);
    out.extend_from_slice(&(body.len() as u32).to_be_bytes());
    out.extend_from_slice(&[0x00, 0x00]);
    out.extend_from_slice(body);
}

fn append_id3_text_frame(out: &mut Vec<u8>, frame_id: &[u8; 4], value: &str) {
    let mut body = Vec::with_capacity(3 + value.len() * 2);
    body.extend_from_slice(&[0x01, 0xFF, 0xFE]);
    for unit in value.encode_utf16() {
        body.extend_from_slice(&unit.to_le_bytes());
    }
    append_id3_frame(out, frame_id, &body);
}

fn append_id3_apic_frame(out: &mut Vec<u8>, cover_data: &[u8], mime: &str) {
    let mut body = Vec::with_capacity(4 + mime.len() + cover_data.len());
    body.push(0x00);
    body.extend_from_slice(mime.as_bytes());
    body.extend_from_slice(&[0x00, 0x03, 0x00]);
    body.extend_from_slice(cover_data);
    append_id3_frame(out, b"APIC", &body);
}

pub fn apply_mp3_tags(
    audio: &[u8],
    meta: Option<&NcmMeta>,
    cover: Option<(&[u8], &str)>,
) -> Vec<u8> {
    let want_text = has_text_metadata(meta);
    let want_cover = has_cover_data(cover);
    if !want_text && !want_cover {
        return audio.to_vec();
    }

    let mut frames = Vec::new();
    if let Some(m) = meta {
        if !m.title.is_empty() {
            append_id3_text_frame(&mut frames, b"TIT2", &m.title);
        }
        if !m.artist.is_empty() {
            append_id3_text_frame(&mut frames, b"TPE1", &m.artist);
        }
        if !m.album.is_empty() {
            append_id3_text_frame(&mut frames, b"TALB", &m.album);
        }
    }
    if let Some((data, mime)) = cover {
        if !data.is_empty() {
            let apic_frame_len = 14usize
                .saturating_add(mime.len())
                .saturating_add(data.len());
            if frames.len().saturating_add(apic_frame_len) <= MAX_ID3_TAG_SIZE {
                append_id3_apic_frame(&mut frames, data, mime);
            }
        }
    }

    if frames.is_empty() || frames.len() > MAX_ID3_TAG_SIZE {
        return audio.to_vec();
    }

    let payload = strip_leading_id3v2(audio);
    let mut out = Vec::with_capacity(10 + frames.len() + payload.len());
    out.extend_from_slice(b"ID3\x03\x00\x00");
    out.extend_from_slice(&encode_synchsafe32(frames.len()));
    out.extend_from_slice(&frames);
    out.extend_from_slice(payload);
    out
}

fn build_vorbis_comment_block(meta: &NcmMeta) -> Vec<u8> {
    let mut entries: Vec<String> = Vec::new();
    if !meta.title.is_empty() {
        entries.push(format!("TITLE={}", meta.title));
    }
    if !meta.artist.is_empty() {
        entries.push(format!("ARTIST={}", meta.artist));
    }
    if !meta.album.is_empty() {
        entries.push(format!("ALBUM={}", meta.album));
    }

    let mut out = Vec::new();
    out.extend_from_slice(&(FLAC_VENDOR.len() as u32).to_le_bytes());
    out.extend_from_slice(FLAC_VENDOR);
    out.extend_from_slice(&(entries.len() as u32).to_le_bytes());
    for entry in &entries {
        let bytes = entry.as_bytes();
        out.extend_from_slice(&(bytes.len() as u32).to_le_bytes());
        out.extend_from_slice(bytes);
    }
    out
}

fn build_flac_picture_block(cover_data: &[u8], mime: &str) -> Vec<u8> {
    let mime_bytes = mime.as_bytes();
    let mut out = Vec::with_capacity(32 + mime_bytes.len() + cover_data.len());
    out.extend_from_slice(&3u32.to_be_bytes()); // Front Cover
    out.extend_from_slice(&(mime_bytes.len() as u32).to_be_bytes());
    out.extend_from_slice(mime_bytes);
    out.extend_from_slice(&0u32.to_be_bytes()); // description length
    out.extend_from_slice(&0u32.to_be_bytes()); // width
    out.extend_from_slice(&0u32.to_be_bytes()); // height
    out.extend_from_slice(&0u32.to_be_bytes()); // color depth
    out.extend_from_slice(&0u32.to_be_bytes()); // indexed colors
    out.extend_from_slice(&(cover_data.len() as u32).to_be_bytes());
    out.extend_from_slice(cover_data);
    out
}

pub fn apply_flac_tags(
    audio: &[u8],
    meta: Option<&NcmMeta>,
    cover: Option<(&[u8], &str)>,
) -> (Vec<u8>, Option<String>) {
    if audio.len() < 4 || &audio[..4] != b"fLaC" {
        return (audio.to_vec(), None);
    }

    let want_text = has_text_metadata(meta);
    let want_cover = has_cover_data(cover);
    if !want_text && !want_cover {
        return (audio.to_vec(), None);
    }

    let mut warning: Option<String> = None;
    let mut picture_data: Option<Vec<u8>> = None;
    if let Some((data, mime)) = cover {
        if !data.is_empty() {
            if data.len() > MAX_FLAC_COVER_BYTES {
                warning = Some("cover image too large for FLAC metadata block (skipped)".to_string());
            } else {
                let candidate = build_flac_picture_block(data, mime);
                if candidate.len() > MAX_FLAC_BLOCK_LEN {
                    warning = Some("cover image too large for FLAC metadata block (skipped)".to_string());
                } else {
                    picture_data = Some(candidate);
                }
            }
        }
    }

    let include_cover = picture_data.is_some();
    if !want_text && !include_cover {
        return (audio.to_vec(), warning);
    }

    // Parse existing metadata blocks
    let mut existing_blocks: Vec<(u8, &[u8])> = Vec::new();
    let mut pos: usize = 4;
    let mut saw_last = false;
    while pos + 4 <= audio.len() {
        let header_byte = audio[pos];
        let is_last = (header_byte & 0x80) != 0;
        let block_type = header_byte & 0x7F;
        let block_len = ((audio[pos + 1] as usize) << 16)
            | ((audio[pos + 2] as usize) << 8)
            | (audio[pos + 3] as usize);
        pos += 4;
        let end = match pos.checked_add(block_len) {
            Some(e) if e <= audio.len() => e,
            _ => return (audio.to_vec(), warning),
        };
        existing_blocks.push((block_type, &audio[pos..end]));
        pos = end;
        if is_last {
            saw_last = true;
            break;
        }
    }
    if !saw_last {
        return (audio.to_vec(), warning);
    }
    let audio_offset = pos;

    let mut stream_info_blocks: Vec<(u8, Vec<u8>)> = Vec::new();
    let mut other_blocks: Vec<(u8, Vec<u8>)> = Vec::new();
    for (block_type, block_data) in existing_blocks {
        if want_text && block_type == 4 {
            continue;
        }
        if include_cover && block_type == 6 {
            continue;
        }
        if block_type == 0 {
            stream_info_blocks.push((block_type, block_data.to_vec()));
        } else {
            other_blocks.push((block_type, block_data.to_vec()));
        }
    }

    let mut final_blocks = stream_info_blocks;
    final_blocks.extend(other_blocks);
    if want_text {
        if let Some(m) = meta {
            let vorbis_data = build_vorbis_comment_block(m);
            if vorbis_data.len() <= MAX_FLAC_BLOCK_LEN {
                final_blocks.push((4, vorbis_data));
            }
        }
    }
    if let Some(pic) = picture_data {
        final_blocks.push((6, pic));
    }

    let mut out = Vec::with_capacity(audio.len() + 256);
    out.extend_from_slice(b"fLaC");
    let last_idx = final_blocks.len().saturating_sub(1);
    for (idx, (block_type, block_data)) in final_blocks.iter().enumerate() {
        let is_last_flag = if idx == last_idx { 0x80 } else { 0x00 };
        let blen = block_data.len();
        out.push(is_last_flag | (block_type & 0x7F));
        out.push(((blen >> 16) & 0xFF) as u8);
        out.push(((blen >> 8) & 0xFF) as u8);
        out.push((blen & 0xFF) as u8);
        out.extend_from_slice(block_data);
    }
    out.extend_from_slice(&audio[audio_offset..]);

    (out, warning)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn minimal_flac() -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(b"fLaC");
        // STREAMINFO block (type 0, last=1, len=34)
        out.push(0x80);
        out.extend_from_slice(&[0x00, 0x00, 34]);
        out.extend_from_slice(&[0u8; 34]);
        // Fake FLAC audio frame
        out.extend_from_slice(&[0xFF, 0xF8, 0x69, 0x00, 0xAA, 0xBB]);
        out
    }

    #[test]
    fn mp3_tags_writes_id3v23_and_replaces_existing_header() {
        let mut existing = Vec::new();
        existing.extend_from_slice(b"ID3\x03\x00\x00\x00\x00\x00\x04");
        existing.extend_from_slice(&[1, 2, 3, 4]);
        let audio_payload = [0xFF, 0xFB, 0x90, 0x00, 0x11, 0x22];
        existing.extend_from_slice(&audio_payload);

        let meta = NcmMeta {
            title: "晴天 🎵".into(),
            artist: "周杰伦/A".into(),
            album: "叶惠美".into(),
            format: "mp3".into(),
        };
        let png = [0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x01];
        let tagged = apply_mp3_tags(&existing, Some(&meta), Some((&png, "image/png")));

        assert_eq!(&tagged[0..6], b"ID3\x03\x00\x00");
        let tag_size = ((tagged[6] as usize) << 21)
            | ((tagged[7] as usize) << 14)
            | ((tagged[8] as usize) << 7)
            | (tagged[9] as usize);
        assert_eq!(&tagged[10 + tag_size..], &audio_payload);

        // Verify frame IDs in deterministic order: TIT2, TPE1, TALB, APIC
        let mut pos = 10;
        let mut ids = Vec::new();
        while pos < 10 + tag_size {
            let id = std::str::from_utf8(&tagged[pos..pos + 4]).unwrap().to_string();
            let sz = u32::from_be_bytes([
                tagged[pos + 4],
                tagged[pos + 5],
                tagged[pos + 6],
                tagged[pos + 7],
            ]) as usize;
            ids.push(id);
            pos += 10 + sz;
        }
        assert_eq!(ids, vec!["TIT2", "TPE1", "TALB", "APIC"]);
    }

    #[test]
    fn flac_tags_writes_vorbis_comment_and_picture_and_guards_oversized_cover() {
        let flac = minimal_flac();
        let meta = NcmMeta {
            title: "Song".into(),
            artist: "Artist".into(),
            album: "Album".into(),
            format: "flac".into(),
        };
        let jpeg = [0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10];
        let (tagged, warn) = apply_flac_tags(&flac, Some(&meta), Some((&jpeg, "image/jpeg")));
        assert!(warn.is_none());
        assert_eq!(&tagged[0..4], b"fLaC");

        // Parse blocks: STREAMINFO (0), VORBIS_COMMENT (4), PICTURE (6)
        let mut pos = 4;
        let mut types = Vec::new();
        loop {
            let hdr = tagged[pos];
            let is_last = (hdr & 0x80) != 0;
            let btype = hdr & 0x7F;
            let blen = ((tagged[pos + 1] as usize) << 16)
                | ((tagged[pos + 2] as usize) << 8)
                | (tagged[pos + 3] as usize);
            types.push(btype);
            pos += 4 + blen;
            if is_last {
                break;
            }
        }
        assert_eq!(types, vec![0, 4, 6]);
        assert_eq!(&tagged[pos..], &[0xFF, 0xF8, 0x69, 0x00, 0xAA, 0xBB]);

        // Oversized cover (> 16 MiB - 64 B) produces warning and skips PICTURE
        let big = vec![0xFFu8; 16 * 1024 * 1024 - 63];
        let (tagged_big, warn_big) = apply_flac_tags(&flac, Some(&meta), Some((&big, "image/jpeg")));
        assert_eq!(
            warn_big.as_deref(),
            Some("cover image too large for FLAC metadata block (skipped)")
        );
        let mut pos2 = 4;
        let mut types2 = Vec::new();
        loop {
            let hdr = tagged_big[pos2];
            let is_last = (hdr & 0x80) != 0;
            let btype = hdr & 0x7F;
            let blen = ((tagged_big[pos2 + 1] as usize) << 16)
                | ((tagged_big[pos2 + 2] as usize) << 8)
                | (tagged_big[pos2 + 3] as usize);
            types2.push(btype);
            pos2 += 4 + blen;
            if is_last {
                break;
            }
        }
        assert_eq!(types2, vec![0, 4]);
    }
}
