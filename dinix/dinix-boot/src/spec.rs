use std::fmt;
use std::path::PathBuf;

/// One step before dinit starts.
#[derive(Debug, PartialEq, Eq)]
pub enum Step {
    /// One of dinix-init's steps: `must-exist`, `copy`, `link`, or `dir` with
    /// an owner. A container that runs one program has no dinix-init.
    Init(crate::init_spec::Step),
    Dir {
        path: PathBuf,
        mode: u32,
    },
    Mount {
        source: String,
        target: PathBuf,
        fstype: String,
        /// Flag words such as `ro`, as mount(2) flags.
        flags: u64,
        /// The rest of the options, as the filesystem's own data.
        data: String,
        /// `mount?`: a mount that may fail, such as a share a host did not
        /// give. Its failure is a line on the console, not the end of boot.
        optional: bool,
    },
    /// Replace this process. Always the last step.
    Exec { program: PathBuf, args: Vec<String> },
    /// Run the program as a child and stay PID 1 for it: reap, pass on
    /// signals, exit with its status (src/supervise.rs). Always the last step.
    Run { program: PathBuf, args: Vec<String> },
}

impl Step {
    fn is_last(&self) -> bool {
        matches!(self, Step::Exec { .. } | Step::Run { .. })
    }
}

#[derive(Debug)]
pub struct ParseError {
    pub line_number: usize,
    pub message: String,
}

impl fmt::Display for ParseError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "line {}: {}", self.line_number, self.message)
    }
}

// From include/uapi/linux/mount.h; the numbers are ABI.
const MS_RDONLY: u64 = 1;
const MS_NOSUID: u64 = 2;
const MS_NODEV: u64 = 4;
const MS_NOEXEC: u64 = 8;
const MS_NOATIME: u64 = 1024;
const MS_RELATIME: u64 = 1 << 21;

/// Split mount options into mount(2) flags and the filesystem's data, as
/// mount(8) does for the flag words it knows. `-` is no options.
fn options(field: &str) -> (u64, String) {
    let mut flags = 0;
    let mut data = Vec::new();
    for option in field.split(',').filter(|o| !o.is_empty() && *o != "-") {
        match option {
            "ro" => flags |= MS_RDONLY,
            "rw" => {}
            "nosuid" => flags |= MS_NOSUID,
            "nodev" => flags |= MS_NODEV,
            "noexec" => flags |= MS_NOEXEC,
            "noatime" => flags |= MS_NOATIME,
            "relatime" => flags |= MS_RELATIME,
            other => data.push(other),
        }
    }
    (flags, data.join(","))
}

/// One of dinix-init's steps, read by its own parser.
fn init_step(line: &str, line_number: usize, lookup: &dyn Fn(&str) -> Option<String>) -> Result<Step, ParseError> {
    let mut parsed = crate::init_spec::parse_with(line, lookup).map_err(|error| ParseError {
        line_number,
        message: error.message,
    })?;
    match (parsed.pop(), parsed.is_empty()) {
        (Some(step), true) => Ok(Step::Init(step)),
        _ => Err(ParseError {
            line_number,
            message: "expected exactly one step".to_string(),
        }),
    }
}

/// Parse a spec: one step per line, tab separated, as dinix-init's, because
/// Nix writes it. `#` starts a comment; blank lines are skipped. Every field
/// takes dinit's `${NAME}` substitution, so a value the kernel command line
/// carries (an unknown `name=value` reaches PID 1 as a variable) reaches a
/// step. Shown with the tabs as `->`:
///
/// ```text
/// dir    -> /host/nix -> 0755
/// mount  -> nix       -> /host/nix -> virtiofs -> ro,dax=always
/// mount  -> overlay   -> /nix      -> overlay  -> lowerdir=/host/nix,upperdir=/.nix-upper,workdir=/.nix-work
/// mount? -> artifacts -> /artifacts -> virtiofs -> -
/// exec   -> /nix/store/...-dinit/bin/dinit -> --system
/// ```
///
/// A container ends with `run` instead of `exec`: `run -> /nix/store/...-app/bin/app -> --flag`.
/// It may also hold dinix-init's steps (src/spec.rs there): `must-exist`,
/// `copy`, `link`, and `dir` with a uid and a gid.
///
/// Exactly one `exec` or `run`, and it is last.
pub fn parse(input: &str) -> Result<Vec<Step>, ParseError> {
    parse_with(input, &|name| std::env::var(name).ok())
}

/// `parse`, reading variables through `lookup`, so a test does not depend on
/// its environment.
pub fn parse_with(input: &str, lookup: &dyn Fn(&str) -> Option<String>) -> Result<Vec<Step>, ParseError> {
    let mut steps = Vec::new();
    let mut last = 0;

    for (index, raw) in input.lines().enumerate() {
        let line_number = index + 1;
        let line = raw.trim_end_matches(['\r']);
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        last = line_number;
        let fail = |message: String| ParseError { line_number, message };
        if steps.last().is_some_and(Step::is_last) {
            return Err(fail("a step after exec or run, which never return".to_string()));
        }
        let fields = line
            .split('\t')
            .map(|field| crate::expand::expand(field, lookup).map_err(|error| fail(error.message)))
            .collect::<Result<Vec<String>, ParseError>>()?;
        let want = |count: usize, names: &str| {
            if fields.len() - 1 == count {
                Ok(())
            } else {
                Err(fail(format!("{} takes {count} fields ({names}), got {}", fields[0], fields.len() - 1)))
            }
        };

        match fields[0].as_str() {
            // dinix-init's parser takes the raw line: it expands it itself.
            "must-exist" | "copy" | "link" => steps.push(init_step(line, line_number, lookup)?),
            "dir" if fields.len() == 5 => steps.push(init_step(line, line_number, lookup)?),
            "dir" => {
                want(2, "path, mode")?;
                steps.push(Step::Dir {
                    path: PathBuf::from(&fields[1]),
                    mode: u32::from_str_radix(&fields[2], 8)
                        .map_err(|_| fail(format!("mode {:?} is not octal", fields[2])))?,
                });
            }
            "mount" | "mount?" => {
                want(4, "source, target, fstype, options")?;
                let (flags, data) = options(&fields[4]);
                steps.push(Step::Mount {
                    source: fields[1].clone(),
                    target: PathBuf::from(&fields[2]),
                    fstype: fields[3].clone(),
                    flags,
                    data,
                    optional: fields[0] == "mount?",
                });
            }
            "exec" | "run" => {
                if fields.len() < 2 || fields[1].is_empty() {
                    return Err(fail(format!("{} takes a program", fields[0])));
                }
                let program = PathBuf::from(&fields[1]);
                let args = fields[2..].to_vec();
                steps.push(if fields[0] == "exec" {
                    Step::Exec { program, args }
                } else {
                    Step::Run { program, args }
                });
            }
            other => return Err(fail(format!("unknown step {other:?}"))),
        }
    }

    if !steps.last().is_some_and(Step::is_last) {
        return Err(ParseError {
            line_number: last,
            message: "the spec ends without exec or run: PID 1 would have nothing to do".to_string(),
        });
    }
    Ok(steps)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn none(_: &str) -> Option<String> {
        None
    }

    #[test]
    fn parses_a_boot() {
        let spec = "# the store\n\
            dir\t/host/nix\t0755\n\
            mount\tnix\t/host/nix\tvirtiofs\tro,dax=always\n\
            mount?\tartifacts\t/artifacts\tvirtiofs\t-\n\
            exec\t/bin/dinit\t--system\n";
        assert_eq!(
            parse_with(spec, &none).unwrap(),
            vec![
                Step::Dir {
                    path: PathBuf::from("/host/nix"),
                    mode: 0o755,
                },
                Step::Mount {
                    source: "nix".to_string(),
                    target: PathBuf::from("/host/nix"),
                    fstype: "virtiofs".to_string(),
                    flags: MS_RDONLY,
                    data: "dax=always".to_string(),
                    optional: false,
                },
                Step::Mount {
                    source: "artifacts".to_string(),
                    target: PathBuf::from("/artifacts"),
                    fstype: "virtiofs".to_string(),
                    flags: 0,
                    data: String::new(),
                    optional: true,
                },
                Step::Exec {
                    program: PathBuf::from("/bin/dinit"),
                    args: vec!["--system".to_string()],
                },
            ]
        );
    }

    #[test]
    fn takes_a_value_from_the_kernel_command_line() {
        let lookup = |name: &str| (name == "VIVARIUM_STORE").then(|| "/run/view".to_string());
        let steps = parse_with("mount\tnone\t/host/nix\thostfs\t${VIVARIUM_STORE}\nexec\t/init", &lookup).unwrap();
        assert!(matches!(&steps[0], Step::Mount { data, .. } if data == "/run/view"));
    }

    #[test]
    fn refuses_a_spec_with_no_exec() {
        let error = parse_with("dir\t/run\t0755\n", &none).unwrap_err();
        assert!(error.message.contains("without exec or run"), "{error}");
    }

    #[test]
    fn refuses_a_step_after_exec() {
        let error = parse_with("exec\t/init\ndir\t/run\t0755\n", &none).unwrap_err();
        assert_eq!(error.line_number, 2);
    }

    #[test]
    fn a_container_ends_with_run() {
        let steps = parse_with("dir\t/run\t0755\nrun\t/bin/app\t--flag\n", &none).unwrap();
        assert_eq!(
            steps[1],
            Step::Run {
                program: PathBuf::from("/bin/app"),
                args: vec!["--flag".to_string()],
            }
        );
    }

    #[test]
    fn takes_dinix_init_steps() {
        let spec = "dir\t/var/lib/app\t0700\t1000\t-\nlink\t/bin/sh\t/nix/store/x/bin/sh\nrun\t/bin/app\n";
        let steps = parse_with(spec, &none).unwrap();
        assert_eq!(
            steps[0],
            Step::Init(crate::init_spec::Step::Dir {
                path: PathBuf::from("/var/lib/app"),
                mode: 0o700,
                uid: Some(1000),
                gid: None,
            })
        );
        assert!(matches!(&steps[1], Step::Init(crate::init_spec::Step::Link { .. })));
    }

    #[test]
    fn a_bad_dinix_init_step_names_its_line() {
        let error = parse_with("dir\t/run\t0755\nlink\t/bin/sh\nrun\t/bin/app\n", &none).unwrap_err();
        assert_eq!(error.line_number, 2);
    }

    #[test]
    fn refuses_a_step_after_run() {
        let error = parse_with("run\t/bin/app\ndir\t/run\t0755\n", &none).unwrap_err();
        assert_eq!(error.line_number, 2);
    }

    #[test]
    fn refuses_a_short_mount() {
        assert!(parse_with("mount\tnix\t/nix\tvirtiofs\nexec\t/init", &none).is_err());
    }
}
