import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

import {
  CORE_KEY,
  META_KEY,
  buildStreamKey,
  parseNcmHeader,
  detectFormat,
  convertNcmFile,
} from '../lib/ncm.mjs';
import { applyMp3Tags, applyFlacTags } from '../lib/tags.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const CLI_PATH = path.resolve(__dirname, '..', 'ncm-convert.mjs');

const TEST_CORE_KEY = Buffer.from([
  0x68, 0x7a, 0x48, 0x52, 0x41, 0x6d, 0x73, 0x6f,
  0x35, 0x6b, 0x49, 0x6e, 0x62, 0x61, 0x78, 0x57,
]);
const TEST_META_KEY = Buffer.from([
  0x23, 0x31, 0x34, 0x6c, 0x6a, 0x6b, 0x5f, 0x21,
  0x5c, 0x5d, 0x26, 0x30, 0x55, 0x3c, 0x27, 0x28,
]);

const PNG_BYTES = Buffer.from([
  0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
  0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
  0xde, 0xad, 0xbe, 0xef,
]);
const JPEG_BYTES = Buffer.from([
  0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46,
  0x49, 0x46, 0x00, 0x01, 0xca, 0xfe, 0xff, 0xd9,
]);

function withTempDir(fn) {
  const dir = fs.mkdtempSync(path.join(__dirname, '.tmp-ncm-test-'));
  try {
    return fn(dir);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

function aes128EcbEncrypt(plaintext, key) {
  const cipher = crypto.createCipheriv('aes-128-ecb', key, null);
  return Buffer.concat([cipher.update(plaintext), cipher.final()]);
}

function xorBuf(buf, byte) {
  const out = Buffer.allocUnsafe(buf.length);
  for (let i = 0; i < buf.length; i++) {
    out[i] = buf[i] ^ byte;
  }
  return out;
}

function computeTestStreamKey(rc4Key) {
  const box = new Uint8Array(256);
  for (let i = 0; i < 256; i++) box[i] = i;
  let c = 0;
  let lastByte = 0;
  let keyOffset = 0;
  for (let i = 0; i < 256; i++) {
    const swap = box[i];
    c = (swap + lastByte + rc4Key[keyOffset]) & 0xff;
    keyOffset = (keyOffset + 1) % rc4Key.length;
    box[i] = box[c];
    box[c] = swap;
    lastByte = c;
  }
  const streamKey = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    const j = (i + 1) & 0xff;
    streamKey[i] = box[(box[j] + box[(box[j] + j) & 0xff]) & 0xff];
  }
  return streamKey;
}

function u32le(n) {
  const b = Buffer.allocUnsafe(4);
  b.writeUInt32LE(n >>> 0, 0);
  return b;
}

function buildSyntheticNcm({
  rc4Key = Buffer.from('0123456789abcdef-test-rc4-key', 'ascii'),
  metaObj = {
    musicName: 'Test Song',
    artist: [['Test Artist', 1]],
    album: 'Test Album',
    format: 'mp3',
  },
  rawMetaBytes,
  coverData = Buffer.alloc(0),
  coverFrameLen,
  audioData = Buffer.from([0xff, 0xfb, 0x90, 0x64, 0x00, 0x11, 0x22, 0x33]),
  magic = Buffer.from('CTENFDAM', 'ascii'),
} = {}) {
  const parts = [];
  parts.push(magic, Buffer.from([0x00, 0x00]));

  // Key block
  const keyPlain = Buffer.concat([Buffer.from('neteasecloudmusic', 'ascii'), rc4Key]);
  const keyEnc = xorBuf(aes128EcbEncrypt(keyPlain, TEST_CORE_KEY), 0x64);
  parts.push(u32le(keyEnc.length), keyEnc);

  // Meta block
  if (rawMetaBytes !== undefined) {
    parts.push(u32le(rawMetaBytes.length), rawMetaBytes);
  } else if (metaObj === null) {
    parts.push(u32le(0));
  } else {
    const metaPlain = Buffer.from(`music:${JSON.stringify(metaObj)}`, 'utf8');
    const metaB64 = aes128EcbEncrypt(metaPlain, TEST_META_KEY).toString('base64');
    const metaRaw = xorBuf(Buffer.from(`163 key(Don't modify):${metaB64}`, 'ascii'), 0x63);
    parts.push(u32le(metaRaw.length), metaRaw);
  }

  // 5-byte CRC + image version gap
  parts.push(Buffer.from([0x12, 0x34, 0x56, 0x78, 0x00]));

  // Cover frame
  const frameLen = coverFrameLen === undefined ? coverData.length : coverFrameLen;
  parts.push(u32le(frameLen), u32le(coverData.length), coverData);
  if (frameLen > coverData.length) {
    parts.push(Buffer.alloc(frameLen - coverData.length, 0xaa));
  }

  // Audio payload encrypted with NCM RC4 stream key
  const streamKey = computeTestStreamKey(rc4Key);
  const encAudio = Buffer.allocUnsafe(audioData.length);
  for (let i = 0; i < audioData.length; i++) {
    encAudio[i] = audioData[i] ^ streamKey[i & 0xff];
  }
  parts.push(encAudio);

  return Buffer.concat(parts);
}

function buildMinimalFlac(audioFrames, extraBlocks = []) {
  const streamInfo = Buffer.alloc(34, 0x11);
  const blocks = [{ type: 0, data: streamInfo }, ...extraBlocks];
  const parts = [Buffer.from('fLaC', 'ascii')];
  for (let i = 0; i < blocks.length; i++) {
    const { type, data } = blocks[i];
    const isLast = i === blocks.length - 1 ? 0x80 : 0x00;
    const hdr = Buffer.allocUnsafe(4);
    hdr[0] = isLast | (type & 0x7f);
    hdr[1] = (data.length >> 16) & 0xff;
    hdr[2] = (data.length >> 8) & 0xff;
    hdr[3] = data.length & 0xff;
    parts.push(hdr, data);
  }
  parts.push(audioFrames);
  return Buffer.concat(parts);
}

function parseId3v23(buf) {
  assert.equal(buf.subarray(0, 3).toString('ascii'), 'ID3');
  assert.equal(buf[3], 3);
  assert.equal(buf[4], 0);
  assert.equal(buf[5], 0);
  const synchSize =
    (buf[6] << 21) | (buf[7] << 14) | (buf[8] << 7) | buf[9];
  const frames = [];
  let pos = 10;
  const end = 10 + synchSize;
  while (pos < end) {
    const id = buf.subarray(pos, pos + 4).toString('ascii');
    const size = buf.readUInt32BE(pos + 4);
    const flags = buf.readUInt16BE(pos + 8);
    assert.equal(flags, 0);
    const body = buf.subarray(pos + 10, pos + 10 + size);
    frames.push({ id, body });
    pos += 10 + size;
  }
  assert.equal(pos, end);
  return { frames, audioOffset: end };
}

function parseFlacBlocks(buf) {
  assert.equal(buf.subarray(0, 4).toString('ascii'), 'fLaC');
  const blocks = [];
  let pos = 4;
  while (true) {
    const b0 = buf[pos];
    const isLast = (b0 & 0x80) !== 0;
    const type = b0 & 0x7f;
    const len = (buf[pos + 1] << 16) | (buf[pos + 2] << 8) | buf[pos + 3];
    const data = buf.subarray(pos + 4, pos + 4 + len);
    blocks.push({ isLast, type, data });
    pos += 4 + len;
    if (isLast) break;
  }
  return { blocks, audioOffset: pos };
}

function parseVorbisComment(data) {
  let pos = 0;
  const vendorLen = data.readUInt32LE(pos);
  pos += 4;
  const vendor = data.subarray(pos, pos + vendorLen).toString('utf8');
  pos += vendorLen;
  const count = data.readUInt32LE(pos);
  pos += 4;
  const comments = [];
  for (let i = 0; i < count; i++) {
    const len = data.readUInt32LE(pos);
    pos += 4;
    comments.push(data.subarray(pos, pos + len).toString('utf8'));
    pos += len;
  }
  assert.equal(pos, data.length);
  return { vendor, comments };
}

function parseFlacPicture(data) {
  let pos = 0;
  const picType = data.readUInt32BE(pos); pos += 4;
  const mimeLen = data.readUInt32BE(pos); pos += 4;
  const mime = data.subarray(pos, pos + mimeLen).toString('ascii'); pos += mimeLen;
  const descLen = data.readUInt32BE(pos); pos += 4;
  const desc = data.subarray(pos, pos + descLen).toString('utf8'); pos += descLen;
  const width = data.readUInt32BE(pos); pos += 4;
  const height = data.readUInt32BE(pos); pos += 4;
  const depth = data.readUInt32BE(pos); pos += 4;
  const colors = data.readUInt32BE(pos); pos += 4;
  const imgLen = data.readUInt32BE(pos); pos += 4;
  const img = data.subarray(pos, pos + imgLen); pos += imgLen;
  assert.equal(pos, data.length);
  return { picType, mime, desc, width, height, depth, colors, img };
}

test('test_mp3_with_cjk_metadata_and_png_cover', () => {
  assert.deepEqual(CORE_KEY, TEST_CORE_KEY);
  assert.deepEqual(META_KEY, TEST_META_KEY);
  assert.equal(buildStreamKey(Buffer.from('abc')).length, 256);

  withTempDir((dir) => {
    // > 64 KiB payload to exercise multi-chunk stream decryption across chunk boundaries
    const body = Buffer.allocUnsafe(70000);
    for (let i = 0; i < body.length; i++) body[i] = (i * 31 + 7) & 0xff;
    const mpegPayload = Buffer.concat([
      Buffer.from([0xff, 0xfb, 0x90, 0x64]),
      body,
    ]);
    const ncmData = buildSyntheticNcm({
      metaObj: {
        musicName: '晴天 🎵',
        artist: [['周杰伦', 6452], ['费玉清', 2745]],
        album: '叶惠美 🎵',
        format: 'mp3',
      },
      coverData: PNG_BYTES,
      audioData: mpegPayload,
    });
    const inPath = path.join(dir, '周杰伦 - 晴天 🎵.ncm');
    fs.writeFileSync(inPath, ncmData);

    const res = convertNcmFile(inPath, { overwrite: false, noTags: false });
    assert.equal(res.status, 'ok');
    assert.equal(res.outputName, '周杰伦 - 晴天 🎵.mp3');
    assert.equal(res.outputPath, path.join(dir, '周杰伦 - 晴天 🎵.mp3'));
    assert.deepEqual(res.warnings, []);

    const outBuf = fs.readFileSync(res.outputPath);
    const { frames, audioOffset } = parseId3v23(outBuf);
    assert.deepEqual(
      frames.map((f) => f.id),
      ['TIT2', 'TPE1', 'TALB', 'APIC'],
    );

    const decodeUtf16Frame = (body) => {
      assert.equal(body[0], 0x01);
      assert.equal(body[1], 0xff);
      assert.equal(body[2], 0xfe);
      return body.subarray(3).toString('utf16le');
    };

    assert.equal(decodeUtf16Frame(frames[0].body), '晴天 🎵');
    assert.equal(decodeUtf16Frame(frames[1].body), '周杰伦/费玉清');
    assert.equal(decodeUtf16Frame(frames[2].body), '叶惠美 🎵');

    const apic = frames[3].body;
    assert.equal(apic[0], 0x00);
    const mimeEnd = apic.indexOf(0x00, 1);
    assert.equal(apic.subarray(1, mimeEnd).toString('ascii'), 'image/png');
    assert.equal(apic[mimeEnd + 1], 0x03);
    assert.equal(apic[mimeEnd + 2], 0x00);
    assert.deepEqual(apic.subarray(mimeEnd + 3), PNG_BYTES);

    assert.deepEqual(outBuf.subarray(audioOffset), mpegPayload);
  });
});

test('test_mp3_existing_id3_replaced_and_headerless_mp3_detected', () => {
  withTempDir((dir) => {
    // 1. Existing ID3v2.3 header should be replaced, not stacked
    const oldBody = Buffer.from('OLD_TAG_PAYLOAD_1234', 'ascii');
    const oldHeader = Buffer.from([
      0x49, 0x44, 0x33, 0x03, 0x00, 0x00,
      0x00, 0x00, 0x00, oldBody.length,
    ]);
    const mpegPayload = Buffer.from([0xff, 0xfb, 0x90, 0x00, 0xde, 0xad, 0xbe, 0xef]);
    const audioWithOldId3 = Buffer.concat([oldHeader, oldBody, mpegPayload]);

    const ncmPath = path.join(dir, 'tagged.ncm');
    fs.writeFileSync(
      ncmPath,
      buildSyntheticNcm({
        metaObj: { musicName: 'New Title', artist: [['New Artist', 1]], album: 'New Album', format: 'mp3' },
        audioData: audioWithOldId3,
      }),
    );

    const res = convertNcmFile(ncmPath, { overwrite: false, noTags: false });
    assert.equal(res.status, 'ok');
    const outBuf = fs.readFileSync(res.outputPath);
    const { frames, audioOffset } = parseId3v23(outBuf);
    assert.deepEqual(frames.map((f) => f.id), ['TIT2', 'TPE1', 'TALB']);
    assert.notEqual(outBuf.subarray(audioOffset, audioOffset + 3).toString('ascii'), 'ID3');
    assert.deepEqual(outBuf.subarray(audioOffset), mpegPayload);

    // 2. Existing ID3v2.4 with footer flag (0x10) also stripped cleanly
    const footer = Buffer.from('3DI\x04\x00\x10\x00\x00\x00\x04', 'latin1');
    const v24WithFooter = Buffer.concat([
      Buffer.from([0x49, 0x44, 0x33, 0x04, 0x00, 0x10, 0x00, 0x00, 0x00, 0x04]),
      Buffer.from('ABCD', 'ascii'),
      footer,
      mpegPayload,
    ]);
    const replaced = applyMp3Tags(v24WithFooter, { title: 'T', artist: '', album: '' }, null);
    const parsed24 = parseId3v23(replaced);
    assert.deepEqual(replaced.subarray(parsed24.audioOffset), mpegPayload);

    // 3. Headerless MP3 (0xFF 0xFB) with no metadata format detected as .mp3
    assert.equal(detectFormat(Buffer.from([0xff, 0xfb, 0x90, 0x64]), ''), 'mp3');
    const headerlessPath = path.join(dir, 'headerless.ncm');
    fs.writeFileSync(
      headerlessPath,
      buildSyntheticNcm({
        metaObj: { musicName: '', artist: [], album: '', format: '' },
        audioData: mpegPayload,
      }),
    );
    const res2 = convertNcmFile(headerlessPath, { overwrite: false, noTags: false });
    assert.equal(res2.outputName, 'headerless.mp3');
    assert.deepEqual(fs.readFileSync(res2.outputPath), mpegPayload);
  });
});

test('test_flac_with_modern_cover_padding_and_jpeg_cover', () => {
  withTempDir((dir) => {
    const flacFrames = Buffer.from([0xff, 0xf8, 0x69, 0x18, 0x01, 0x02, 0x03, 0x04]);
    const paddingBlock = { type: 1, data: Buffer.alloc(16, 0x00) };
    const oldVorbis = { type: 4, data: Buffer.from([0x03, 0x00, 0x00, 0x00, 0x6f, 0x6c, 0x64, 0x00, 0x00, 0x00, 0x00]) };
    const flacAudio = buildMinimalFlac(flacFrames, [paddingBlock, oldVorbis]);

    const ncmPath = path.join(dir, 'lossless.ncm');
    fs.writeFileSync(
      ncmPath,
      buildSyntheticNcm({
        metaObj: {
          musicName: 'Flac Song',
          artist: [['Artist A', 1], ['Artist B', 2]],
          album: 'Flac Album',
          format: 'flac',
        },
        coverData: JPEG_BYTES,
        coverFrameLen: JPEG_BYTES.length + 32,
        audioData: flacAudio,
      }),
    );

    const res = convertNcmFile(ncmPath, { overwrite: false, noTags: false });
    assert.equal(res.status, 'ok');
    assert.equal(res.outputName, 'lossless.flac');
    assert.deepEqual(res.warnings, []);

    const outBuf = fs.readFileSync(res.outputPath);
    const { blocks, audioOffset } = parseFlacBlocks(outBuf);
    // STREAMINFO(0), PADDING(1), new VORBIS_COMMENT(4), new PICTURE(6)
    assert.deepEqual(blocks.map((b) => b.type), [0, 1, 4, 6]);
    assert.deepEqual(blocks.map((b) => b.isLast), [false, false, false, true]);
    assert.equal(blocks[0].data.length, 34);

    const vc = parseVorbisComment(blocks[2].data);
    assert.equal(vc.vendor, 'ncm-convert');
    assert.deepEqual(vc.comments, [
      'TITLE=Flac Song',
      'ARTIST=Artist A/Artist B',
      'ALBUM=Flac Album',
    ]);

    const pic = parseFlacPicture(blocks[3].data);
    assert.equal(pic.picType, 3);
    assert.equal(pic.mime, 'image/jpeg');
    assert.equal(pic.desc, '');
    assert.equal(pic.width, 0);
    assert.equal(pic.height, 0);
    assert.equal(pic.depth, 0);
    assert.equal(pic.colors, 0);
    assert.deepEqual(pic.img, JPEG_BYTES);

    assert.deepEqual(outBuf.subarray(audioOffset), flacFrames);
  });
});

test('test_missing_metadata_and_zero_cover', () => {
  withTempDir((dir) => {
    // 1. meta_len == 0 and image_len == 0 -> warning "missing metadata", magic detects FLAC
    const flacFrames = Buffer.from([0xff, 0xf8, 0xaa, 0xbb]);
    const flacAudio = buildMinimalFlac(flacFrames);
    const noMetaPath = path.join(dir, 'nometa.ncm');
    fs.writeFileSync(
      noMetaPath,
      buildSyntheticNcm({
        metaObj: null,
        coverData: Buffer.alloc(0),
        audioData: flacAudio,
      }),
    );

    const res = convertNcmFile(noMetaPath, { overwrite: false, noTags: false });
    assert.equal(res.status, 'ok');
    assert.equal(res.outputName, 'nometa.flac');
    assert.deepEqual(res.warnings, ['missing metadata']);
    assert.deepEqual(fs.readFileSync(res.outputPath), flacAudio);

    // 2. Corrupt metadata JSON -> warning "invalid metadata (continuing without tags)"
    const badMetaPlain = Buffer.from('music:{not valid json', 'utf8');
    const badMetaB64 = aes128EcbEncrypt(badMetaPlain, TEST_META_KEY).toString('base64');
    const badMetaRaw = xorBuf(Buffer.from(`163 key(Don't modify):${badMetaB64}`, 'ascii'), 0x63);
    const mpegPayload = Buffer.from([0xff, 0xfb, 0x90, 0x64, 0x42, 0x43]);
    const badMetaPath = path.join(dir, 'badmeta.ncm');
    fs.writeFileSync(
      badMetaPath,
      buildSyntheticNcm({
        rawMetaBytes: badMetaRaw,
        coverData: Buffer.alloc(0),
        audioData: mpegPayload,
      }),
    );

    const resBad = convertNcmFile(badMetaPath, { overwrite: false, noTags: false });
    assert.equal(resBad.status, 'ok');
    assert.equal(resBad.outputName, 'badmeta.mp3');
    assert.deepEqual(resBad.warnings, ['invalid metadata (continuing without tags)']);
    assert.deepEqual(fs.readFileSync(resBad.outputPath), mpegPayload);

    // 3. applyFlacTags oversized cover (> 16_777_215 - 64 bytes) -> warns and omits PICTURE
    const hugeCover = Buffer.alloc(16_777_215 - 63, 0x22);
    const flacRes = applyFlacTags(
      flacAudio,
      { title: 'Big Cover Song', artist: 'Artist', album: '' },
      { data: hugeCover, mime: 'image/jpeg' },
    );
    assert.equal(
      flacRes.warning,
      'cover image too large for FLAC metadata block (skipped)',
    );
    const parsed = parseFlacBlocks(flacRes.buffer);
    assert.deepEqual(parsed.blocks.map((b) => b.type), [0, 4]);
    assert.equal(parsed.blocks[parsed.blocks.length - 1].isLast, true);
    assert.deepEqual(flacRes.buffer.subarray(parsed.audioOffset), flacFrames);
  });
});

test('test_corrupt_header_and_malformed_cover_frame', () => {
  withTempDir((dir) => {
    // 1. Bad magic
    const badMagicPath = path.join(dir, 'badmagic.ncm');
    fs.writeFileSync(badMagicPath, Buffer.from('NOT_AN_NCM_FILE_AT_ALL'));
    assert.throws(
      () => convertNcmFile(badMagicPath, { overwrite: false, noTags: false }),
      /invalid NCM header/,
    );

    // 2. cover_frame_len < image_len (when cover_frame_len > 0)
    const badCoverPath = path.join(dir, 'badcover.ncm');
    fs.writeFileSync(
      badCoverPath,
      buildSyntheticNcm({
        coverData: JPEG_BYTES,
        coverFrameLen: 4, // smaller than JPEG_BYTES.length (16)
      }),
    );
    const fd = fs.openSync(badCoverPath, 'r');
    try {
      const size = fs.fstatSync(fd).size;
      assert.throws(() => parseNcmHeader(fd, size), /cover/i);
    } finally {
      fs.closeSync(fd);
    }
    assert.throws(
      () => convertNcmFile(badCoverPath, { overwrite: false, noTags: false }),
      /cover/i,
    );

    // 3. Ensure zero .tmp.* files left behind
    const leftoverTmp = fs.readdirSync(dir).filter((name) => name.includes('.tmp.'));
    assert.deepEqual(leftoverTmp, []);
  });
});

test('test_cli_batch_flags_and_edge_cases', () => {
  const runCli = (args, cwd) =>
    spawnSync(process.execPath, [CLI_PATH, ...args], {
      cwd,
      encoding: 'utf8',
    });

  withTempDir((dir) => {
    // -V / --version
    for (const flag of ['-V', '--version']) {
      const r = runCli([flag], dir);
      assert.equal(r.status, 0);
      assert.equal(r.stdout.trim(), 'ncm-convert 0.1.0');
      assert.equal(r.stderr, '');
    }

    // -h / --help
    for (const flag of ['-h', '--help']) {
      const r = runCli([flag], dir);
      assert.equal(r.status, 0);
      assert.match(r.stdout, /Usage:/);
      assert.match(r.stdout, /--overwrite/);
      assert.match(r.stdout, /--no-recursive/);
      assert.match(r.stdout, /--no-tags/);
    }

    // Unknown flag -> exit 2
    const unk = runCli(['--bogus-flag', dir], dir);
    assert.equal(unk.status, 2);
    assert.match(unk.stderr, /unknown option/i);

    // Zero positional paths -> exit 2
    const noArgs = runCli([], dir);
    assert.equal(noArgs.status, 2);
    assert.match(noArgs.stderr, /Usage:/i);

    // Empty directory -> "No .ncm files found.", exit 0
    const emptyDir = path.join(dir, 'empty');
    fs.mkdirSync(emptyDir);
    const emptyRes = runCli([emptyDir], dir);
    assert.equal(emptyRes.status, 0);
    assert.equal(emptyRes.stdout.trim(), 'No .ncm files found.');
    assert.equal(emptyRes.stderr, '');

    // Build nested folder tree with spaces, uppercase .NCM, non-ncm file
    const batchDir = path.join(dir, 'my folder');
    const subDir = path.join(batchDir, 'sub dir');
    fs.mkdirSync(subDir, { recursive: true });

    const mpegA = Buffer.from([0xff, 0xfb, 0x90, 0x64, 0x01, 0x02, 0x03, 0x04]);
    const mpegB = Buffer.from([0xff, 0xfb, 0x90, 0x64, 0x05, 0x06, 0x07, 0x08]);

    const fileTop = path.join(batchDir, 'a song.ncm');
    const fileSub = path.join(subDir, 'b song.NCM');
    const nonNcm = path.join(batchDir, 'readme.txt');
    fs.writeFileSync(
      fileTop,
      buildSyntheticNcm({
        metaObj: { musicName: 'Song A', artist: [['Art A', 1]], album: 'Alb A', format: 'mp3' },
        audioData: mpegA,
      }),
    );
    fs.writeFileSync(
      fileSub,
      buildSyntheticNcm({
        metaObj: { musicName: 'Song B', artist: [['Art B', 2]], album: 'Alb B', format: 'mp3' },
        audioData: mpegB,
      }),
    );
    fs.writeFileSync(nonNcm, 'ignore me');

    // --no-recursive converts only top-level
    const noRec = runCli(['--no-recursive', batchDir], dir);
    assert.equal(noRec.status, 0);
    assert.ok(fs.existsSync(path.join(batchDir, 'a song.mp3')));
    assert.ok(!fs.existsSync(path.join(subDir, 'b song.mp3')));
    assert.match(noRec.stdout, /Done: 1 converted, 0 skipped, 0 failed\./);

    // Recursive run skips existing top-level and converts subfolder
    const rec = runCli([batchDir], dir);
    assert.equal(rec.status, 0);
    assert.ok(fs.existsSync(path.join(subDir, 'b song.mp3')));
    assert.match(rec.stdout, /\[SKIP\].*a song\.mp3 already exists/);
    assert.match(rec.stdout, /\[OK\].*b song\.mp3/);
    assert.match(rec.stdout, /Done: 1 converted, 1 skipped, 0 failed\./);

    // -f / --overwrite overwrites existing output with --no-tags (mixed option order)
    const ovw = runCli([fileTop, '-f', '--no-tags'], dir);
    assert.equal(ovw.status, 0);
    assert.match(ovw.stdout, /\[OK\].*a song\.mp3/);
    assert.match(ovw.stdout, /Done: 1 converted, 0 skipped, 0 failed\./);
    assert.deepEqual(fs.readFileSync(path.join(batchDir, 'a song.mp3')), mpegA);

    // --overwrite long flag works too
    const ovwLong = runCli(['--overwrite', fileTop], dir);
    assert.equal(ovwLong.status, 0);
    assert.equal(
      fs.readFileSync(path.join(batchDir, 'a song.mp3')).subarray(0, 3).toString('ascii'),
      'ID3',
    );

    // Leading dash filename via `-- -dash.ncm`
    const dashDir = path.join(dir, 'dash');
    fs.mkdirSync(dashDir);
    const dashFile = path.join(dashDir, '-dash.ncm');
    fs.writeFileSync(
      dashFile,
      buildSyntheticNcm({
        metaObj: { musicName: 'Dash', artist: [], album: '', format: 'mp3' },
        audioData: mpegA,
      }),
    );
    const dashRes = runCli(['--', '-dash.ncm'], dashDir);
    assert.equal(dashRes.status, 0);
    assert.ok(fs.existsSync(path.join(dashDir, '-dash.mp3')));

    // Mixed valid + corrupt + missing batch -> exit 1 + exact summary counts
    const mixedDir = path.join(dir, 'mixed');
    fs.mkdirSync(mixedDir);
    const goodPath = path.join(mixedDir, 'good.ncm');
    const badPath = path.join(mixedDir, 'corrupt.ncm');
    const missingPath = path.join(mixedDir, 'missing.ncm');
    fs.writeFileSync(
      goodPath,
      buildSyntheticNcm({
        metaObj: { musicName: 'Good', artist: [], album: '', format: 'mp3' },
        audioData: mpegA,
      }),
    );
    fs.writeFileSync(badPath, Buffer.from('BAD_MAGIC'));

    const mixRes = runCli([mixedDir, missingPath], dir);
    assert.equal(mixRes.status, 1);
    assert.match(mixRes.stderr, /\[ERR\]  .*corrupt\.ncm: invalid NCM header/);
    assert.match(mixRes.stderr, /\[ERR\]  .*missing\.ncm:/);
    assert.match(mixRes.stdout, /Done: 1 converted, 0 skipped, 2 failed\./);
  });
});
