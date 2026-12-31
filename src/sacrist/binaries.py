"""The binaries of a package: where they are, and their CMake targets."""

import collections
import dataclasses
import os
import pathlib

from sacrist import cmake as cmake_lib
from sacrist import errors, library
from sacrist import package as package_lib


@dataclasses.dataclass(frozen=True)
class Binary:
    """A binary of a package.

    Attributes:
        name: The name of the binary, and of the file it is built as.
        main: The source with its `main`.
        sources: The sources of the binary, with `main` among them.
        directory: The directory of the binary, for one that has a
            directory in `src/bin/` to itself.
    """

    name: str
    main: pathlib.Path
    sources: tuple[pathlib.Path, ...]
    directory: pathlib.Path | None = None


def find(package: package_lib.Package) -> list[Binary]:
    """Finds the binaries of a package.

    They are `src/main.cpp`, named after the package, each source in
    `src/bin/`, each directory there with a `main.cpp`, and those that the
    manifest declares. A binary in a directory is made of every source in
    it and below. A declaration with the path of a binary that is found by
    convention gives that binary its name. Hidden files and directories,
    and the tests, which end in `_test`, are left out.

    Args:
        package: The package.

    Returns:
        The binaries, in the order of their names.

    Raises:
        errors.SacristError: Two binaries have the same name or two
            declarations the same path, a file in `src/bin/` has a name
            that cannot name a binary, the path of a declared binary is
            not a source, or a source has a path that CMake and Ninja
            cannot carry.
    """
    found: dict[pathlib.Path, Binary] = {}
    if package.main.is_file():
        found[package.main] = Binary(
            package.name, package.main, (package.main,)
        )
    bin_dir = package.root / "src" / "bin"
    entries = sorted(bin_dir.iterdir()) if bin_dir.is_dir() else []
    for entry in entries:
        if entry.is_dir() and _is_source(entry / "main.cpp", bin_dir):
            sources = tuple(
                path
                for path in sorted(entry.rglob("*"))
                if _is_source(path, bin_dir)
            )
            found[entry / "main.cpp"] = Binary(
                entry.name, entry / "main.cpp", sources, entry
            )
        elif _is_source(entry, bin_dir):
            found[entry] = Binary(entry.stem, entry, (entry,))

    # A declaration with the path of a binary found above gives it its
    # name, so the names found are only checked for those that keep them.
    declared: dict[pathlib.Path, Binary] = {}
    for declaration in package.bins:
        path = declaration.path
        if path in declared:
            raise errors.SacristError(
                f"the binaries {declared[path].name} and {declaration.name}, "
                f"declared in [[bin]], have the same path: "
                f"{_shown(package, path)}"
            )
        _check_declared_source(package, declaration)
        convention = found.pop(path, None)
        declared[path] = Binary(
            declaration.name,
            path,
            convention.sources if convention else (path,),
            convention.directory if convention else None,
        )
    for binary in found.values():
        try:
            package_lib.check_name(binary.name, "binary")
        except errors.SacristError as error:
            path = binary.directory or binary.main
            raise errors.SacristError(
                f"{_shown(package, path)}: {error}"
            ) from error

    binaries = [*found.values(), *declared.values()]
    by_name = collections.defaultdict(list)
    for binary in binaries:
        by_name[binary.name].append(_shown(package, binary.main))
        for source in binary.sources:
            library.check_path(_shown(package, source))
    for name, mains in sorted(by_name.items()):
        if len(mains) > 1:
            raise errors.SacristError(
                f"{len(mains)} binaries are named {name}: "
                + " and ".join(sorted(mains))
            )
    return sorted(binaries, key=lambda binary: binary.name)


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


def has_c(binaries: list[Binary]) -> bool:
    """Returns whether any of the sources of the binaries is a C one."""
    return any(library.has_c(list(binary.sources)) for binary in binaries)


def cmake(
    package: package_lib.Package,
    binaries: list[Binary],
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines the binaries of a package.

    Each binary is linked to the library of the package, and includes its
    headers from `src/` and, with a directory of its own, from there.

    Args:
        package: The package.
        binaries: The binaries.
        cc: The C compiler. It is only needed for binaries with C sources.

    Returns:
        The CMake code.

    Raises:
        ValueError: A binary has C sources and there is no C compiler.
    """
    src = cmake_lib.quoted((package.root / "src").as_posix())
    lines = []
    if has_c(binaries):
        if cc is None:
            raise ValueError("a binary with C sources needs a C compiler")
        lines += ["", *cmake_lib.enable_c(cc)]
    for binary in binaries:
        target = f"{package.name}.bin.{binary.name}"
        include = src
        if binary.directory:
            include += f" {cmake_lib.quoted(binary.directory.as_posix())}"
        lines += ["", f"add_executable({target}"]
        lines += [
            f"  {cmake_lib.quoted(source.as_posix())}"
            for source in binary.sources
        ]
        link = library.link_item(package)
        lines += [
            ")",
            f"set_target_properties({target} PROPERTIES",
            f'  OUTPUT_NAME "{binary.name}"',
            ")",
            f"target_include_directories({target} PRIVATE {include})",
            f"target_link_libraries({target} PRIVATE {link})",
        ]
    return "".join(f"{line}\n" for line in lines)


def _is_source(path: pathlib.Path, bin_dir: pathlib.Path) -> bool:
    """Returns whether a path is a source of a binary in `src/bin/`.

    Args:
        path: The path, in `bin_dir` or below.
        bin_dir: The `src/bin/` of the package.

    Returns:
        Whether the path is a source file that is not a test, with nothing
        hidden between `bin_dir` and it.
    """
    return (
        path.suffix in library.SOURCE_SUFFIXES
        and not path.stem.endswith("_test")
        and not any(
            part.startswith(".") for part in path.relative_to(bin_dir).parts
        )
        and path.is_file()
    )


def _check_declared_source(
    package: package_lib.Package, declaration: package_lib.DeclaredBinary
) -> None:
    """Checks that the path of a declared binary is a source to build.

    Args:
        package: The package.
        declaration: The `[[bin]]` table.

    Raises:
        errors.SacristError: The path is a directory, does not exist or
            does not have the extension of a source.
    """
    path = declaration.path
    where = (
        f"{_shown(package, path)}: the path of the binary "
        f"{declaration.name}, declared in [[bin]],"
    )
    if path.is_dir():
        raise errors.SacristError(f"{where} is a directory, not a source")
    if not path.is_file():
        raise errors.SacristError(f"{where} does not exist")
    if path.suffix not in library.SOURCE_SUFFIXES:
        raise errors.SacristError(
            f"{where} is not a source: use a "
            + ", ".join(library.SOURCE_SUFFIXES[:-1])
            + f" or {library.SOURCE_SUFFIXES[-1]} file"
        )


def _shown(package: package_lib.Package, path: pathlib.Path) -> str:
    """Returns the path of a file as an error shows it, from the root."""
    return pathlib.Path(os.path.relpath(path, package.root)).as_posix()
