//! Makes the directories, files and links a service tree needs before dinit
//! starts it.
//!
//! There is deliberately no way to run a program from here. The whole point of
//! this binary over a shell is that an image containing it gains nothing that
//! can execute anything else. Adding an `exec` step would throw that away.

use std::fs;
use std::io::Write;
use std::os::unix::fs::MetadataExt;
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::ExitCode;

mod expand;
mod spec;

use spec::{Kind, Step};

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
        if let Err(error) = apply(step) {
            eprintln!("dinix-init: {error}");
            return ExitCode::FAILURE;
        }
    }

    ExitCode::SUCCESS
}

/// Whether every owner the spec names already holds, so a chown would
/// change nothing and is skipped rather than attempted.
fn owner_matches(
    current_uid: u32,
    current_gid: u32,
    want_uid: Option<u32>,
    want_gid: Option<u32>,
) -> bool {
    want_uid.is_none_or(|wanted| current_uid == wanted)
        && want_gid.is_none_or(|wanted| current_gid == wanted)
}

fn apply(step: &Step) -> Result<(), String> {
    match step {
        Step::Dir {
            path,
            mode,
            uid,
            gid,
        } => {
            let shown = path.display();

            fs::create_dir_all(path).map_err(|error| format!("creating {shown}: {error}"))?;

            // create_dir_all is happy when the path is a symlink to a
            // directory, and both set_permissions and chown follow symlinks.
            // Together that lets anything able to plant a symlink here choose
            // what gets chowned instead. Refuse rather than follow.
            let found = fs::symlink_metadata(path)
                .map_err(|error| format!("checking {shown}: {error}"))?
                .file_type();
            if found.is_symlink() {
                return Err(format!(
                    "{shown} is a symlink, refusing to touch its target"
                ));
            }
            if !found.is_dir() {
                return Err(format!("{shown} exists and is not a directory"));
            }

            let current =
                fs::metadata(path).map_err(|error| format!("checking {shown}: {error}"))?;

            // A chmod and a chown that would change nothing are both skipped
            // rather than attempted, for the same reason: only the owner may
            // chmod and only root may chown, so on a directory that already
            // holds what the spec asks for, attempting either fails a step
            // that is already satisfied. That is the ordinary case for a
            // mounted volume an unprivileged service owns. Anything the spec
            // actually asks to change is still an error when it cannot.
            if current.permissions().mode() & 0o7777 != *mode {
                fs::set_permissions(path, fs::Permissions::from_mode(*mode))
                    .map_err(|error| format!("setting mode on {shown}: {error}"))?;
            }

            if !owner_matches(current.uid(), current.gid(), *uid, *gid) {
                std::os::unix::fs::chown(path, *uid, *gid).map_err(|error| {
                    format!("setting owner on {shown}: {error} (only root may do this)")
                })?;
            }

            Ok(())
        }

        Step::MustExist { path, kind } => {
            let shown = path.display();

            // Follows symlinks on purpose: the question is whether something
            // usable is there, not how it got there.
            let found = match fs::metadata(path) {
                Ok(found) => found,
                Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                    return Err(format!(
                        "{shown} must exist and does not. \
                         Nothing creates it, so a volume that should provide it \
                         is probably not mounted."
                    ))
                }
                Err(error) => return Err(format!("checking {shown}: {error}")),
            };

            let ok = match kind {
                Kind::Any => true,
                Kind::Dir => found.is_dir(),
                Kind::File => found.is_file(),
            };
            if !ok {
                return Err(format!("{shown} must be {}, and is not", kind.describe()));
            }

            Ok(())
        }

        Step::Copy {
            path,
            source,
            mode,
            uid,
            gid,
        } => copy(path, source, *mode, *uid, *gid),

        Step::Link { path, target } => {
            let shown = path.display();
            if let Some(parent) = path.parent() {
                fs::create_dir_all(parent)
                    .map_err(|error| format!("creating {}: {error}", parent.display()))?;
            }
            match std::os::unix::fs::symlink(target, path) {
                Ok(()) => Ok(()),
                Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => {
                    let there = fs::read_link(path)
                        .map_err(|_| format!("{shown} is there and is not a link"))?;
                    if &there == target {
                        Ok(())
                    } else {
                        Err(format!(
                            "{shown} is there and links to {}, not {}",
                            there.display(),
                            target.display()
                        ))
                    }
                }
                Err(error) => Err(format!("linking {shown}: {error}")),
            }
        }
    }
}

/// Write the copy beside its target and rename it over: whatever is at the
/// target, a link included, is replaced and never written through. Owner
/// first, then mode, because chown clears the set-id bits.
fn copy(
    path: &Path,
    source: &Path,
    mode: u32,
    uid: Option<u32>,
    gid: Option<u32>,
) -> Result<(), String> {
    let shown = path.display();
    let content =
        fs::read(source).map_err(|error| format!("reading {}: {error}", source.display()))?;
    let parent = path
        .parent()
        .ok_or_else(|| format!("{shown} has no parent directory"))?;
    fs::create_dir_all(parent)
        .map_err(|error| format!("creating {}: {error}", parent.display()))?;
    let name = path
        .file_name()
        .ok_or_else(|| format!("{shown} names no file"))?;
    let mut temp_name = std::ffi::OsString::from(".dinix-init-");
    temp_name.push(name);
    let temp = parent.join(temp_name);
    let written = (|| {
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&temp)
            .map_err(|error| format!("creating {}: {error}", temp.display()))?;
        file.write_all(&content)
            .map_err(|error| format!("writing {}: {error}", temp.display()))?;
        let current = file
            .metadata()
            .map_err(|error| format!("checking {}: {error}", temp.display()))?;
        if !owner_matches(current.uid(), current.gid(), uid, gid) {
            std::os::unix::fs::fchown(&file, uid, gid).map_err(|error| {
                format!("setting owner on {shown}: {error} (only root may do this)")
            })?;
        }
        file.set_permissions(fs::Permissions::from_mode(mode))
            .map_err(|error| format!("setting mode on {shown}: {error}"))?;
        fs::rename(&temp, path).map_err(|error| format!("replacing {shown}: {error}"))
    })();
    if written.is_err() {
        let _ = fs::remove_file(&temp);
    }
    written
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matching_owner_is_no_chown() {
        assert!(owner_matches(1000, 100, Some(1000), Some(100)));
    }

    #[test]
    fn unnamed_half_always_matches() {
        assert!(owner_matches(1000, 100, Some(1000), None));
        assert!(owner_matches(1000, 100, None, Some(100)));
        assert!(owner_matches(1000, 100, None, None));
    }

    #[test]
    fn differing_owner_needs_chown() {
        assert!(!owner_matches(1000, 100, Some(0), Some(100)));
        assert!(!owner_matches(1000, 100, Some(1000), Some(0)));
    }

    fn scratch(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("dinix-init-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn copy_replaces_a_link_without_writing_through_it() {
        let dir = scratch("copy");
        let outside = dir.join("outside");
        fs::write(&outside, "node file\n").unwrap();
        let source = dir.join("source");
        fs::write(&source, "root:x:0:0::/root:/bin/sh\n").unwrap();
        let target = dir.join("etc/passwd");
        fs::create_dir_all(dir.join("etc")).unwrap();
        std::os::unix::fs::symlink(&outside, &target).unwrap();

        apply(&Step::Copy {
            path: target.clone(),
            source,
            mode: 0o644,
            uid: None,
            gid: None,
        })
        .unwrap();

        assert_eq!(fs::read_to_string(&outside).unwrap(), "node file\n");
        let found = fs::symlink_metadata(&target).unwrap();
        assert!(found.is_file());
        assert_eq!(found.permissions().mode() & 0o7777, 0o644);
        assert_eq!(fs::read_dir(dir.join("etc")).unwrap().count(), 1);
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn link_passes_only_with_the_same_target() {
        let dir = scratch("link");
        let path = dir.join("bin/sh");
        let step = |target: &str| Step::Link {
            path: path.clone(),
            target: target.into(),
        };
        apply(&step("/nix/store/x-bash/bin/bash")).unwrap();
        apply(&step("/nix/store/x-bash/bin/bash")).unwrap();
        assert!(apply(&step("/bin/dash")).is_err());
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn dir_step_with_own_owner_applies() {
        // Exercises the stat-and-skip path end to end. A directory just
        // made is owned by whoever runs this, so the spec below always
        // matches and the chown is skipped: whatever user runs this — the
        // Nix sandbox builds without privilege — only mkdir and chmod run.
        let dir = std::env::temp_dir().join(format!("dinix-init-test-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let me = fs::metadata(&dir).unwrap().uid();
        apply(&Step::Dir {
            path: dir.clone(),
            mode: 0o700,
            uid: Some(me),
            gid: None,
        })
        .unwrap();
        fs::remove_dir(&dir).unwrap();
    }
}
