"""Ask a build backend what more it needs, through PEP 517's `get_requires_for_build_*`.

**The answer exists only once the backend is built**, so the planner that asks
runs after the backend environment, and takes that environment as an input
(nixidae/nixidae#847). It runs the target's interpreter, as the build node
does, in the unpacked project, in a venv of the backend's nodes that
`scripts/make-venv.py` makes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from packaging.requirements import Requirement

MAKE_VENV = Path(__file__).parent / "scripts" / "make-venv.py"

#: Run under the target's interpreter, which may hold no `packaging`, so the
#: answer travels back as JSON text and is parsed here. `backend-path` goes
#: first, as `scripts/build-sdist.sh` puts it.
HOOK = """
import importlib, json, sys, tomllib
from pathlib import Path

hook, name, settings = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
declaration = Path("pyproject.toml")
table = tomllib.loads(declaration.read_text()) if declaration.exists() else {}
for entry in reversed(table.get("build-system", {}).get("backend-path", [])):
    path = (Path.cwd() / entry).resolve()
    if not path.is_relative_to(Path.cwd()):
        raise RuntimeError(f"backend-path names {entry!r}, which leaves the project")
    sys.path.insert(0, str(path))
module, _, attribute = name.partition(":")
backend = importlib.import_module(module)
if attribute:
    backend = getattr(backend, attribute)
function = getattr(backend, "get_requires_for_build_" + hook, None)
print("\\n" + json.dumps(list(function(settings)) if function else []))
"""


def unpack(archive: str, into: Path) -> Path:
    """Unpack a source distribution, and return its one top directory."""
    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as zip_file:
            zip_file.extractall(into)
    else:
        with tarfile.open(archive) as tar_file:
            tar_file.extractall(into, filter="data")
    tops = list(into.iterdir())
    if len(tops) != 1 or not tops[0].is_dir():
        raise RuntimeError(f"{archive} holds {len(tops)} entries at its top, and an sdist holds one directory")
    return tops[0]


def sites_of(manifest: str) -> list[str]:
    """The sites that the root of a `backend` planner names, in order."""
    return [site for site in Path(manifest).read_text().strip().split(":") if site]


def writable(source: str, into: Path) -> Path:
    """The project of `source`: a source distribution unpacked, or a tree copied.

    The copy has to be writable: setuptools' hook runs `egg_info`, which
    writes into the project, and a tree in the store is read only. A link
    stays a link: its target may be outside the sandbox.
    """
    if not Path(source).is_dir():
        return unpack(source, into)
    tree = into / "tree"
    shutil.copytree(source, tree, symlinks=True)
    for path in [tree, *tree.rglob("*")]:
        if not path.is_symlink():
            path.chmod(path.stat().st_mode | 0o200)
    return tree


def requires_for_build(
    *,
    hook: str,
    python: str,
    source: str,
    subdirectory: str,
    backend: str,
    sites: list[str],
    config_settings: str | None,
    path: str = "",
    env: dict[str, str] | None = None,
) -> list[Requirement]:
    """What `get_requires_for_build_<hook>` of `backend` returns for `source`.

    `source` is a source distribution, or the tree of a local project.

    A backend that defines no such hook needs nothing more, which PEP 517 says
    is the same as an empty list.
    """
    with tempfile.TemporaryDirectory() as scratch:
        project = writable(source, Path(scratch) / "src") / subdirectory
        venv = Path(scratch) / "backend"
        subprocess.run([python, str(MAKE_VENV), str(venv), ":".join(sites)], check=True)
        result = subprocess.run(
            [str(venv / "bin" / "python"), "-c", HOOK, hook, backend, config_settings or "null"],
            cwd=project,
            env=(env or {}) | {"PATH": f"{venv / 'bin'}:{path}", "HOME": scratch, "TMPDIR": scratch},
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise RuntimeError(f"{Path(source).name}: get_requires_for_build_{hook} of {backend} failed\n{result.stderr}")
    return [Requirement(text) for text in json.loads(result.stdout.splitlines()[-1])]
