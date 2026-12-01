"""What an image tarball holds, read on the host before it is loaded.

`vivarium load` and `load_images` check after the import that each name
the tarball gives is in the node's runtime, and report them; so both
read the names here, from the tarball's own index, not from the
runtime's output. They also skip an image the runtime already holds
with the same ID: a 1.1 GB nixkube image took 13.8 s to import again.
"""

from __future__ import annotations

import json
import re
import tarfile
from collections.abc import Mapping
from pathlib import Path
from typing import Final

STORE: Final = Path("/nix/store")
HEX: Final = re.compile(r"[0-9a-f]{64}")
DOCKER_HUB: Final = "docker.io"
# The two annotations an OCI archive names its images by: OCI's own, and
# the one `ctr images export` and nerdctl write.
REF_ANNOTATIONS: Final = ("io.containerd.image.name", "org.opencontainers.image.ref.name")


class ImageError(ValueError):
    pass


def image_refs(tarball: Path) -> list[str]:
    """The image names a `docker save` or OCI archive gives, gzipped or
    not, normalized as the runtime lists them. Raises ImageError for a
    tarball that names none: an image without a name cannot be asked for."""
    return sorted(image_ids(tarball))


def image_ids(tarball: Path) -> dict[str, str | None]:
    """Each normalized name `image_refs` gives, to its image's ID: the
    config digest's hex, which a CRI runtime lists as the image's id.
    None where the archive does not say, as for a nested OCI index."""
    try:
        with tarfile.open(tarball, "r:*") as archive:
            names = set(archive.getnames())
            if "manifest.json" in names:
                found = _docker(archive)
            elif "index.json" in names:
                found = _oci(archive, names)
            else:
                raise ImageError(f"{tarball} is no image archive: neither manifest.json nor index.json")
    except (tarfile.TarError, OSError, json.JSONDecodeError) as error:
        raise ImageError(f"{tarball}: {error}") from error
    if not found:
        raise ImageError(f"{tarball} names no image: tag it (`docker save NAME:TAG`, or `name`/`tag` in dockerTools)")
    return {normalized(ref): ident for ref, ident in found}


def _read(archive: tarfile.TarFile, name: str) -> object:
    member = archive.extractfile(name)
    if member is None:
        raise ImageError(f"{name} is not a file in the archive")
    return json.load(member)


def _hex(digest: object) -> str | None:
    """The hex of a `sha256:` digest or of a blob's file name, as
    `docker save` (`<hex>.json`) and the OCI layout (`blobs/sha256/<hex>`)
    name a config."""
    if not isinstance(digest, str):
        return None
    tail = digest.removeprefix("sha256:").rsplit("/", 1)[-1].removesuffix(".json")
    return tail if HEX.fullmatch(tail) else None


def _docker(archive: tarfile.TarFile) -> list[tuple[str, str | None]]:
    manifest = _read(archive, "manifest.json")
    if not isinstance(manifest, list):
        raise ImageError("manifest.json is not a list")
    return [
        (str(tag), _hex(entry.get("Config")))
        for entry in manifest
        if isinstance(entry, dict)
        for tag in entry.get("RepoTags") or []
    ]


def _oci(archive: tarfile.TarFile, names: set[str]) -> list[tuple[str, str | None]]:
    index = _read(archive, "index.json")
    if not isinstance(index, dict):
        raise ImageError("index.json is not an object")
    found: list[tuple[str, str | None]] = []
    for manifest in index.get("manifests") or []:
        annotations = manifest.get("annotations") if isinstance(manifest, dict) else None
        if not isinstance(annotations, dict):
            continue
        ref = next((annotations[key] for key in REF_ANNOTATIONS if key in annotations), None)
        if ref is not None:
            found.append((str(ref), _oci_config(archive, names, manifest.get("digest"))))
    return found


def _oci_config(archive: tarfile.TarFile, names: set[str], digest: object) -> str | None:
    blob = _hex(digest)
    if blob is None or f"blobs/sha256/{blob}" not in names:
        return None
    body = _read(archive, f"blobs/sha256/{blob}")
    config = body.get("config") if isinstance(body, dict) else None
    return _hex(config.get("digest")) if isinstance(config, dict) else None


def held_images(listing: str) -> dict[str, str]:
    """Each name a node's runtime holds, to its image's ID, from
    `crictl images -o json`. containerd lists an id as `sha256:<hex>`."""
    held: dict[str, str] = {}
    for image in json.loads(listing).get("images") or []:
        ident = _hex(image.get("id"))
        if ident is not None:
            held.update(dict.fromkeys(image.get("repoTags") or [], ident))
    return held


def already_held(images: Mapping[str, str | None], held: Mapping[str, str]) -> bool:
    """Whether the runtime holds every image under each of its names with
    the same ID. An unknown ID is never held: a rebuild under the same tag
    has to replace the old image."""
    return all(
        ident is not None and any(held.get(name) == ident for name in listed_as(ref)) for ref, ident in images.items()
    )


def normalized(ref: str) -> str:
    """*ref* as containerd lists it: `busybox:1` is
    `docker.io/library/busybox:1`. A first part with a dot or a port, or
    `localhost`, is a registry and stays."""
    first, _, rest = ref.partition("/")
    if rest and ("." in first or ":" in first or first == "localhost"):
        return ref
    if not rest:
        return f"{DOCKER_HUB}/library/{ref}"
    return f"{DOCKER_HUB}/{ref}"


def listed_as(ref: str) -> set[str]:
    """The names a runtime may list the normalized *ref* by: containerd
    keeps it; podman (CRI-O) puts an image without a registry under
    `localhost/`."""
    return {ref, f"localhost/{ref.removeprefix(f'{DOCKER_HUB}/library/').removeprefix(f'{DOCKER_HUB}/')}"}


def latest(ref: str) -> bool:
    """Whether *ref* is `:latest`, or untagged: kubelet's default pull
    policy for it is Always, and a pull of a loaded image finds nothing."""
    name = ref.rsplit("/", 1)[-1]
    return "@" not in name and (":" not in name or name.endswith(":latest"))


def store_path(path: Path) -> Path | None:
    """The store path *path* is in, or None for a file outside the store."""
    if len(path.parts) > len(STORE.parts) and path.parts[: len(STORE.parts)] == STORE.parts:
        return Path(*path.parts[: len(STORE.parts) + 1])
    return None
