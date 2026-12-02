import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { applyFlacTags, applyMp3Tags } from './tags.mjs';

export const CORE_KEY = Buffer.from([
  0x68, 0x7a, 0x48, 0x52, 0x41, 0x6d, 0x73, 0x6f,
  0x35, 0x6b, 0x49, 0x6e, 0x62, 0x61, 0x78, 0x57,
]);

export const META_KEY = Buffer.from([
  0x23, 0x31, 0x34, 0x6c, 0x6a, 0x6b, 0x5f, 0x21,
  0x5c, 0x5d, 0x26, 0x30, 0x55, 0x3c, 0x27, 0x28,
]);

const NCM_MAGIC = Buffer.from('CTENFDAM', 'ascii');
const KEY_PREFIX = Buffer.from('neteasecloudmusic', 'ascii');
const META_XOR_PREFIX = Buffer.from("163 key(Don't modify):", 'ascii');
const META_JSON_PREFIX = Buffer.from('music:', 'ascii');
const PNG_MAGIC = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

const MAX_KEY_BLOCK_LEN = 1024 * 1024;
const CHUNK_SIZE = 65536;
const UTF8_DECODER = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });

function hasLoneSurrogate(str) {
  for (let i = 0; i < str.length; i++) {
    const code = str.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff) {
      if (i + 1 < str.length) {
        const next = str.charCodeAt(i + 1);
        if (next >= 0xdc00 && next <= 0xdfff) {
          i++;
          continue;
        }
      }
      return true;
    }
    if (code >= 0xdc00 && code <= 0xdfff) {
      return true;
    }
  }
  return false;
}

function readExact(fd, length, position) {
  const buf = Buffer.allocUnsafe(length);
  let offset = 0;
  while (offset < length) {
    const bytesRead = fs.readSync(fd, buf, offset, length - offset, position + offset);
    if (bytesRead === 0) {
      throw new Error('unexpected end of file');
    }
    offset += bytesRead;
  }
  return buf;
}

function xorInPlace(buf, mask) {
  for (let i = 0; i < buf.length; i++) {
    buf[i] ^= mask;
  }
  return buf;
}

function aes128EcbDecrypt(ciphertext, key) {
  if (ciphertext.length === 0 || ciphertext.length % 16 !== 0) {
    throw new Error('invalid AES block length');
  }
  const decipher = crypto.createDecipheriv('aes-128-ecb', key, null);
  decipher.setAutoPadding(false);
  const raw = Buffer.concat([decipher.update(ciphertext), decipher.final()]);
  const pad = raw[raw.length - 1];
  if (pad < 1 || pad > 16 || pad > raw.length) {
    throw new Error('invalid PKCS#7 padding');
  }
  for (let i = raw.length - pad; i < raw.length; i++) {
    if (raw[i] !== pad) {
      throw new Error('invalid PKCS#7 padding');
    }
  }
  return raw.subarray(0, raw.length - pad);
}

export function buildStreamKey(rc4Key) {
  if (!rc4Key || rc4Key.length === 0) {
    throw new Error('empty RC4 key');
  }
  const box = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    box[i] = i;
  }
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

function decodeMetadata(rawMeta) {
  xorInPlace(rawMeta, 0x63);
  if (
    rawMeta.length < META_XOR_PREFIX.length ||
    !rawMeta.subarray(0, META_XOR_PREFIX.length).equals(META_XOR_PREFIX)
  ) {
    throw new Error('missing metadata prefix');
  }
  const b64Str = rawMeta
    .subarray(META_XOR_PREFIX.length)
    .toString('latin1')
    .replace(/\s+/g, '');
  if (b64Str.length === 0 || b64Str.length % 4 !== 0 || !/^[A-Za-z0-9+/]*={0,2}$/.test(b64Str)) {
    throw new Error('invalid base64 metadata');
  }
  const encMeta = Buffer.from(b64Str, 'base64');
  const decMeta = aes128EcbDecrypt(encMeta, META_KEY);
  if (
    decMeta.length < META_JSON_PREFIX.length ||
    !decMeta.subarray(0, META_JSON_PREFIX.length).equals(META_JSON_PREFIX)
  ) {
    throw new Error('missing music: prefix');
  }
  const jsonText = UTF8_DECODER.decode(decMeta.subarray(META_JSON_PREFIX.length));
  const parsed = JSON.parse(jsonText);
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    throw new Error('metadata JSON is not an object');
  }

  const title = typeof parsed.musicName === 'string' ? parsed.musicName : '';
  const artistNames = [];
  if (Array.isArray(parsed.artist)) {
    for (const pair of parsed.artist) {
      if (Array.isArray(pair) && typeof pair[0] === 'string' && pair[0].length > 0) {
        artistNames.push(pair[0]);
      }
    }
  }
  const artist = artistNames.join('/');
  const album = typeof parsed.album === 'string' ? parsed.album : '';
  for (const val of [title, artist, album]) {
    if (hasLoneSurrogate(val)) {
      throw new Error('unpaired UTF-16 surrogate in metadata');
    }
  }
  let format = '';
  if (typeof parsed.format === 'string') {
    const lower = parsed.format.toLowerCase();
    if (lower === 'mp3' || lower === 'flac') {
      format = lower;
    }
  }

  return { title, artist, album, format };
}

export function parseNcmHeader(fd, fileSize) {
  if (fileSize < 10) {
    throw new Error('invalid NCM header');
  }
  const magic = readExact(fd, 8, 0);
  if (!magic.equals(NCM_MAGIC)) {
    throw new Error('invalid NCM header');
  }

  let pos = 10; // 8-byte magic + 2-byte gap

  // RC4 key block
  if (pos + 4 > fileSize) {
    throw new Error('truncated NCM key length');
  }
  const keyLen = readExact(fd, 4, pos).readUInt32LE(0);
  pos += 4;
  if (
    keyLen === 0 ||
    keyLen % 16 !== 0 ||
    keyLen > MAX_KEY_BLOCK_LEN ||
    pos + keyLen > fileSize
  ) {
    throw new Error('invalid NCM key block length');
  }
  const encKey = xorInPlace(readExact(fd, keyLen, pos), 0x64);
  pos += keyLen;
  const decKey = aes128EcbDecrypt(encKey, CORE_KEY);
  if (
    decKey.length <= KEY_PREFIX.length ||
    !decKey.subarray(0, KEY_PREFIX.length).equals(KEY_PREFIX)
  ) {
    throw new Error('invalid NCM key prefix');
  }
  const rc4Key = decKey.subarray(KEY_PREFIX.length);
  const streamKey = buildStreamKey(rc4Key);

  // Metadata block
  if (pos + 4 > fileSize) {
    throw new Error('truncated NCM metadata length');
  }
  const metaLen = readExact(fd, 4, pos).readUInt32LE(0);
  pos += 4;
  if (pos + metaLen > fileSize) {
    throw new Error('invalid NCM metadata length');
  }

  const warnings = [];
  let meta = null;
  if (metaLen === 0) {
    warnings.push('missing metadata');
  } else {
    const rawMeta = readExact(fd, metaLen, pos);
    pos += metaLen;
    try {
      meta = decodeMetadata(rawMeta);
    } catch {
      warnings.push('invalid metadata (continuing without tags)');
      meta = null;
    }
  }

  // CRC (4B) + image version (1B) + cover_frame_len (4B) + image_len (4B)
  if (pos + 13 > fileSize) {
    throw new Error('truncated NCM cover frame header');
  }
  pos += 5;
  const coverHeader = readExact(fd, 8, pos);
  pos += 8;
  const coverFrameLen = coverHeader.readUInt32LE(0);
  const imageLen = coverHeader.readUInt32LE(4);
  const remaining = fileSize - pos;

  if (
    (coverFrameLen > 0 && coverFrameLen < imageLen) ||
    imageLen > remaining ||
    (coverFrameLen >= imageLen && coverFrameLen > remaining)
  ) {
    throw new Error('invalid cover image frame');
  }

  let cover = null;
  if (imageLen > 0) {
    const coverData = readExact(fd, imageLen, pos);
    pos += imageLen;
    const isPng =
      coverData.length >= PNG_MAGIC.length &&
      coverData.subarray(0, PNG_MAGIC.length).equals(PNG_MAGIC);
    cover = { data: coverData, mime: isPng ? 'image/png' : 'image/jpeg' };
  }
  if (coverFrameLen > imageLen) {
    pos += coverFrameLen - imageLen;
  }

  const audioOffset = pos;
  if (audioOffset >= fileSize) {
    throw new Error('empty audio payload');
  }

  return { streamKey, meta, cover, audioOffset, warnings };
}

export function detectFormat(firstChunk, metaFormat) {
  if (
    firstChunk.length >= 4 &&
    firstChunk[0] === 0x66 &&
    firstChunk[1] === 0x4c &&
    firstChunk[2] === 0x61 &&
    firstChunk[3] === 0x43
  ) {
    return 'flac';
  }
  if (
    (firstChunk.length >= 3 &&
      firstChunk[0] === 0x49 &&
      firstChunk[1] === 0x44 &&
      firstChunk[2] === 0x33) ||
    (firstChunk.length >= 2 &&
      firstChunk[0] === 0xff &&
      (firstChunk[1] & 0xe0) === 0xe0)
  ) {
    return 'mp3';
  }
  if (metaFormat === 'flac' || metaFormat === 'mp3') {
    return metaFormat;
  }
  return 'mp3';
}

function decryptChunkInPlace(buf, length, streamKey, streamMod) {
  for (let i = 0; i < length; i++) {
    buf[i] ^= streamKey[(streamMod + i) & 0xff];
  }
  return (streamMod + length) & 0xff;
}

function writeAllSync(fd, buf) {
  let offset = 0;
  while (offset < buf.length) {
    const written = fs.writeSync(fd, buf, offset, buf.length - offset);
    offset += written;
  }
}

function isSameFile(inputPath, outputPath) {
  let inReal;
  let outReal;
  try {
    inReal = fs.realpathSync(inputPath);
  } catch {
    inReal = path.resolve(inputPath);
  }
  try {
    outReal = fs.realpathSync(outputPath);
  } catch {
    outReal = path.resolve(outputPath);
  }
  if (process.platform === 'win32') {
    if (inReal.toLowerCase() === outReal.toLowerCase()) {
      return true;
    }
  } else if (inReal === outReal) {
    return true;
  }
  try {
    const inStat = fs.statSync(inputPath, { bigint: true });
    const outStat = fs.statSync(outputPath, { bigint: true });
    if (inStat.dev === outStat.dev && inStat.ino === outStat.ino && inStat.ino !== 0n) {
      return true;
    }
  } catch {
    // destination does not exist or cannot be stat'd
  }
  return false;
}

export function convertNcmFile(inputPath, options = {}) {
  const { overwrite = false, noTags = false } = options;
  let fd = fs.openSync(inputPath, 'r');
  let tmpFd = null;
  let tmpPath = null;

  try {
    const stat = fs.fstatSync(fd);
    const { streamKey, meta, cover, audioOffset, warnings } = parseNcmHeader(fd, stat.size);

    // Read & decrypt the first chunk to detect output format before checking destination existence
    const firstBuf = Buffer.allocUnsafe(CHUNK_SIZE);
    const firstRead = fs.readSync(fd, firstBuf, 0, CHUNK_SIZE, audioOffset);
    if (firstRead === 0) {
      throw new Error('empty audio payload');
    }
    const firstChunk = firstBuf.subarray(0, firstRead);
    let streamMod = decryptChunkInPlace(firstChunk, firstRead, streamKey, 0);
    let filePos = audioOffset + firstRead;

    const format = detectFormat(firstChunk, meta ? meta.format : '');
    const dir = path.dirname(inputPath);
    const ext = path.extname(inputPath);
    const stem = path.basename(inputPath, ext);
    const outputName = `${stem}.${format}`;
    const outputPath = path.join(dir, outputName);

    if (isSameFile(inputPath, outputPath)) {
      throw new Error('refusing to overwrite input file');
    }

    if (!overwrite && fs.existsSync(outputPath)) {
      return { status: 'skip', outputPath, outputName, warnings };
    }

    const needTags =
      !noTags &&
      (Boolean(meta && (meta.title || meta.artist || meta.album)) ||
        Boolean(cover && cover.data && cover.data.length > 0));

    tmpPath = path.join(dir, `${outputName}.tmp.${process.pid}`);
    tmpFd = fs.openSync(tmpPath, 'w');

    if (!needTags) {
      writeAllSync(tmpFd, firstChunk);
      const chunkBuf = Buffer.allocUnsafe(CHUNK_SIZE);
      while (filePos < stat.size) {
        const bytesRead = fs.readSync(fd, chunkBuf, 0, CHUNK_SIZE, filePos);
        if (bytesRead === 0) break;
        streamMod = decryptChunkInPlace(chunkBuf, bytesRead, streamKey, streamMod);
        writeAllSync(tmpFd, chunkBuf.subarray(0, bytesRead));
        filePos += bytesRead;
      }
    } else {
      const chunks = [Buffer.from(firstChunk)];
      while (filePos < stat.size) {
        const chunkBuf = Buffer.allocUnsafe(CHUNK_SIZE);
        const bytesRead = fs.readSync(fd, chunkBuf, 0, CHUNK_SIZE, filePos);
        if (bytesRead === 0) break;
        streamMod = decryptChunkInPlace(chunkBuf, bytesRead, streamKey, streamMod);
        chunks.push(chunkBuf.subarray(0, bytesRead));
        filePos += bytesRead;
      }
      const rawAudio = Buffer.concat(chunks);
      let finalAudio;
      if (format === 'flac') {
        const tagged = applyFlacTags(rawAudio, meta, cover);
        if (tagged.warning) {
          warnings.push(tagged.warning);
        }
        finalAudio = tagged.buffer;
      } else {
        finalAudio = applyMp3Tags(rawAudio, meta, cover);
      }
      writeAllSync(tmpFd, finalAudio);
    }

    fs.closeSync(tmpFd);
    tmpFd = null;
    fs.closeSync(fd);
    fd = null;
    fs.renameSync(tmpPath, outputPath);
    tmpPath = null;

    return { status: 'ok', outputPath, outputName, warnings };
  } catch (err) {
    if (tmpFd !== null) {
      try { fs.closeSync(tmpFd); } catch {}
      tmpFd = null;
    }
    if (tmpPath !== null) {
      try { fs.unlinkSync(tmpPath); } catch {}
      tmpPath = null;
    }
    throw err;
  } finally {
    if (fd !== null) {
      fs.closeSync(fd);
    }
  }
}
