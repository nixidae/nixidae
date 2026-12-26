"""`scripts/make-venv.py`: the interpreter that a program of an environment runs."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).parents[2] / "src/pydd/python/scripts/make-venv.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("make_venv", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("interpreter", "rewritten"),
    [("python3.14", True), ("python3.13t", True), ("pypy3.11", True), ("bash", False)],
)
def test_a_python_program_runs_the_environments_interpreter(interpreter: str, rewritten: bool, tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_text(f"#!/nix/store/x/bin/{interpreter}\nbody\n")
    target = tmp_path / "target"

    load().link_script(source, target, b"/env/bin/python")

    assert target.is_symlink() is not rewritten
    first = "#!/env/bin/python" if rewritten else f"#!/nix/store/x/bin/{interpreter}"
    assert target.read_text() == f"{first}\nbody\n"
