"""
nix::FlakeRef: ``nix/flake/flakeref.hh``.

What ``github:NixOS/nixpkgs/nixos-unstable`` or ``./.`` means before
anything is fetched: an input for a fetcher, and the subdirectory of
the flake inside it.

A VALUE. Nix 2.34's :class:`Input` keeps no pointer to the settings it was
parsed with, so a reference outlives them and crosses as a copy. Its
one part is its attributes: ``toAttrs`` writes the subdirectory as
``dir``, and ``fromAttrs`` reads it back.
"""

from huggorm_decl.decl.registry import Attr
from huggorm_dsl.declare import (
    Cxx,
    Local,
    Map,
    Opt,
    Path,
    Str,
    binding,
    blocks,
    header,
    local,
    needs,
    produced,
    reads,
    threading,
    wire_value,
)


@produced
@header(Local("nix/flake/flakeref.hh"))
@binding(
    cxx="nix::FlakeRef",
    # Every accessor reads what the object holds.
    threading="pool",
    blocking=False,
)
@wire_value(
    fields=("to_attrs",),
    # `operator==` is defaulted upstream. There is an `operator<` and
    # no `<=>`, so the binding declares no ordering.
    compare="cxx",
    text="to_string",
)
class FlakeRef:
    """A flake reference, parsed.

    Produced, not constructed: a constructor takes the parts that
    cross the wire, and a URL is not one of them."""

    @local
    def to_string(self) -> Str:
        """The reference as a URL, as ``nix flake metadata`` prints it."""
        # A call, not the member: Determinate Nix adds a defaulted
        # `abbreviate`, which a member pointer would make a parameter.
        Cxx("return self.to_string();")

    @local
    @reads("subdir")
    def subdir(self) -> Str:
        """The flake's directory inside the input, empty at the top."""

    def to_attrs(self) -> Map[Str, Attr]:
        """The input's attributes, with the subdirectory as ``dir``."""
        Cxx("return self.toAttrs();")

    @local
    def source_path(self) -> Opt[Path]:
        """The top of the input on this machine, without the subdirectory,
        or None for an input that is not on this machine. What ``nix fmt``
        sets ``PRJ_ROOT`` to."""
        Cxx("return self.input.getSourcePath();")

    @local
    def lock_file_path(self) -> Opt[Path]:
        """Where ``lockFlake`` writes this flake's ``flake.lock``, or None for
        a flake that is not on this machine, which it never writes.

        ``lockFlake``'s own two lines, from the top reference."""
        Cxx("""
            auto source = self.input.getSourcePath();
            if (!source)
                return std::nullopt;
            return *source / ((self.subdir == "" ? "" : self.subdir + "/") + "flake.lock");
        """)

    @staticmethod
    @needs(
        Local("huggorm_decl/cpp/call_settings.hpp"),
        Local("huggorm_decl/cpp/flakeref.hpp"),
        Local("nix/fetchers/fetch-settings.hh"),
    )
    def _from_parts() -> FlakeRef:
        """Rebuild one from its attributes, with the process's fetcher
        settings: the attributes already say everything a setting would
        decide at parse time."""
        Cxx("""
            auto fetch = huggorm::call_settings<nix::fetchers::Settings>({});
            return huggorm::flake_ref_from_attrs(*fetch, to_attrs);
        """)


@needs(
    Local("huggorm_decl/cpp/call_settings.hpp"),
    Local("huggorm_decl/cpp/flakeref.hpp"),
    Local("nix/fetchers/fetch-settings.hh"),
    Local("nix/flake/flakeref.hh"),
)
@threading("pool")
@blocks
def parse_flake_ref(url: Str, base: Opt[Str] = None) -> FlakeRef:
    """Parse *url* as ``nix`` parses a flake reference.

    *base* is the directory a relative path names from, None for the
    working directory. Without one a git working tree parses as ``path:``
    rather than ``git+file:``, and ``./x`` does not parse at all. A path
    reference looks for ``.git`` upward, so this reads the filesystem.

    No fetcher setting a caller passes takes part: a Nix whose parser
    takes settings gets the process's. Nix requires the ``flakes``
    feature, and so does this."""
    Cxx("""
        auto fetch = huggorm::call_settings<nix::fetchers::Settings>({});
        auto dir = base ? std::filesystem::path(*base) : std::filesystem::current_path();
        return huggorm::flake_ref_of(*fetch, url, dir);
    """)
