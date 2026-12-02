// Standard FIPS-197 AES S-box (used in key expansion)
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

const INV_SBOX: [u8; 256] = {
    let mut inv = [0u8; 256];
    let mut i = 0;
    while i < 256 {
        inv[SBOX[i] as usize] = i as u8;
        i += 1;
    }
    inv
};

const RCON: [u8; 10] = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1B, 0x36];

const fn gmul(mut a: u8, mut b: u8) -> u8 {
    let mut p = 0u8;
    let mut i = 0;
    while i < 8 {
        if (b & 1) != 0 {
            p ^= a;
        }
        let hi = a & 0x80;
        a <<= 1;
        if hi != 0 {
            a ^= 0x1B;
        }
        b >>= 1;
        i += 1;
    }
    p
}

const fn build_mul_table(k: u8) -> [u8; 256] {
    let mut table = [0u8; 256];
    let mut i = 0;
    while i < 256 {
        table[i] = gmul(i as u8, k);
        i += 1;
    }
    table
}

const MUL9: [u8; 256] = build_mul_table(9);
const MUL11: [u8; 256] = build_mul_table(11);
const MUL13: [u8; 256] = build_mul_table(13);
const MUL14: [u8; 256] = build_mul_table(14);

fn expand_key_128(key: &[u8; 16]) -> [[u8; 16]; 11] {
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
    let mut round_keys = [[0u8; 16]; 11];
    for r in 0..11 {
        for w in 0..4 {
            round_keys[r][w * 4..(w + 1) * 4].copy_from_slice(&words[r * 4 + w]);
        }
    }
    round_keys
}

fn decrypt_block(block: &[u8; 16], round_keys: &[[u8; 16]; 11]) -> [u8; 16] {
    let mut s = [0u8; 16];
    for i in 0..16 {
        s[i] = block[i] ^ round_keys[10][i];
    }

    for r in (1..10).rev() {
        // InvShiftRows + InvSubBytes
        let mut t = [
            INV_SBOX[s[0] as usize],  INV_SBOX[s[13] as usize], INV_SBOX[s[10] as usize], INV_SBOX[s[7] as usize],
            INV_SBOX[s[4] as usize],  INV_SBOX[s[1] as usize],  INV_SBOX[s[14] as usize], INV_SBOX[s[11] as usize],
            INV_SBOX[s[8] as usize],  INV_SBOX[s[5] as usize],  INV_SBOX[s[2] as usize],  INV_SBOX[s[15] as usize],
            INV_SBOX[s[12] as usize], INV_SBOX[s[9] as usize],  INV_SBOX[s[6] as usize],  INV_SBOX[s[3] as usize],
        ];
        // AddRoundKey
        let rk = &round_keys[r];
        for i in 0..16 {
            t[i] ^= rk[i];
        }
        // InvMixColumns
        let mut mixed = [0u8; 16];
        for col in 0..4 {
            let i = col * 4;
            let (a0, a1, a2, a3) = (t[i] as usize, t[i + 1] as usize, t[i + 2] as usize, t[i + 3] as usize);
            mixed[i] = MUL14[a0] ^ MUL11[a1] ^ MUL13[a2] ^ MUL9[a3];
            mixed[i + 1] = MUL9[a0] ^ MUL14[a1] ^ MUL11[a2] ^ MUL13[a3];
            mixed[i + 2] = MUL13[a0] ^ MUL9[a1] ^ MUL14[a2] ^ MUL11[a3];
            mixed[i + 3] = MUL11[a0] ^ MUL13[a1] ^ MUL9[a2] ^ MUL14[a3];
        }
        s = mixed;
    }

    // Final round: InvShiftRows + InvSubBytes + AddRoundKey
    let rk0 = &round_keys[0];
    [
        INV_SBOX[s[0] as usize] ^ rk0[0],   INV_SBOX[s[13] as usize] ^ rk0[1],
        INV_SBOX[s[10] as usize] ^ rk0[2],  INV_SBOX[s[7] as usize] ^ rk0[3],
        INV_SBOX[s[4] as usize] ^ rk0[4],   INV_SBOX[s[1] as usize] ^ rk0[5],
        INV_SBOX[s[14] as usize] ^ rk0[6],  INV_SBOX[s[11] as usize] ^ rk0[7],
        INV_SBOX[s[8] as usize] ^ rk0[8],   INV_SBOX[s[5] as usize] ^ rk0[9],
        INV_SBOX[s[2] as usize] ^ rk0[10],  INV_SBOX[s[15] as usize] ^ rk0[11],
        INV_SBOX[s[12] as usize] ^ rk0[12], INV_SBOX[s[9] as usize] ^ rk0[13],
        INV_SBOX[s[6] as usize] ^ rk0[14],  INV_SBOX[s[3] as usize] ^ rk0[15],
    ]
}

/// Decrypt AES-128-ECB ciphertext and strip strict PKCS#7 padding.
pub fn aes128_ecb_decrypt(data: &[u8], key: &[u8; 16]) -> Result<Vec<u8>, String> {
    if data.is_empty() || data.len() % 16 != 0 {
        return Err("invalid AES block length".to_string());
    }
    let round_keys = expand_key_128(key);
    let mut raw = Vec::with_capacity(data.len());
    for chunk in data.chunks_exact(16) {
        let mut block = [0u8; 16];
        block.copy_from_slice(chunk);
        raw.extend_from_slice(&decrypt_block(&block, &round_keys));
    }
    let pad = *raw.last().unwrap() as usize;
    if pad == 0 || pad > 16 || pad > raw.len() {
        return Err("invalid PKCS#7 padding".to_string());
    }
    if raw[raw.len() - pad..].iter().any(|&b| b != pad as u8) {
        return Err("invalid PKCS#7 padding".to_string());
    }
    raw.truncate(raw.len() - pad);
    Ok(raw)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fips197_appendix_c1_single_block_and_pkcs7_decrypt() {
        // FIPS-197 Appendix C.1:
        // Key:        000102030405060708090a0b0c0d0e0f
        // Block 1 PT: 00112233445566778899aabbccddeeff -> CT: 69c4e0d86a7b0430d8cdb78070b4c55a
        // Block 2 PT: 10101010101010101010101010101010 -> CT: 954f64f2e4e86e9eee82d20216684899
        let key: [u8; 16] = [
            0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
            0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f,
        ];
        let block1_ct: [u8; 16] = [
            0x69, 0xc4, 0xe0, 0xd8, 0x6a, 0x7b, 0x04, 0x30,
            0xd8, 0xcd, 0xb7, 0x80, 0x70, 0xb4, 0xc5, 0x5a,
        ];
        let block1_pt: [u8; 16] = [
            0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
            0x88, 0x99, 0xaa, 0xbb, 0xcc, 0xdd, 0xee, 0xff,
        ];
        let rks = expand_key_128(&key);
        assert_eq!(decrypt_block(&block1_ct, &rks), block1_pt);

        let mut ct = Vec::new();
        ct.extend_from_slice(&block1_ct);
        ct.extend_from_slice(&[
            0x95, 0x4f, 0x64, 0xf2, 0xe4, 0xe8, 0x6e, 0x9e,
            0xee, 0x82, 0xd2, 0x02, 0x16, 0x68, 0x48, 0x99,
        ]);
        let pt = aes128_ecb_decrypt(&ct, &key).expect("FIPS-197 decrypt should succeed");
        assert_eq!(pt, block1_pt.to_vec());
    }

    #[test]
    fn rejects_empty_or_unaligned_ciphertext() {
        let key = [0u8; 16];
        assert!(aes128_ecb_decrypt(&[], &key).is_err());
        assert!(aes128_ecb_decrypt(&[1u8; 15], &key).is_err());
        assert!(aes128_ecb_decrypt(&[1u8; 17], &key).is_err());
    }

    #[test]
    fn rejects_invalid_pkcs7_padding() {
        let key: [u8; 16] = [
            0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
            0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f,
        ];
        // Decrypts to 00112233445566778899aabbccddeeff (last byte 0xff -> invalid pad)
        let ct = [
            0x69, 0xc4, 0xe0, 0xd8, 0x6a, 0x7b, 0x04, 0x30,
            0xd8, 0xcd, 0xb7, 0x80, 0x70, 0xb4, 0xc5, 0x5a,
        ];
        assert!(aes128_ecb_decrypt(&ct, &key).is_err());
    }
}
