import sys

import huggorm

huggorm.enable_experimental_feature("flakes")
state = huggorm.EvalState(huggorm.Store("dummy://?read-only=false"))

ref = huggorm.parse_flake_ref(sys.argv[1])
outputs = state.call_flake(state.lock_flake(ref, write_lock_file=False))
print(outputs.get("answer").integer())
