"""The parts of a store path, by position: ``/nix/store/<hash>-<name>/...``."""

from __future__ import annotations


def store_root(path: str) -> str:
    """The store path that holds *path*."""
    return "/".join(path.split("/")[:4])


def store_base_name(path: str) -> str:
    """``<hash>-<name>`` of the store path that holds *path*. A context element of Nix names a store path by it."""
    return path.split("/")[3]
