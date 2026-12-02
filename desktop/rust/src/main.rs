mod aes;
mod json;
mod ncm;
mod tags;

use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process;

use crate::ncm::{convert_ncm_file, ConvertStatus};

const VERSION: &str = "ncm-convert 0.1.0";

const HELP_TEXT: &str = "\
Usage:
  ncm-convert [options] <path> [path...]

Arguments:
  <path>            One or more .ncm files or folders containing .ncm files.
                    Converted files are written into the same folder as each .ncm file.

Options:
  -f, --overwrite   Overwrite existing output .mp3/.flac files instead of skipping
  --no-recursive    Do not scan subfolders when a folder path is given
  --no-tags         Write decrypted audio only; do not rewrite ID3/FLAC tags or cover art
  -h, --help        Show this help message and exit
  -V, --version     Show version (`ncm-convert 0.1.0`) and exit
";

struct CliOptions {
    overwrite: bool,
    recursive: bool,
    no_tags: bool,
    help: bool,
    version: bool,
    inputs: Vec<String>,
    error: Option<String>,
}

fn parse_args<I: IntoIterator<Item = String>>(args: I) -> CliOptions {
    let mut opts = CliOptions {
        overwrite: false,
        recursive: true,
        no_tags: false,
        help: false,
        version: false,
        inputs: Vec::new(),
        error: None,
    };

    let mut after_dash_dash = false;
    for arg in args {
        if !after_dash_dash {
            if arg == "--" {
                after_dash_dash = true;
                continue;
            }
            if arg == "-f" || arg == "--overwrite" {
                opts.overwrite = true;
                continue;
            }
            if arg == "--no-recursive" {
                opts.recursive = false;
                continue;
            }
            if arg == "--no-tags" {
                opts.no_tags = true;
                continue;
            }
            if arg == "-h" || arg == "--help" {
                opts.help = true;
                continue;
            }
            if arg == "-V" || arg == "--version" {
                opts.version = true;
                continue;
            }
            if arg.starts_with('-') && arg.len() > 1 {
                opts.error = Some(format!("unknown option: {}", arg));
                return opts;
            }
        }
        opts.inputs.push(arg);
    }
    opts
}

fn is_ncm_filename(path: &Path) -> bool {
    path.file_name().map_or(false, |name| {
        let s = name.to_string_lossy();
        s.len() >= 4 && s.as_bytes()[s.len() - 4..].eq_ignore_ascii_case(b".ncm")
    })
}

fn collect_ncm_files(
    dir_path: &Path,
    recursive: bool,
    files: &mut Vec<PathBuf>,
    errors: &mut Vec<(String, String)>,
) {
    let entries = match fs::read_dir(dir_path) {
        Ok(rd) => rd,
        Err(err) => {
            errors.push((dir_path.display().to_string(), err.to_string()));
            return;
        }
    };

    for entry_res in entries {
        let entry = match entry_res {
            Ok(e) => e,
            Err(err) => {
                errors.push((dir_path.display().to_string(), err.to_string()));
                continue;
            }
        };
        let full_path = entry.path();
        let file_type = match entry.file_type() {
            Ok(ft) => ft,
            Err(err) => {
                errors.push((full_path.display().to_string(), err.to_string()));
                continue;
            }
        };

        if file_type.is_symlink() {
            // Ignore symlinks to directories to prevent loops; allow file symlinks only if .ncm
            if let Ok(meta) = fs::metadata(&full_path) {
                if meta.is_file() && is_ncm_filename(&full_path) {
                    files.push(full_path);
                }
            }
            continue;
        }
        if file_type.is_dir() {
            if recursive {
                collect_ncm_files(&full_path, recursive, files, errors);
            }
            continue;
        }
        if file_type.is_file() && is_ncm_filename(&full_path) {
            files.push(full_path);
        }
    }
}

fn sort_paths(paths: &mut [PathBuf]) {
    #[cfg(windows)]
    {
        paths.sort_by_cached_key(|p| {
            let s = p.to_string_lossy().into_owned();
            (s.to_lowercase(), s)
        });
    }
    #[cfg(not(windows))]
    {
        paths.sort_by(|a, b| a.to_string_lossy().cmp(&b.to_string_lossy()));
    }
}

struct Counters {
    converted: usize,
    skipped: usize,
    failed: usize,
}

fn process_file(file_path: &Path, display_path: &str, opts: &CliOptions, counts: &mut Counters) {
    match convert_ncm_file(file_path, opts.overwrite, opts.no_tags) {
        Ok(res) => {
            for warn in &res.warnings {
                eprintln!("[WARN] {}: {}", display_path, warn);
            }
            match res.status {
                ConvertStatus::Ok => {
                    println!("[OK]   {} -> {}", display_path, res.output_name);
                    counts.converted += 1;
                }
                ConvertStatus::Skip => {
                    println!(
                        "[SKIP] {} ({} already exists)",
                        display_path, res.output_name
                    );
                    counts.skipped += 1;
                }
            }
        }
        Err(reason) => {
            eprintln!("[ERR]  {}: {}", display_path, reason);
            counts.failed += 1;
        }
    }
}

fn run() -> i32 {
    let opts = parse_args(env::args().skip(1));

    if let Some(err) = opts.error {
        eprintln!("Error: {}\nUsage: ncm-convert [options] <path> [path...]", err);
        return 2;
    }
    if opts.help {
        print!("{}", HELP_TEXT);
        return 0;
    }
    if opts.version {
        println!("{}", VERSION);
        return 0;
    }
    if opts.inputs.is_empty() {
        eprintln!(
            "Error: missing required <path> argument\nUsage: ncm-convert [options] <path> [path...]"
        );
        return 2;
    }

    let mut counts = Counters {
        converted: 0,
        skipped: 0,
        failed: 0,
    };

    for input_str in &opts.inputs {
        let input_path = Path::new(input_str);
        let meta = match fs::metadata(input_path) {
            Ok(m) => m,
            Err(err) => {
                eprintln!("[ERR]  {}: {}", input_str, err);
                counts.failed += 1;
                continue;
            }
        };

        if meta.is_dir() {
            let mut files = Vec::new();
            let mut dir_errors = Vec::new();
            collect_ncm_files(input_path, opts.recursive, &mut files, &mut dir_errors);
            for (err_path, reason) in dir_errors {
                eprintln!("[ERR]  {}: {}", err_path, reason);
                counts.failed += 1;
            }
            sort_paths(&mut files);
            for file_path in files {
                let display = file_path.to_string_lossy().into_owned();
                process_file(&file_path, &display, &opts, &mut counts);
            }
        } else {
            process_file(input_path, input_str, &opts, &mut counts);
        }
    }

    if counts.converted + counts.skipped + counts.failed == 0 {
        println!("No .ncm files found.");
        return 0;
    }

    println!(
        "Done: {} converted, {} skipped, {} failed.",
        counts.converted, counts.skipped, counts.failed
    );
    if counts.failed > 0 {
        1
    } else {
        0
    }
}

fn main() {
    process::exit(run());
}
