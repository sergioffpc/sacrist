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
        errors.SacristError: Two binaries have the same name, a file in
            `src/bin/` has a name that cannot name a binary, the source of
            a declared binary does not exist, or a source has a path that
            CMake and Ninja cannot carry.
    """
    found: dict[pathlib.Path, Binary] = {}
    if package.main.is_file():
        found[package.main] = Binary(
            package.name, package.main, (package.main,)
        )
    bin_dir = package.root / "src" / "bin"
    entries = sorted(bin_dir.iterdir()) if bin_dir.is_dir() else []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_dir() and (entry / "main.cpp").is_file():
            main = entry / "main.cpp"
            sources = tuple(
                path for path in sorted(entry.rglob("*")) if _is_source(path)
            )
            found[main] = Binary(entry.name, main, sources, entry)
        elif entry.is_file() and _is_source(entry):
            found[entry] = Binary(entry.stem, entry, (entry,))
    for binary in found.values():
        try:
            package_lib.check_name(binary.name, "binary")
        except errors.SacristError as error:
            path = _shown(package, binary.directory or binary.main)
            raise errors.SacristError(f"{path}: {error}") from error

    for declared in package.bins:
        if not declared.path.is_file():
            raise errors.SacristError(
                f"{_shown(package, declared.path)}: the source of the binary "
                f"{declared.name}, declared in [[bin]], does not exist"
            )
        convention = found.pop(declared.path, None)
        found[declared.path] = dataclasses.replace(
            convention or Binary("", declared.path, (declared.path,)),
            name=declared.name,
        )

    by_name = collections.defaultdict(list)
    for binary in found.values():
        by_name[binary.name].append(_shown(package, binary.main))
        for source in binary.sources:
            library.check_path(_shown(package, source))
    for name, mains in sorted(by_name.items()):
        if len(mains) > 1:
            raise errors.SacristError(
                f"{len(mains)} binaries are named {name}: "
                + " and ".join(sorted(mains))
            )
    return sorted(found.values(), key=lambda binary: binary.name)


def select(package: package_lib.Package, name: str | None) -> str:
    """Chooses the binary of a package to run.

    Args:
        package: The package.
        name: The name that the user asked for, or None to run the only
            binary of the package.

    Returns:
        The name of the binary.

    Raises:
        errors.SacristError: The package has no binary, none with the name,
            or several and no name to choose one. Or as `find` raises.
    """
    names = [binary.name for binary in find(package)]
    if not names:
        raise errors.SacristError(
            "the package has no binary to run: there is no src/main.cpp, "
            "no binary in src/bin/ and no [[bin]] in the manifest"
        )
    available = ", ".join(names)
    if name is None:
        if len(names) > 1:
            raise errors.SacristError(
                "the package has several binaries: choose one with --bin "
                f"(available: {available})"
            )
        return names[0]
    if name not in names:
        raise errors.SacristError(
            f"the package has no binary named {name} (available: {available})"
        )
    return name


def cmake(package: package_lib.Package, binaries: list[Binary]) -> str:
    """Returns the CMake code that defines the binaries of a package.

    Each binary is linked to the library of the package, and includes its
    headers from `src/` and, with a directory of its own, from there.

    Args:
        package: The package.
        binaries: The binaries.

    Returns:
        The CMake code.
    """
    src = cmake_lib.quoted((package.root / "src").as_posix())
    lines = []
    if any(s.suffix == ".c" for b in binaries for s in b.sources):
        lines += ["", *cmake_lib.enable_c()]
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


def _is_source(path: pathlib.Path) -> bool:
    """Returns whether a file below `src/bin/` is a source of a binary."""
    bin_dir = next(p for p in path.parents if p.name == "bin")
    return (
        path.suffix in library.SOURCE_SUFFIXES
        and not path.stem.endswith("_test")
        and not any(
            part.startswith(".") for part in path.relative_to(bin_dir).parts
        )
        and path.is_file()
    )


def _shown(package: package_lib.Package, path: pathlib.Path) -> str:
    """Returns the path of a file as an error shows it, from the root."""
    return pathlib.Path(os.path.relpath(path, package.root)).as_posix()
