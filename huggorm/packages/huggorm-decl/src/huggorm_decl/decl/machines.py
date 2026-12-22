"""
nix::Machine: ``nix/store/machines.hh``.

One machine of the ``builders`` setting: where a build may go, and what
that machine can build. ``Machine::parseConfig`` reads the setting.
"""

from huggorm_decl.decl.store_reference import StoreReference
from huggorm_dsl.declare import (
    F64,
    NIX_2_35,
    U64,
    Cxx,
    Local,
    Opt,
    Str,
    Vec,
    binding,
    header,
    local,
    needs,
    produced,
    reads,
    threading,
    wire_value,
)


@produced
@header(Local("nix/store/machines.hh"))
@binding(
    cxx="nix::Machine",
    # Every accessor reads memory the object already owns.
    threading="pool",
    blocking=False,
)
@wire_value()
class Machine:
    """One line of ``builders``, read. A value: eight columns and nothing
    behind them."""

    # WIRE ORDER: the columns, in the order the line gives them.

    def store_uri(self) -> Str:
        """Column 1, the store URL, rendered: ``ssh://`` stands in front of
        a bare host name."""
        Cxx("return self.storeUri.render();")

    @reads("systemTypes")
    def system_types(self) -> Vec[Str]:
        """Column 2, the systems it builds for, or the default systems."""

    if NIX_2_35:

        @reads("sshKey")
        def ssh_key(self) -> Opt[Str]:
            """Column 3, the SSH key file, or ``None`` for ``-`` or none."""
    else:

        def ssh_key(self) -> Opt[Str]:
            """Column 3, the SSH key file, or ``None`` for ``-`` or none.
            2.34 keeps no key as the empty path."""
            Cxx("""
                if (self.sshKey.empty())
                    return std::nullopt;
                return self.sshKey.string();
            """)

    def max_jobs(self) -> U64:
        """Column 4: how many builds it runs at once."""
        Cxx("return self.maxJobs;")

    def speed_factor(self) -> F64:
        """Column 5, a ``float`` in Nix: 0 reads as 1."""
        Cxx("return self.speedFactor;")

    @reads("supportedFeatures")
    def supported_features(self) -> Vec[Str]:
        """Column 6."""

    @reads("mandatoryFeatures")
    def mandatory_features(self) -> Vec[Str]:
        """Column 7."""

    @reads("sshPublicHostKey")
    def ssh_public_host_key(self) -> Str:
        """Column 8, the host key in Base64, as the line gives it."""

    @local
    def complete_store_reference(self) -> StoreReference:
        """The store URL with what the other columns add: the SSH key,
        the host key and the system features."""
        Cxx("return self.completeStoreReference();")

    if NIX_2_35:

        @staticmethod
        def _from_parts() -> Machine:
            """Rebuild one from the parts that crossed."""
            Cxx("""
                return nix::Machine{
                    store_uri,
                    {system_types.begin(), system_types.end()},
                    std::optional<std::filesystem::path>{ssh_key},
                    static_cast<unsigned int>(max_jobs),
                    static_cast<float>(speed_factor),
                    {supported_features.begin(), supported_features.end()},
                    {mandatory_features.begin(), mandatory_features.end()},
                    ssh_public_host_key};
            """)
    else:

        @staticmethod
        def _from_parts() -> Machine:
            """Rebuild one from the parts that crossed."""
            Cxx("""
                return nix::Machine{
                    store_uri,
                    {system_types.begin(), system_types.end()},
                    ssh_key.value_or(""),
                    static_cast<unsigned int>(max_jobs),
                    static_cast<float>(speed_factor),
                    {supported_features.begin(), supported_features.end()},
                    {mandatory_features.begin(), mandatory_features.end()},
                    ssh_public_host_key};
            """)


@needs(Local("nix/store/machines.hh"))
@threading("pool")
def parse_machines(default_systems: Vec[Str], config: Str) -> Vec[Machine]:
    """Read *config* as ``Machine::parseConfig`` reads the ``builders``
    setting: one machine per line or ``;``, ``#`` comments, and ``@<file>``
    for the lines of a file. *default_systems* stands in for a missing
    column 2. Raises ``FormatError`` or :exc:`UsageError` in Nix's words."""
    Cxx("return nix::Machine::parseConfig({default_systems.begin(), default_systems.end()}, config);")
