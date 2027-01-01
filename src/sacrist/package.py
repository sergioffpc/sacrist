"""A sacrist package: its root directory and its manifest."""

from collections.abc import Mapping
import dataclasses
import enum
import os
import pathlib
import re

from sacrist import editions
from sacrist import errors
from sacrist import lints as lints_lib
from sacrist import manifest as manifest_lib
from sacrist import profiles

MANIFEST_NAME = "sacrist.toml"

# The standard of a package whose manifest does not set one.
DEFAULT_CXX = 23

# The standards that `cxx` accepts: those that CMake 3.25 knows.
CXX_STANDARDS = (98, 11, 14, 17, 20, 23, 26)

LIBSTDCXX = "libstdc++"
LIBCXX = "libc++"

# The standard libraries that `stdlib` accepts.
STDLIBS = (LIBSTDCXX, LIBCXX)

# The name of a package, of a binary or of a dependency ends up in file names
# and in CMake target names. No file that sacrist or CMake generates has a name
# of this form with no extension.
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_NAME_RULE = "have only letters, digits, '-' and '_', and start with a letter"

# The hash of a commit, whole or cut, with SHA-1 or SHA-256.
_HASH = re.compile(r"[0-9a-fA-F]{7,64}")

# The names that CMake lets a target have, without those that it would give to
# the linker as a flag.
_TARGET = re.compile(r"[A-Za-z0-9_.+:][A-Za-z0-9_.+:-]*")

_PATH_OF_SOURCE = "the path of a source, from the root of the package"

# The keys of each table of the manifest that is read here. Those of
# `[lints]` are in `lints.KEYS`. A table takes no key but these.
_PACKAGE_KEYS = {
    "name": manifest_lib.string_key(required=True),
    "version": manifest_lib.string_key(),
    "edition": manifest_lib.choice_key(*editions.EDITIONS),
    "cxx": manifest_lib.choice_key(*CXX_STANDARDS),
    "stdlib": manifest_lib.choice_key(*STDLIBS),
    "exceptions": manifest_lib.boolean_key(),
    "rtti": manifest_lib.boolean_key(),
    # It belongs to plugins: whatever it holds is ignored.
    "metadata": manifest_lib.any_key(),
}
_LIB_KEYS = {
    "type": manifest_lib.choice_key("static", "shared"),
    "whole-archive": manifest_lib.boolean_key(),
}
_BIN_KEYS = {
    "name": manifest_lib.string_key(required=True),
    "path": manifest_lib.Key(
        _PATH_OF_SOURCE,
        lambda value: isinstance(value, str) and value != "",
    ),
}


class ReferenceKind(enum.Enum):
    """What says which commit of a dependency to build.

    The value is its key in the manifest. A dependency has one of them, or
    none for the default branch of its repository.
    """

    TAG = "tag"
    REV = "rev"
    BRANCH = "branch"


def _is_argument(value: object) -> bool:
    """Returns whether a value is text that git can get as an argument."""
    return isinstance(value, str) and value != "" and value.isprintable()


_DEPENDENCY_KEYS = {
    "git": manifest_lib.Key(
        "the URL or the path of a git repository",
        _is_argument,
        required=True,
    ),
    "tag": manifest_lib.Key("the name of a tag", _is_argument),
    "rev": manifest_lib.Key(
        "the hash of a commit, with at least 7 digits",
        lambda value: (
            isinstance(value, str) and _HASH.fullmatch(value) is not None
        ),
    ),
    "branch": manifest_lib.Key("the name of a branch", _is_argument),
    "targets": manifest_lib.Key(
        "an array of the names of CMake targets, with at least one",
        lambda value: (
            isinstance(value, list)
            and value != []
            and all(isinstance(item, str) for item in value)
        ),
    ),
}


@dataclasses.dataclass(frozen=True)
class Dependency:
    """A library in git that the package uses.

    Attributes:
        name: The name of the dependency, which is that of its CMake
            package.
        git: The URL or the path of its repository, as the manifest has it.
        kind: What `reference` is, or None for the default branch of the
            repository, which the repository chooses.
        reference: The tag, the hash of the commit or the branch to build.
            Empty for the default branch.
        chosen_targets: The CMake targets that the manifest names. Empty
            when it names none.
    """

    name: str
    git: str
    kind: ReferenceKind | None
    reference: str
    chosen_targets: tuple[str, ...] = ()

    @property
    def targets(self) -> tuple[str, ...]:
        """The CMake targets that the package is linked to."""
        return self.chosen_targets or (f"{self.name}::{self.name}",)


@dataclasses.dataclass(frozen=True)
class DeclaredBinary:
    """A binary that a `[[bin]]` table of the manifest declares.

    Attributes:
        name: The name of the binary.
        path: The source with its `main`, or None when the table has no
            `path`: it is then found by the name.
        table: The table, which a mistake found later is reported to.
    """

    name: str
    path: pathlib.Path | None
    table: manifest_lib.Table = dataclasses.field(compare=False, repr=False)


@dataclasses.dataclass(frozen=True)
class Package:
    """A package, as its manifest describes it.

    Attributes:
        root: The directory that holds the manifest.
        name: The name of the package, of its library and of the binary
            that `src/main.cpp` is built as.
        edition: The edition, which decides what the presets mean.
        cxx: The C++ standard, such as 23.
        stdlib: The C++ standard library, "libstdc++" or "libc++".
        exceptions: Whether the C++ code may use exceptions.
        rtti: Whether the C++ code may use `dynamic_cast` and `typeid`.
        lints: The compiler warnings of the package's own code.
        lib_type: The type of the library, "static" or "shared".
        whole_archive: Whether each binary keeps the whole library, and not
            only what something refers to: every object of a static one
            and, under the strict preset, a shared one that nothing refers
            to.
        bins: The binaries that the manifest declares.
        hardening: The hardening mode of the standard library in each
            profile whose table in the manifest sets one.
        dependencies: The libraries that the package uses, in the order of
            the manifest.
    """

    root: pathlib.Path
    name: str
    edition: str
    cxx: int
    stdlib: str
    exceptions: bool
    rtti: bool
    lints: lints_lib.Lints
    lib_type: str = "static"
    whole_archive: bool = False
    bins: tuple[DeclaredBinary, ...] = ()
    hardening: Mapping[profiles.Profile, str] = dataclasses.field(
        default_factory=dict
    )
    dependencies: tuple[Dependency, ...] = ()

    @property
    def main(self) -> pathlib.Path:
        """The source of the binary that is named after the package."""
        return self.root / "src" / "main.cpp"


def is_name(name: str) -> bool:
    """Returns whether a name can name a package or a binary."""
    return _NAME.fullmatch(name) is not None


def show_reference(kind: ReferenceKind | None, reference: str) -> str:
    """Returns a reference as a message shows it, such as `the tag "v1"`.

    Args:
        kind: What the reference is, or None for the default branch.
        reference: The tag, the hash or the branch.
    """
    if kind is None:
        return "the default branch"
    return f"the {kind.value} {manifest_lib.show(reference)}"


def is_commit_of(
    kind: ReferenceKind | None, reference: str, commit: str
) -> bool:
    """Returns whether a reference can be to a commit, going by their text.

    Args:
        kind: What the reference is, or None for the default branch.
        reference: The tag, the hash or the branch.
        commit: The whole hash of the commit, in lowercase.

    Returns:
        Whether the hash of a `rev` is that of the commit, whole or cut. A
        tag and a branch can be to any commit.
    """
    return kind is not ReferenceKind.REV or commit.startswith(reference.lower())


def check_name(name: str, kind: str = "package") -> None:
    """Checks that a name can name a package or a binary.

    Args:
        name: The name to check.
        kind: What the name is for, "package" or "binary".

    Raises:
        errors.SacristError: The name is not valid.
    """
    if not is_name(name):
        raise errors.SacristError(
            f"{name!r} is not a valid {kind} name: it must {_NAME_RULE}"
        )


def read_package(
    start: pathlib.Path,
) -> tuple[Package, manifest_lib.Manifest]:
    """Reads the package that a directory belongs to.

    Args:
        start: The directory to search from. The root of the package is the
            nearest directory, from this one upwards, with a manifest.

    Returns:
        The package and its manifest. The mistakes found in the manifest
        are not reported yet: its `check` does that, and until it passes
        the package holds a default for whatever has a mistake.

    Raises:
        errors.SacristError: No manifest was found, or it is not TOML.
    """
    start = start.resolve()
    root = next(
        (d for d in (start, *start.parents) if (d / MANIFEST_NAME).is_file()),
        None,
    )
    if root is None:
        raise errors.SacristError(
            f"could not find {MANIFEST_NAME} in {start} or any parent directory"
        )

    manifest = manifest_lib.Manifest(root / MANIFEST_NAME)
    package = manifest.table("package", _PACKAGE_KEYS, required=True)
    package_name = _name(package) or ""
    edition = package.get("edition", editions.DEFAULT)
    lib = manifest.table("lib", _LIB_KEYS)
    bins = []
    for table in manifest.tables("bin", _BIN_KEYS):
        name = _name(table)
        if name is not None and not table.has("path"):
            bins.append(DeclaredBinary(name, None, table))
        path = table.get("path")
        if path is None:
            continue
        # The path is compared with those of the sources found in src/.
        source = pathlib.Path(os.path.normpath(root / path))
        if not source.is_relative_to(root):
            table.report(
                "path",
                f"is {manifest_lib.show(path)}, which is outside the package",
            )
        elif name is not None:
            bins.append(DeclaredBinary(name, source, table))
    lints = lints_lib.from_manifest(
        manifest.table("lints", lints_lib.KEYS), edition
    )
    # The strict preset changes the defaults of `stdlib` and `exceptions`, and
    # what the manifest sets always wins.
    return (
        Package(
            root=root,
            name=package_name,
            edition=edition,
            cxx=package.get("cxx", DEFAULT_CXX),
            stdlib=package.get("stdlib", LIBCXX if lints.strict else LIBSTDCXX),
            exceptions=package.get("exceptions", not lints.strict),
            # Without RTTI, a `dynamic_cast` in a dependency may crash.
            rtti=package.get("rtti", True),
            lints=lints,
            lib_type=lib.get("type", "static"),
            whole_archive=lib.get("whole-archive", False),
            bins=tuple(bins),
            hardening=profiles.hardening_from_manifest(manifest),
            dependencies=_dependencies(manifest),
        ),
        manifest,
    )


def _dependencies(
    manifest: manifest_lib.Manifest,
) -> tuple[Dependency, ...]:
    """Reads the `[dependencies]` of a manifest.

    Args:
        manifest: The manifest. The mistakes of the table are reported to
            it.

    Returns:
        The dependencies that have no mistake.
    """
    dependencies = []
    tables = manifest.chosen_tables(
        "dependencies", _DEPENDENCY_KEYS, is_name, _NAME_RULE
    )
    for name, table in tables.items():
        targets = _targets(table)
        given = [kind for kind in ReferenceKind if table.has(kind.value)]
        if len(given) > 1:
            others = " and ".join(kind.value for kind in given[1:])
            table.report(
                given[0].value,
                f"is set beside {others}: only one of tag, rev and branch "
                "may be set",
            )
        else:
            kind = given[0] if given else None
            reference = table.get(kind.value) if kind else ""
            git = table.get("git")
            if git is not None and reference is not None:
                dependencies.append(
                    Dependency(name, git, kind, reference, targets)
                )
    return tuple(dependencies)


def _targets(table: manifest_lib.Table) -> tuple[str, ...]:
    """Reads the `targets` of a dependency.

    Args:
        table: The table of the dependency. A name that no CMake target can
            have, or that is there twice, is reported to it.

    Returns:
        The names, or none when the table has no valid `targets`.
    """
    targets: list[str] = table.get("targets", [])
    for name in targets:
        if not _TARGET.fullmatch(name):
            table.report(
                "targets",
                f"has {manifest_lib.show(name)}, but must have the names of "
                'CMake targets, such as "fmt::fmt-header-only"',
            )
        elif targets.count(name) > 1:
            table.report(
                "targets", f"has {manifest_lib.show(name)} more than once"
            )
    return tuple(targets)


def _name(table: manifest_lib.Table) -> str | None:
    """Reads the `name` of a table, which names a package or a binary.

    Args:
        table: The table. A name that breaks the rule is reported to it.

    Returns:
        The name, or None when the table has none that is valid.
    """
    name: str | None = table.get("name")
    if name is None or is_name(name):
        return name
    table.report("name", f"is {manifest_lib.show(name)}, but must {_NAME_RULE}")
    return None
