"""A sacrist package: its root directory and its manifest."""

import collections
from collections.abc import Mapping, Sequence
import dataclasses
import difflib
import enum
import os
import pathlib
import re

from sacrist import editions
from sacrist import errors
from sacrist import lints as lints_lib
from sacrist import manifest as manifest_lib
from sacrist import options as options_lib
from sacrist import profiles

MANIFEST_NAME = "sacrist.toml"

# The standard of a package whose manifest does not set one.
DEFAULT_CXX = 23

# The standards that `cxx` accepts: those that CMake 4.2.3 knows.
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

# CMake and Ninja put what they make of a name, or of two, in the name of a
# file. `docs/design.md` says how this leaves room for it.
LONGEST_NAME = 64

# The hash of a commit, whole or cut, with SHA-1 or SHA-256.
_HASH = re.compile(r"[0-9a-fA-F]{7,64}")

# The names that CMake lets a target have, without those that it would give to
# the linker as a flag.
_TARGET = re.compile(r"[A-Za-z0-9_.+:][A-Za-z0-9_.+:-]*")

# The names that a CMake package may have here: no character of them means
# anything to CMake or in the name of a file.
_CMAKE_PACKAGE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")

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


class Purpose(enum.Enum):
    """What a dev-dependency is for. The value is the one in its `for`."""

    TEST = "test"
    BENCH = "bench"


def _is_argument(value: object) -> bool:
    """Returns whether a value is text that git can get as an argument."""
    return isinstance(value, str) and value != "" and value.isprintable()


def _names_key(what: str) -> manifest_lib.Key:
    """Returns a key whose value is an array with at least one name.

    Args:
        what: What the names are of, in the plural.
    """
    return manifest_lib.Key(
        f"an array of the names of {what}, with at least one",
        lambda value: (
            isinstance(value, list)
            and value != []
            and all(isinstance(item, str) for item in value)
        ),
    )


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
    "provides": _names_key("CMake packages"),
    "targets": _names_key("CMake targets"),
    "options": options_lib.key(),
    "deps": _names_key("dependencies"),
}
_DEV_DEPENDENCY_KEYS = {
    **_DEPENDENCY_KEYS,
    "for": manifest_lib.Key(
        'an array with "test", "bench" or both',
        lambda value: (
            value in (["test"], ["bench"], ["test", "bench"], ["bench", "test"])
        ),
    ),
}


@dataclasses.dataclass(frozen=True)
class Dependency:
    """A library in git that the package uses.

    Attributes:
        name: The name of the dependency.
        git: The URL or the path of its repository, as the manifest has it.
        kind: What `reference` is, or None for the default branch of the
            repository, which the repository chooses.
        reference: The tag, the hash of the commit or the branch to build.
            Empty for the default branch.
        chosen_targets: The CMake targets that the manifest names. Empty
            when it names none.
        provides: The CMake packages that the manifest says it has. Empty
            when it says none.
        options: The CMake options of its build that the manifest sets.
        deps: The names of the dependencies that its build uses.
        purposes: What uses it, for a dev-dependency. Empty for one of
            `[dependencies]`, which everything uses.
    """

    name: str
    git: str
    kind: ReferenceKind | None
    reference: str
    chosen_targets: tuple[str, ...] = ()
    provides: tuple[str, ...] = ()
    options: tuple[options_lib.Option, ...] = ()
    deps: tuple[str, ...] = ()
    purposes: tuple[Purpose, ...] = ()

    @property
    def cmake_packages(self) -> tuple[str, ...]:
        """The names that `find_package` finds it by."""
        return self.provides or (self.name,)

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
        edition: The edition, which decides what the strict preset means.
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
        dev_dependencies: Those that only its tests and benchmarks use, in the
            same order. Neither its library nor its binaries get them.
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
    dev_dependencies: tuple[Dependency, ...] = ()

    @property
    def all_dependencies(self) -> tuple[Dependency, ...]:
        """Every dependency, whatever uses it: what the lockfile has."""
        return (*self.dependencies, *self.dev_dependencies)

    def dependencies_for(
        self, purpose: Purpose | None
    ) -> tuple[Dependency, ...]:
        """Returns the dependencies that a build needs.

        Args:
            purpose: What is built besides the library and the binaries, or
                None for those alone.

        Returns:
            Those of `[dependencies]`, and then the dev-dependencies for the
            purpose.
        """
        return (
            *self.dependencies,
            *(
                each
                for each in self.dev_dependencies
                if purpose in each.purposes
            ),
        )

    @property
    def main(self) -> pathlib.Path:
        """The source of the binary that is named after the package."""
        return self.root / "src" / "main.cpp"


def broken_rule(name: str) -> str | None:
    """Says what is wrong with the name of a package or of a binary.

    Args:
        name: The name.

    Returns:
        What the name must do and does not, as it follows "must" in an error,
        or None for a name that is valid.
    """
    if _NAME.fullmatch(name) is None:
        return _NAME_RULE
    if len(name) > LONGEST_NAME:
        return f"have at most {LONGEST_NAME} characters"
    return None


def is_name(name: str) -> bool:
    """Returns whether a name can name a package or a binary."""
    return broken_rule(name) is None


def is_cmake_package(name: str) -> bool:
    """Returns whether `provides` takes a name for that of a CMake package."""
    return _CMAKE_PACKAGE.fullmatch(name) is not None


def in_build_order(
    dependencies: Sequence[Dependency],
) -> tuple[Dependency, ...]:
    """Returns some dependencies with the `deps` of each one before it.

    Args:
        dependencies: The dependencies, none of which needs itself. What one
            names in `deps` and is not among them is ignored.

    Returns:
        The same ones. One that nothing names stays after those that came
        before it.
    """
    by_name = {each.name: each for each in dependencies}
    ordered: dict[str, Dependency] = {}
    waiting = [(each, False) for each in reversed(dependencies)]
    while waiting:
        each, has_deps = waiting.pop()
        if each.name in ordered:
            continue
        if has_deps:
            ordered[each.name] = each
            continue
        waiting.append((each, True))
        waiting += [
            (by_name[name], False)
            for name in reversed(each.deps)
            if name in by_name
        ]
    return tuple(ordered.values())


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
    """Checks that a name can name a package, a binary or a dependency.

    Args:
        name: The name to check.
        kind: What the name is for, "package", "binary" or "dependency".

    Raises:
        errors.SacristError: The name is not valid.
    """
    if rule := broken_rule(name):
        raise errors.SacristError(
            f"{name!r} is not a valid {kind} name: it must {rule}"
        )


def find_root(start: pathlib.Path) -> pathlib.Path:
    """Finds the root of the package that a directory belongs to.

    Args:
        start: The directory to search from.

    Returns:
        The nearest directory, from this one upwards, with a manifest.

    Raises:
        errors.SacristError: There is none.
    """
    start = start.resolve()
    for directory in (start, *start.parents):
        if (directory / MANIFEST_NAME).is_file():
            return directory
    raise errors.SacristError(
        f"could not find {MANIFEST_NAME} in {start} or any parent directory"
    )


def read_package(
    start: pathlib.Path, text: str | None = None
) -> tuple[Package, manifest_lib.Manifest]:
    """Reads the package that a directory belongs to.

    Args:
        start: The directory to search from, as `find_root` does.
        text: What to read in place of the content of the manifest, if
            anything.

    Returns:
        The package and its manifest. The mistakes found in the manifest
        are not reported yet: its `check` does that, and until it passes
        the package holds a default for whatever has a mistake.

    Raises:
        errors.SacristError: No manifest was found, or it is not TOML.
    """
    root = find_root(start)
    manifest = manifest_lib.Manifest(root / MANIFEST_NAME, text)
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
    hardening = profiles.hardening_from_manifest(manifest)
    used, dev = _dependencies(manifest)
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
            hardening=hardening,
            dependencies=used,
            dev_dependencies=dev,
        ),
        manifest,
    )


def _dependencies(
    manifest: manifest_lib.Manifest,
) -> tuple[tuple[Dependency, ...], tuple[Dependency, ...]]:
    """Reads the `[dependencies]` and `[dev-dependencies]` of a manifest.

    Args:
        manifest: The manifest. The mistakes of the tables are reported to
            it.

    Returns:
        The dependencies and the dev-dependencies that have no mistake.
    """
    tables = manifest.chosen_tables(
        "dependencies", _DEPENDENCY_KEYS, broken_rule
    )
    used = [_dependency(name, table) for name, table in tables.items()]
    dev_tables = manifest.chosen_tables(
        "dev-dependencies", _DEV_DEPENDENCY_KEYS, broken_rule
    )
    dev = [
        _dependency(name, table, _purposes(table))
        for name, table in dev_tables.items()
    ]
    for name in dev_tables:
        if name in tables:
            manifest.report(
                "[dev-dependencies]",
                f"{name} is in [dependencies] too, which tests and benchmarks "
                "also use: only one of them may have it",
            )
    _check_provided([*tables.items(), *dev_tables.items()])
    _check_deps(tables, dev_tables)
    return tuple(filter(None, used)), tuple(filter(None, dev))


def _purposes(table: manifest_lib.Table) -> tuple[Purpose, ...]:
    """Reads what a dev-dependency is for.

    Args:
        table: Its table.

    Returns:
        The purposes, always in the same order: all of them if the table
        does not say.
    """
    chosen = table.get("for", [purpose.value for purpose in Purpose])
    return tuple(purpose for purpose in Purpose if purpose.value in chosen)


def _dependency(
    name: str,
    table: manifest_lib.Table,
    purposes: tuple[Purpose, ...] = (),
) -> Dependency | None:
    """Reads a dependency.

    Args:
        name: Its name.
        table: Its table. A mistake in it is reported to it.
        purposes: What a dev-dependency is for.

    Returns:
        The dependency, or None if the table does not say what to build.
    """
    targets = _names(
        table,
        "targets",
        _TARGET,
        'CMake targets, such as "fmt::fmt-header-only"',
    )
    provides = _names(
        table, "provides", _CMAKE_PACKAGE, 'CMake packages, such as "GTest"'
    )
    options = options_lib.from_manifest(table, "options")
    given = [kind for kind in ReferenceKind if table.has(kind.value)]
    if len(given) > 1:
        others = " and ".join(kind.value for kind in given[1:])
        table.report(
            given[0].value,
            f"is set beside {others}: only one of tag, rev and branch "
            "may be set",
        )
        return None
    kind = given[0] if given else None
    reference = table.get(kind.value) if kind else ""
    git = table.get("git")
    if git is None or reference is None:
        return None
    return Dependency(
        name,
        git,
        kind,
        reference,
        targets,
        provides,
        options=options,
        deps=tuple(table.get("deps", [])),
        purposes=purposes,
    )


def _check_provided(tables: list[tuple[str, manifest_lib.Table]]) -> None:
    """Reports a name in `provides` that is also that of another dependency.

    Args:
        tables: The name and the table of each dependency. What is wrong with
            a name by itself, and a dependency that is there twice, are
            reported elsewhere.
    """
    names = {name: table.where for name, table in reversed(tables)}
    providers: dict[str, tuple[str, str]] = {}
    for name, table in tables:
        for provided in table.get("provides", []):
            if provided == name or not is_cmake_package(provided):
                continue
            shown = manifest_lib.show(provided)
            provider, where = providers.setdefault(
                provided, (name, table.where)
            )
            if provided in names:
                table.report(
                    "provides",
                    f"has {shown}, which is the name of {names[provided]}",
                )
            elif provider != name:
                table.report(
                    "provides", f"has {shown}, which {where} provides too"
                )


def _check_deps(
    tables: Mapping[str, manifest_lib.Table],
    dev_tables: Mapping[str, manifest_lib.Table],
) -> None:
    """Reports what cannot be in the `deps` of a dependency.

    Args:
        tables: The table of each of `[dependencies]`, by its name.
        dev_tables: The same for `[dev-dependencies]`. A dependency that is in
            both is reported elsewhere.
    """
    # Every build has those of `[dependencies]`.
    purposes = {
        **{name: _purposes(table) for name, table in dev_tables.items()},
        **dict.fromkeys(tables, tuple(Purpose)),
    }
    others = {**dev_tables, **tables}
    uses: dict[str, list[str]] = {}
    for name, table in [*tables.items(), *dev_tables.items()]:
        names: list[str] = table.get("deps", [])
        uses[name] = [each for each in names if each in purposes]
        for each in names:
            shown = manifest_lib.show(each)
            if each == name:
                table.report("deps", f"has {shown}, which is its own name")
            elif each not in purposes:
                close = difflib.get_close_matches(
                    each, [other for other in purposes if other != name], n=1
                )
                hint = f": did you mean {close[0]}?" if close else ""
                table.report(
                    "deps",
                    f"has {shown}, which is in neither [dependencies] nor "
                    f"[dev-dependencies]{hint}",
                )
            elif name in tables and each not in tables:
                table.report(
                    "deps",
                    f"has {shown}, which only tests and benchmarks have: move "
                    "it to [dependencies]",
                )
            elif name not in tables and (
                missing := [
                    purpose.value
                    for purpose in purposes[name]
                    if purpose not in purposes[each]
                ]
            ):
                table.report(
                    "deps",
                    f"has {shown}, which is not for "
                    f"{manifest_lib.show(missing[0])} as this one is: add it "
                    f"to the for of {dev_tables[each].where}",
                )
            elif names.count(each) > 1:
                table.report("deps", f"has {shown} more than once")
        _check_sources(table, {each: others[each] for each in uses[name]})
    _check_cycles(uses, others)


def _check_sources(
    table: manifest_lib.Table, used: Mapping[str, manifest_lib.Table]
) -> None:
    """Reports the options that give a library other sources than its `deps`.

    `FetchContent` takes them without asking anyone.

    Args:
        table: The table of the dependency.
        used: The table of each of its `deps`, by its name.
    """
    for name, other in used.items():
        names = {name, *other.get("provides", [])}
        options = {f"FETCHCONTENT_SOURCE_DIR_{each.upper()}" for each in names}
        for option in sorted(options & {*table.get("options", {})}):
            table.report(
                "options",
                f"has {option}, which an option cannot set: the library uses "
                f"{name}, which is in its deps",
            )


def _check_cycles(
    uses: Mapping[str, list[str]], tables: Mapping[str, manifest_lib.Table]
) -> None:
    """Reports the dependencies that need each other, in `deps`.

    Args:
        uses: What each dependency uses, by its name. One that uses itself is
            reported elsewhere.
        tables: The table of each dependency, by its name.
    """
    reported: set[str] = set()
    for name in uses:
        # The shortest way from each dependency that this one needs.
        ways = {each: [name, each] for each in uses[name] if each != name}
        waiting = list(ways)
        for each in waiting:
            for other in uses[each]:
                if other not in ways:
                    ways[other] = [*ways[each], other]
                    waiting.append(other)
        if name in ways and reported.isdisjoint(ways[name]):
            reported.update(ways[name])
            tables[name].report(
                "deps",
                f"has {manifest_lib.show(ways[name][1])}, which needs this one "
                f"in turn: {' -> '.join(ways[name])}",
            )


def _names(
    table: manifest_lib.Table, key: str, pattern: re.Pattern[str], what: str
) -> tuple[str, ...]:
    """Reads an array of names of a dependency.

    Args:
        table: The table of the dependency. A name that breaks the rule, or
            that is there twice, is reported to it.
        key: The key of the array.
        pattern: What a name has to match.
        what: What the names are of, with an example, for an error.

    Returns:
        The names, or none when the table has no valid array.
    """
    names: list[str] = table.get(key, [])
    for name, times in collections.Counter(names).items():
        if not pattern.fullmatch(name):
            table.report(
                key,
                f"has {manifest_lib.show(name)}, but must have the names of "
                f"{what}",
            )
        elif times > 1:
            table.report(key, f"has {manifest_lib.show(name)} more than once")
    return tuple(names)


def _name(table: manifest_lib.Table) -> str | None:
    """Reads the `name` of a table, which names a package or a binary.

    Args:
        table: The table. A name that breaks the rule is reported to it.

    Returns:
        The name, or None when the table has none that is valid.
    """
    name: str | None = table.get("name")
    if name is None:
        return None
    if rule := broken_rule(name):
        table.report("name", f"is {manifest_lib.show(name)}, but must {rule}")
        return None
    return name
