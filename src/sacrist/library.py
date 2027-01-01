"""The library of a package: its sources, its headers and its CMake target."""

import pathlib

from sacrist import cmake as cmake_lib
from sacrist import dependencies
from sacrist import errors
from sacrist import package as package_lib

SOURCE_SUFFIXES = (".cpp", ".cc", ".cxx", ".c")
_HEADER_SUFFIXES = (".h", ".hh", ".hpp", ".hxx")

# What CMake or Ninja cannot carry in the path of a source, with the name to
# give each in an error.
_UNSUPPORTED = {
    ";": "';'",
    "\\": "'\\'",
    "$": "'$'",
    "|": "'|'",
    "\n": "a line break",
    "\r": "a line break",
}


def find_sources(package: package_lib.Package) -> list[pathlib.Path]:
    """Finds the sources of the library of a package.

    They are the sources in `src/` and below, except `src/main.cpp`, whatever
    is in `src/bin/`, the binaries that the manifest declares, and the tests,
    which end in `_test`. Hidden files and directories are left out.

    Args:
        package: The package.

    Returns:
        The sources, in a stable order. Empty when the package has no library
        or a header-only one.

    Raises:
        errors.SacristError: There is a C++ module among the sources, or a
            source with a path that CMake and Ninja cannot carry.
    """
    src = package.root / "src"
    declared = {binary.path for binary in package.bins}
    sources = []
    for path in files(src):
        refuse_module(package, path)
        if (
            path.suffix in SOURCE_SUFFIXES
            and path != package.main
            and path not in declared
            and path.relative_to(src).parts[0] != "bin"
            and not path.stem.endswith("_test")
        ):
            check_path(path.relative_to(package.root).as_posix())
            sources.append(path)
    return sources


def files(directory: pathlib.Path) -> list[pathlib.Path]:
    """Returns the files in a directory and below, without the hidden ones.

    Args:
        directory: The directory, which may not exist.

    Returns:
        The files, in a stable order. None is hidden, nor is in a directory
        that is.
    """
    return [
        path
        for path in sorted(directory.rglob("*"))
        if not any(
            part.startswith(".") for part in path.relative_to(directory).parts
        )
        and path.is_file()
    ]


def refuse_module(package: package_lib.Package, path: pathlib.Path) -> None:
    """Checks that a file of a package is not a C++ module.

    Args:
        package: The package.
        path: The path of the file.

    Raises:
        errors.SacristError: The file is a C++ module.
    """
    if path.suffix == ".cppm":
        raise errors.SacristError(
            f"{path.relative_to(package.root).as_posix()}: "
            "C++ modules are not supported"
        )


def has_c(sources: list[pathlib.Path]) -> bool:
    """Returns whether any of the sources of a library is a C one."""
    return any(source.suffix == ".c" for source in sources)


def has_cxx(sources: list[pathlib.Path]) -> bool:
    """Returns whether any of the sources of a library is a C++ one."""
    return any(source.suffix != ".c" for source in sources)


def has_headers(package: package_lib.Package) -> bool:
    """Returns whether a package has a file in `include/` or below."""
    return any(p.is_file() for p in (package.root / "include").rglob("*"))


def output_name(
    package: package_lib.Package, sources: list[pathlib.Path]
) -> str | None:
    """Returns the name of the file that the library of a package is built as.

    Args:
        package: The package.
        sources: The sources of the library.

    Returns:
        The name, such as `libnet.a`, or None for a library with no sources,
        which is built as no file.
    """
    if not sources:
        return None
    suffix = "so" if package.lib_type == "shared" else "a"
    return f"lib{package.name}.{suffix}"


def link_item(package: package_lib.Package) -> str:
    """Returns what a binary of a package gives CMake to link to its library.

    Args:
        package: The package.

    Returns:
        The arguments of `target_link_libraries`.
    """
    target = _target(package)
    if not package.whole_archive:
        return target
    # The hardening of the strict preset has the linker leave out a shared
    # library that the binary refers to nothing of.
    if package.lints.strict and package.lib_type == "shared":
        return f"-Wl,--push-state,--no-as-needed {target} -Wl,--pop-state"
    # A static library only gives the binary the objects that something
    # refers to, unless the linker is told to take the whole archive. For a
    # library of another type, CMake links it as if nothing was asked.
    return f'"$<LINK_LIBRARY:WHOLE_ARCHIVE,{target}>"'


def misplaced_headers(package: package_lib.Package) -> list[str]:
    """Describes the public headers that are not where they belong.

    The public headers of a package belong in `include/<package>/`, with the
    hyphens of the name of the package turned into `_`, so that no two
    packages have a header with the same path.

    Args:
        package: The package.

    Returns:
        One message for each misplaced header, in a stable order.
    """
    include = package.root / "include"
    directory = package.name.replace("-", "_")
    return [
        f"{path.relative_to(package.root).as_posix()} is outside "
        f"include/{directory}/, where the public headers of "
        f"{package.name} belong"
        for path in sorted(include.rglob("*"))
        if path.suffix in _HEADER_SUFFIXES
        and path.is_file()
        and path.relative_to(include).parts[0] != directory
    ]


def cmake(
    package: package_lib.Package,
    sources: list[pathlib.Path],
    output_dir: pathlib.Path,
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines the library of a package.

    The library is an `INTERFACE` one when it has no sources.

    Args:
        package: The package.
        sources: The sources of the library.
        output_dir: The directory that the library is written to.
        cc: The C compiler. It is only needed for a library with C sources.

    Returns:
        The CMake code.

    Raises:
        ValueError: The library has C sources and there is no C compiler.
    """
    name = _target(package)
    output = cmake_lib.quoted(output_dir.as_posix())
    src = cmake_lib.quoted((package.root / "src").as_posix())
    include = package.root / "include"
    lines = [""]
    if not sources:
        lines.append(f"add_library({name} INTERFACE)")
        scope = "INTERFACE"
    else:
        if has_c(sources):
            if cc is None:
                raise ValueError("a library with C sources needs a C compiler")
            lines += cmake_lib.enable_c(cc)
        lines.append(f"add_library({name} {package.lib_type.upper()}")
        lines += [
            f"  {cmake_lib.quoted(source.as_posix())}" for source in sources
        ]
        lines += [
            ")",
            f"set_target_properties({name} PROPERTIES",
            f'  OUTPUT_NAME "{package.name}"',
            f"  ARCHIVE_OUTPUT_DIRECTORY {output}",
            f"  LIBRARY_OUTPUT_DIRECTORY {output}",
            "  POSITION_INDEPENDENT_CODE ON",
            ")",
            f"target_include_directories({name} PRIVATE {src})",
            # A library with no sources has nothing to link: whatever uses
            # its headers is linked to the dependencies itself.
            *dependencies.link(package, name),
        ]
        scope = "PUBLIC"
    if include.is_dir():
        lines.append(
            f"target_include_directories({name} {scope} "
            f"{cmake_lib.quoted(include.as_posix())})"
        )
    return "\n".join(lines) + "\n"


def _target(package: package_lib.Package) -> str:
    """Returns the name of the CMake target of the library of a package."""
    return f"{package.name}.lib"


def check_path(path: str) -> None:
    """Checks that CMake and Ninja can carry the path of a source.

    Args:
        path: The path, as an error is to show it.

    Raises:
        errors.SacristError: The path has a character that is not supported.
    """
    problem = path_problem(path)
    if problem:
        raise errors.SacristError(f"{path}: {problem}")


def path_problem(path: str) -> str | None:
    """Says why CMake and Ninja cannot carry the path of a source.

    Args:
        path: The path.

    Returns:
        What the path has that is not supported, as a sentence with no
        subject, or None for a path with nothing of the kind.
    """
    found = {name for text, name in _UNSUPPORTED.items() if text in path}
    if not found:
        return None
    return "the path of a source cannot have " + " or ".join(sorted(found))
