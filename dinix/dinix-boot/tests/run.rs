//! The `run` step, through the built binary. It is not PID 1 here, so it
//! makes itself a child subreaper and orphans come to it as they would to a
//! container's init.

use std::path::PathBuf;
use std::process::{Command, ExitStatus};
use std::time::{Duration, Instant};

/// A spec that runs `script` with /bin/sh. The script goes in a file of its
/// own: dinix-boot expands `$NAME` in every field of a spec, and would expand
/// the script's variables too.
fn spec(name: &str, script: &str) -> PathBuf {
    let base = std::env::temp_dir().join(format!("dinix-boot-{}-{name}", std::process::id()));
    let script_path = base.with_extension("sh");
    std::fs::write(&script_path, script).unwrap();
    let path = base.with_extension("spec");
    std::fs::write(&path, format!("run\t/bin/sh\t{}\n", script_path.display())).unwrap();
    path
}

fn boot(spec: &PathBuf) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_dinix-boot"));
    command.arg(spec);
    command
}

fn wait_at_most(child: &mut std::process::Child, limit: Duration) -> ExitStatus {
    let start = Instant::now();
    loop {
        if let Some(status) = child.try_wait().unwrap() {
            return status;
        }
        assert!(start.elapsed() < limit, "dinix-boot still runs after {limit:?}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[test]
fn reaps_orphans_and_exits_with_the_programs_status() {
    // The orphan exits while the program runs; the program then looks for a
    // zombie whose parent is dinix-boot ($PPID).
    let spec = spec(
        "orphan",
        "sh -c 'sleep 0.2 & exit 0'\nsleep 0.8\n\
         for s in /proc/[0-9]*/stat; do read -r l < $s 2>/dev/null || continue\n\
         set -- ${l##*) }; [ \"$1\" = Z ] && [ \"$2\" = \"$PPID\" ] && exit 1; done\nexit 3\n",
    );
    let status = boot(&spec).status().unwrap();
    assert_eq!(status.code(), Some(3), "1 means a zombie was left");
}

#[test]
fn passes_a_signal_on_and_reports_it_as_128_plus_its_number() {
    let spec = spec("signal", "exec sleep 30");
    let mut child = boot(&spec).spawn().unwrap();
    std::thread::sleep(Duration::from_millis(300));
    let killed = Command::new("/bin/sh")
        .args(["-c", &format!("kill -TERM {}", child.id())])
        .status()
        .unwrap();
    assert!(killed.success());
    assert_eq!(wait_at_most(&mut child, Duration::from_secs(5)).code(), Some(143));
}

#[test]
fn a_program_that_cannot_start_is_a_failure() {
    let path = std::env::temp_dir().join(format!("dinix-boot-{}-missing.spec", std::process::id()));
    std::fs::write(&path, "run\t/nonexistent/program\n").unwrap();
    assert_eq!(boot(&path).status().unwrap().code(), Some(1));
}
