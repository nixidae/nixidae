"""Determinate Nix's parallel evaluator beside a thread that reads the same values.

`builtins.parallel` hands a list's thunks to evaluator threads, and the
calling thread goes on to walk the same list. It reads each value before
it claims it, while an evaluator thread may be finishing that value.
Determinate Nix 3.24.0 read the second word of such a value with no
synchronisation, in `force()` and in `Value::determinePos`, and the TSAN
lanes report it (nixidae/nixidae#1794). Every lane checks the answer.

Short lists and many rounds, not one long list: the read races only
with a thread that claims the same value at the same moment, and every
thread starts at the front of a fresh list. Measured on the unpatched
determinate-tsan lane: a report in 4 of 5 runs, each under 5 seconds.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from huggorm_dsl.declare import DETERMINATE

THREADS = "8"
ELEMENTS = 200
ROUNDS = 200


@pytest.fixture
def crowded_state() -> Any:
    """A Determinate Nix state with eight evaluator threads.

    `parallel_state`'s two threads rarely meet the calling thread on one
    value. The settings are put back at once, as there."""
    from huggorm_bindings import EvalState, Store, get_setting, set_setting

    saved = {name: get_setting(name) for name in ("eval-cores", "experimental-features")}
    set_setting("eval-cores", THREADS)
    set_setting("extra-experimental-features", "parallel-eval")
    try:
        return EvalState(Store("dummy://"))
    finally:
        for name, value in saved.items():
            assert value is not None
            set_setting(name, value)


@pytest.mark.skipif(not DETERMINATE, reason="parallel evaluation is Determinate Nix's")
def test_the_calling_thread_reads_values_parallel_threads_are_finishing(crowded_state: Any) -> None:
    for round_ in range(ROUNDS):
        got = crowded_state.eval_expr(
            f"let l = builtins.genList (i: {{ x = i + {round_}; }}) {ELEMENTS};"
            " in builtins.deepSeq (builtins.parallel l l) (map (e: e.x) l)"
        ).to_json()
        assert json.loads(got) == [i + round_ for i in range(ELEMENTS)]
