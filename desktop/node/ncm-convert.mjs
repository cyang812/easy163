#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { convertNcmFile } from './lib/ncm.mjs';

const VERSION = 'ncm-convert 0.1.0';

const HELP_TEXT = `Usage:
  ncm-convert [options] <path> [path...]

Arguments:
  <path>            One or more .ncm files or folders containing .ncm files.
                    Converted files are written into the same folder as each .ncm file.

Options:
  -f, --overwrite   Overwrite existing output .mp3/.flac files instead of skipping
  --no-recursive    Do not scan subfolders when a folder path is given
  --no-tags         Write decrypted audio only; do not rewrite ID3/FLAC tags or cover art
  -h, --help        Show this help message and exit
  -V, --version     Show version (\`${VERSION}\`) and exit
`;

function parseArgs(argv) {
  const options = {
    overwrite: false,
    recursive: true,
    noTags: false,
    help: false,
    version: false,
    inputs: [],
    error: null,
  };

  let afterDashDash = false;
  for (const arg of argv) {
    if (!afterDashDash) {
      if (arg === '--') {
        afterDashDash = true;
        continue;
      }
      if (arg === '-f' || arg === '--overwrite') {
        options.overwrite = true;
        continue;
      }
      if (arg === '--no-recursive') {
        options.recursive = false;
        continue;
      }
      if (arg === '--no-tags') {
        options.noTags = true;
        continue;
      }
      if (arg === '-h' || arg === '--help') {
        options.help = true;
        continue;
      }
      if (arg === '-V' || arg === '--version') {
        options.version = true;
        continue;
      }
      if (arg.startsWith('-') && arg.length > 1) {
        options.error = `unknown option: ${arg}`;
        return options;
      }
    }
    options.inputs.push(arg);
  }
  return options;
}

function comparePaths(a, b) {
  const ka = process.platform === 'win32' ? a.toLowerCase() : a;
  const kb = process.platform === 'win32' ? b.toLowerCase() : b;
  if (ka < kb) return -1;
  if (ka > kb) return 1;
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

function collectNcmFiles(dirPath, recursive, files, errors) {
  let entries;
  try {
    entries = fs.readdirSync(dirPath, { withFileTypes: true });
  } catch (err) {
    errors.push({ path: dirPath, reason: err.message });
    return;
  }

  for (const entry of entries) {
    const fullPath = path.join(dirPath, entry.name);
    if (entry.isSymbolicLink()) {
      // Ignore symlinks to directories to prevent loops; allow file symlinks only if .ncm
      try {
        const targetStat = fs.statSync(fullPath);
        if (targetStat.isFile() && entry.name.toLowerCase().endsWith('.ncm')) {
          files.push(fullPath);
        }
      } catch {
        // Broken symlink ignored during directory scan
      }
      continue;
    }
    if (entry.isDirectory()) {
      if (recursive) {
        collectNcmFiles(fullPath, recursive, files, errors);
      }
      continue;
    }
    if (entry.isFile() && entry.name.toLowerCase().endsWith('.ncm')) {
      files.push(fullPath);
    }
  }
}

function main(argv) {
  const opts = parseArgs(argv);
  if (opts.error) {
    process.stderr.write(`Error: ${opts.error}\nUsage: ncm-convert [options] <path> [path...]\n`);
    return 2;
  }
  if (opts.help) {
    process.stdout.write(HELP_TEXT);
    return 0;
  }
  if (opts.version) {
    process.stdout.write(`${VERSION}\n`);
    return 0;
  }
  if (opts.inputs.length === 0) {
    process.stderr.write('Error: missing required <path> argument\nUsage: ncm-convert [options] <path> [path...]\n');
    return 2;
  }

  let converted = 0;
  let skipped = 0;
  let failed = 0;

  const processFile = (filePath) => {
    try {
      const res = convertNcmFile(filePath, {
        overwrite: opts.overwrite,
        noTags: opts.noTags,
      });
      for (const warn of res.warnings) {
        process.stderr.write(`[WARN] ${filePath}: ${warn}\n`);
      }
      if (res.status === 'ok') {
        process.stdout.write(`[OK]   ${filePath} -> ${res.outputName}\n`);
        converted++;
      } else {
        process.stdout.write(`[SKIP] ${filePath} (${res.outputName} already exists)\n`);
        skipped++;
      }
    } catch (err) {
      process.stderr.write(`[ERR]  ${filePath}: ${err.message}\n`);
      failed++;
    }
  };

  for (const inputPath of opts.inputs) {
    let stat;
    try {
      stat = fs.statSync(inputPath);
    } catch (err) {
      process.stderr.write(`[ERR]  ${inputPath}: ${err.message}\n`);
      failed++;
      continue;
    }

    if (stat.isDirectory()) {
      const files = [];
      const dirErrors = [];
      collectNcmFiles(inputPath, opts.recursive, files, dirErrors);
      for (const dirErr of dirErrors) {
        process.stderr.write(`[ERR]  ${dirErr.path}: ${dirErr.reason}\n`);
        failed++;
      }
      files.sort(comparePaths);
      for (const filePath of files) {
        processFile(filePath);
      }
    } else {
      processFile(inputPath);
    }
  }

  if (converted + skipped + failed === 0) {
    process.stdout.write('No .ncm files found.\n');
    return 0;
  }

  process.stdout.write(`Done: ${converted} converted, ${skipped} skipped, ${failed} failed.\n`);
  return failed > 0 ? 1 : 0;
}

process.exitCode = main(process.argv.slice(2));
