"""What a guest call raises, apart from `machine`: the function groups under
`guest` raise these too, and `machine` imports the groups."""

from __future__ import annotations


class MachineError(Exception):
    """A guest failed to boot, or a command in it did not do as told."""


class GuestTimeout(MachineError):
    """A command or agent call ran past its own timeout in the guest. The
    guest killed it, and still answers."""
