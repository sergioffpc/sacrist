"""The binaries of a package: where they are, and their CMake targets."""

import collections
from collections.abc import Callable, Mapping, Sequence
import dataclasses
import os
import pathlib

from sacrist import cmake as cmake_lib
from sacrist import dependencies
from sacrist import errors
from sacrist import library
from sacrist import manifest as manifest_lib
from sacrist import package as package_lib


@dataclasses.dataclass(frozen=True)
class Binary:
    """A binary of a package, be it a test or a benchmark.

    Attributes:
        name: The name of the binary. The file of a test or of a benchmark has
            another one.
        main: The source with its `main`.
        sources: The sources of the binary, with `main` among them.
        directory: The directory of the binary, for one that has a
            directory to itself, such as one in `src/bin/`.
    """

    name: str
    main: pathlib.Path
    sources: tuple[pathlib.Path, ...]
    directory: pathlib.Path | None = None


def load(start: pathlib.Path) -> tuple[package_lib.Package, list[Binary]]:
    """Loads the package that a directory belongs to, with its binaries.

    Args:
        start: The directory to search from. The root of the package is the
            nearest directory, from this one upwards, with a manifest.

    Returns:
        The package and its binaries, in the order of their names.

    Raises:
        manifest.ManifestError: The manifest has mistakes: all of them,
            with those of its `[[bin]]` tables that only the files of the
            package show.
        errors.SacristError: No manifest was found, or a binary that the
            manifest does not declare cannot be built, as `find` says.
    """
    package, manifest = package_lib.read_package(start)
    try:
        binaries = find(package)
    finally:
        # The mistakes of the manifest come first, and all together.
        manifest.check()
    return package, binaries


def find(package: package_lib.Package) -> list[Binary]:
    """Finds the binaries of a package.

    They are `src/main.cpp`, named after the package, each source in
    `src/bin/`, each directory there with a `main.cpp`, and those that the
    manifest declares. A binary in a directory is made of every source in
    it and below. A declaration with the path of a binary that is found by
    convention gives that binary its name, and one with no path is the
    binary found by convention with its name. Hidden files and directories,
    and the tests, which end in `_test`, are left out.

    A declaration that cannot be built is reported to its table of the
    manifest, and left out: a path that is not a source or that is the
    path of another, a name that another binary has, and one with no path
    whose name no binary found by convention has, or several have.

    Args:
        package: The package.

    Returns:
        The binaries, in the order of their names.

    Raises:
        errors.SacristError: Two binaries that the manifest does not
            declare have the same name, a file in `src/bin/` has a name
            that cannot name a binary, or a source has a path that CMake
            and Ninja cannot carry.
    """
    found: dict[pathlib.Path, Binary] = {}
    if package.main.is_file():
        found[package.main] = Binary(
            package.name, package.main, (package.main,)
        )
    for binary in find_in(package.root / "src" / "bin", _is_source):
        found[binary.main] = binary

    # A declaration with the path of a binary found above gives it its
    # name, so the names found are only checked for those that keep them.
    by_path: dict[pathlib.Path, package_lib.DeclaredBinary] = {}
    for declaration in package.bins:
        path = declaration.path
        if path is None:
            continue
        first = by_path.get(path)
        if first:
            _report_path(
                declaration, f"which is the path of {first.table.where} too"
            )
        elif _is_declared_source(package, declaration, path):
            by_path[path] = declaration
    # Those without a path come last: they get what the others leave.
    for declaration in package.bins:
        if declaration.path is None:
            path = _source_by_name(package, declaration, found, by_path)
            if path:
                by_path[path] = declaration
    conventions = {path: found[path] for path in found if path not in by_path}
    by_name = check_names(
        package, list(conventions.values()), "binary", "binaries"
    )
    declared: dict[str, Binary] = {}
    tables: dict[str, str] = {}
    for path, declaration in by_path.items():
        name = declaration.name
        if name in tables or name in by_name:
            other = tables.get(name) or f"the binary in {by_name[name]}"
            _report_name(declaration, other)
            continue
        tables[name] = declaration.table.where
        convention = found.get(path)
        declared[name] = Binary(
            name,
            path,
            convention.sources if convention else (path,),
            convention.directory if convention else None,
        )

    binaries = [*conventions.values(), *declared.values()]
    for binary in binaries:
        for source in binary.sources:
            library.check_path(_shown(package, source))
    return sorted(binaries, key=lambda binary: binary.name)


def find_in(
    directory: pathlib.Path, accepts: Callable[[pathlib.Path], bool]
) -> list[Binary]:
    """Finds the binaries of a directory where each entry may be one.

    Args:
        directory: The directory, such as `src/bin/`. It may not exist.
        accepts: Whether a file there is a source of a binary, by its path.

    Returns:
        A binary for each source in it, named after the file, and for each
        directory in it with a `main.cpp`, made of every source in that one
        and below. The names are not checked. Hidden files and directories
        are left out.
    """

    def is_source(path: pathlib.Path) -> bool:
        parts = path.relative_to(directory).parts
        is_hidden = any(part.startswith(".") for part in parts)
        return accepts(path) and not is_hidden and path.is_file()

    binaries = []
    for entry in sorted(directory.iterdir()) if directory.is_dir() else []:
        main = entry / "main.cpp"
        if is_source(main):
            # A link to a directory is as good as one.
            sources = tuple(filter(is_source, sorted(entry.rglob("*"))))
            binaries.append(Binary(entry.name, main, sources, entry))
        elif is_source(entry):
            binaries.append(Binary(entry.stem, entry, (entry,)))
    return binaries


def check_names(
    package: package_lib.Package, binaries: list[Binary], kind: str, plural: str
) -> dict[str, str]:
    """Checks the names that binaries have from their files.

    Args:
        package: The package.
        binaries: The binaries.
        kind: What an error calls one of them, such as "binary".
        plural: What it calls several.

    Returns:
        The path of the `main` of each binary, from the root, by its name.

    Raises:
        errors.SacristError: A name cannot name a binary, or two of them have
            the same one.
    """
    for binary in binaries:
        try:
            package_lib.check_name(binary.name, kind)
        except errors.SacristError as error:
            path = binary.directory or binary.main
            raise errors.SacristError(
                f"{_shown(package, path)}: {error}"
            ) from error
    by_name = collections.defaultdict(list)
    for binary in binaries:
        by_name[binary.name].append(_shown(package, binary.main))
    for name, mains in sorted(by_name.items()):
        if len(mains) > 1:
            raise errors.SacristError(
                f"{len(mains)} {plural} are named {name}: "
                + " and ".join(sorted(mains))
            )
    return {name: mains[0] for name, mains in by_name.items()}


def select(binaries: list[Binary], name: str | None) -> Binary:
    """Chooses the binary of a package to run.

    Args:
        binaries: The binaries of the package.
        name: The name that the user asked for, or None to run the only
            binary of the package.

    Returns:
        The binary.

    Raises:
        errors.SacristError: The package has no binary, none with the name,
            or several and no name to choose one.
    """
    if not binaries:
        raise errors.SacristError(
            "the package has no binary to run: there is no src/main.cpp, "
            "no binary in src/bin/ and no [[bin]] in the manifest"
        )
    available = ", ".join(binary.name for binary in binaries)
    if name is None:
        if len(binaries) > 1:
            raise errors.SacristError(
                "the package has several binaries: choose one with --bin "
                f"(available: {available})"
            )
        return binaries[0]
    for binary in binaries:
        if binary.name == name:
            return binary
    raise errors.SacristError(
        f"the package has no binary named {name} (available: {available})"
    )


def has_c(binaries: Sequence[Binary]) -> bool:
    """Returns whether any of the sources of the binaries is a C one."""
    return any(library.has_c(list(binary.sources)) for binary in binaries)


def has_cxx(binaries: Sequence[Binary]) -> bool:
    """Returns whether any of the sources of the binaries is a C++ one."""
    return any(library.has_cxx(list(binary.sources)) for binary in binaries)


def target(package: package_lib.Package, binary: Binary) -> str:
    """Returns the name of the CMake target of a binary in `cmake`."""
    return f"{package.name}.bin.{binary.name}"


def cmake(
    package: package_lib.Package,
    binaries: list[Binary],
    output_dir: pathlib.Path,
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines the binaries of a package.

    Each binary is linked to the library of the package and to its
    dependencies. It includes the headers of the package from `src/` and, with
    a directory of its own, from there.

    Args:
        package: The package.
        binaries: The binaries.
        output_dir: The directory that they are written to, below the root.
        cc: The C compiler. It is only needed for binaries with C sources.

    Returns:
        The CMake code.

    Raises:
        ValueError: A binary has C sources and there is no C compiler.
    """
    root = cmake_lib.quoted(package.root.as_posix())
    lines = enable_c(binaries, cc)
    for binary in binaries:
        # CMake gives Ninja a rule named as the output, and has others of its
        # own with names that a binary may have, such as `all` and `clean`. With
        # the directories in the name of the output, the two never meet.
        output = (output_dir / binary.name).relative_to(package.root)
        lines += define(
            package,
            binary,
            target(package, binary),
            output.as_posix(),
            [package.root / "src"],
        )
        lines.append(
            f"set_target_properties({target(package, binary)} PROPERTIES "
            f"RUNTIME_OUTPUT_DIRECTORY {root})"
        )
    return "".join(f"{line}\n" for line in lines)


def enable_c(binaries: Sequence[Binary], cc: pathlib.Path | None) -> list[str]:
    """Returns the CMake lines that the C sources of binaries need, if any.

    Args:
        binaries: The binaries.
        cc: The C compiler. It is only needed for binaries with C sources.

    Returns:
        The lines.

    Raises:
        ValueError: A binary has C sources and there is no C compiler.
    """
    if not has_c(binaries):
        return []
    if cc is None:
        raise ValueError("a binary with C sources needs a C compiler")
    return ["", *cmake_lib.enable_c(cc)]


def define(
    package: package_lib.Package,
    binary: Binary,
    target: str,
    output: str,
    include: list[pathlib.Path],
    purpose: package_lib.Purpose | None = None,
    options: Sequence[str] = (),
) -> list[str]:
    """Returns the CMake lines that define a binary and what it is linked to.

    Args:
        package: The package.
        binary: The binary.
        target: The name of its CMake target.
        output: The name of the file that it is built as, which may start with
            directories.
        include: Its include directories, besides its own directory and those
            that it gets from the library.
        purpose: What the binary is for, if it is a test or a benchmark. It is
            linked to the dev-dependencies for that, and may register itself.
        options: Flags of the compiler, besides those of the package.

    Returns:
        The lines.
    """
    if binary.directory:
        include = [*include, binary.directory]
    registering = package.lints.registering_flags if purpose else ()
    flags = " ".join(map(cmake_lib.quoted, (*registering, *options)))
    return [
        "",
        f"add_executable({target}",
        *(f"  {cmake_lib.quoted(path.as_posix())}" for path in binary.sources),
        ")",
        f"set_target_properties({target} PROPERTIES",
        f'  OUTPUT_NAME "{output}"',
        ")",
        # CMake refuses a directory whose name ends in `-NOTFOUND`, as one that
        # it did not find. It does not see that before the `/`, which it drops:
        # the compiler gets the same path with it and without it.
        f"target_include_directories({target} PRIVATE "
        + " ".join(cmake_lib.quoted(f"{path.as_posix()}/") for path in include)
        + ")",
        f"target_link_libraries({target} PRIVATE {library.link_item(package)})",
        *dependencies.link(package, target, purpose),
        # After the flags of the preset, which every target has.
        *(
            [f"target_compile_options({target} PRIVATE {flags})"]
            if flags
            else []
        ),
    ]


def _is_source(path: pathlib.Path) -> bool:
    """Returns whether a file in `src/bin/` is a source, and not a test."""
    return path.suffix in library.SOURCE_SUFFIXES and not path.stem.endswith(
        "_test"
    )


def _source_by_name(
    package: package_lib.Package,
    declaration: package_lib.DeclaredBinary,
    found: Mapping[pathlib.Path, Binary],
    by_path: Mapping[pathlib.Path, package_lib.DeclaredBinary],
) -> pathlib.Path | None:
    """Finds the source of a declared binary that has no path.

    Args:
        package: The package.
        declaration: The `[[bin]]` table. A name that none of the binaries
            left has, or that several have, is reported to it.
        found: The binaries found by convention, by the path of their
            `main`.
        by_path: The tables that have a source already, by its path.

    Returns:
        The path of the `main` of the only binary found with that name that
        no other table has, or None when there is no such binary.
    """
    name = declaration.name
    shown = manifest_lib.show(name)
    named = [path for path, binary in found.items() if binary.name == name]
    free = [path for path in named if path not in by_path]
    if len(free) == 1:
        return free[0]
    if free:
        mains = _listed(sorted(_shown(package, path) for path in free))
        declaration.table.report(
            "name",
            f"is {shown}, which is the name of {len(free)} binaries: {mains}. "
            "Rename all but one of them",
        )
        return None
    for other in by_path.values():
        # A path would not solve this: the name is taken.
        if other.name == name:
            _report_name(declaration, other.table.where)
            return None
    if named:
        problem = (
            f"the source for {shown}, {_shown(package, named[0])}, is the "
            f"path of {by_path[named[0]].table.where}"
        )
    elif not package.name:
        # That of the package is a mistake, which is reported already: with a
        # right one, it may be the name of `src/main.cpp`.
        return None
    else:
        problem = (
            f"there is no source for {shown}: sacrist looked for "
            + _places(package, name)
        )
    declaration.table.report("path", f"is missing, and {problem}")
    return None


def _places(package: package_lib.Package, name: str) -> str:
    """Returns where `find` looks for a binary by its name, as text."""
    places = [_shown(package, package.main)] if name == package.name else []
    is_test = name.endswith("_test")
    if not is_test:
        places += [f"src/bin/{name}{end}" for end in library.SOURCE_SUFFIXES]
    places.append(f"src/bin/{name}/main.cpp")
    text = _listed([manifest_lib.show(place) for place in places])
    if is_test:
        text += ", and a file whose name ends in _test is a test"
    return text


def _listed(items: list[str]) -> str:
    """Returns one or more items as a list in a sentence."""
    *others, last = items
    return f"{', '.join(others)} and {last}" if others else last


def _is_declared_source(
    package: package_lib.Package,
    declaration: package_lib.DeclaredBinary,
    path: pathlib.Path,
) -> bool:
    """Checks that the path of a declared binary is a source to build.

    Args:
        package: The package.
        declaration: The `[[bin]]` table, which a path that is not a source
            to build is reported to: one that does not exist, is a
            directory, does not have the extension of a source or cannot
            be carried by CMake and Ninja.
        path: The path of the declaration.

    Returns:
        Whether the path is a source to build.
    """
    suffixes = (
        "must be a "
        + ", ".join(library.SOURCE_SUFFIXES[:-1])
        + f" or {library.SOURCE_SUFFIXES[-1]} file"
    )
    unsupported = library.path_problem(_shown(package, path))
    if path.is_dir():
        problem = f"which is a directory, but {suffixes}"
    elif not path.is_file():
        problem = "which does not exist"
    elif path.suffix not in library.SOURCE_SUFFIXES:
        problem = f"but {suffixes}"
    elif unsupported:
        problem = f"but {unsupported}"
    else:
        return True
    _report_path(declaration, problem)
    return False


def _report_name(declaration: package_lib.DeclaredBinary, other: str) -> None:
    """Reports to the table of a declared binary that its name is taken.

    Args:
        declaration: The `[[bin]]` table.
        other: What has the name, as an error shows it.
    """
    name = manifest_lib.show(declaration.name)
    declaration.table.report(
        "name", f"is {name}, which is the name of {other} too"
    )


def _report_path(declaration: package_lib.DeclaredBinary, problem: str) -> None:
    """Reports a mistake in the path of a declared binary to its table.

    Args:
        declaration: The `[[bin]]` table.
        problem: What is wrong with the path, as it follows the path in a
            sentence.
    """
    path = manifest_lib.show(declaration.table.get("path"))
    declaration.table.report("path", f"is {path}, {problem}")


def _shown(package: package_lib.Package, path: pathlib.Path) -> str:
    """Returns the path of a file as an error shows it, from the root."""
    return pathlib.Path(os.path.relpath(path, package.root)).as_posix()
