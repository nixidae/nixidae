"""
nix::SourceAccessor: ``huggorm_decl/cpp/source_accessor.hpp``.

A file tree Nix reads (nixidae/nixidae#737). A subclass answers four hooks, and
Nix reads through them wherever it takes an accessor::

    class Memory(SourceAccessor):
        def __init__(self, files):
            super().__init__()
            self.files = files

        def maybe_lstat(self, path):
            if path in self.files:
                return Stat(FileType.REGULAR, len(self.files[path]))
            ...

        def read_file(self, path):
            return self.files[path]

A path is absolute within the tree: the root is ``/``. A subclass made
over another accessor forwards what it does not override, and :func:`super`
reaches the one below.

In process, or EXPERIMENTALLY from a remote client that enables
callbacks: the server then calls the client's accessor back over the
connection for every read (nixidae/nixidae#738).
"""

from huggorm_decl.decl.path import StorePath
from huggorm_decl.decl.words import FileType
from huggorm_dsl.declare import (
    NIX_2_37,
    U64,
    Bint,
    Bytes,
    Cxx,
    Filename,
    Local,
    LookupMap,
    Map,
    Opt,
    Path,
    Str,
    Vec,
    batch_of,
    binding,
    calls_back,
    header,
    in_process,
    needs,
    reads,
    virtual,
    wire_value,
)


@header(Local("nix/util/source-accessor.hh"))
@binding(cxx="nix::SourceAccessor::Stat", threading="pool", blocking=False)
@wire_value(
    # PARTS: `Stat` has no comparison of its own.
    compare="parts",
)
class Stat:
    """What one file system object is, without following a symlink.

    A value, so a remote accessor's answer crosses as a copy."""

    # WIRE ORDER: the parts, in the order the constructor takes them.

    def __init__(self, type: FileType, file_size: Opt[U64] = None, is_executable: Bint = False) -> None:
        """Describe an object. Only a regular file has a size or an
        executable bit."""
        Cxx("""
            new (self) nix::SourceAccessor::Stat{
                .type = type, .fileSize = file_size, .isExecutable = is_executable};
        """)

    @reads("type")
    def type(self) -> FileType:
        """What kind of object this is."""

    @reads("fileSize")
    def file_size(self) -> Opt[U64]:
        """A regular file's size, when the accessor knows it."""

    @reads("isExecutable")
    def is_executable(self) -> Bint:
        """Whether a regular file is executable."""


@in_process
@calls_back
@header(Local("huggorm_decl/cpp/source_accessor.hpp"))
@binding(cxx="huggorm::SourceAccessor", holder="shared_ptr", threading="pool", blocking=True)
class SourceAccessor:
    """A file tree Nix reads. See the module."""

    def __init__(self, below: Opt[SourceAccessor] = None) -> None:
        """An accessor over *below*, or over nothing."""

    @virtual
    def maybe_lstat(self, path: Str) -> Opt[Stat]:
        """What is at *path*, or None when nothing is."""

    if NIX_2_37:

        @virtual
        def read_directory(self, path: Str) -> LookupMap[Filename, Opt[FileType]]:
            """The entries of the directory at *path*, each with its type.
            None for a type the accessor does not know: Nix asks
            :meth:`maybe_lstat` for it when it needs it. A name Nix refuses
            as a directory entry (empty, ``.``, ``..``, a ``/``) raises."""
    else:

        @virtual
        def read_directory(self, path: Str) -> Map[Str, Opt[FileType]]:
            """The entries of the directory at *path*, each with its type.
            None for a type the accessor does not know: Nix asks
            :meth:`maybe_lstat` for it when it needs it."""

    @virtual
    def read_link(self, path: Str) -> Str:
        """The target of the symlink at *path*."""

    @virtual
    def read_file(self, path: Str) -> Bytes:
        """The contents of the regular file at *path*. Not a symlink's
        target: Nix follows a symlink itself."""

    @virtual
    @batch_of("read_file")
    def read_files(self, paths: Vec[Str]) -> Vec[Bytes]:
        """The contents of each regular file in *paths*, in order, as
        :meth:`read_file` answers each. huggorm asks for many at once where
        Nix reads them all, as a copy into the store does."""

    def fingerprint(self) -> Opt[Str]:
        """What names the whole tree in Nix's fetcher cache, or None for
        a tree nothing names: Nix hashes such a tree each time it needs
        its store path.

        A git commit's accessor has one. A wrapper over an accessor Nix
        made answers as that accessor does. A subclass has none, even
        over an accessor that has one: it may hide or change a file."""
        Cxx("return self.getFingerprint(nix::CanonPath::root).second;")

    def lstat(self, path: Str) -> Stat:
        """What is at *path*. Raises Nix's error when nothing is:
        ``path '«unknown»/x' does not exist``."""
        Cxx("return self.lstat(nix::CanonPath(path));")

    @needs(Local("nix/util/nar-listing.hh"), Local("nlohmann/json.hpp"))
    def list_nar(self, path: Str, recursive: Bint = False) -> Str:
        """The object at *path* as JSON text, as ``nix nar ls --json``
        prints it: ``listNarShallow``, or ``listNarDeep`` when
        *recursive*. A regular file in a NAR carries its ``narOffset``."""
        Cxx("""
            nix::CanonPath at{path};
            nlohmann::json j = recursive ? nlohmann::json(nix::listNarDeep(self, at))
                                         : nlohmann::json(nix::listNarShallow(self, at));
            return j.dump();
        """)


@header(Local("huggorm_decl/cpp/source_accessor.hpp"))
# Blocking: `supply` and `supply_shape` hash everything they are given.
@binding(cxx="huggorm::Mount", holder="shared_ptr", threading="pool", blocking=True)
class Mount:
    """A tree an :class:`EvalState` shows at a store path: what :meth:`EvalState.mount`
    answers.

    Nix cannot replace a mounted tree, so the state mounts this once and
    :meth:`rebind` swaps the tree behind it. A client that reconnects and
    claims the state rebinds its mount to the accessor it holds now."""

    # nixidae/nixidae#738

    def path(self) -> StorePath:
        """The store path the tree is shown at."""
        Cxx("return self.path();")

    def is_mounted(self) -> Bint:
        """Whether the evaluator reads the tree through this mount. False
        when the store already held the path: the evaluator then reads
        the store's own copy."""
        Cxx("return self.isMounted();")

    def rebind(self, accessor: SourceAccessor) -> None:
        """Show *accessor*'s tree at this path from now on. It must hold
        the same files: the path names their content, and the evaluator
        keeps what it read through the old tree."""
        Cxx("self.rebind(accessor);")

    def lacking(self) -> Vec[Str]:
        """The paths of shown files whose bytes the state does not hold,
        one for each distinct content: what a read would ask the client
        for."""
        Cxx("return self.lacking();")

    def lacking_among(self, among: Vec[Str]) -> Vec[Str]:
        """As :meth:`lacking`, of the paths *among* only, such as the files an
        earlier evaluation read. A path the tree does not show is not
        lacking."""
        Cxx("return self.lackingAmong(among);")

    def read_paths(self) -> Vec[Str]:
        """Every path in the tree whose bytes the evaluator read through
        this mount, whether the state held them or a read asked the
        client: what a later show of the tree is likely to read again."""
        Cxx("return self.readPaths();")

    def supply(self, contents: Vec[Bytes]) -> U64:
        """Keep *contents*, the bytes of files the tree was shown with,
        in the state, so no read asks the client for them. Answers how
        many the state holds now: past its budget it keeps no more, and
        those files are read through the tree. Bytes whose hash is no
        file shown are refused.

        BLOCKS: it hashes every file."""
        Cxx("""
            uint64_t held = 0;
            for (auto & data : contents)
                held += self.supply(std::string(data.c_str(), data.size()));
            return held;
        """)

    def shape_lacking(self) -> Vec[Str]:
        """The hashes of the shape's chunks the state does not hold, each
        once: what :meth:`supply_shape` takes. Empty once the mount knows the
        whole shape, and for a mount shown with none."""
        Cxx("return self.shapeLacking();")

    def supply_shape(self, chunks: Vec[Bytes]) -> Bint:
        """Take *chunks*, chunks of the shape the tree was shown with
        (:meth:`TreeShape.chunks`), and keep them in the state for later
        shows. Answers whether the mount knows the whole shape now: until
        it does, the evaluator reads the shape through the tree, and
        :meth:`lacking` and :meth:`lacking_among` know only what the state read.
        Bytes whose hash is no chunk shown are refused.

        BLOCKS: it hashes every chunk."""
        Cxx("""
            bool complete = false;
            for (auto & data : chunks)
                complete = self.supplyShape(std::string(data.c_str(), data.size()));
            return complete;
        """)


@needs(Local("huggorm_decl/cpp/source_accessor.hpp"))
def filesystem_accessor(root: Path) -> SourceAccessor:
    """The file tree at *root* on this machine, read as Nix reads one.

    Nix's own accessor (``makeFSSourceAccessor``): it does not follow a
    symlink, and a path cannot leave *root* through ``..``. Hand it to
    :meth:`Store.add_accessor_to_store`, or to :meth:`EvalState.mount` over a
    connection with experimental callbacks to evaluate this machine's
    files on a server."""
    # nixidae/nixidae#738
    Cxx("""
        return std::make_shared<huggorm::SourceAccessor>(
            nix::makeFSSourceAccessor(std::filesystem::absolute(root)).get_ptr());
    """)


@needs(
    Local("huggorm_decl/cpp/source_accessor.hpp"),
    Local("nix/util/file-system.hh"),
    Local("nix/util/nar-accessor.hh"),
)
def nar_accessor(nar: Path) -> SourceAccessor:
    """The file tree inside the NAR file at *nar*, as ``nix nar ls``
    reads one. The whole NAR is read into memory and parsed once, so a
    file that is not a NAR raises here."""
    Cxx("""
        return std::make_shared<huggorm::SourceAccessor>(
            std::shared_ptr<nix::SourceAccessor>(nix::makeNarAccessor(nix::readFile(nar)).get_ptr()));
    """)
