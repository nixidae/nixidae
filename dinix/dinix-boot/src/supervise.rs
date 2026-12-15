//! The `run` step: stay PID 1, run one program, and end with its status.
//!
//! A container's first process inherits every orphan in its PID namespace and
//! receives the runtime's stop signal. A program that is not written to be an
//! init leaves orphans as zombies and may ignore that signal. So this process
//! keeps the init's two duties for it: it reaps every child, and it passes on
//! each signal sent to it. When the program ends, this process exits with the
//! program's status, or 128 plus the signal that ended it, as a shell reports
//! it. The kernel then ends whatever else is left in the namespace.

use std::os::raw::{c_int, c_ulong};
use std::os::unix::process::CommandExt;
use std::process::Command;

/// `sigset_t`: 128 bytes in glibc and in musl.
#[repr(C)]
#[derive(Clone, Copy)]
struct SigSet([u64; 16]);

/// `siginfo_t`: 128 bytes. Only `si_code` is read, at byte offset 8 after
/// `si_signo` and `si_errno`.
#[repr(C)]
struct SigInfo([i32; 32]);

extern "C" {
    fn sigfillset(set: *mut SigSet) -> c_int;
    fn sigdelset(set: *mut SigSet, signal: c_int) -> c_int;
    fn sigprocmask(how: c_int, set: *const SigSet, old: *mut SigSet) -> c_int;
    fn sigwaitinfo(set: *const SigSet, info: *mut SigInfo) -> c_int;
    fn waitpid(pid: c_int, status: *mut c_int, options: c_int) -> c_int;
    fn kill(pid: c_int, signal: c_int) -> c_int;
    fn getpid() -> c_int;
    fn prctl(option: c_int, arg2: c_ulong, arg3: c_ulong, arg4: c_ulong, arg5: c_ulong) -> c_int;
}

// From the Linux UAPI headers; the numbers are ABI.
const SIG_BLOCK: c_int = 0;
const SIG_SETMASK: c_int = 2;
const SIGCHLD: c_int = 17;
const WNOHANG: c_int = 1;
const PR_SET_CHILD_SUBREAPER: c_int = 36;
const SI_KERNEL: i32 = 0x80;
/// Signals the kernel raises for a fault in this process itself. Blocking one
/// makes the kernel kill the process instead of reporting it.
const FAULTS: [c_int; 7] = [4, 5, 6, 7, 8, 11, 31]; // ILL TRAP ABRT BUS FPE SEGV SYS

/// The exit code a shell gives for a `waitpid` status.
pub fn exit_code(status: c_int) -> u8 {
    let signal = status & 0x7f;
    if signal == 0 {
        ((status >> 8) & 0xff) as u8
    } else {
        (128 + signal) as u8
    }
}

fn os_error(what: &str) -> String {
    format!("{what}: {}", std::io::Error::last_os_error())
}

/// Run `command` to its end as described in the module comment, and return
/// the exit code for this process.
pub fn run(mut command: Command) -> Result<u8, String> {
    // Blocked before the spawn, so no signal arrives between the two
    // unhandled.
    let mut blocked = SigSet([0; 16]);
    let mut inherited = SigSet([0; 16]);
    // SAFETY: each call gets a valid pointer to a sigset_t-sized buffer.
    unsafe {
        sigfillset(&mut blocked);
        for signal in FAULTS {
            sigdelset(&mut blocked, signal);
        }
        if sigprocmask(SIG_BLOCK, &blocked, &mut inherited) != 0 {
            return Err(os_error("blocking signals"));
        }
    }
    // Measured: the standard library's spawn keeps the parent's mask, so the
    // program would start with every signal blocked and a forwarded SIGTERM
    // would wait forever. The child restores the mask this process inherited.
    // SAFETY: sigprocmask is async-signal-safe, as pre_exec requires.
    unsafe {
        command.pre_exec(move || {
            if sigprocmask(SIG_SETMASK, &inherited, std::ptr::null_mut()) == 0 {
                Ok(())
            } else {
                Err(std::io::Error::last_os_error())
            }
        });
    }

    // Outside a PID namespace, orphans go to the real PID 1 unless this
    // process asks for them.
    // SAFETY: plain system calls with integer arguments.
    if unsafe { getpid() } != 1 && unsafe { prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) } != 0 {
        return Err(os_error("becoming a child subreaper"));
    }

    let child = command
        .spawn()
        .map_err(|error| format!("starting {:?}: {error}", command.get_program()))?;
    let main = child.id() as c_int;

    loop {
        let mut info = SigInfo([0; 32]);
        // SAFETY: both pointers are valid for the call.
        let signal = unsafe { sigwaitinfo(&blocked, &mut info) };
        if signal < 0 {
            // EINTR: a stop and continue of this process. Wait again.
            continue;
        }
        if signal != SIGCHLD {
            // A terminal's signals already reach the program, which shares
            // this process group; passing them on would deliver each twice.
            if info.0[2] != SI_KERNEL {
                // SAFETY: plain system call. A program that has just exited
                // is a zombie until reaped below, so the pid is still its.
                unsafe { kill(main, signal) };
            }
            continue;
        }
        // One SIGCHLD may stand for several children: reap until none is left.
        loop {
            let mut status: c_int = 0;
            // SAFETY: `status` is valid for the call.
            let pid = unsafe { waitpid(-1, &mut status, WNOHANG) };
            if pid <= 0 {
                break;
            }
            if pid == main {
                return Ok(exit_code(status));
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_exit_status_is_its_code() {
        assert_eq!(exit_code(3 << 8), 3);
        assert_eq!(exit_code(0), 0);
    }

    #[test]
    fn a_signal_is_128_plus_its_number() {
        assert_eq!(exit_code(9), 137);
        assert_eq!(exit_code(15 | 0x80), 143); // with the core-dump bit
    }
}
