#pragma once

/**
 * A new file to download into, refused when one is there.
 *
 * Nix 2.37 returns `openNewFileForWrite`'s failure as a `Result`, which
 * `nix/util/result.hh` declares; earlier Nix returns an invalid
 * descriptor and leaves `errno`. The header is the test.
 */

#include <filesystem>

#include "nix/util/file-system.hh"
#include "nix/util/fmt.hh"

#if __has_include("nix/util/result.hh")
#  include "nix/util/result.hh"
#  define HUGGORM_OPEN_RESULT 1
#endif

namespace huggorm {

/** `path`, created with `mode` and open for write. Raises as `prefetchFile` does when it cannot. */
inline nix::AutoCloseFD open_new_file(const std::filesystem::path & path, mode_t mode)
{
#ifdef HUGGORM_OPEN_RESULT
    return nix::valueOr(
        nix::openNewFileForWrite(path, mode, {.truncateExisting = false}),
        NIX_THROW_NATIVE_SYS_ERROR_HANDLER("creating temporary file %s", nix::PathFmt(path)));
#else
    auto fd = nix::openNewFileForWrite(path, mode, {.truncateExisting = false});
    if (!fd)
        throw nix::SysError("creating temporary file %s", nix::PathFmt(path));
    return fd;
#endif
}

}  // namespace huggorm
