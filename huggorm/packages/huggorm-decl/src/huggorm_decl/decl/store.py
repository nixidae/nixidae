"""
The real nix::Store (nixidae/nixidae#552).

Abstract in C++, and its implementation is chosen by a URI, so the
binding is constructed through openStore rather than a constructor.
"dummy://" is an in-memory store and needs nothing on disk, which is
what makes this testable in a build sandbox.
"""

# Declarations this one names. A declaration names another
# declaration's type by importing it, and the reader follows the
# import - nothing here runs, so this costs a parse.
from huggorm_decl.decl.build_result import KeyedBuildResult
from huggorm_decl.decl.content_address import ContentAddress
from huggorm_decl.decl.derivation import BasicDerivation, Derivation
from huggorm_decl.decl.derived_path import DerivedPath
from huggorm_decl.decl.gc import GCOptions, GCResults
from huggorm_decl.decl.hash import Hash
from huggorm_decl.decl.nar_info import NarInfo
from huggorm_decl.decl.path import StorePath
from huggorm_decl.decl.pathinfo import PathInfo
from huggorm_decl.decl.realisation import DrvOutput, Realisation
from huggorm_decl.decl.serialise import Sink, Source
from huggorm_decl.decl.signature import Signature
from huggorm_decl.decl.source_accessor import SourceAccessor
from huggorm_decl.decl.words import (
    BuildMode,
    ContentAddressMethod,
    FileSerialisationMethod,
    GCAction,
    HashAlgorithm,
    TrustedFlag,
)
from huggorm_dsl.declare import (
    I64,
    NIX_2_36,
    U64,
    Bint,
    Bytes,
    Cxx,
    Local,
    Map,
    Opt,
    Path,
    Std,
    Str,
    StrView,
    Vec,
    abstract,
    binding,
    binds,
    blocks,
    constructs,
    cxx_name,
    header,
    instant,
    needs,
    produced,
    reads,
    startup,
    wire_value,
)


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class GcRoot:
    """One root the collector keeps, and the store path it keeps.

    One record per link. Upstream maps each store path to the set of
    links that root it, and several links can root one path."""

    def link(self) -> Str:
        """The root: a symlink, or the process file that holds the
        path, or a name in braces such as ``{temp:PID}``, ``{lsof}`` or
        ``{censored}``."""

    def path(self) -> StorePath:
        """The store path the root keeps alive."""


@produced
@binding(threading="pool", blocking=False)
@wire_value()
class StoreLocation:
    """Where one file sits: which store path holds it, and where
    inside.

    What :meth:`Store.to_store_path` answers. A store path names an OBJECT,
    and a file inside that object is not one - so the answer is a pair
    and both halves are needed to reach the file again.

    A VALUE, like PathInfo, and produced rather than constructed: it
    is the result of a split that only a store can perform, because
    only a store knows its own directory."""

    def path(self) -> StorePath:
        """The store path that holds the file."""

    def sub_path(self) -> Str:
        """Where the file sits inside it, leading slash included:
        ``/bin/python3``.

        Empty when the path given WAS the store path. That is a real
        answer rather than a gap - there is nothing below it."""


@produced
@header(Local("nix/store/store-api.hh"))
@binding(
    cxx="nix::MissingPaths",
    # Five members the object already owns.
    threading="pool",
    blocking=False,
)
@wire_value()
class MissingPaths:
    """What a build would have to do, without doing any of it.

    The answer to "what is missing", which is the question a caller
    asks before deciding whether to build at all: how much would be
    fetched, how much would be built here, and how much this store
    cannot account for.

    A VALUE, and the honest kind: it is a snapshot of what the store
    believed when it was asked, so nothing about it can go stale in a
    way a caller could act on without asking again.
    """

    @reads("willBuild")
    def will_build(self) -> Vec[StorePath]:
        """The derivations that would be BUILT here.

        Sorted, because Nix keeps them in a set and the order is that
        set's."""

    @reads("willSubstitute")
    def will_substitute(self) -> Vec[StorePath]:
        """The outputs that would be FETCHED from a substituter."""

    @reads("unknown")
    def unknown(self) -> Vec[StorePath]:
        """The paths this store cannot account for at all.

        Neither buildable nor substitutable from here - usually a
        derivation this store does not have."""

    @reads("downloadSize")
    def download_size(self) -> U64:
        """Bytes that would come over the network, compressed.

        What a substituter would send, not what lands on disk."""

    @reads("narSize")
    def nar_size(self) -> U64:
        """Bytes the substituted paths take once unpacked."""


# The C++ FACT, and it could not be stated until 061 split it from
# "Python may not construct one". nix::Store has pure virtuals -
# every store this hands back is really a LocalStore or a
# UDSRemoteStore - and it is still opened by `Store(uri)`, because
# openStore answers the abstractness with a concrete subclass.
@abstract
@header(Local("nix/store/store-api.hh"))
@binding(
    cxx="nix::Store",
    # openStore hands back a ref<Store>, which is a shared_ptr that
    # cannot be null. Python keeps a share, so a store stays open for
    # as long as the object naming it does.
    holder="shared_ptr",
    # A store carries its own locking, so any pool thread will do.
    threading="pool",
    # It talks to a daemon or a database. Every call can wait.
    blocking=True,
)
class Store:
    """A real nix::Store, opened from a URI.

    ``Store("dummy://")`` is in-memory. ``Store()`` is the store Nix's own
    ``store`` setting names, as the ``nix`` command opens it."""

    # PROSE only, and the reader enforces that. `@constructs(Store)`
    # below makes `open_store` what builds one, so `open_store`
    # owns the signature - its parameters and its defaults are what a
    # caller passes to `Store(...)`. Declaring them here too is how
    # the `uri="auto"` default died: two statements of one signature,
    # and the emitter read the one without the default.
    #
    # Written anyway, because this is where a caller looks: they call
    # `Store(...)`, not `open_store(...)`, and the docstring belongs
    # under the name they type.
    def __init__(self) -> None:
        """Open a store from a URI.

        Not a C++ constructor. nix::Store is abstract and its
        implementation is chosen by the URI, so :func:`open_store` is the
        factory that makes one, marked ``@constructs(Store)``."""

    # Reads a string the config already holds. Releasing the GIL
    # around it would cost two thread-state transitions to save
    # nothing.
    @instant
    def get_uri(self) -> Str:
        """How this store describes itself.

        For logging only, upstream is explicit about that: it does
        not round-trip as a store reference and it is not a cache
        key.

        The config's ``getHumanReadableURI``."""
        # 2.34 moved getUri() onto the config. Store reaches its config
        # by reference, so this reads through the member rather than
        # declaring the whole config type for one string.
        Cxx("return self.config.getHumanReadableURI();")

    @needs(Local("nix/store/local-fs-store.hh"))
    @instant
    def reference(self) -> Str:
        """The store reference, with its parameters, as a URI.

        Unlike :meth:`get_uri`, this round-trips: ``Store(s.reference())``
        opens a store configured the same way."""
        # `getReference` renders the settings a URI gave. A store opened by
        # its path has that path as the default of `root`, so Nix leaves it
        # out, and `local` alone names the host's store (nixidae/nixidae#2069).
        # `local://?root=` is what Nix renders for a root that a URI gave.
        Cxx("""
            auto reference = self.config.getReference();
            auto * fs = dynamic_cast<const nix::LocalFSStoreConfig *>(&self.config);
            if (fs != nullptr && fs->rootDir.get()) {
                reference.params.insert({"root", std::filesystem::path(*fs->rootDir.get()).string()});
                if (std::holds_alternative<nix::StoreReference::Local>(reference.variant))
                    reference.variant = nix::StoreReference::Specified{.scheme = "local"};
            }
            return reference.render();
        """)

    @instant
    def store_dir(self) -> Str:
        """The directory this store's paths live under, such as
        ``/nix/store``. A chroot store keeps the logical one here."""
        Cxx("return self.config.storeDir_;")

    @needs(Local("nix/store/remote-store.hh"))
    def close(self) -> None:
        """Shut down this store's daemon connections now.

        Nothing else here closes a store: it ends when the last
        reference goes. A remote store keeps a pool of connections
        until then, and a caller that is done with it releases them
        here. Any other store has nothing to close."""
        Cxx("""
            if (auto * remote = dynamic_cast<nix::RemoteStore *>(&self))
                remote->shutdownConnections();
        """)

    @needs(Local("nix/store/remote-store.hh"))
    def is_remote_store(self) -> Bint:
        """Whether this store is a client of a Nix daemon: ``ssh-ng://``,
        ``unix://``, ``daemon``.

        Such a store sends its substituter questions to the daemon, so
        :meth:`query_missing` and :meth:`query_substitutable_paths` answer
        with the daemon's substituters. Every other store answers them with
        this process's own ``substituters`` setting: an empty ``file://`` cache
        calls a path missing from it substitutable when cache.nixos.org
        holds it."""
        Cxx("return dynamic_cast<nix::RemoteStore *>(&self) != nullptr;")

    @cxx_name("isValidPath")
    def is_valid_path(self, path: StorePath) -> Bint:
        """Whether the store has that path."""

    # The first declared methods that take a VOCABULARY. A member IS
    # the string libstore parses, so it crosses as one and nothing
    # here translates - which is why the words are declared rather
    # than bound.
    @needs(Local("nix/util/serialise.hh"), Local("nix/util/archive.hh"))
    def add_to_store(
        self,
        name: Str,
        data: Bytes,
        method: ContentAddressMethod = ContentAddressMethod.NAR,
        hash_algo: HashAlgorithm = HashAlgorithm.SHA256,
        references: Opt[Vec[StorePath]] = None,
    ) -> StorePath:
        """Add one file's contents to the store, and name the result.

        *data* is a regular file's CONTENTS - bytes, not text, because
        a store holds files and the hash that names the path is a hash
        of exactly these bytes.

        *method* and *hash_algo* are Nix's own words, parsed by Nix.
        They are StrEnums, so a member IS the string and a plain
        "flat" is the same call - the types exist so an editor offers
        the options. A word libstore does not know still raises with
        libstore's message rather than being corrected here, and one
        it knows but has gated says so instead: ``git`` and ``blake3`` are
        experimental features, and "disabled" is a different answer
        from "unknown".

        Both defaults are libstore's own, read off addToStoreFromDump:
        ``hashMethod = NixArchive`` and ``hashAlgo = SHA256``. They are not
        a judgement made here, so a caller who omits them gets what Nix
        itself would have done - which is also what ``nix-store --add``
        does.

        The method says how the hash that names the path is computed.
        The binding takes a file's contents and sends them as the dump
        that method needs: flat for ``flat`` and ``text``, a one-file NAR
        for ``nar`` and ``git``, which is the only pairing a daemon takes.

        *references* is what the added path POINTS AT. Nix is told
        them; it does not scan an added path for them, so a path that
        mentions another and does not declare it is a broken closure
        the store will happily hold. None and an empty list mean the
        same thing, which is what lets the wire carry absence as a
        repeated field with nothing in it."""
        Cxx("""
            std::string contents(data.c_str(), data.size());
            // RemoteStore::addToStoreFromDump takes only the dump its method
            // names: flat for flat and text, a NAR for NAR and git
            // (remote-store.cc:414 of 2.34). A flat dump with a NAR hash
            // failed on every daemon (nixidae/nixidae#1289).
            auto dumpMethod = nix::FileSerialisationMethod::Flat;
            if (method.getFileIngestionMethod() != nix::FileIngestionMethod::Flat) {
                nix::StringSink nar;
                nix::dumpString(contents, nar);
                contents = std::move(nar.s);
                dumpMethod = nix::FileSerialisationMethod::NixArchive;
            }
            // An lvalue, so the string_view inside cannot dangle - which is
            // the case StringSource deletes its rvalue constructor to stop.
            nix::StringSource dump{contents};
            return self.addToStoreFromDump(
                dump,
                name,
                dumpMethod,
                method,
                hash_algo,
                as_set<nix::StorePathSet>(references));
        """)

    @needs(Local("nix/util/source-accessor.hh"))
    def add_path_to_store(
        self,
        name: Str,
        path: Str,
        method: ContentAddressMethod = ContentAddressMethod.NAR,
        hash_algo: HashAlgorithm = HashAlgorithm.SHA256,
        references: Opt[Vec[StorePath]] = None,
    ) -> StorePath:
        """Add a file or a directory from the filesystem to the store.

        The other half of :meth:`add_to_store`. That one takes a regular
        file's contents; this one takes a path and reads it, which is
        the only way to add a DIRECTORY - a directory has no contents
        to hand over as bytes, and ``nar`` is the only method that can
        describe one.

        *path* names a file on the filesystem THE STORE READS. In
        process that is this machine. Over RPC it is the server's, and
        no client path is sent: the argument crosses as the string it
        is, and libstore opens it on the far side. That is libstore's
        own meaning, not a limit added here - :meth:`add_to_store` is the
        call that carries bytes across.

        The defaults are libstore's, read off this overload of
        ``addToStore``: ``nar`` and ``sha256``, the same pair ``nix-store --add``
        uses.

        A missing path fails with libstore's message. This body
        canonicalises weakly, which upstream asks for and which does
        not require the path to exist - so the error comes from the
        layer that knows what it was for.

        *references* is what the added path POINTS AT. Nix is told
        them; it does not scan an added path for them, so a path that
        mentions another and does not declare it is a broken closure
        the store will happily hold. None and an empty list mean the
        same thing, which is what lets the wire carry absence as a
        repeated field with nothing in it."""
        Cxx("""
            // The root filesystem's accessor, spelled as every lane spells it:
            // 2.37 removed `getFSSourceAccessor`, which was this, cached.
            nix::SourcePath source{
                nix::makeFSSourceAccessor("/"),
                nix::CanonPath{std::filesystem::weakly_canonical(std::filesystem::path{path}).string()}};
            return self.addToStore(
                name,
                source,
                method,
                hash_algo,
                as_set<nix::StorePathSet>(references));
        """)

    @needs(Local("nix/util/source-accessor.hh"))
    def compute_store_path(
        self,
        name: Str,
        path: Str,
        method: ContentAddressMethod = ContentAddressMethod.NAR,
        hash_algo: HashAlgorithm = HashAlgorithm.SHA256,
        references: Opt[Vec[StorePath]] = None,
    ) -> StorePath:
        """The path :meth:`add_path_to_store` would give, without adding.

        Same arguments, same defaults, same reading of *path*: the
        file is hashed where the store is, and the store is not
        written. What ``nix store add --dry-run`` answers."""
        Cxx("""
            // The root filesystem's accessor, spelled as every lane spells it:
            // 2.37 removed `getFSSourceAccessor`, which was this, cached.
            nix::SourcePath source{
                nix::makeFSSourceAccessor("/"),
                nix::CanonPath{std::filesystem::weakly_canonical(std::filesystem::path{path}).string()}};
            return self.computeStorePath(
                name,
                source,
                method,
                hash_algo,
                as_set<nix::StorePathSet>(references)).first;
        """)

    @needs(Local("nix/util/source-accessor.hh"))
    def add_to_store_slow(
        self,
        name: Str,
        path: Str,
        method: ContentAddressMethod = ContentAddressMethod.NAR,
        hash_algo: HashAlgorithm = HashAlgorithm.SHA256,
        expected_hash: Opt[Hash] = None,
    ) -> PathInfo:
        """Add a file or a directory from the filesystem, hashing it here.

        ``addToStoreSlow``, which is what ``nix store prefetch-file`` calls.
        It computes the content address in this process before it adds,
        so it can check *expected_hash*: a hash that differs raises with
        Nix's hash-mismatch message, and nothing is added. The answer
        is the path info, whose :attr:`ca` holds the hash under *hash_algo*.

        *path* is on the filesystem of the process that runs the
        binding. The added path has no references."""
        Cxx("""
            nix::SourcePath source{
                nix::makeFSSourceAccessor("/"),
                nix::CanonPath{std::filesystem::weakly_canonical(std::filesystem::path{path}).string()}};
            return self.addToStoreSlow(name, source, method, hash_algo, {}, expected_hash);
        """)

    @needs(Local("nix/store/content-address.hh"))
    @instant
    def make_fixed_output_path_from_ca(self, name: Str, ca: ContentAddress) -> StorePath:
        """The path a content-addressed object with no references gets.

        ``makeFixedOutputPathFromCA``. Nothing is read or written: the
        path follows from the name, the method and the hash alone,
        which is how ``nix store prefetch-file --expected-hash`` finds a
        file it already holds without a download."""
        Cxx("""
            return self.makeFixedOutputPathFromCA(name, nix::ContentAddressWithReferences::withoutRefs(ca));
        """)

    def add_accessor_to_store(
        self,
        name: Str,
        accessor: SourceAccessor,
        path: Str = "/",
        method: ContentAddressMethod = ContentAddressMethod.NAR,
        hash_algo: HashAlgorithm = HashAlgorithm.SHA256,
        references: Opt[Vec[StorePath]] = None,
    ) -> StorePath:
        """Add the object at *path* in *accessor* to the store.

        :meth:`add_path_to_store`, with the tree read through *accessor*
        instead of the filesystem."""
        Cxx("""
            return self.addToStore(
                name,
                nix::SourcePath{nix::ref<nix::SourceAccessor>{accessor}, nix::CanonPath{path}},
                method,
                hash_algo,
                as_set<nix::StorePathSet>(references));
        """)

    @cxx_name("queryAllValidPaths")
    def query_all_valid_paths(self) -> Vec[StorePath]:
        """Every path this store holds.

        Not every store answers it. nix::Store's own implementation
        raises "not supported by store", and only the local and remote
        stores override it - which is honest, because a substituter has
        no such list to give.

        Sorted, because libstore answers with a set."""

    @cxx_name("queryValidDerivers")
    def query_valid_derivers(
        self,
        path: StorePath,
    ) -> Vec[StorePath]:
        """Every derivation this store still holds that has *path* as
        an output.

        A different question from :attr:`PathInfo.deriver`, which names the
        .drv that actually BUILT this path - and which may be gone. A
        path that several derivations can produce has several derivers,
        and one whose .drv was collected has none.

        Empty is a normal answer. nix::Store's own implementation
        returns an empty set rather than raising, so a store that does
        not track this says nothing rather than failing."""

    @cxx_name("queryValidPaths")
    def query_valid_paths(
        self,
        paths: Vec[StorePath],
    ) -> Vec[StorePath]:
        """Which of these paths this store actually holds.

        The set form of :meth:`is_valid_path`, and not merely a loop over
        it: a store that talks to a daemon answers the whole set in
        one round trip.

        Nothing is substituted. libstore's overload takes a flag that
        would go and FETCH what is missing, which is a different
        operation with a different cost - it belongs in its own
        binding rather than in a boolean here.

        Sorted, and shorter than what went in when the store is
        missing something."""

    # The first declared method with DEFAULTS. They are libstore's
    # own, not a judgement made here: a caller who omits all three
    # gets what `nix-store -qR` does.
    def compute_fs_closure(
        self,
        paths: Vec[StorePath],
        flip_direction: Bint = False,
        include_outputs: Bint = False,
        include_derivers: Bint = False,
    ) -> Vec[StorePath]:
        """Every path reachable from these, transitively.

        What ``nix-store --query --requisites`` answers, and the reason
        :attr:`references` is worth having: one edge is a fact, the closure
        is what a caller can copy, sign or delete as a unit. The
        starting paths are included.

        *flip_direction* walks referrers instead, so the answer is
        what would BREAK if these paths went away - the question a
        garbage collector asks.

        *include_outputs* and *include_derivers* widen the walk at a
        .drv: the first follows a derivation to what it builds, the
        second follows a path back to what could build it. Both are
        off, which is what ``nix-store -qR`` does.

        Sorted, because libstore answers with a set - so the order is
        NOT topological. A caller who needs build order has to ask for
        it another way."""
        Cxx("""
            nix::StorePathSet out;
            self.computeFSClosure(
                as_set<nix::StorePathSet>(paths), out, flip_direction,
                include_outputs, include_derivers);
            return as_list(out);
        """)

    def query_referrers(
        self,
        path: StorePath,
    ) -> Vec[StorePath]:
        """Which store paths point AT this one.

        The inverse of :attr:`PathInfo.references`, and the direction a
        garbage collector reads: a path with referrers is one something
        else still needs.

        Only a store with a database can answer. nix::Store's own
        implementation raises "not supported by store", the way
        :meth:`query_all_valid_paths` does, because a substituter has no such
        index."""
        Cxx("""
            nix::StorePathSet referrers;
            self.queryReferrers(path, referrers);
            return as_list(referrers);
        """)

    def make_validity_registration(
        self,
        paths: Vec[StorePath],
        show_derivers: Bint = True,
        show_hash: Bint = True,
    ) -> Str:
        """These paths as ``nix-store --dump-db`` prints them, which is
        what ``nix-store --load-db`` reads back.

        Per path, a line each: the path; its NAR hash in base16 and
        its size, when *show_hash*; its deriver, empty when it has
        none or *show_derivers* is false; the number of references;
        each reference. In store-path order, because Nix takes a
        set."""
        Cxx("""
            return self.makeValidityRegistration(as_set<nix::StorePathSet>(paths),
                                                 show_derivers, show_hash);
        """)

    # A pathlib.Path, not a str, and the alias says so. The boundary
    # still carries a std::string; what changes above it is that this
    # answer names a file on the store's machine, so it is a path a
    # caller there can open. Over RPC that is the server's machine,
    # which a same-uid Unix socket makes the caller's (nixidae/nixidae#722).
    @needs(Local("nix/store/local-fs-store.hh"))
    def real_path(self, path: StorePath) -> Path:
        """Where this store object's files really are.

        A different question from :meth:`print_store_path`, which joins the
        store DIRECTORY onto the path. A chroot store keeps
        /nix/store as its store directory and puts the files under
        <root>/nix/store, so its printed path does not exist and this
        one does.

        Only a store with a filesystem can answer. A remote or a
        binary-cache store raises "not supported by store", which is
        libstore's own refusal rather than one invented here.

        The answer is for the machine the store runs on. In process
        that is here; over RPC it is the server's."""
        # nixidae/nixidae#577
        Cxx("""
            auto * fs = dynamic_cast<nix::LocalFSStore *>(&self);
            if (fs == nullptr)
                throw nix::Unsupported(
                    "operation 'real_path' is not supported by store '%s'",
                    self.config.getHumanReadableURI());
            return fs->toRealPath(path);
        """)

    # The directories below answer None, not `real_path`'s refusal:
    # "this store has no state directory" is a fact about a daemon
    # store, and a caller that lists a store's directories asks it of
    # every kind.
    @instant
    @needs(Local("nix/store/local-fs-store.hh"))
    def root_dir(self) -> Opt[Path]:
        """The directory a chroot store is rooted at, or None for a
        store at its logical location or with no filesystem."""
        Cxx("""
            auto * fs = dynamic_cast<nix::LocalFSStore *>(&self);
            if (fs == nullptr || !fs->config.rootDir.get())
                return std::nullopt;
            return std::filesystem::path(*fs->config.rootDir.get()).string();
        """)

    @instant
    @needs(Local("nix/store/local-fs-store.hh"))
    def state_dir(self) -> Opt[Path]:
        """Where the store keeps its database, roots and profiles, or
        None for a store with no filesystem."""
        Cxx("""
            auto * fs = dynamic_cast<nix::LocalFSStore *>(&self);
            if (fs == nullptr)
                return std::nullopt;
            return std::filesystem::path(fs->config.stateDir.get()).string();
        """)

    @instant
    @needs(Local("nix/store/local-fs-store.hh"))
    def log_dir(self) -> Opt[Path]:
        """Where the store keeps build logs, or None for a store with
        no filesystem."""
        Cxx("""
            auto * fs = dynamic_cast<nix::LocalFSStore *>(&self);
            if (fs == nullptr)
                return std::nullopt;
            return std::filesystem::path(fs->config.logDir.get()).string();
        """)

    @instant
    @needs(Local("nix/store/local-fs-store.hh"))
    def real_store_dir(self) -> Opt[Path]:
        """Where the store's files really are, or None for a store with
        no filesystem. Differs from :meth:`store_dir` for a chroot store."""
        Cxx("""
            auto * fs = dynamic_cast<nix::LocalFSStore *>(&self);
            if (fs == nullptr)
                return std::nullopt;
            return std::filesystem::path(fs->config.realStoreDir.get()).string();
        """)

    @instant
    @needs(Local("nix/store/local-store.hh"))
    def build_dir(self) -> Opt[Path]:
        """Where a local store runs its builds, or None for any other
        kind of store: a daemon's builds run where the daemon says."""
        Cxx("""
            auto * local = dynamic_cast<nix::LocalStore *>(&self);
            if (local == nullptr)
                return std::nullopt;
            return local->config->getBuildDir().string();
        """)

    # Nothing about PathInfo is here any more, and that is the whole
    # of nixidae/nixidae#593. It binds nix::ValidPathInfo, in `decl/pathinfo.py`
    # beside the header it comes from, and this file IMPORTS it. What
    # is left is the call.
    #
    # `queryPathInfo` answers a `ref<const ValidPathInfo>` - a share
    # of the store's own cached entry - and this dereferences into a
    # copy. Holding the share instead is available and is not needed
    # yet: a VALUE is what the store said when it was asked, and a
    # caller who holds one should not see it change.
    def query_path_info(self, path: StorePath) -> PathInfo:
        """What this store knows about one path it holds.

        Raises InvalidPath when it does not hold it, which is a
        different answer from a malformed name: BadStorePath means the
        string is not a store path at all.

        The result is a VALUE - what the store said when asked - so it
        crosses the wire as a copy and a caller reads it without
        another round trip."""
        Cxx("return *self.queryPathInfo(path);")

    # On the store, not on PathInfo: `ValidPathInfo::fingerprint` takes
    # the store's directory, and `decl/pathinfo.py` cannot import this
    # file, which imports it.
    @instant
    def fingerprint(self, info: PathInfo) -> Str:
        """What a signature of *info* signs, as ``ValidPathInfo::fingerprint``
        renders it: the path, the NAR hash and size, and the references.

        Raises when *info* has no NAR hash or size, as Nix does."""
        Cxx("return info.fingerprint(self);")

    @instant
    def is_content_addressed(self, info: PathInfo) -> Bint:
        """Whether *info*'s content address gives its path in this
        store's directory, as ``ValidPathInfo::isContentAddressed`` checks.

        Nix logs a warning for a path that claims a content address that
        does not give it."""
        Cxx("return info.isContentAddressed(self);")

    # The keys are Nix's own, and a caller cannot pass others: Determinate
    # Nix holds `PublicKeys` as `unique_ptr`s and Nix holds them by value,
    # so a list from Python has no one conversion to both.
    @needs(Local("huggorm_decl/cpp/signature.hpp"))
    def check_signature(self, info: PathInfo, sig: Signature) -> Bint:
        """Whether *sig* signs *info* with a trusted key, as
        ``ValidPathInfo::checkSignature`` checks it with
        ``getDefaultPublicKeys``: ``trusted-public-keys``, and the public half
        of each key in ``secret-key-files``."""
        Cxx("return huggorm::trusted_signature(info, self, sig);")

    def compute_nar_hash(self, path: StorePath, algorithm: HashAlgorithm) -> Hash:
        """The hash of *path*'s NAR in *algorithm*, as ``nix store verify``
        computes it. The NAR does not leave the store's side.

        Raises InvalidPath when the store does not hold it."""
        Cxx("""
            nix::HashSink sink{algorithm};
            self.narFromPath(path, sink);
            return sink.finish().hash;
        """)

    @needs(Local("huggorm_decl/cpp/signature.hpp"))
    def add_signatures(self, path: StorePath, sigs: Vec[Signature]) -> None:
        """Add *sigs* to the signatures of *path*, as ``nix store sign``
        does. A signature the path has already is kept once.

        Raises InvalidPath when the store does not hold *path*. A store
        that cannot keep signatures raises Unsupported."""
        Cxx("self.addSignatures(path, huggorm::signature_set(sigs));")

    def nar_from_path(self, path: StorePath, sink: Sink) -> None:
        """Write *path* as a NAR into *sink*. ``nix-store --dump``.

        Raises InvalidPath when the store does not hold it."""
        Cxx("""
            huggorm::SinkBuffer buffered{sink};
            self.narFromPath(path, buffered);
            buffered.flush();
        """)

    def get_fs_accessor(self, path: StorePath, require_valid_path: Bint = True) -> Opt[SourceAccessor]:
        """The files of *path*, or None when the store has no object
        there. With *require_valid_path* off, a path the store holds but
        has not registered is read too."""
        Cxx("""
            auto found = self.getFSAccessor(path, require_valid_path);
            if (!found)
                return std::nullopt;
            return std::make_shared<huggorm::SourceAccessor>(std::move(found));
        """)

    # `add_to_store` is this with the bytes in memory and a flat dump.
    def add_to_store_from_dump(
        self,
        dump: Source,
        name: Str,
        dump_method: FileSerialisationMethod = FileSerialisationMethod.NAR,
        hash_method: ContentAddressMethod = ContentAddressMethod.NAR,
        hash_algo: HashAlgorithm = HashAlgorithm.SHA256,
        references: Opt[Vec[StorePath]] = None,
        repair: Bint = False,
    ) -> StorePath:
        """Add what *dump* serialises, and name the result. Nix's
        ``addToStoreFromDump``.

        *dump_method* says how the bytes arrive, *hash_method* how the
        name is hashed. The defaults are Nix's own."""
        Cxx("""
            return self.addToStoreFromDump(
                dump, name, dump_method, hash_method, hash_algo,
                as_set<nix::StorePathSet>(references),
                repair ? nix::Repair : nix::NoRepair);
        """)

    # Named after the daemon's `AddToStoreNar`: `add_to_store` is
    # `addToStoreFromDump`, which hashes a file and names the path.
    # Here the caller names it, in `info`, and Nix checks the NAR
    # against that.
    def add_to_store_nar(self, info: PathInfo, source: Source, repair: Bint = False, check_sigs: Bint = True) -> None:
        """Add the path *info* describes, read as a NAR from *source*.
        ``nix-store --import``, one path at a time.

        *check_sigs* refuses a path no trusted key signed, as Nix
        does by default."""
        Cxx("""
            huggorm::SourceBuffer buffered{source, info.narSize};
            self.addToStore(
                info, buffered, repair ? nix::Repair : nix::NoRepair,
                check_sigs ? nix::CheckSigs : nix::NoCheckSigs);
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_path_info_wire(self, source: Source, version: U64, features: Vec[Str]) -> PathInfo:
        """Read one path info from *source* as a daemon reads it from a
        client: ``WorkerProto::Serialise<ValidPathInfo>::read``, which
        ``AddMultipleToStore`` calls for each path.

        *version* is the protocol version as the wire carries it
        (``(major << 8) | minor``), and *features* the negotiated
        features. Reads nothing after the path info."""
        Cxx("""
            return nix::WorkerProto::Serialise<nix::ValidPathInfo>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)});
        """)

    # `worker-protocol-impl.hh` defines the length-prefixed reader of a
    # `std::vector`; libstore exports no instance of it for `DerivedPaths`.
    @needs(
        Local("huggorm_decl/cpp/serialise.hpp"),
        Local("huggorm_decl/cpp/store.hpp"),
        Local("nix/store/worker-protocol-impl.hh"),
    )
    def read_derived_paths_wire(self, source: Source, version: U64, features: Vec[Str]) -> Vec[DerivedPath]:
        """Read the targets of a ``BuildPaths`` request from *source*:
        ``WorkerProto::Serialise<DerivedPaths>::read``, a count and then
        each path as a string.

        *version* and *features* as :meth:`read_path_info_wire` takes them.
        From 1.30 on a path is ``DerivedPath::parseLegacy``'s ``!`` form.
        Reads nothing after the last path."""
        Cxx("""
            return nix::WorkerProto::Serialise<nix::DerivedPaths>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)});
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_store_paths_wire(self, source: Source, version: U64, features: Vec[Str]) -> Vec[StorePath]:
        """Read a set of store paths from *source*:
        ``WorkerProto::Serialise<StorePathSet>::read``, a count and then
        each path as a string. The references of an ``AddToStore``
        request, for one.

        *version* and *features* as :meth:`read_path_info_wire` takes them.
        Sorted, and a repeated path once: libstore reads a set. Reads
        nothing after the last path."""
        Cxx("""
            return as_list(nix::WorkerProto::Serialise<nix::StorePathSet>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)}));
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_store_path_wire(self, source: Source, version: U64, features: Vec[Str]) -> StorePath:
        """Read one store path from *source*:
        ``WorkerProto::Serialise<StorePath>::read``, a string that
        ``parseStorePath`` reads. What ``IsValidPath``, ``QueryPathInfo``
        and most single-path requests carry."""
        Cxx("""
            return nix::WorkerProto::Serialise<nix::StorePath>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)});
        """)

    # As for `read_derived_paths_wire`: the length-prefixed reader of a
    # `std::set` is a template in `worker-protocol-impl.hh`.
    @needs(
        Local("huggorm_decl/cpp/serialise.hpp"),
        Local("huggorm_decl/cpp/signature.hpp"),
        Local("huggorm_decl/cpp/store.hpp"),
        Local("nix/store/worker-protocol-impl.hh"),
    )
    def read_signatures_wire(self, source: Source, version: U64, features: Vec[Str]) -> Vec[Signature]:
        """Read a set of signatures from *source*:
        ``WorkerProto::Serialise<std::set<Signature>>::read``, a count and
        then each signature as ``Signature::parse`` reads it. What
        ``AddSignatures`` carries after its path.

        Sorted, and a repeated signature once: libstore reads a set."""
        Cxx("""
            return huggorm::signature_list(nix::WorkerProto::Serialise<huggorm::SignatureSet>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)}));
        """)

    # The length-prefixed reader of a `std::map` is a template there too.
    @needs(
        Local("huggorm_decl/cpp/serialise.hpp"),
        Local("huggorm_decl/cpp/store.hpp"),
        Local("nix/store/worker-protocol-impl.hh"),
    )
    def read_store_path_ca_map_wire(
        self, source: Source, version: U64, features: Vec[Str]
    ) -> Map[StorePath, Opt[ContentAddress]]:
        """Read a ``StorePathCAMap`` from *source*:
        ``WorkerProto::Serialise<StorePathCAMap>::read``, a count and then
        each store path with a content address, empty for none. What
        ``QuerySubstitutablePathInfos`` carries.

        A path sent twice is kept once, with the content address sent
        last: libstore reads into a ``std::map`` with ``insert_or_assign``."""
        Cxx("""
            return nix::WorkerProto::Serialise<nix::StorePathCAMap>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)});
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_build_mode_wire(self, source: Source, version: U64, features: Vec[Str]) -> BuildMode:
        """Read a build request's mode from *source*:
        ``WorkerProto::Serialise<BuildMode>::read``, one number that
        must fit a ``uint8_t`` and name a mode."""
        Cxx("""
            return huggorm::as_word(nix::WorkerProto::Serialise<nix::BuildMode>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)}));
        """)

    if NIX_2_36:

        @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
        def read_verbosity_wire(self, source: Source, version: U64, features: Vec[Str]) -> I64:
            """Read a ``SetOptions`` request's verbosity from *source*:
            ``WorkerProto::Serialise<Verbosity>::read``, one number that
            must fit an ``unsigned int``. A number above ``Verbosity.VOMIT``
            reads as ``VOMIT``. Nix 2.35 and Determinate 3.24 have no such
            reader: their daemon casts ``readInt`` to a level with no clamp."""
            Cxx("""
                return static_cast<std::int64_t>(nix::WorkerProto::Serialise<nix::Verbosity>::read(
                    self.config, {.from = source, .version = huggorm::negotiated(version, features)}));
            """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_gc_action_wire(self, source: Source, version: U64, features: Vec[Str]) -> GCAction:
        """Read a ``CollectGarbage`` request's action from *source*:
        ``WorkerProto::Serialise<GCAction>::read``, one number that must
        fit an ``unsigned int`` and name an action."""
        Cxx("""
            return huggorm::as_word(nix::WorkerProto::Serialise<nix::GCAction>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)}));
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_drv_output_wire(self, source: Source, version: U64, features: Vec[Str]) -> DrvOutput:
        """Read a ``QueryRealisation`` request's key from *source*:
        ``WorkerProto::Serialise<DrvOutput>::read``.

        On 2.34 one string, ``<hash>!<output>``, as ``DrvOutput::parse``
        reads it. From 2.35 a store path and an output name, and only
        with the ``realisation-with-path-not-hash`` feature in *features*."""
        Cxx("""
            return nix::WorkerProto::Serialise<nix::DrvOutput>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)});
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def read_realisation_wire(self, source: Source, version: U64, features: Vec[Str]) -> Realisation:
        """Read a ``RegisterDrvOutput`` request's realisation from *source*:
        ``WorkerProto::Serialise<Realisation>::read``.

        On 2.34 one string that holds the JSON :func:`parse_realisation`
        reads. From 2.35 the key as :meth:`read_drv_output_wire` reads it, then
        a store path and a set of signatures, and only with the
        ``realisation-with-path-not-hash`` feature in *features*."""
        Cxx("""
            return nix::WorkerProto::Serialise<nix::Realisation>::read(
                self.config, {.from = source, .version = huggorm::negotiated(version, features)});
        """)

    @needs(Local("huggorm_decl/cpp/serialise.hpp"), Local("huggorm_decl/cpp/derivation.hpp"))
    def read_derivation_wire(self, source: Source, name: StrView) -> BasicDerivation:
        """Read one derivation from *source* as a daemon reads it from
        a ``BuildDerivation`` request: ``readDerivation(Source &, ...)``,
        after the request's ``.drv`` path.

        *name* is the derivation's name without ``.drv``, which a fixed
        output's path is checked against on 2.36. Each output needs
        the experimental features of this process, as the daemon's
        do. Reads nothing after the derivation."""
        Cxx("return huggorm::read_derivation(source, self.config, name);")

    # Pure string work: no daemon, no lock, no file. Releasing
    # the GIL around it costs two thread-state transitions to
    # save nothing, and these are the calls a caller makes most.
    @instant
    # An ordinary body. It used to be `@cxx_parts`: a prelude plus one
    # C++ expression per declared field, which described StoreLocation
    # a second time, on the method that returns one.
    #
    # StoreLocation's own accessors already say what its fields are -
    # that is where `record_fields` reads them - so all this needs to
    # say is how to build one. The emitter still declares the struct,
    # because `toStorePath` answers a std::pair and there is no
    # upstream type to bind.
    def to_store_path(self, path: Str) -> StoreLocation:
        """Which store path CONTAINS this file, and where inside it.

        A different question from :meth:`parse_store_path`, which takes the
        store path itself and refuses anything below it. An
        interpreter lives at ``<store path>/bin/python3``, which is a
        file in a store object and is not a store object - so asking
        which one holds it needs this call.

        String work only: it splits on the store DIRECTORY and never
        touches the filesystem. So it answers for a path that does not
        exist, and it answers in the store's own terms rather than in
        this machine's - which is why a chroot store answers about
        ``/nix/store/...`` and not about ``<root>/nix/store/...``.
        :meth:`real_path` is the call that goes the other way.

        Symlinks are not followed. nix::Store has
        ``followLinksToStorePath`` for that, and it is a different call
        with a different failure mode: it reads the filesystem.

        A path outside the store raises NixError, not BadStorePath.
        That is upstream's answer: StoreDirConfig::toStorePath throws
        a bare Error where parseStorePath throws BadStorePath, for the
        same fact. The binding does not correct it - it would then
        disagree with ``nix`` for the same input - so a caller catching
        the narrow type around both calls must catch the wide one
        here."""
        Cxx("""
            auto [store_path, sub] = self.config.toStorePath(path);
            return huggorm::StoreLocation{store_path, sub.absOrEmpty()};
        """)

    # UPSTREAM answers an `UnkeyedRealisation` here, because the key
    # is the one you passed. `decl/realisation.py` says why the
    # binding hands back the KEYED type instead, and this is where
    # the key is put back: it is the caller's own argument.
    @needs(Local("nix/store/realisation.hh"))
    def query_realisation(self, id: DrvOutput) -> Opt[Realisation]:
        """What a CA derivation's output turned out to be, or None.

        None is a normal answer twice over. The store may simply not
        have realised that output - and a store with ``ca-derivations``
        turned off answers None for EVERY id, because there is no
        mapping to consult. libstore decides that, not this binding:
        ``LocalStore::queryRealisationUncached`` checks the experimental
        feature and hands back nothing.

        So a caller who gets None has learnt that this store cannot
        tell them, which is different from learning the output does
        not exist. Nothing here can tell the two apart, and pretending
        otherwise would need a second question."""
        Cxx("""
            auto found = self.queryRealisation(id);
            if (!found)
                return std::nullopt;
            return nix::Realisation{*found, id};
        """)

    # The first method taking a UNION, and the reason the union
    # mechanism exists (nixidae/nixidae#596). A target is a path to fetch or
    # outputs to build, and upstream says so with a std::variant.
    #
    # READ-ONLY, which is why this is the first consumer rather than
    # `build_paths`: it answers against a chroot store with nothing
    # built, so the hermetic suite can exercise the whole shape.
    def query_missing(self, targets: Vec[DerivedPath]) -> MissingPaths:
        """What building these would have to do.

        Nothing is built, fetched or locked. A path already valid here
        appears in none of the three lists - it is not missing - so an
        empty answer means there is nothing to do.

        :attr:`unknown` is the interesting one: a derivation this store does
        not hold cannot be planned around, and saying so is different
        from saying it needs building."""
        Cxx("return self.queryMissing(targets);")

    # The first declared MAP over a bound class, and the method that
    # was waiting for it. `OutputPathMap` is a
    # `std::map<std::string, StorePath>` upstream, and until the
    # emitter could spell one the only dict the DSL had was a
    # hard-coded `dict[str, int]` serving one free function.
    @cxx_name("queryDerivationOutputMap")
    def query_derivation_output_map(self, path: StorePath) -> Map[Str, StorePath]:
        """Which path each of this derivation's outputs has.

        Keyed by output NAME - ``out``, ``dev``, ``man`` - because that is
        how a derivation names them and how a caller asks. The order
        is the map's, which is upstream's, which is alphabetical.

        Assumes every output has a path and raises otherwise, and
        that is upstream's own contract rather than a choice here:
        ``queryStaticPartialDerivationOutputMap`` is the one that
        answers with holes in it, and it is a different method.

        A path that is NOT a derivation has no one answer: a local store
        gives an empty dict, and another store can raise. Do not depend
        on either.

        This does not bind upstream's second parameter, ``evalStore``."""
        Cxx("return self.queryDerivationOutputMap(path);")

    @needs(Local("nix/store/realisation.hh"))
    def register_drv_output(self, output: Realisation, check_sigs: Bint = True) -> None:
        """Record what a content-addressed output turned out to be.

        *check_sigs* refuses a realisation no trusted key signed, as
        Nix does by default."""
        Cxx("self.registerDrvOutput(output, check_sigs ? nix::CheckSigs : nix::NoCheckSigs);")

    # `query_missing` says what building these WOULD do; this does it.
    # The pair is upstream's own, and it is why the union exists
    # (nixidae/nixidae#596): both take the same list, and only one of them
    # changes the store.
    @needs(Local("huggorm_decl/cpp/build.hpp"))
    def build_paths(
        self, targets: Vec[DerivedPath], mode: BuildMode = BuildMode.NORMAL, eval_store: Opt[Store] = None
    ) -> None:
        """Build or fetch every one of these, and wait.

        A target that is a derivation gets BUILT, which means its
        outputs are made valid - by substituting them if they can be
        substituted, and by running the builder if they cannot,
        recursively through the inputs. A target that is a plain
        store path gets SUBSTITUTED.

        Already valid is a no-op, and that is upstream's own word for
        it. So building twice costs nothing the second time, and
        building an empty list does nothing at all.

        Raises rather than reporting. A failed build is a
        ``nix::Error``, so it reaches Python as a NixError with
        libstore's message. :meth:`build_paths_with_results` is the
        other shape: a result per target, and no exception.

        *mode* says what the build is FOR. ``normal`` stops as soon as
        the outputs are valid; ``repair`` replaces one whose contents
        no longer hash to its name; ``check`` rebuilds a valid output
        and compares without replacing it. The default is upstream's.

        *eval_store* is where the ``.drv`` files are, when that is not
        this store: ``nix --eval-store A --store B`` builds in B from
        derivations A holds. None reads them from this store."""
        Cxx("huggorm::build_paths(self, targets, mode, eval_store.value_or(nullptr));")

    @needs(Local("nix/store/build-result.hh"), Local("huggorm_decl/cpp/build.hpp"))
    def build_paths_with_results(
        self,
        targets: Vec[DerivedPath],
        mode: BuildMode = BuildMode.NORMAL,
        eval_store: Opt[Store] = None,
    ) -> Vec[KeyedBuildResult]:
        """Build or fetch every one of these, and report on each.

        The same work :meth:`build_paths` does, and the other shape of the
        answer. Upstream's own comment says the difference: this does
        not throw on a build error, it returns a result carrying the
        message, where :meth:`build_paths` raises on the first failure.

        With ``keep-going`` on, one result per target. Without it, Nix
        stops at the first failure, and a target that never started
        gets no result: two failing targets gave one result. Each
        result holds the target it is about, so match by that, not
        by position.

        It still raises for the things that are not a build failure -
        an invalid path, a store that cannot do this. The value shape
        is for a build that RAN and did not produce the outputs, and
        not for a caller who asked something incoherent.

        *eval_store* is :meth:`build_paths`' own."""
        Cxx("""
            return huggorm::build_paths_with_results(self, targets, mode, eval_store.value_or(nullptr));
        """)

    @needs(Local("huggorm_decl/cpp/build.hpp"))
    def ensure_path(self, path: StorePath) -> None:
        """Make this path valid, by substituting it if it is not.

        The narrow half of :meth:`build_paths`. That one takes a target
        which may be a derivation and will RUN a builder; this takes
        a path and will only fetch. So a caller who wants a binary
        cache hit and no local build asks for this, and finds out by
        the raise rather than by waiting.

        Already valid is a no-op. Nothing to substitute from raises,
        in libstore's own words."""
        Cxx("huggorm::ensure_path(self, path);")

    @cxx_name("addTempRoot")
    def add_temp_root(self, path: StorePath) -> None:
        """Keep this path from the collector while the store is open.

        A temporary root, held by THIS process: :meth:`collect_garbage`
        here or in any other process will not take the path until the
        store object goes away. That is the answer to the race
        upstream documents - root the path BEFORE checking whether it
        is valid, because between the check and the use is where the
        collector runs.

        :meth:`add_to_store` already calls this for what it adds, so a
        caller who only adds needs nothing. A caller who BUILDS does:
        :meth:`build_paths` does not root its targets, and upstream is
        explicit that rooting them is the caller's job and would be
        too late if the call did it.

        A store with no garbage collector does NOTHING here, and does
        not say so - upstream logs a debug line and returns. So this
        is not a promise the path is rooted; it is a promise this
        store was asked. A binary cache has nothing to root."""

    @cxx_name("querySubstitutablePaths")
    def query_substitutable_paths(self, paths: Vec[StorePath]) -> Vec[StorePath]:
        """Which of these this store could FETCH rather than build.

        Asked of the substituters, not of this store: a path already
        valid here is not the question. So the answer says what a
        :meth:`build_paths` would get cheaply, and the difference from
        :meth:`query_missing` is the grain - that one plans a whole target
        including its derivations, this one answers about paths.

        Shorter than what went in, and sorted, because upstream keeps
        them in a set."""

    @cxx_name("topoSortPaths")
    def topo_sort_paths(self, paths: Vec[StorePath]) -> Vec[StorePath]:
        """These paths in reference order: a path before what it needs.

        If p refers to q then p comes before q. That is the order to
        DELETE in, and the reverse of the order to register in - so a
        caller copying a closure into another store walks this
        backwards.

        :meth:`compute_fs_closure` answers WHICH paths; this answers in what
        order. The pair is how a closure becomes something a caller
        can act on one path at a time.

        Raises on a cycle. A store path graph cannot have one, so
        that is a corrupt store rather than a bad ask."""

    @cxx_name("readDerivation")
    def read_derivation(self, path: StorePath) -> Derivation:
        """Parse the ``.drv`` at this path. ``nix derivation show``.

        Raises when the path is not a valid derivation in this
        store."""

    @needs(Local("nlohmann/json.hpp"), Local("huggorm_decl/cpp/store.hpp"))
    def add_derivation(self, json: Str) -> StorePath:
        """Write a derivation from Nix's JSON, and answer its path.

        ``nix derivation add``: upstream's ``parseJsonAndValidate`` fills
        in the output paths a deferred output leaves open, checks the
        invariants, and ``writeDerivation`` stores it. So a caller can
        take :meth:`Derivation.to_json`, change it, and write the result
        without computing a hash itself."""
        Cxx("""
            auto drv = huggorm::derivation_from_json(self, nlohmann::json::parse(json));
            return self.writeDerivation(drv);
        """)

    @needs(Local("nix/store/derivations.hh"))
    def write_derivation(self, drv: Derivation, repair: Bint = False) -> StorePath:
        """Write *drv* to the store as a ``.drv``, and answer its path.

        :meth:`add_derivation` does the same from Nix's JSON."""
        Cxx("return self.writeDerivation(drv, repair ? nix::Repair : nix::NoRepair);")

    # A store's act, as for a derived path: the ATerm names store paths,
    # and which directory they live under is the store's fact.
    @needs(Local("huggorm_decl/cpp/derivation.hpp"))
    def parse_derivation(self, text: Str, name: StrView) -> Derivation:
        """The text of a ``.drv`` file as a derivation named *name*.

        Raises when the text is not one, in libstore's own words.
        *name* is the base name without ``.drv``: a fixed output's path
        is checked against it. ``DrvWithVersion``, floating and impure
        outputs need their experimental features."""
        Cxx("return huggorm::parse_derivation(self.config, std::move(text), name);")

    @needs(Local("huggorm_decl/cpp/derivation.hpp"))
    def print_derivation(self, drv: Derivation) -> Str:
        """*drv* as the text of its ``.drv`` file, which is what
        :meth:`write_derivation` writes and :meth:`parse_derivation` reads."""
        Cxx("return huggorm::unparse_derivation(self.config, drv);")

    # A store's act, as for a derivation: `StorePath:` is read against
    # this store's directory.
    @needs(Local("nix/store/nar-info.hh"))
    def parse_nar_info(self, text: Str, whence: Str) -> NarInfo:
        """The text of a ``.narinfo`` file, as a binary cache reads it.

        Raises when Nix calls the file corrupt, naming *whence* in the
        message. ``CA:`` lines go through ``ContentAddress::parse``, so
        ``git:`` and ``blake3`` need their experimental features."""
        Cxx("return nix::NarInfo{self.config, text, whence};")

    if NIX_2_36:

        @needs(Local("nix/store/store-cast.hh"), Local("nix/store/submit-store.hh"))
        def submit_output(self, path: StorePath, output: Str) -> None:
            """Register *path* as output *output* of the build that runs now.

            ``nix store submit-output``. Only the store a ``builder-rpc-v0``
            build gets on ``NIX_REMOTE`` implements it. Every other store
            raises, in libstore's own words.

            Submit a ``.drv`` with a text-ingested output to register a
            whole graph. The build cannot realise it; its consumer
            does, through ``builtins.outputOf``."""
            Cxx("""
                nix::require<nix::SubmitStore>(self).submitOutput(
                    nix::SingleDerivedPath::Opaque{path}, output);
            """)

    @needs(Local("nix/store/log-store.hh"), Local("nix/store/store-cast.hh"))
    def get_build_log(self, path: StorePath) -> Opt[Str]:
        """The log of the build that made this path, or None.

        *path* may be the derivation or one of its outputs; libstore
        finds the derivation from an output through its deriver.

        None when the store keeps logs and has none for this path.
        Raises ``UsageError`` for a store that keeps no logs at all,
        such as ``dummy://``: that is a different answer from an empty
        log. The class is libstore's, from ``require<LogStore>``."""
        # The free template, as `nix-store --read-log` does. 2.34's
        # header also declares a static `LogStore::require`, and no
        # library defines it: the import failed on the symbol.
        Cxx("return nix::require<nix::LogStore>(self).getBuildLog(path);")

    def copy_closure(
        self,
        destination: Store,
        paths: Vec[StorePath],
        repair: Bint = False,
        check_sigs: Bint = True,
        substitute: Bint = False,
    ) -> None:
        """Copy these paths and everything they reference to another
        store.

        What ``nix copy`` does. Paths the destination already holds are
        skipped. *check_sigs* is libstore's default and refuses a path
        no trusted key signed, unless the destination trusts this
        store; turn it off only for a destination that does not care.
        *substitute* lets the destination fetch from its own
        substituters instead of receiving the bytes."""
        Cxx("""
            nix::copyClosure(
                self, *destination, as_set<nix::StorePathSet>(paths),
                repair ? nix::Repair : nix::NoRepair,
                check_sigs ? nix::CheckSigs : nix::NoCheckSigs,
                substitute ? nix::Substitute : nix::NoSubstitute);
        """)

    @cxx_name("queryPathFromHashPart")
    def query_path_from_hash_part(self, hash_part: Str) -> Opt[StorePath]:
        """Which store path has this hash part, or None.

        A store path's name begins with a 32-character base-32 hash,
        and that hash alone identifies the object: it is what a
        substituter is asked for, and what a ``.narinfo`` is named
        after. So this is the lookup that turns a bare hash back into
        a name.

        None is a normal answer, not a failure - the store does not
        have it. That is upstream's std::optional, and it is a
        different answer from :meth:`query_path_info`, which raises
        InvalidPath: there the caller named a path and was wrong,
        here the caller asked whether one exists."""

    @cxx_name("isTrustedClient")
    def is_trusted_client(self) -> Opt[TrustedFlag]:
        """Whether this store trusts US, or None if it cannot say.

        Not a bool, because the answer has three values and upstream
        says so with ``std::optional<TrustedFlag>``. A binary cache over
        HTTP returns nothing at all - it has no notion of who is
        asking - and that is a different answer from being untrusted.

        Whether the STORE trusts the client, which is upstream's own
        clarification and reads backwards at first. A store's
        ``trusted`` setting is the other question, whether we trust
        what comes out of it, and neither implies the other.

        Worth asking before a call that an untrusted client cannot
        make: repairing a path, or adding one with signatures. A
        local store trusts everyone, and a daemon decides from the
        connecting user."""
        Cxx("""
            auto flag = self.isTrustedClient();
            if (!flag)
                return std::nullopt;
            return huggorm::as_word(*flag);
        """)

    @cxx_name("getVersion")
    def get_version(self) -> Opt[Str]:
        """The Nix version of whatever answers for this store, or None.

        A daemon client answers the version the daemon sent in its
        handshake, so it takes a connection. A local store answers the
        version of the Nix these bindings link. Every other store, a
        binary cache or ``dummy://``, answers nothing: Nix does not
        know which Nix wrote it."""

    @needs(Local("nix/store/gc-store.hh"))
    @cxx_name("collectGarbage")
    def collect_garbage(self, options: GCOptions) -> GCResults:
        """Run a garbage collection, and say what it found or removed.

        What ``nix-store --gc`` does. ``options.action`` decides whether
        anything is deleted at all, so ``GCAction.RETURN_DEAD`` asks the
        same question without answering it destructively.

        One argument rather than four, because upstream takes one and
        the four have upstream defaults this file would otherwise
        restate.

        Only a store that COLLECTS can answer. ``nix::GcStore`` is a
        separate interface from ``nix::Store`` - a binary cache holds
        paths and has no collector - so a store that is not one raises
        "not supported by store", which is libstore's own refusal.

        Upstream fills a :class:`GCResults` through an out parameter. Python
        has no out parameters, so the result is the return value and
        the caller never sees the empty one going in.
        """
        Cxx("""
            auto * gc = dynamic_cast<nix::GcStore *>(&self);
            if (gc == nullptr)
                throw nix::Unsupported(
                    "operation 'collect_garbage' is not supported by store '%s'",
                    self.config.getHumanReadableURI());
            nix::GCResults results;
            gc->collectGarbage(options, results);
            return results;
        """)

    @needs(Local("nix/store/local-fs-store.hh"))
    def add_perm_root(self, path: StorePath, gc_root: Str) -> Path:
        """Make *gc_root* a symlink to this path, and root the path
        through it. ``nix-store --add-root``.

        A permanent root: it outlives this process, and removing the
        symlink removes the root. libstore registers every link in
        ``gcroots/auto`` as an indirect root, and answers the link in
        canonical form.

        *gc_root* must be absolute: libstore's ``canonPath`` refuses a
        relative one. The empty string raises here, because
        ``canonPath`` asserts on it and the assertion ends the process.

        Only a store with a filesystem can hold one. Another store
        raises "not supported by store", as :meth:`collect_garbage` does."""
        Cxx("""
            auto * fs = dynamic_cast<nix::LocalFSStore *>(&self);
            if (fs == nullptr)
                throw nix::Unsupported(
                    "operation 'add_perm_root' is not supported by store '%s'",
                    self.config.getHumanReadableURI());
            if (gc_root.empty())
                throw nix::Error("a garbage collector root must not be empty");
            return fs->addPermRoot(path, gc_root).string();
        """)

    @cxx_name("optimiseStore")
    def optimise_store(self) -> None:
        """Hard-link identical files in the store together.
        ``nix-store --optimise``.

        A store that cannot optimise does nothing and does not say so:
        that is ``nix::Store``'s own default. A daemon store asks the
        daemon."""

    @needs(Local("nix/store/indirect-root-store.hh"))
    def add_indirect_root(self, path: Str) -> None:
        """Register the symlink at *path* as a root, and leave the
        symlink to the caller. ``nix-store --add-root --indirect`` does
        this after it writes the link.

        Pass an absolute path. libstore does not canonicalise *path*,
        and the collector resolves a relative one against
        ``gcroots/auto``. The collector drops a root whose symlink is
        gone.

        Only a local or daemon store holds one. Another store raises
        "not supported by store", as :meth:`collect_garbage` does."""
        Cxx("""
            auto * indirect = dynamic_cast<nix::IndirectRootStore *>(&self);
            if (indirect == nullptr)
                throw nix::Unsupported(
                    "operation 'add_indirect_root' is not supported by store '%s'",
                    self.config.getHumanReadableURI());
            indirect->addIndirectRoot(path);
        """)

    @needs(Std("algorithm"))
    def find_roots(self, censor: Bint) -> Vec[GcRoot]:
        """Every root the collector would keep, sorted by link.
        ``nix-store --gc --print-roots``.

        libstore reads ``/proc`` of the whole machine for the roots that
        running processes hold. *censor* names each of those and each
        temporary root ``{censored}``, as the daemon does for an
        untrusted client, rather than the process that holds it.

        Only a store that collects can answer. Another store raises
        "not supported by store", as :meth:`collect_garbage` does."""
        Cxx("""
            auto * gc = dynamic_cast<nix::GcStore *>(&self);
            if (gc == nullptr)
                throw nix::Unsupported(
                    "operation 'find_roots' is not supported by store '%s'",
                    self.config.getHumanReadableURI());
            std::vector<huggorm::GcRoot> roots;
            for (auto & [path, links] : gc->findRoots(censor))
                for (auto & link : links)
                    roots.push_back(huggorm::GcRoot{link, path});
            std::ranges::sort(roots, {}, &huggorm::GcRoot::link);
            return roots;
        """)

    def verify_store(self, check_contents: Bint, repair: Bint = False) -> Bint:
        """Check the store's database against its files.
        ``nix-store --verify``, and True when errors remain.

        *check_contents* hashes every path, which reads the whole
        store. *repair* fixes what it can, and an error it fixes does
        not count. A store that cannot verify answers False: that is
        ``nix::Store``'s own default."""
        Cxx("""
            return self.verifyStore(check_contents,
                                    repair ? nix::Repair : nix::NoRepair);
        """)

    def follow_links_to_store(self, path: Str) -> Str:
        """Follow symlinks until the path lands in the store, and
        stop there.

        The first half of :meth:`follow_links_to_store_path`, and the half
        that keeps what the other one drops. A ``result`` symlink
        pointing at a package resolves to ``<store path>/bin/foo``; the
        other call answers with the store path alone.

        A str, not a pathlib.Path, and the difference is real. The
        answer is in the STORE's terms - the same spelling
        :meth:`print_store_path` gives - so its directory is the store
        directory, which a chroot store keeps at ``/nix/store`` while
        its files live under ``<root>/nix/store``. :meth:`real_path` is the
        call that answers where the bytes are on THIS machine, and it
        returns a path because it can.

        The symlinks are read on the machine the store runs on. In
        process that is here; over RPC it is the server's filesystem,
        which is what makes this a remote call worth having - and the
        same meaning :meth:`add_path_to_store` already carries.

        Raises BadStorePath when the links run out somewhere else."""
        Cxx("return self.followLinksToStore(path).string();")

    @cxx_name("followLinksToStorePath")
    def follow_links_to_store_path(self, path: StrView) -> StorePath:
        """Follow symlinks until the path lands in the store, and say
        which store path it landed in.

        The whole of :meth:`follow_links_to_store`, minus the part below the
        store path. A ``result`` symlink pointing at a package resolves
        to ``<store path>/bin/foo``, and this answers with the store
        path alone.

        The symlinks are read on the machine the store runs on. In
        process that is here; over RPC it is the server's filesystem.

        A path that is already in the store is answered without
        touching the filesystem at all: the loop tests that first. So
        this is a superset of :meth:`to_store_path`, minus the sub-path.

        Raises BadStorePath when the links run out somewhere else -
        the narrow type, unlike :meth:`to_store_path`, and that asymmetry is
        upstream's."""

    # Pure string work: no daemon, no lock, no file. Releasing
    # the GIL around it costs two thread-state transitions to
    # save nothing, and these are the calls a caller makes most.
    @instant
    @cxx_name("printStorePath")
    def print_store_path(self, path: StorePath) -> Str:
        """This path as the store spells it: its directory, then the
        base name.

        The store's directory, not this machine's. A chroot store
        keeps ``/nix/store`` in its paths while its files live under a
        root somewhere else, so this is what the store calls the path
        and :meth:`real_path` is where the bytes are."""

    # A bound object crosses back as itself, and the emitter derives
    # the whole binding from the return type alone. All this says is
    # what C++ calls the method.
    # Pure string work: no daemon, no lock, no file. Releasing
    # the GIL around it costs two thread-state transitions to
    # save nothing, and these are the calls a caller makes most.
    # The other half of 040's split, for the other path type. A
    # DerivedPath cannot print itself - `DerivedPath::to_string` takes
    # a StoreDirConfig by upstream's own signature - so rendering is a
    # store's act, exactly as it is for a StorePath.
    @instant
    def print_derived_path(self, target: DerivedPath) -> Str:
        """This target as the store spells it.

        ``<drv>^out,dev`` for outputs of a derivation, ``^*`` for all of
        them, and a plain store path for the opaque arm. The ``^``
        spelling, not the ``!`` one: upstream keeps both and ``^`` is what
        the command line takes."""
        Cxx("return target.to_string(self.config);")

    # Pure string work: no daemon, no lock, no file.
    @instant
    def parse_derived_path(self, target: StrView) -> DerivedPath:
        """Read back what :meth:`print_derived_path` wrote.

        Raises when the string is not one, in libstore's own words.
        The nested arm is behind the ``dynamic-derivations``
        experimental feature, so a ``^`` inside a ``^`` says so rather
        than being read as something else.

        The empty string raises ``BadStorePath`` here, for the reason
        :meth:`parse_store_path` gives."""
        Cxx("""
            if (target.empty())
                throw nix::BadStorePath("a derived path must not be empty");
            return nix::DerivedPath::parse(self.config, target);
        """)

    # Pure string work: no daemon, no lock, no file.
    @instant
    def print_derived_path_legacy(self, target: DerivedPath) -> Str:
        """This target in the ``!`` spelling: ``<drv>!out,dev``.

        The daemon protocol carries this form (``WorkerProto::Serialise<DerivedPath>``),
        so it is what a client sends and a daemon reads."""
        Cxx("return target.to_string_legacy(self.config);")

    # Pure string work: no daemon, no lock, no file.
    @instant
    def parse_derived_path_legacy(self, target: StrView) -> DerivedPath:
        """Read back what :meth:`print_derived_path_legacy` wrote: the parser of the daemon protocol.

        The grammar of :meth:`parse_derived_path` with ``!`` between the parts, and the same refusals.
        The empty string raises ``BadStorePath`` here, for the reason :meth:`parse_store_path` gives."""
        Cxx("""
            if (target.empty())
                throw nix::BadStorePath("a derived path must not be empty");
            return nix::DerivedPath::parseLegacy(self.config, target);
        """)

    @instant
    def parse_store_path(self, path: StrView) -> StorePath:
        """This string as a store path of THIS store.

        A store path is a base name, and which directory it belongs
        under is the store's fact rather than the name's. So parsing
        one is a question for a store: ``/nix/store/<hash>-name`` is a
        path of the default store and not of a chroot store rooted
        somewhere else.

        Raises when it is not in this store's directory - which is a
        different question from whether the name is well formed, and
        the reason this lives on the store rather than on StorePath.

        The empty string raises ``BadStorePath`` in this body, because
        Nix does not: ``parseStorePath`` reaches ``canonPath``, which
        ASSERTS a non-empty path, and the assertion ends the
        process."""
        # file-system.cc:99
        Cxx("""
            if (path.empty())
                throw nix::BadStorePath("a store path must not be empty");
            return self.parseStorePath(path);
        """)


# A FREE binding: it belongs to no class, because it is what makes a
# class. `nix::openStore` picks an implementation from a URI, so
# there is no constructor to declare, and `@constructs(Store)` makes
# this function the way in.
@constructs(Store)
@needs(Local("nix/store/store-open.hh"))
@blocks
def open_store(uri: Opt[Str] = None) -> Store:
    """Open the store this URI names.

    The URI picks the implementation. None opens what the ``nix`` command
    opens: the ``store`` setting, which is NIX_REMOTE, else nix.conf
    after :func:`load_config`, else "auto". "auto" is the daemon when one is
    running and the local store when it is not. "dummy://" is in
    memory and touches no disk, which is what makes a store testable
    in a build sandbox. A path opens a chroot store rooted there.

    The store stays open for as long as Python holds it. libstore
    hands back a reference-counted handle and the binding keeps it, so
    a store outliving the call that opened it is the normal case
    rather than a leak.

    Blocks. Opening a daemon store connects to it, and opening a local
    store may create its database.
    """
    # `nix::openStore` returns a `ref<Store>` - a shared_ptr that
    # cannot be null - and `ref` defines an implicit conversion to
    # the `shared_ptr` nanobind holds as this class. So the body is
    # the call and nothing else has to say anything.
    #
    # This was three lines in `cpp/libstore.hpp` because a factory
    # had to be a NAMED C++ symbol. It does not any more, so the one
    # call lives beside the declaration that describes it
    # (nixidae/nixidae#600).
    Cxx("return uri ? nix::openStore(*uri) : nix::openStore();")


# --- what the module does before a caller exists -------------------

# Neither of these is surface. They are declared because this is
# where a module's C++ facts live, and a module that does not bind
# libstore needs neither - which is what the emitter used to assume
# and get wrong.


@needs(Local("nix/store/store-reference.hh"))
def render_store_reference(uri: Str, with_params: Bint = True) -> Str:
    """Parse a store URI and render it back, as Nix normalises it.

    String in, string out. *with_params* false drops the query
    parameters. It never collapses to ``daemon`` the way an opened
    store's own URI can."""
    Cxx("""
        return nix::StoreReference::parse(uri).render(with_params);
    """)


@needs(
    Local("nix/store/store-registration.hh"),
    Local("nix/util/experimental-features.hh"),
    Local("nix/util/json-utils.hh"),
)
def store_types_json() -> Str:
    """Every registered store type, in JSON, keyed by its name.

    Each entry holds ``doc``, ``uri-schemes``, ``settings`` and
    ``experimentalFeature``, as ``nix __dump-cli`` prints them under
    ``stores``. ``settings`` are the settings a URI can set, each at its
    default, in the shape :func:`settings_json` gives.

    The registry fills at load, one entry per linked store, and grows
    when a caller registers a store of its own."""
    # main.cc:204
    Cxx("""
        auto out = nlohmann::json::object();
        for (auto & [name, implementation] : nix::Implementations::registered()) {
            auto & entry = out[name];
            entry["doc"] = implementation.doc;
            entry["uri-schemes"] = implementation.uriSchemes;
            entry["settings"] = implementation.getConfig()->toJSON();
            entry["experimentalFeature"] = implementation.experimentalFeature;
        }
        return out.dump();
    """)


@needs(Local("huggorm_decl/cpp/libstore.hpp"))
@binds("huggorm::init_libstore")
@startup
def _init_libstore() -> None:
    """Initialise libstore, once, at import.

    libstore does not raise when it has not been initialised: it
    ABORTS the process, with "The program must call nix::initNix()
    before calling any libstore library functions". A binding cannot
    let a caller discover that, so this runs before anything else in
    the module - including the imports, which run another module's
    initialisation.
    """


# No translator here. nanobind's translators serve the whole process,
# and this module imports `path`, whose translator is registered
# first. A second one here would emit the catch chain twice.
