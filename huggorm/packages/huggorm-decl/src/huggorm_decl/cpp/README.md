# The hand-written C++

These headers hold what a declaration cannot say. Most have the name of
the declaration that uses them: `store.hpp` is for `decl/store.py`. The
others hold what several declarations share, such as `errors.hpp`,
`gc.hpp` and `strings.hpp`.

A helper belongs here when the call is not a binding:

- **A decision.** `position_file` in `error_info.hpp` answers the file of
  a position, or the name that Nix gives to a string or to stdin. What to
  answer is a choice, and a choice is not a binding.
- **A lifetime that the binding cannot own.** `NativeError`
  (`error_info.hpp`) copies the `ErrorInfo` and not the thrown exception.
  An `EvalBaseError` holds a reference to its `EvalState`, and the Python
  value can outlive the state.
- **An order of initialisation.** libstore aborts the process when a call
  comes before `initLibStore`. So `init_libstore` (`libstore.hpp`) runs at
  import.

A free function reaches a helper with `@binds`. A method reaches one with
a `Cxx(...)` in its body. The build counts both: its log gives the lines
of each header and the number of `Cxx` bodies for each module.

A helper does not belong here when the emitter can derive it. nanobind
casts a method pointer, a lambda over a parameter and a container, and the
emitter writes the comparisons of a value. A hand-written version is a
second answer to the same question.
