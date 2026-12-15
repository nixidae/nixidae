//! Makes the directories, files and links a service tree needs before dinit
//! starts it.
//!
//! There is deliberately no way to run a program from here. The whole point of
//! this binary over a shell is that an image containing it gains nothing that
//! can execute anything else. Adding an `exec` step would throw that away.

use std::fs;
use std::path::Path;
use std::process::ExitCode;

mod apply;
mod expand;
mod spec;

// apply.rs names the spec module this way, as dinix-boot does.
use spec as init_spec;

fn main() -> ExitCode {
    let mut args = std::env::args_os().skip(1);
    let Some(spec_path) = args.next() else {
        eprintln!("dinix-init: usage: dinix-init <spec-file>");
        return ExitCode::FAILURE;
    };
    if args.next().is_some() {
        eprintln!("dinix-init: takes exactly one spec file");
        return ExitCode::FAILURE;
    }

    let spec_path = Path::new(&spec_path);
    let source = match fs::read_to_string(spec_path) {
        Ok(source) => source,
        Err(error) => {
            eprintln!("dinix-init: reading {}: {error}", spec_path.display());
            return ExitCode::FAILURE;
        }
    };

    let steps = match spec::parse(&source) {
        Ok(steps) => steps,
        Err(error) => {
            eprintln!("dinix-init: {}: {error}", spec_path.display());
            return ExitCode::FAILURE;
        }
    };

    for step in &steps {
        if let Err(error) = apply::apply(step) {
            eprintln!("dinix-init: {error}");
            return ExitCode::FAILURE;
        }
    }

    ExitCode::SUCCESS
}
