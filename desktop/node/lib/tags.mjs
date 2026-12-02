const MAX_ID3_TAG_SIZE = 0x0fffffff;
const MAX_FLAC_BLOCK_LEN = 0xffffff;
const MAX_FLAC_COVER_BYTES = 16 * 1024 * 1024 - 64;
const FLAC_VENDOR = 'ncm-convert';

function hasTextMetadata(meta) {
  return Boolean(meta && (meta.title || meta.artist || meta.album));
}

function hasCoverData(cover) {
  return Boolean(cover && cover.data && cover.data.length > 0);
}

function encodeSynchsafe32(value) {
  return Buffer.from([
    (value >>> 21) & 0x7f,
    (value >>> 14) & 0x7f,
    (value >>> 7) & 0x7f,
    value & 0x7f,
  ]);
}

function stripLeadingId3v2(audio) {
  if (
    audio.length < 10 ||
    audio[0] !== 0x49 ||
    audio[1] !== 0x44 ||
    audio[2] !== 0x33
  ) {
    return audio;
  }
  const versionMajor = audio[3];
  if (versionMajor < 2 || versionMajor > 4) {
    return audio;
  }
  if (
    (audio[6] & 0x80) !== 0 ||
    (audio[7] & 0x80) !== 0 ||
    (audio[8] & 0x80) !== 0 ||
    (audio[9] & 0x80) !== 0
  ) {
    return audio;
  }
  const tagSize =
    (audio[6] << 21) | (audio[7] << 14) | (audio[8] << 7) | audio[9];
  const hasFooter = (audio[5] & 0x10) !== 0;
  const skip = 10 + tagSize + (hasFooter ? 10 : 0);
  return skip <= audio.length ? audio.subarray(skip) : audio;
}

function buildId3Frame(frameId, body) {
  const header = Buffer.allocUnsafe(10);
  header.write(frameId, 0, 4, 'ascii');
  header.writeUInt32BE(body.length >>> 0, 4);
  header[8] = 0x00;
  header[9] = 0x00;
  return Buffer.concat([header, body]);
}

function buildId3TextFrame(frameId, value) {
  const utf16 = Buffer.from(value, 'utf16le');
  const body = Buffer.concat([Buffer.from([0x01, 0xff, 0xfe]), utf16]);
  return buildId3Frame(frameId, body);
}

function buildId3ApicFrame(cover) {
  const mimeBuf = Buffer.from(cover.mime, 'ascii');
  const body = Buffer.concat([
    Buffer.from([0x00]),
    mimeBuf,
    Buffer.from([0x00, 0x03, 0x00]),
    cover.data,
  ]);
  return buildId3Frame('APIC', body);
}

export function applyMp3Tags(audio, meta, cover) {
  const wantText = hasTextMetadata(meta);
  const wantCover = hasCoverData(cover);
  if (!wantText && !wantCover) {
    return audio;
  }

  const frames = [];
  let totalLen = 0;
  if (meta && meta.title) {
    const f = buildId3TextFrame('TIT2', meta.title);
    frames.push(f);
    totalLen += f.length;
  }
  if (meta && meta.artist) {
    const f = buildId3TextFrame('TPE1', meta.artist);
    frames.push(f);
    totalLen += f.length;
  }
  if (meta && meta.album) {
    const f = buildId3TextFrame('TALB', meta.album);
    frames.push(f);
    totalLen += f.length;
  }
  if (wantCover) {
    const apicFrameLen = 14 + Buffer.byteLength(cover.mime, 'ascii') + cover.data.length;
    if (totalLen + apicFrameLen <= MAX_ID3_TAG_SIZE) {
      const f = buildId3ApicFrame(cover);
      frames.push(f);
      totalLen += f.length;
    }
  }

  if (frames.length === 0 || totalLen > MAX_ID3_TAG_SIZE) {
    return audio;
  }

  const framesBuf = Buffer.concat(frames);
  const header = Buffer.concat([
    Buffer.from([0x49, 0x44, 0x33, 0x03, 0x00, 0x00]),
    encodeSynchsafe32(framesBuf.length),
  ]);
  const payload = stripLeadingId3v2(audio);
  return Buffer.concat([header, framesBuf, payload]);
}

function u32le(value) {
  const buf = Buffer.allocUnsafe(4);
  buf.writeUInt32LE(value >>> 0, 0);
  return buf;
}

function u32be(value) {
  const buf = Buffer.allocUnsafe(4);
  buf.writeUInt32BE(value >>> 0, 0);
  return buf;
}

function buildVorbisCommentBlock(meta) {
  const vendorBuf = Buffer.from(FLAC_VENDOR, 'utf8');
  const entries = [];
  if (meta.title) entries.push(Buffer.from(`TITLE=${meta.title}`, 'utf8'));
  if (meta.artist) entries.push(Buffer.from(`ARTIST=${meta.artist}`, 'utf8'));
  if (meta.album) entries.push(Buffer.from(`ALBUM=${meta.album}`, 'utf8'));

  const parts = [u32le(vendorBuf.length), vendorBuf, u32le(entries.length)];
  for (const entry of entries) {
    parts.push(u32le(entry.length), entry);
  }
  return Buffer.concat(parts);
}

function buildFlacPictureBlock(cover) {
  const mimeBuf = Buffer.from(cover.mime, 'ascii');
  return Buffer.concat([
    u32be(3), // Front Cover
    u32be(mimeBuf.length),
    mimeBuf,
    u32be(0), // description length
    u32be(0), // width
    u32be(0), // height
    u32be(0), // color depth
    u32be(0), // indexed colors
    u32be(cover.data.length),
    cover.data,
  ]);
}

export function applyFlacTags(audio, meta, cover) {
  if (
    audio.length < 4 ||
    audio[0] !== 0x66 ||
    audio[1] !== 0x4c ||
    audio[2] !== 0x61 ||
    audio[3] !== 0x43
  ) {
    return { buffer: audio, warning: null };
  }

  const wantText = hasTextMetadata(meta);
  const wantCover = hasCoverData(cover);
  if (!wantText && !wantCover) {
    return { buffer: audio, warning: null };
  }

  let warning = null;
  let pictureData = null;
  if (wantCover) {
    if (cover.data.length > MAX_FLAC_COVER_BYTES) {
      warning = 'cover image too large for FLAC metadata block (skipped)';
    } else {
      const candidate = buildFlacPictureBlock(cover);
      if (candidate.length > MAX_FLAC_BLOCK_LEN) {
        warning = 'cover image too large for FLAC metadata block (skipped)';
      } else {
        pictureData = candidate;
      }
    }
  }

  const includeCover = pictureData !== null;
  if (!wantText && !includeCover) {
    return { buffer: audio, warning };
  }

  // Parse existing metadata blocks
  const existingBlocks = [];
  let pos = 4;
  let sawLast = false;
  while (pos + 4 <= audio.length) {
    const headerByte = audio[pos];
    const isLast = (headerByte & 0x80) !== 0;
    const blockType = headerByte & 0x7f;
    const blockLen =
      (audio[pos + 1] << 16) | (audio[pos + 2] << 8) | audio[pos + 3];
    pos += 4;
    if (pos + blockLen > audio.length) {
      return { buffer: audio, warning };
    }
    existingBlocks.push({
      type: blockType,
      data: audio.subarray(pos, pos + blockLen),
    });
    pos += blockLen;
    if (isLast) {
      sawLast = true;
      break;
    }
  }
  if (!sawLast) {
    return { buffer: audio, warning };
  }
  const audioOffset = pos;

  const streamInfoBlocks = [];
  const otherBlocks = [];
  for (const block of existingBlocks) {
    if (wantText && block.type === 4) continue;
    if (includeCover && block.type === 6) continue;
    if (block.type === 0) {
      streamInfoBlocks.push(block);
    } else {
      otherBlocks.push(block);
    }
  }

  const finalBlocks = [...streamInfoBlocks, ...otherBlocks];
  if (wantText) {
    const vorbisData = buildVorbisCommentBlock(meta);
    if (vorbisData.length <= MAX_FLAC_BLOCK_LEN) {
      finalBlocks.push({ type: 4, data: vorbisData });
    }
  }
  if (includeCover) {
    finalBlocks.push({ type: 6, data: pictureData });
  }

  const parts = [Buffer.from('fLaC', 'ascii')];
  for (let i = 0; i < finalBlocks.length; i++) {
    const block = finalBlocks[i];
    const isLast = i === finalBlocks.length - 1;
    const hdr = Buffer.allocUnsafe(4);
    hdr[0] = (isLast ? 0x80 : 0x00) | (block.type & 0x7f);
    hdr[1] = (block.data.length >>> 16) & 0xff;
    hdr[2] = (block.data.length >>> 8) & 0xff;
    hdr[3] = block.data.length & 0xff;
    parts.push(hdr, block.data);
  }
  parts.push(audio.subarray(audioOffset));

  return { buffer: Buffer.concat(parts), warning };
}
