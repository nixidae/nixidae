use std::fmt;
use std::path::PathBuf;

/// What a path has to be for a `MustExist` step to pass.
#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Kind {
    Any,
    Dir,
    File,
}

impl Kind {
    pub fn describe(self) -> &'static str {
        match self {
            Kind::Any => "anything",
            Kind::Dir => "a directory",
            Kind::File => "a file",
        }
    }
}

/// One thing to do before the services start.
#[derive(Debug, PartialEq, Eq)]
pub enum Step {
    Dir {
        path: PathBuf,
        mode: u32,
        uid: Option<u32>,
        gid: Option<u32>,
    },
    /// Check something is already there. Nothing is created; this is how a
    /// missing mount is caught before a service starts and fails obscurely.
    MustExist { path: PathBuf, kind: Kind },
    /// Replace the file at `path` with a copy of `source`: one file, written
    /// beside it and renamed over whatever is there.
    Copy {
        path: PathBuf,
        source: PathBuf,
        mode: u32,
        uid: Option<u32>,
        gid: Option<u32>,
    },
    /// A symlink at `path`. One already there with the same target passes;
    /// anything else there is an error.
    Link { path: PathBuf, target: PathBuf },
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

/// Parse a spec.
///
/// The format is one step per line, tab separated, because Nix writes it and
/// nothing else does. A tab separator keeps spaces in paths working without
/// quoting rules. `#` starts a comment and blank lines are skipped.
///
/// Written with the tabs shown as `->`:
///
/// ```text
/// must-exist -> /data     -> dir
/// dir        -> /run/sshd -> 0755 -> 0 -> 0
/// dir        -> /var/log  -> 0755 -> - -> -
/// copy       -> /etc/passwd -> /nix/store/...-etc/passwd -> 0644 -> 0 -> 0
/// link       -> /bin/sh   -> /nix/store/...-bash/bin/bash
/// ```
///
/// A `-` for uid or gid leaves that owner alone. NRI applies the same steps
/// from a StorePaths resource (nixkube `src/nri/rootinit.py`); a step this
/// parser does not know fails the whole spec rather than being skipped.
pub fn parse(input: &str) -> Result<Vec<Step>, ParseError> {
    parse_with(input, &|name| std::env::var(name).ok())
}

/// `parse`, reading variables through `lookup` rather than the environment, so
/// that a test does not depend on what is set around it.
pub fn parse_with(
    input: &str,
    lookup: &dyn Fn(&str) -> Option<String>,
) -> Result<Vec<Step>, ParseError> {
    let mut steps = Vec::new();

    for (index, raw) in input.lines().enumerate() {
        let line_number = index + 1;
        let line = raw.trim_end_matches(['\r']);
        if line.is_empty() || line.starts_with('#') {
            continue;
        }

        let fields: Vec<&str> = line.split('\t').collect();
        let fail = |message: String| ParseError {
            line_number,
            message,
        };

        // Paths carry dinit's own substitution syntax, so that one spec serves
        // a container and an uncontained run alike. See expand.rs.
        let path = |field: &str| {
            crate::expand::expand(field, lookup)
                .map(PathBuf::from)
                .map_err(|error| fail(error.message))
        };

        match fields[0] {
            "dir" => {
                if fields.len() != 5 {
                    return Err(fail(format!(
                        "dir takes 4 fields (path, mode, uid, gid), got {}",
                        fields.len() - 1
                    )));
                }
                if fields[1].is_empty() {
                    return Err(fail("empty path".to_string()));
                }
                steps.push(Step::Dir {
                    path: path(fields[1])?,
                    mode: u32::from_str_radix(fields[2], 8)
                        .map_err(|_| fail(format!("mode {:?} is not octal", fields[2])))?,
                    uid: parse_id(fields[3]).map_err(fail)?,
                    gid: parse_id(fields[4]).map_err(fail)?,
                });
            }
            "must-exist" => {
                if fields.len() != 3 {
                    return Err(fail(format!(
                        "must-exist takes 2 fields (path, kind), got {}",
                        fields.len() - 1
                    )));
                }
                if fields[1].is_empty() {
                    return Err(fail("empty path".to_string()));
                }
                steps.push(Step::MustExist {
                    path: path(fields[1])?,
                    kind: match fields[2] {
                        "any" => Kind::Any,
                        "dir" => Kind::Dir,
                        "file" => Kind::File,
                        other => {
                            return Err(fail(format!("kind {other:?} is not any, dir or file")))
                        }
                    },
                });
            }
            "copy" => {
                if fields.len() != 6 {
                    return Err(fail(format!(
                        "copy takes 5 fields (path, source, mode, uid, gid), got {}",
                        fields.len() - 1
                    )));
                }
                if fields[1].is_empty() || fields[2].is_empty() {
                    return Err(fail("empty path".to_string()));
                }
                steps.push(Step::Copy {
                    path: path(fields[1])?,
                    source: path(fields[2])?,
                    mode: u32::from_str_radix(fields[3], 8)
                        .map_err(|_| fail(format!("mode {:?} is not octal", fields[3])))?,
                    uid: parse_id(fields[4]).map_err(fail)?,
                    gid: parse_id(fields[5]).map_err(fail)?,
                });
            }
            "link" => {
                if fields.len() != 3 {
                    return Err(fail(format!(
                        "link takes 2 fields (path, target), got {}",
                        fields.len() - 1
                    )));
                }
                if fields[1].is_empty() || fields[2].is_empty() {
                    return Err(fail("empty path".to_string()));
                }
                steps.push(Step::Link {
                    path: path(fields[1])?,
                    target: path(fields[2])?,
                });
            }
            other => return Err(fail(format!("unknown step {other:?}"))),
        }
    }

    Ok(steps)
}

fn parse_id(field: &str) -> Result<Option<u32>, String> {
    if field == "-" {
        return Ok(None);
    }
    field
        .parse()
        .map(Some)
        .map_err(|_| format!("{field:?} is not a number or \"-\""))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_a_dir() {
        let steps = parse("dir\t/run/sshd\t0755\t0\t0").unwrap();
        assert_eq!(
            steps,
            vec![Step::Dir {
                path: PathBuf::from("/run/sshd"),
                mode: 0o755,
                uid: Some(0),
                gid: Some(0),
            }]
        );
    }

    #[test]
    fn keeps_owner_when_dashed() {
        let steps = parse("dir\t/var/log\t0700\t-\t-").unwrap();
        assert!(matches!(
            steps[0],
            Step::Dir {
                uid: None,
                gid: None,
                ..
            }
        ));
    }

    #[test]
    fn mode_is_octal_not_decimal() {
        let Step::Dir { mode, .. } = parse("dir\t/x\t0644\t-\t-").unwrap().remove(0) else {
            panic!("expected a dir step")
        };
        assert_eq!(mode, 0o644);
    }

    #[test]
    fn allows_spaces_in_paths() {
        let Step::Dir { path, .. } = parse("dir\t/var/a b\t0755\t-\t-").unwrap().remove(0) else {
            panic!("expected a dir step")
        };
        assert_eq!(path, PathBuf::from("/var/a b"));
    }

    #[test]
    fn skips_blanks_and_comments() {
        assert!(parse("# a comment\n\n").unwrap().is_empty());
    }

    #[test]
    fn rejects_unknown_steps() {
        assert!(parse("exec\t/bin/sh").is_err());
    }

    #[test]
    fn parses_must_exist() {
        let steps = parse("must-exist\t/data\tdir").unwrap();
        assert_eq!(
            steps,
            vec![Step::MustExist {
                path: PathBuf::from("/data"),
                kind: Kind::Dir,
            }]
        );
    }

    #[test]
    fn rejects_an_unknown_kind() {
        assert!(parse("must-exist\t/data\tsocket").is_err());
    }

    #[test]
    fn rejects_must_exist_without_a_kind() {
        assert!(parse("must-exist\t/data").is_err());
    }

    #[test]
    fn rejects_a_short_line() {
        assert!(parse("dir\t/run\t0755").is_err());
    }

    #[test]
    fn parses_a_copy() {
        let steps = parse("copy\t/etc/passwd\t/nix/store/x-etc/passwd\t0644\t0\t-").unwrap();
        assert_eq!(
            steps,
            vec![Step::Copy {
                path: PathBuf::from("/etc/passwd"),
                source: PathBuf::from("/nix/store/x-etc/passwd"),
                mode: 0o644,
                uid: Some(0),
                gid: None,
            }]
        );
    }

    #[test]
    fn parses_a_link() {
        let steps = parse("link\t/bin/sh\t/nix/store/x-bash/bin/bash").unwrap();
        assert_eq!(
            steps,
            vec![Step::Link {
                path: PathBuf::from("/bin/sh"),
                target: PathBuf::from("/nix/store/x-bash/bin/bash"),
            }]
        );
    }

    #[test]
    fn rejects_a_copy_without_owners() {
        assert!(parse("copy\t/etc/passwd\t/nix/store/x\t0644").is_err());
    }

    #[test]
    fn reports_the_line_number() {
        let error = parse("dir\t/a\t0755\t-\t-\nnonsense").unwrap_err();
        assert_eq!(error.line_number, 2);
    }
}
