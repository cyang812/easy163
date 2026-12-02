#!/usr/bin/env python3
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

from ncm_lib.ncm import convert_ncm_file

VERSION = "ncm-convert 0.1.0"

HELP_TEXT = f"""Usage:
  ncm-convert [options] <path> [path...]

Arguments:
  <path>            One or more .ncm files or folders containing .ncm files.
                    Converted files are written into the same folder as each .ncm file.

Options:
  -f, --overwrite   Overwrite existing output .mp3/.flac files instead of skipping
  --no-recursive    Do not scan subfolders when a folder path is given
  --no-tags         Write decrypted audio only; do not rewrite ID3/FLAC tags or cover art
  -h, --help        Show this help message and exit
  -V, --version     Show version (`{VERSION}`) and exit
"""


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def _parse_args(argv: list[str]) -> dict:
    options: dict = {
        "overwrite": False,
        "recursive": True,
        "no_tags": False,
        "help": False,
        "version": False,
        "inputs": [],
        "error": None,
    }

    after_dash_dash = False
    for arg in argv:
        if not after_dash_dash:
            if arg == "--":
                after_dash_dash = True
                continue
            if arg in ("-f", "--overwrite"):
                options["overwrite"] = True
                continue
            if arg == "--no-recursive":
                options["recursive"] = False
                continue
            if arg == "--no-tags":
                options["no_tags"] = True
                continue
            if arg in ("-h", "--help"):
                options["help"] = True
                continue
            if arg in ("-V", "--version"):
                options["version"] = True
                continue
            if arg.startswith("-") and len(arg) > 1:
                options["error"] = f"unknown option: {arg}"
                return options
        options["inputs"].append(arg)
    return options


def _sort_key(path_str: str) -> tuple[str, str]:
    if sys.platform == "win32":
        return (path_str.lower(), path_str)
    return (path_str, path_str)


def _format_error(exc: Exception) -> str:
    if isinstance(exc, OSError) and exc.strerror:
        return exc.strerror
    return str(exc)


def _collect_ncm_files(
    dir_path: str,
    recursive: bool,
    files: list[str],
    errors: list[tuple[str, str]],
) -> None:
    try:
        with os.scandir(dir_path) as it:
            entries = list(it)
    except OSError as exc:
        errors.append((dir_path, _format_error(exc)))
        return

    for entry in entries:
        full_path = entry.path
        try:
            if entry.is_symlink():
                # Ignore symlinks to directories to prevent loops; allow file symlinks only if .ncm
                try:
                    if entry.is_file(follow_symlinks=True) and entry.name.lower().endswith(".ncm"):
                        files.append(full_path)
                except OSError:
                    pass
                continue
            if entry.is_dir(follow_symlinks=False):
                if getattr(entry, "is_junction", lambda: False)():
                    continue
                if sys.platform == "win32":
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if bool(st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                            continue
                    except OSError:
                        continue
                if recursive:
                    _collect_ncm_files(full_path, recursive, files, errors)
                continue
            if entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".ncm"):
                files.append(full_path)
        except OSError as exc:
            errors.append((full_path, _format_error(exc)))


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    opts = _parse_args(sys.argv[1:] if argv is None else argv)

    if opts["error"]:
        sys.stderr.write(
            f"Error: {opts['error']}\nUsage: ncm-convert [options] <path> [path...]\n"
        )
        return 2
    if opts["help"]:
        sys.stdout.write(HELP_TEXT)
        return 0
    if opts["version"]:
        sys.stdout.write(f"{VERSION}\n")
        return 0
    if not opts["inputs"]:
        sys.stderr.write(
            "Error: missing required <path> argument\nUsage: ncm-convert [options] <path> [path...]\n"
        )
        return 2

    converted = 0
    skipped = 0
    failed = 0

    def process_file(file_path: str) -> None:
        nonlocal converted, skipped, failed
        try:
            status, out_path, warnings = convert_ncm_file(
                Path(file_path),
                overwrite=opts["overwrite"],
                no_tags=opts["no_tags"],
            )
            for warn in warnings:
                sys.stderr.write(f"[WARN] {file_path}: {warn}\n")
            if status == "ok":
                sys.stdout.write(f"[OK]   {file_path} -> {out_path.name}\n")
                converted += 1
            else:
                sys.stdout.write(f"[SKIP] {file_path} ({out_path.name} already exists)\n")
                skipped += 1
        except Exception as exc:
            sys.stderr.write(f"[ERR]  {file_path}: {_format_error(exc)}\n")
            failed += 1

    for input_path in opts["inputs"]:
        try:
            st = os.stat(input_path)
        except OSError as exc:
            sys.stderr.write(f"[ERR]  {input_path}: {_format_error(exc)}\n")
            failed += 1
            continue

        if stat.S_ISDIR(st.st_mode):
            files: list[str] = []
            dir_errors: list[tuple[str, str]] = []
            _collect_ncm_files(input_path, opts["recursive"], files, dir_errors)
            for err_path, reason in dir_errors:
                sys.stderr.write(f"[ERR]  {err_path}: {reason}\n")
                failed += 1
            files.sort(key=_sort_key)
            for file_path in files:
                process_file(file_path)
        else:
            process_file(input_path)

    if converted + skipped + failed == 0:
        sys.stdout.write("No .ncm files found.\n")
        return 0

    sys.stdout.write(
        f"Done: {converted} converted, {skipped} skipped, {failed} failed.\n"
    )
    return 1 if failed > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
