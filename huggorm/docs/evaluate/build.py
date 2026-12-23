import tempfile

import huggorm

store = huggorm.Store(tempfile.mkdtemp())
state = huggorm.EvalState(store)

note = state.eval_expr("""
  derivation {
    name = "note";
    system = builtins.currentSystem;
    builder = "/bin/sh";
    args = [ "-c" "echo built > $out" ];
  }
""")

print(note.drv_path())
out = note.realise_string()
print(out)
with open(store.real_path(store.to_store_path(out).path())) as built:
    print(built.read())
