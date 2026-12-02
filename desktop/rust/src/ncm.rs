use std::fs::{self, File};
use std::io::{Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use crate::aes::aes128_ecb_decrypt;
use crate::json::{parse_json, JsonValue};
use crate::tags::{apply_flac_tags, apply_mp3_tags};

const CORE_KEY: [u8; 16] = [
    0x68, 0x7A, 0x48, 0x52, 0x41, 0x6D, 0x73, 0x6F,
    0x35, 0x6B, 0x49, 0x6E, 0x62, 0x61, 0x78, 0x57,
];

const META_KEY: [u8; 16] = [
    0x23, 0x31, 0x34, 0x6C, 0x6A, 0x6B, 0x5F, 0x21,
    0x5C, 0x5D, 0x26, 0x30, 0x55, 0x3C, 0x27, 0x28,
];

const NCM_MAGIC: &[u8; 8] = b"CTENFDAM";
const KEY_PREFIX: &[u8] = b"neteasecloudmusic";
const META_XOR_PREFIX: &[u8] = b"163 key(Don't modify):";
const META_JSON_PREFIX: &[u8] = b"music:";
const PNG_MAGIC: &[u8; 8] = b"\x89PNG\r\n\x1a\n";

const MAX_KEY_BLOCK_LEN: u64 = 1024 * 1024;
const CHUNK_SIZE: usize = 65536;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct NcmMeta {
    pub title: String,
    pub artist: String,
    pub album: String,
    pub format: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ConvertStatus {
    Ok,
    Skip,
}

#[allow(dead_code)]
#[derive(Debug, Clone)]
pub struct ConvertResult {
    pub status: ConvertStatus,
    pub output_path: PathBuf,
    pub output_name: String,
    pub warnings: Vec<String>,
}

struct NcmHeader {
    stream_key: [u8; 256],
    meta: Option<NcmMeta>,
    cover: Option<(Vec<u8>, &'static str)>,
    audio_offset: u64,
    warnings: Vec<String>,
}

struct TempFileGuard {
    path: Option<PathBuf>,
}

impl TempFileGuard {
    fn new(path: PathBuf) -> Self {
        Self { path: Some(path) }
    }

    fn disarm(&mut self) {
        self.path = None;
    }
}

impl Drop for TempFileGuard {
    fn drop(&mut self) {
        if let Some(ref p) = self.path {
            let _ = fs::remove_file(p);
        }
    }
}

pub fn build_stream_key(rc4_key: &[u8]) -> [u8; 256] {
    assert!(!rc4_key.is_empty(), "empty RC4 key");
    let mut box_arr = [0u8; 256];
    for (i, slot) in box_arr.iter_mut().enumerate() {
        *slot = i as u8;
    }
    let mut last_byte: u8 = 0;
    let mut key_offset: usize = 0;
    for i in 0..256 {
        let swap = box_arr[i];
        let c = swap.wrapping_add(last_byte).wrapping_add(rc4_key[key_offset]);
        key_offset = (key_offset + 1) % rc4_key.len();
        box_arr[i] = box_arr[c as usize];
        box_arr[c as usize] = swap;
        last_byte = c;
    }
    let mut stream_key = [0u8; 256];
    for i in 0..256 {
        let j = ((i + 1) & 0xFF) as u8;
        let idx = box_arr[j as usize]
            .wrapping_add(box_arr[box_arr[j as usize].wrapping_add(j) as usize]);
        stream_key[i] = box_arr[idx as usize];
    }
    stream_key
}

fn base64_decode(input: &[u8]) -> Result<Vec<u8>, String> {
    let clean: Vec<u8> = input
        .iter()
        .copied()
        .filter(|b| !matches!(b, b' ' | b'\t' | b'\r' | b'\n'))
        .collect();
    if clean.is_empty() || clean.len() % 4 != 0 {
        return Err("invalid base64 metadata".to_string());
    }

    let decode_val = |b: u8| -> Option<u8> {
        match b {
            b'A'..=b'Z' => Some(b - b'A'),
            b'a'..=b'z' => Some(b - b'a' + 26),
            b'0'..=b'9' => Some(b - b'0' + 52),
            b'+' => Some(62),
            b'/' => Some(63),
            _ => None,
        }
    };

    let mut out = Vec::with_capacity((clean.len() / 4) * 3);
    let num_chunks = clean.len() / 4;
    for (idx, chunk) in clean.chunks_exact(4).enumerate() {
        let is_last = idx + 1 == num_chunks;
        let c0 = decode_val(chunk[0]).ok_or_else(|| "invalid base64 character".to_string())?;
        let c1 = decode_val(chunk[1]).ok_or_else(|| "invalid base64 character".to_string())?;

        if chunk[2] == b'=' {
            if !is_last || chunk[3] != b'=' {
                return Err("invalid base64 padding".to_string());
            }
            out.push((c0 << 2) | (c1 >> 4));
        } else if chunk[3] == b'=' {
            if !is_last {
                return Err("invalid base64 padding".to_string());
            }
            let c2 = decode_val(chunk[2]).ok_or_else(|| "invalid base64 character".to_string())?;
            out.push((c0 << 2) | (c1 >> 4));
            out.push((c1 << 4) | (c2 >> 2));
        } else {
            let c2 = decode_val(chunk[2]).ok_or_else(|| "invalid base64 character".to_string())?;
            let c3 = decode_val(chunk[3]).ok_or_else(|| "invalid base64 character".to_string())?;
            out.push((c0 << 2) | (c1 >> 4));
            out.push((c1 << 4) | (c2 >> 2));
            out.push((c2 << 6) | c3);
        }
    }
    Ok(out)
}

fn read_exact_vec(file: &mut File, len: usize) -> Result<Vec<u8>, String> {
    let mut buf = vec![0u8; len];
    file.read_exact(&mut buf)
        .map_err(|_| "unexpected end of file".to_string())?;
    Ok(buf)
}

fn read_u32_le(file: &mut File, err_msg: &str) -> Result<u32, String> {
    let mut buf = [0u8; 4];
    file.read_exact(&mut buf)
        .map_err(|_| err_msg.to_string())?;
    Ok(u32::from_le_bytes(buf))
}

fn decode_metadata(raw_meta: &[u8]) -> Result<NcmMeta, String> {
    let xored: Vec<u8> = raw_meta.iter().map(|&b| b ^ 0x63).collect();
    if !xored.starts_with(META_XOR_PREFIX) {
        return Err("missing metadata prefix".to_string());
    }
    let enc_meta = base64_decode(&xored[META_XOR_PREFIX.len()..])?;
    let dec_meta = aes128_ecb_decrypt(&enc_meta, &META_KEY)?;
    if !dec_meta.starts_with(META_JSON_PREFIX) {
        return Err("missing music: prefix".to_string());
    }
    let json_str = std::str::from_utf8(&dec_meta[META_JSON_PREFIX.len()..])
        .map_err(|_| "invalid UTF-8 in metadata".to_string())?;
    let parsed = parse_json(json_str)?;
    let entries = match parsed {
        JsonValue::Object(entries) => entries,
        _ => return Err("metadata JSON is not an object".to_string()),
    };

    let mut title = String::new();
    let mut artist = String::new();
    let mut album = String::new();
    let mut format = String::new();

    for (k, v) in entries {
        match k.as_str() {
            "musicName" => {
                if let JsonValue::String(s) = v {
                    title = s;
                }
            }
            "artist" => {
                if let JsonValue::Array(pairs) = v {
                    let mut names = Vec::new();
                    for pair in pairs {
                        if let JsonValue::Array(elems) = pair {
                            if let Some(JsonValue::String(name)) = elems.into_iter().next() {
                                if !name.is_empty() {
                                    names.push(name);
                                }
                            }
                        }
                    }
                    artist = names.join("/");
                }
            }
            "album" => {
                if let JsonValue::String(s) = v {
                    album = s;
                }
            }
            "format" => {
                if let JsonValue::String(s) = v {
                    let lower = s.to_ascii_lowercase();
                    if lower == "mp3" || lower == "flac" {
                        format = lower;
                    }
                }
            }
            _ => {}
        }
    }

    Ok(NcmMeta {
        title,
        artist,
        album,
        format,
    })
}

fn parse_ncm_header(file: &mut File, file_size: u64) -> Result<NcmHeader, String> {
    if file_size < 10 {
        return Err("invalid NCM header".to_string());
    }
    file.seek(SeekFrom::Start(0))
        .map_err(|e| e.to_string())?;
    let mut magic = [0u8; 8];
    file.read_exact(&mut magic)
        .map_err(|_| "invalid NCM header".to_string())?;
    if &magic != NCM_MAGIC {
        return Err("invalid NCM header".to_string());
    }
    // Skip 2-byte gap
    file.seek(SeekFrom::Start(10))
        .map_err(|e| e.to_string())?;
    let mut pos: u64 = 10;

    // RC4 key block
    if pos.checked_add(4).map_or(true, |end| end > file_size) {
        return Err("truncated NCM key length".to_string());
    }
    let key_len = read_u32_le(file, "truncated NCM key length")? as u64;
    pos += 4;
    if key_len == 0
        || key_len % 16 != 0
        || key_len > MAX_KEY_BLOCK_LEN
        || pos.checked_add(key_len).map_or(true, |end| end > file_size)
    {
        return Err("invalid NCM key block length".to_string());
    }
    let mut enc_key = read_exact_vec(file, key_len as usize)?;
    pos += key_len;
    for b in &mut enc_key {
        *b ^= 0x64;
    }
    let dec_key = aes128_ecb_decrypt(&enc_key, &CORE_KEY)?;
    if dec_key.len() <= KEY_PREFIX.len() || !dec_key.starts_with(KEY_PREFIX) {
        return Err("invalid NCM key prefix".to_string());
    }
    let stream_key = build_stream_key(&dec_key[KEY_PREFIX.len()..]);

    // Metadata block
    if pos.checked_add(4).map_or(true, |end| end > file_size) {
        return Err("truncated NCM metadata length".to_string());
    }
    let meta_len = read_u32_le(file, "truncated NCM metadata length")? as u64;
    pos += 4;
    if pos.checked_add(meta_len).map_or(true, |end| end > file_size) {
        return Err("invalid NCM metadata length".to_string());
    }

    let mut warnings = Vec::new();
    let meta = if meta_len == 0 {
        warnings.push("missing metadata".to_string());
        None
    } else {
        let raw_meta = read_exact_vec(file, meta_len as usize)?;
        pos += meta_len;
        match decode_metadata(&raw_meta) {
            Ok(m) => Some(m),
            Err(_) => {
                warnings.push("invalid metadata (continuing without tags)".to_string());
                None
            }
        }
    };

    // CRC (4B) + image version (1B) + cover_frame_len (4B) + image_len (4B)
    if pos.checked_add(13).map_or(true, |end| end > file_size) {
        return Err("truncated NCM cover frame header".to_string());
    }
    pos += 5;
    file.seek(SeekFrom::Start(pos))
        .map_err(|e| e.to_string())?;
    let cover_frame_len = read_u32_le(file, "truncated NCM cover frame header")? as u64;
    let image_len = read_u32_le(file, "truncated NCM cover frame header")? as u64;
    pos += 8;

    let remaining = file_size
        .checked_sub(pos)
        .ok_or_else(|| "invalid cover image frame".to_string())?;
    if (cover_frame_len > 0 && cover_frame_len < image_len)
        || image_len > remaining
        || (cover_frame_len >= image_len && cover_frame_len > remaining)
    {
        return Err("invalid cover image frame".to_string());
    }

    let cover = if image_len > 0 {
        let cover_data = read_exact_vec(file, image_len as usize)?;
        pos += image_len;
        let mime = if cover_data.starts_with(PNG_MAGIC) {
            "image/png"
        } else {
            "image/jpeg"
        };
        Some((cover_data, mime))
    } else {
        None
    };

    if let Some(pad) = cover_frame_len.checked_sub(image_len) {
        if pad > 0 {
            pos = pos
                .checked_add(pad)
                .ok_or_else(|| "invalid cover image frame".to_string())?;
            file.seek(SeekFrom::Start(pos))
                .map_err(|e| e.to_string())?;
        }
    }

    if pos >= file_size {
        return Err("empty audio payload".to_string());
    }

    Ok(NcmHeader {
        stream_key,
        meta,
        cover,
        audio_offset: pos,
        warnings,
    })
}

fn detect_format(first_chunk: &[u8], meta_format: &str) -> &'static str {
    if first_chunk.starts_with(b"fLaC") {
        return "flac";
    }
    if first_chunk.starts_with(b"ID3")
        || (first_chunk.len() >= 2 && first_chunk[0] == 0xFF && (first_chunk[1] & 0xE0) == 0xE0)
    {
        return "mp3";
    }
    if meta_format == "flac" {
        return "flac";
    }
    if meta_format == "mp3" {
        return "mp3";
    }
    "mp3"
}

fn read_chunk(file: &mut File, buf: &mut [u8]) -> Result<usize, String> {
    let mut total = 0;
    while total < buf.len() {
        match file.read(&mut buf[total..]) {
            Ok(0) => break,
            Ok(n) => total += n,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e.to_string()),
        }
    }
    Ok(total)
}

fn decrypt_in_place(buf: &mut [u8], stream_key: &[u8; 256], stream_mod: &mut usize) {
    let mut m = *stream_mod;
    for byte in buf.iter_mut() {
        *byte ^= stream_key[m];
        m = (m + 1) & 0xFF;
    }
    *stream_mod = m;
}

fn is_same_file(input_path: &Path, output_path: &Path) -> bool {
    if let (Ok(in_canon), Ok(out_canon)) = (fs::canonicalize(input_path), fs::canonicalize(output_path)) {
        #[cfg(windows)]
        {
            if in_canon.to_string_lossy().to_lowercase()
                == out_canon.to_string_lossy().to_lowercase()
            {
                return true;
            }
        }
        #[cfg(not(windows))]
        {
            if in_canon == out_canon {
                return true;
            }
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            if let (Ok(in_meta), Ok(out_meta)) = (fs::metadata(&in_canon), fs::metadata(&out_canon))
            {
                if in_meta.dev() == out_meta.dev() && in_meta.ino() == out_meta.ino() {
                    return true;
                }
            }
        }
    }
    #[cfg(windows)]
    {
        input_path.to_string_lossy().to_lowercase() == output_path.to_string_lossy().to_lowercase()
    }
    #[cfg(not(windows))]
    {
        input_path == output_path
    }
}

pub fn convert_ncm_file(
    input_path: &Path,
    overwrite: bool,
    no_tags: bool,
) -> Result<ConvertResult, String> {
    let mut file = File::open(input_path).map_err(|e| e.to_string())?;
    let file_size = file.metadata().map_err(|e| e.to_string())?.len();

    let header = parse_ncm_header(&mut file, file_size)?;
    let NcmHeader {
        stream_key,
        meta,
        cover,
        audio_offset,
        mut warnings,
    } = header;

    file.seek(SeekFrom::Start(audio_offset))
        .map_err(|e| e.to_string())?;
    let mut chunk_buf = vec![0u8; CHUNK_SIZE];
    let first_len = read_chunk(&mut file, &mut chunk_buf)?;
    if first_len == 0 {
        return Err("empty audio payload".to_string());
    }
    let mut stream_mod: usize = 0;
    decrypt_in_place(&mut chunk_buf[..first_len], &stream_key, &mut stream_mod);

    let meta_format = meta.as_ref().map(|m| m.format.as_str()).unwrap_or("");
    let audio_format = detect_format(&chunk_buf[..first_len], meta_format);

    let stem = input_path
        .file_stem()
        .ok_or_else(|| "invalid input filename".to_string())?
        .to_string_lossy();
    let output_name = format!("{}.{}", stem, audio_format);
    let parent = match input_path.parent() {
        Some(p) if !p.as_os_str().is_empty() => p,
        _ => Path::new("."),
    };
    let output_path = parent.join(&output_name);

    if is_same_file(input_path, &output_path) {
        return Err("refusing to overwrite input file".to_string());
    }

    if !overwrite && output_path.exists() {
        return Ok(ConvertResult {
            status: ConvertStatus::Skip,
            output_path,
            output_name,
            warnings,
        });
    }

    let has_text = meta
        .as_ref()
        .map_or(false, |m| !m.title.is_empty() || !m.artist.is_empty() || !m.album.is_empty());
    let has_cover = cover.as_ref().map_or(false, |(d, _)| !d.is_empty());
    let need_tags = !no_tags && (has_text || has_cover);

    let tmp_path = parent.join(format!("{}.tmp.{}", output_name, std::process::id()));
    let mut guard = TempFileGuard::new(tmp_path.clone());

    {
        let mut out_file = File::create(&tmp_path).map_err(|e| e.to_string())?;
        if !need_tags {
            out_file
                .write_all(&chunk_buf[..first_len])
                .map_err(|e| e.to_string())?;
            loop {
                let n = read_chunk(&mut file, &mut chunk_buf)?;
                if n == 0 {
                    break;
                }
                decrypt_in_place(&mut chunk_buf[..n], &stream_key, &mut stream_mod);
                out_file
                    .write_all(&chunk_buf[..n])
                    .map_err(|e| e.to_string())?;
            }
        } else {
            let expected_audio = (file_size - audio_offset) as usize;
            let mut raw_audio = Vec::with_capacity(expected_audio);
            raw_audio.extend_from_slice(&chunk_buf[..first_len]);
            loop {
                let n = read_chunk(&mut file, &mut chunk_buf)?;
                if n == 0 {
                    break;
                }
                decrypt_in_place(&mut chunk_buf[..n], &stream_key, &mut stream_mod);
                raw_audio.extend_from_slice(&chunk_buf[..n]);
            }
            let cover_ref = cover.as_ref().map(|(d, m)| (d.as_slice(), *m));
            let final_audio = if audio_format == "flac" {
                let (tagged, tag_warning) = apply_flac_tags(&raw_audio, meta.as_ref(), cover_ref);
                if let Some(w) = tag_warning {
                    warnings.push(w);
                }
                tagged
            } else {
                apply_mp3_tags(&raw_audio, meta.as_ref(), cover_ref)
            };
            out_file
                .write_all(&final_audio)
                .map_err(|e| e.to_string())?;
        }
        out_file.flush().map_err(|e| e.to_string())?;
    }

    drop(file);
    fs::rename(&tmp_path, &output_path).map_err(|e| e.to_string())?;
    guard.disarm();

    Ok(ConvertResult {
        status: ConvertStatus::Ok,
        output_path,
        output_name,
        warnings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn build_stream_key_matches_known_rc4_table() {
        let key = build_stream_key(b"test-rc4-key-12345");
        assert!(key.iter().any(|&b| b != 0));
        let rc4_key = b"test-rc4-key-12345";
        let mut box_arr = [0u8; 256];
        for (i, slot) in box_arr.iter_mut().enumerate() {
            *slot = i as u8;
        }
        let mut last_byte: u8 = 0;
        let mut key_offset: usize = 0;
        for i in 0..256 {
            let swap = box_arr[i];
            let c = swap.wrapping_add(last_byte).wrapping_add(rc4_key[key_offset]);
            key_offset = (key_offset + 1) % rc4_key.len();
            box_arr[i] = box_arr[c as usize];
            box_arr[c as usize] = swap;
            last_byte = c;
        }
        let mut expected = [0u8; 256];
        for i in 0..256 {
            let j = ((i + 1) & 0xFF) as u8;
            let idx = box_arr[j as usize]
                .wrapping_add(box_arr[box_arr[j as usize].wrapping_add(j) as usize]);
            expected[i] = box_arr[idx as usize];
        }
        assert_eq!(key, expected);
    }

    #[test]
    fn base64_decoder_handles_whitespace_padding_and_rejects_invalid() {
        assert_eq!(base64_decode(b"aGVs bG8=\r\n").unwrap(), b"hello");
        assert_eq!(base64_decode(b"YQ==").unwrap(), b"a");
        assert_eq!(base64_decode(b"YWI=").unwrap(), b"ab");
        assert_eq!(base64_decode(b"YWJj").unwrap(), b"abc");
        assert!(base64_decode(b"").is_err());
        assert!(base64_decode(b"abc").is_err());
        assert!(base64_decode(b"ab=c").is_err());
        assert!(base64_decode(b"!!!!").is_err());
    }
}
