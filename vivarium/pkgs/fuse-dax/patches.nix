/**
  The two DAX fixes of `package.nix`, for one kernel version. Each patch
  starts with its reason. Linux 7.4 has a part of the first, and renames
  what the second changes.

  # Type

  ```
  patches :: String -> [ Path ]
  ```
*/
{ lib, version }:
if lib.versionAtLeast version "7.4" then
  [
    ./7.4-0001-fuse-do-not-invalidate-a-DAX-inode-s-mappings-on-an-attribute-change.patch
    ./7.4-0002-fuse-unmap-again-while-waiting-to-reclaim-a-DAX-range.patch
  ]
else
  [
    ./0001-fuse-do-not-invalidate-a-DAX-inode-s-mappings-on-open.patch
    ./0002-fuse-unmap-again-while-waiting-to-reclaim-a-DAX-range.patch
  ]
