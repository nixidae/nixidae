//! What the copied libkrun modules name from libkrun's `utils` crate.
//!
//! libkrun maps DAX windows by sending these to its VMM. This server offers
//! no DAX window, so it never sends one: `map_sender` and `shm_region` are
//! always `None`.

pub mod worker_message {
    #[allow(dead_code)]
    #[derive(Debug)]
    pub enum WorkerMessage {
        GpuAddMapping(crossbeam_channel::Sender<bool>, u64, u64, u64),
        GpuRemoveMapping(crossbeam_channel::Sender<bool>, u64, u64),
    }
}

/// `vmm_sys_util::tempdir`, which libkrun's tests use.
#[cfg(test)]
pub mod tempdir {
    use std::ffi::{CString, OsStr};
    use std::os::unix::ffi::OsStrExt;
    use std::path::{Path, PathBuf};
    use std::{env, fs, io};

    pub struct TempDir(PathBuf);

    impl TempDir {
        pub fn new() -> io::Result<Self> {
            let template = env::temp_dir().join("darwin-virtiofsd-XXXXXX");
            let template = CString::new(template.as_os_str().as_bytes())?.into_raw();
            // Safe because mkdtemp writes in the template's own bytes, which CString owns again.
            let (made, path) = unsafe {
                let made = !libc::mkdtemp(template).is_null();
                (made, CString::from_raw(template))
            };
            if !made {
                return Err(io::Error::last_os_error());
            }
            Ok(Self(PathBuf::from(OsStr::from_bytes(path.as_bytes()))))
        }

        pub fn as_path(&self) -> &Path {
            &self.0
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
}
