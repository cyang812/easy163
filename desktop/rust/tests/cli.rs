use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering};

const CORE_KEY: [u8; 16] = [
    0x68, 0x7A, 0x48, 0x52, 0x41, 0x6D, 0x73, 0x6F,
    0x35, 0x6B, 0x49, 0x6E, 0x62, 0x61, 0x78, 0x57,
];

const META_KEY: [u8; 16] = [
    0x23, 0x31, 0x34, 0x6C, 0x6A, 0x6B, 0x5F, 0x21,
    0x5C, 0x5D, 0x26, 0x30, 0x55, 0x3C, 0x27, 0x28,
];

const SBOX: [u8; 256] = [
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
];

const RCON: [u8; 10] = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36];

fn xtime(a: u8) -> u8 {
    if a & 0x80 != 0 {
        (a << 1) ^ 0x1B
    } else {
        a << 1
    }
}

fn expand_key(key: &[u8; 16]) -> [[u8; 16]; 11] {
    let mut words = [[0u8; 4]; 44];
    for i in 0..4 {
        words[i].copy_from_slice(&key[i * 4..(i + 1) * 4]);
    }
    for i in 4..44 {
        let mut temp = words[i - 1];
        if i % 4 == 0 {
            temp = [
                SBOX[temp[1] as usize] ^ RCON[i / 4 - 1],
                SBOX[temp[2] as usize],
                SBOX[temp[3] as usize],
                SBOX[temp[0] as usize],
            ];
        }
        for b in 0..4 {
            words[i][b] = words[i - 4][b] ^ temp[b];
        }
    }
    let mut rks = [[0u8; 16]; 11];
    for r in 0..11 {
        for w in 0..4 {
            rks[r][w * 4..(w + 1) * 4].copy_from_slice(&words[r * 4 + w]);
        }
    }
    rks
}

fn aes128_encrypt_block(block: &[u8; 16], rks: &[[u8; 16]; 11]) -> [u8; 16] {
    let mut s = [0u8; 16];
    for i in 0..16 {
        s[i] = block[i] ^ rks[0][i];
    }
    for r in 1..10 {
        // SubBytes + ShiftRows
        let t = [
            SBOX[s[0] as usize],  SBOX[s[5] as usize],  SBOX[s[10] as usize], SBOX[s[15] as usize],
            SBOX[s[4] as usize],  SBOX[s[9] as usize],  SBOX[s[14] as usize], SBOX[s[3] as usize],
            SBOX[s[8] as usize],  SBOX[s[13] as usize], SBOX[s[2] as usize],  SBOX[s[7] as usize],
            SBOX[s[12] as usize], SBOX[s[1] as usize],  SBOX[s[6] as usize],  SBOX[s[11] as usize],
        ];
        // MixColumns + AddRoundKey
        let mut m = [0u8; 16];
        for c in 0..4 {
            let i = c * 4;
            let (a0, a1, a2, a3) = (t[i], t[i + 1], t[i + 2], t[i + 3]);
            let xor_all = a0 ^ a1 ^ a2 ^ a3;
            m[i] = a0 ^ xor_all ^ xtime(a0 ^ a1) ^ rks[r][i];
            m[i + 1] = a1 ^ xor_all ^ xtime(a1 ^ a2) ^ rks[r][i + 1];
            m[i + 2] = a2 ^ xor_all ^ xtime(a2 ^ a3) ^ rks[r][i + 2];
            m[i + 3] = a3 ^ xor_all ^ xtime(a3 ^ a0) ^ rks[r][i + 3];
        }
        s = m;
    }
    [
        SBOX[s[0] as usize] ^ rks[10][0],   SBOX[s[5] as usize] ^ rks[10][1],
        SBOX[s[10] as usize] ^ rks[10][2],  SBOX[s[15] as usize] ^ rks[10][3],
        SBOX[s[4] as usize] ^ rks[10][4],   SBOX[s[9] as usize] ^ rks[10][5],
        SBOX[s[14] as usize] ^ rks[10][6],  SBOX[s[3] as usize] ^ rks[10][7],
        SBOX[s[8] as usize] ^ rks[10][8],   SBOX[s[13] as usize] ^ rks[10][9],
        SBOX[s[2] as usize] ^ rks[10][10],  SBOX[s[7] as usize] ^ rks[10][11],
        SBOX[s[12] as usize] ^ rks[10][12], SBOX[s[1] as usize] ^ rks[10][13],
        SBOX[s[6] as usize] ^ rks[10][14],  SBOX[s[11] as usize] ^ rks[10][15],
    ]
}

fn aes128_ecb_encrypt_pkcs7(plain: &[u8], key: &[u8; 16]) -> Vec<u8> {
    let rks = expand_key(key);
    let pad = 16 - (plain.len() % 16);
    let mut padded = plain.to_vec();
    padded.extend(std::iter::repeat(pad as u8).take(pad));
    let mut out = Vec::with_capacity(padded.len());
    for chunk in padded.chunks_exact(16) {
        let mut blk = [0u8; 16];
        blk.copy_from_slice(chunk);
        out.extend_from_slice(&aes128_encrypt_block(&blk, &rks));
    }
    out
}

fn base64_encode(data: &[u8]) -> Vec<u8> {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = Vec::with_capacity((data.len() + 2) / 3 * 4);
    for chunk in data.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = if chunk.len() > 1 { chunk[1] as u32 } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] as u32 } else { 0 };
        let n = (b0 << 16) | (b1 << 8) | b2;
        out.push(TABLE[((n >> 18) & 0x3F) as usize]);
        out.push(TABLE[((n >> 12) & 0x3F) as usize]);
        out.push(if chunk.len() > 1 { TABLE[((n >> 6) & 0x3F) as usize] } else { b'=' });
        out.push(if chunk.len() > 2 { TABLE[(n & 0x3F) as usize] } else { b'=' });
    }
    out
}

fn build_stream_key(rc4_key: &[u8]) -> [u8; 256] {
    let mut box_arr = [0u8; 256];
    for i in 0..256 {
        box_arr[i] = i as u8;
    }
    let mut last_byte: u8 = 0;
    let mut key_offset = 0;
    for i in 0..256 {
        let swap = box_arr[i];
        let c = swap.wrapping_add(last_byte).wrapping_add(rc4_key[key_offset]);
        key_offset = (key_offset + 1) % rc4_key.len();
        box_arr[i] = box_arr[c as usize];
        box_arr[c as usize] = swap;
        last_byte = c;
    }
    let mut sk = [0u8; 256];
    for i in 0..256 {
        let j = ((i + 1) & 0xFF) as u8;
        let idx = box_arr[j as usize]
            .wrapping_add(box_arr[box_arr[j as usize].wrapping_add(j) as usize]);
        sk[i] = box_arr[idx as usize];
    }
    sk
}

struct NcmFixture<'a> {
    meta_json: Option<&'a str>,
    corrupt_meta: bool,
    cover: &'a [u8],
    cover_frame_len_override: Option<u32>,
    audio: &'a [u8],
}

fn build_ncm_bytes(spec: &NcmFixture<'_>) -> Vec<u8> {
    let rc4_key = b"fixture-rc4-key-0123456789";
    let mut out = Vec::new();
    // Magic + 2-byte gap
    out.extend_from_slice(b"CTENFDAM");
    out.extend_from_slice(&[0x00, 0x00]);

    // RC4 key block
    let mut key_plain = b"neteasecloudmusic".to_vec();
    key_plain.extend_from_slice(rc4_key);
    let mut key_enc = aes128_ecb_encrypt_pkcs7(&key_plain, &CORE_KEY);
    for b in &mut key_enc {
        *b ^= 0x64;
    }
    out.extend_from_slice(&(key_enc.len() as u32).to_le_bytes());
    out.extend_from_slice(&key_enc);

    // Metadata block
    if spec.corrupt_meta {
        let bad = b"not-valid-meta-payload";
        out.extend_from_slice(&(bad.len() as u32).to_le_bytes());
        out.extend_from_slice(bad);
    } else if let Some(json) = spec.meta_json {
        let mut meta_plain = b"music:".to_vec();
        meta_plain.extend_from_slice(json.as_bytes());
        let meta_enc = aes128_ecb_encrypt_pkcs7(&meta_plain, &META_KEY);
        let mut meta_wrapped = b"163 key(Don't modify):".to_vec();
        meta_wrapped.extend_from_slice(&base64_encode(&meta_enc));
        for b in &mut meta_wrapped {
            *b ^= 0x63;
        }
        out.extend_from_slice(&(meta_wrapped.len() as u32).to_le_bytes());
        out.extend_from_slice(&meta_wrapped);
    } else {
        out.extend_from_slice(&0u32.to_le_bytes());
    }

    // CRC (4B) + image version (1B)
    out.extend_from_slice(&[0x11, 0x22, 0x33, 0x44, 0x01]);
    let img_len = spec.cover.len() as u32;
    let frame_len = spec.cover_frame_len_override.unwrap_or(img_len);
    out.extend_from_slice(&frame_len.to_le_bytes());
    out.extend_from_slice(&img_len.to_le_bytes());
    out.extend_from_slice(spec.cover);
    if frame_len > img_len {
        out.extend(std::iter::repeat(0x00u8).take((frame_len - img_len) as usize));
    }

    // Encrypted audio payload
    let sk = build_stream_key(rc4_key);
    for (i, &b) in spec.audio.iter().enumerate() {
        out.push(b ^ sk[i & 0xFF]);
    }
    out
}

fn minimal_flac_audio() -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(b"fLaC");
    // STREAMINFO block (type 0, last=1, len=34)
    out.push(0x80);
    out.extend_from_slice(&[0x00, 0x00, 34]);
    out.extend_from_slice(&[0x10; 34]);
    // Audio frames
    out.extend_from_slice(&[0xFF, 0xF8, 0x69, 0x00, 0xDE, 0xAD, 0xBE, 0xEF]);
    out
}

fn minimal_mp3_audio() -> Vec<u8> {
    let mut out = vec![0xFF, 0xFB, 0x90, 0x00];
    out.extend_from_slice(&[0x55; 64]);
    out
}

struct TempDir {
    path: PathBuf,
}

static COUNTER: AtomicUsize = AtomicUsize::new(0);

impl TempDir {
    fn new(name: &str) -> Self {
        let base = PathBuf::from(env!("CARGO_TARGET_TMPDIR"));
        let id = COUNTER.fetch_add(1, Ordering::Relaxed);
        let dir = base.join(format!("{}-{}-{}", name, std::process::id(), id));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).expect("create test workspace dir");
        Self { path: dir }
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.path);
    }
}

fn run_cli(args: &[&str]) -> std::process::Output {
    Command::new(env!("CARGO_BIN_EXE_ncm-convert"))
        .args(args)
        .output()
        .expect("failed to execute ncm-convert")
}

fn has_tmp_files(dir: &Path) -> bool {
    for entry in fs::read_dir(dir).unwrap() {
        let entry = entry.unwrap();
        let name = entry.file_name().to_string_lossy().to_string();
        if name.contains(".tmp.") {
            return true;
        }
        if entry.path().is_dir() && has_tmp_files(&entry.path()) {
            return true;
        }
    }
    false
}

#[test]
fn converts_cjk_emoji_mp3_with_png_cover_and_replaces_existing_id3() {
    let ws = TempDir::new("mp3-cjk");
    let png_cover = [0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0xDE, 0xAD];
    let raw_mp3 = minimal_mp3_audio();
    // Prepend an existing ID3v2.3 header to verify replacement without stacking
    let mut mp3_with_old_id3 = b"ID3\x03\x00\x00\x00\x00\x00\x04OLD!".to_vec();
    mp3_with_old_id3.extend_from_slice(&raw_mp3);

    let meta = r#"{"musicName":"晴天 \uD83C\uDFB5","artist":[["周杰伦",6452],["A/B",1]],"album":"叶惠美","format":"mp3"}"#;
    let ncm = build_ncm_bytes(&NcmFixture {
        meta_json: Some(meta),
        corrupt_meta: false,
        cover: &png_cover,
        cover_frame_len_override: None,
        audio: &mp3_with_old_id3,
    });
    let in_path = ws.path.join("晴天.ncm");
    fs::write(&in_path, &ncm).unwrap();

    let out = run_cli(&[in_path.to_str().unwrap()]);
    assert_eq!(out.status.code(), Some(0), "stderr: {}", String::from_utf8_lossy(&out.stderr));
    let stdout = String::from_utf8_lossy(&out.stdout);
    assert!(stdout.contains("[OK]   "), "stdout: {}", stdout);
    assert!(stdout.contains("-> 晴天.mp3"), "stdout: {}", stdout);
    assert!(stdout.contains("Done: 1 converted, 0 skipped, 0 failed."));

    let mp3_bytes = fs::read(ws.path.join("晴天.mp3")).unwrap();
    assert_eq!(&mp3_bytes[0..6], b"ID3\x03\x00\x00");
    let tag_size = ((mp3_bytes[6] as usize) << 21)
        | ((mp3_bytes[7] as usize) << 14)
        | ((mp3_bytes[8] as usize) << 7)
        | (mp3_bytes[9] as usize);
    // Old ID3 was stripped; audio payload starts immediately after new ID3 tag
    assert_eq!(&mp3_bytes[10 + tag_size..], raw_mp3.as_slice());
    assert!(!has_tmp_files(&ws.path));
}

#[test]
fn converts_headerless_mp3_and_flac_with_cover_padding() {
    let ws = TempDir::new("flac-and-headerless");
    // Headerless MP3 (no ID3, no 0xFF 0xE0 sync, relies on meta/default)
    let headerless_audio = vec![0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08];
    let ncm_mp3 = build_ncm_bytes(&NcmFixture {
        meta_json: Some(r#"{"musicName":"Headerless","artist":[["Art",1]],"album":"Alb","format":"mp3"}"#),
        corrupt_meta: false,
        cover: &[],
        cover_frame_len_override: None,
        audio: &headerless_audio,
    });
    let mp3_in = ws.path.join("headerless.ncm");
    fs::write(&mp3_in, &ncm_mp3).unwrap();

    // FLAC with cover_frame_len > image_len padding and JPEG cover
    let jpeg_cover = [0xFF, 0xD8, 0xFF, 0xE0, 0x12, 0x34];
    let flac_audio = minimal_flac_audio();
    let ncm_flac = build_ncm_bytes(&NcmFixture {
        meta_json: Some(r#"{"musicName":"Lossless","artist":[["Singer",1]],"album":"LP","format":"flac"}"#),
        corrupt_meta: false,
        cover: &jpeg_cover,
        cover_frame_len_override: Some((jpeg_cover.len() + 16) as u32),
        audio: &flac_audio,
    });
    let flac_in = ws.path.join("lossless.ncm");
    fs::write(&flac_in, &ncm_flac).unwrap();

    let out = run_cli(&[mp3_in.to_str().unwrap(), flac_in.to_str().unwrap()]);
    assert_eq!(out.status.code(), Some(0), "stderr: {}", String::from_utf8_lossy(&out.stderr));
    assert!(ws.path.join("headerless.mp3").exists());
    let flac_out = fs::read(ws.path.join("lossless.flac")).unwrap();
    assert_eq!(&flac_out[0..4], b"fLaC");
    // Verify VORBIS_COMMENT vendor "ncm-convert" and JPEG bytes are present
    assert!(flac_out.windows(b"ncm-convert".len()).any(|w| w == b"ncm-convert"));
    assert!(flac_out.windows(jpeg_cover.len()).any(|w| w == jpeg_cover));
}

#[test]
fn handles_missing_metadata_and_corrupt_metadata_warnings() {
    let ws = TempDir::new("warnings");
    let ncm_missing = build_ncm_bytes(&NcmFixture {
        meta_json: None,
        corrupt_meta: false,
        cover: &[],
        cover_frame_len_override: None,
        audio: &minimal_flac_audio(),
    });
    let p1 = ws.path.join("a_missing.ncm");
    fs::write(&p1, &ncm_missing).unwrap();

    let ncm_corrupt_meta = build_ncm_bytes(&NcmFixture {
        meta_json: None,
        corrupt_meta: true,
        cover: &[],
        cover_frame_len_override: None,
        audio: &minimal_mp3_audio(),
    });
    let p2 = ws.path.join("b_corrupt_meta.ncm");
    fs::write(&p2, &ncm_corrupt_meta).unwrap();

    let out = run_cli(&[ws.path.to_str().unwrap()]);
    assert_eq!(out.status.code(), Some(0));
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stderr.contains("[WARN] ") && stderr.contains(": missing metadata"), "stderr: {}", stderr);
    assert!(
        stderr.contains(": invalid metadata (continuing without tags)"),
        "stderr: {}",
        stderr
    );
    assert!(ws.path.join("a_missing.flac").exists());
    assert!(ws.path.join("b_corrupt_meta.mp3").exists());
}

#[test]
fn rejects_corrupt_header_and_cover_frame_underflow_without_temp_files() {
    let ws = TempDir::new("corrupt");
    let bad_hdr = ws.path.join("a_bad.ncm");
    fs::write(&bad_hdr, b"NOT_AN_NCM_FILE").unwrap();

    // Valid header except cover_frame_len (2) < image_len (6)
    let underflow = build_ncm_bytes(&NcmFixture {
        meta_json: None,
        corrupt_meta: false,
        cover: &[0xFF, 0xD8, 0xFF, 0xE0, 0x01, 0x02],
        cover_frame_len_override: Some(2),
        audio: &minimal_mp3_audio(),
    });
    let bad_cover = ws.path.join("b_underflow.ncm");
    fs::write(&bad_cover, &underflow).unwrap();

    // Plus one valid file for mixed batch test (exit 1)
    let valid = build_ncm_bytes(&NcmFixture {
        meta_json: Some(r#"{"musicName":"Ok","artist":[],"album":"","format":"mp3"}"#),
        corrupt_meta: false,
        cover: &[],
        cover_frame_len_override: None,
        audio: &minimal_mp3_audio(),
    });
    let ok_file = ws.path.join("c_valid.ncm");
    fs::write(&ok_file, &valid).unwrap();

    let out = run_cli(&[ws.path.to_str().unwrap()]);
    assert_eq!(out.status.code(), Some(1));
    let stdout = String::from_utf8_lossy(&out.stdout);
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(stdout.contains("Done: 1 converted, 0 skipped, 2 failed."), "stdout: {}", stdout);
    assert!(stderr.contains("[ERR]  ") && stderr.contains("invalid NCM header"), "stderr: {}", stderr);
    assert!(stderr.contains("invalid cover image frame"), "stderr: {}", stderr);
    assert!(ws.path.join("c_valid.mp3").exists());
    assert!(!has_tmp_files(&ws.path));
}

#[test]
fn recursive_skip_overwrite_no_recursive_no_tags_dash_and_spaces() {
    let ws = TempDir::new("flags");
    let sub = ws.path.join("sub folder");
    fs::create_dir_all(&sub).unwrap();

    let raw_mp3 = minimal_mp3_audio();
    let ncm = build_ncm_bytes(&NcmFixture {
        meta_json: Some(r#"{"musicName":"T","artist":[["A",1]],"album":"B","format":"mp3"}"#),
        corrupt_meta: false,
        cover: &[],
        cover_frame_len_override: None,
        audio: &raw_mp3,
    });
    fs::write(ws.path.join("root song.ncm"), &ncm).unwrap();
    fs::write(sub.join("nested.NCM"), &ncm).unwrap();
    fs::write(sub.join("ignore.txt"), b"ignore").unwrap();

    // --no-recursive converts only root song
    let out1 = run_cli(&["--no-recursive", ws.path.to_str().unwrap()]);
    assert_eq!(out1.status.code(), Some(0));
    assert!(ws.path.join("root song.mp3").exists());
    assert!(!sub.join("nested.mp3").exists());

    // Default recursive run skips root song and converts nested.NCM
    let out2 = run_cli(&[ws.path.to_str().unwrap()]);
    assert_eq!(out2.status.code(), Some(0));
    let stdout2 = String::from_utf8_lossy(&out2.stdout);
    assert!(stdout2.contains("[SKIP] "), "stdout: {}", stdout2);
    assert!(stdout2.contains("Done: 1 converted, 1 skipped, 0 failed."), "stdout: {}", stdout2);
    assert!(sub.join("nested.mp3").exists());

    // -f --no-tags overwrites with untagged raw audio
    let out3 = run_cli(&["-f", "--no-tags", ws.path.join("root song.ncm").to_str().unwrap()]);
    assert_eq!(out3.status.code(), Some(0));
    assert_eq!(fs::read(ws.path.join("root song.mp3")).unwrap(), raw_mp3);

    // -- -dash.ncm
    let dash_path = ws.path.join("-dash.ncm");
    fs::write(&dash_path, &ncm).unwrap();
    let out4 = Command::new(env!("CARGO_BIN_EXE_ncm-convert"))
        .current_dir(&ws.path)
        .args(["--", "-dash.ncm"])
        .output()
        .unwrap();
    assert_eq!(out4.status.code(), Some(0), "stderr: {}", String::from_utf8_lossy(&out4.stderr));
    assert!(ws.path.join("-dash.mp3").exists());
}

#[test]
fn cli_empty_dir_help_version_and_usage_errors() {
    let ws = TempDir::new("cli-meta");
    let out_empty = run_cli(&[ws.path.to_str().unwrap()]);
    assert_eq!(out_empty.status.code(), Some(0));
    assert_eq!(String::from_utf8_lossy(&out_empty.stdout).trim(), "No .ncm files found.");

    let out_ver = run_cli(&["-V"]);
    assert_eq!(out_ver.status.code(), Some(0));
    assert_eq!(String::from_utf8_lossy(&out_ver.stdout).trim(), "ncm-convert 0.1.0");

    let out_help = run_cli(&["-h"]);
    assert_eq!(out_help.status.code(), Some(0));
    let help = String::from_utf8_lossy(&out_help.stdout);
    assert!(help.contains("Usage:") && help.contains("--overwrite") && help.contains("--no-tags"));

    let out_bad_flag = run_cli(&["--unknown-flag"]);
    assert_eq!(out_bad_flag.status.code(), Some(2));
    assert!(!out_bad_flag.stderr.is_empty());

    let out_no_args = run_cli(&[]);
    assert_eq!(out_no_args.status.code(), Some(2));
    assert!(!out_no_args.stderr.is_empty());

    // Long flag variants & missing path handling
    let out_ver_long = run_cli(&["--version"]);
    assert_eq!(out_ver_long.status.code(), Some(0));
    assert_eq!(String::from_utf8_lossy(&out_ver_long.stdout).trim(), "ncm-convert 0.1.0");

    let out_help_long = run_cli(&["--help"]);
    assert_eq!(out_help_long.status.code(), Some(0));

    let missing = ws.path.join("does_not_exist.ncm");
    let out_missing = run_cli(&[missing.to_str().unwrap()]);
    assert_eq!(out_missing.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out_missing.stderr).contains("[ERR]  "));
}

#[test]
fn decrypts_multi_chunk_audio_over_64kib_and_non_ncm_extension_file() {
    let ws = TempDir::new("multi-chunk");
    let mut big_mp3 = vec![0xFF, 0xFB, 0x90, 0x00];
    for i in 0..70_000usize {
        big_mp3.push((i % 251) as u8);
    }
    let ncm = build_ncm_bytes(&NcmFixture {
        meta_json: Some(r#"{"musicName":"Big","artist":[["A",1]],"album":"B","format":"mp3"}"#),
        corrupt_meta: false,
        cover: &[],
        cover_frame_len_override: None,
        audio: &big_mp3,
    });
    let in_path = ws.path.join("big.ncm");
    fs::write(&in_path, &ncm).unwrap();

    // --no-tags exercises streaming chunk-by-chunk writer
    let out1 = run_cli(&["--no-tags", in_path.to_str().unwrap()]);
    assert_eq!(out1.status.code(), Some(0));
    assert_eq!(fs::read(ws.path.join("big.mp3")).unwrap(), big_mp3);

    // --overwrite rewrites with ID3v2.3 tags cleanly
    let out2 = run_cli(&["--overwrite", in_path.to_str().unwrap()]);
    assert_eq!(out2.status.code(), Some(0));
    let tagged = fs::read(ws.path.join("big.mp3")).unwrap();
    assert_eq!(&tagged[0..6], b"ID3\x03\x00\x00");
    let tag_size = ((tagged[6] as usize) << 21)
        | ((tagged[7] as usize) << 14)
        | ((tagged[8] as usize) << 7)
        | (tagged[9] as usize);
    assert_eq!(&tagged[10 + tag_size..], big_mp3.as_slice());

    // Explicitly passed non-.ncm file with invalid content fails cleanly
    let txt_path = ws.path.join("not_ncm.txt");
    fs::write(&txt_path, b"hello").unwrap();
    let out3 = run_cli(&[txt_path.to_str().unwrap()]);
    assert_eq!(out3.status.code(), Some(1));
    assert!(String::from_utf8_lossy(&out3.stderr).contains("invalid NCM header"));
    assert!(!has_tmp_files(&ws.path));
}
