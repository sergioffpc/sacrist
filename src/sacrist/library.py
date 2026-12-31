"""The library of a package: its sources, its headers and its CMake target."""

import pathlib

from sacrist import errors
from sacrist import package as package_lib

_SOURCE_SUFFIXES = (".cpp", ".cc", ".cxx", ".c")
_HEADER_SUFFIXES = (".h", ".hh", ".hpp", ".hxx")


def target(package: package_lib.Package) -> str:
    """Returns the name of the CMake target of the library of a package."""
    return f"{package.name}.lib"


def find_sources(package: package_lib.Package) -> list[pathlib.Path]:
    """Finds the sources of the library of a package.

    They are the sources in `src/` and below, except `src/main.cpp`, whatever
    is in `src/bin/`, and the tests, which end in `_test`. Hidden files and
    directories are left out.

    Args:
        package: The package.

    Returns:
        The sources, in a stable order. Empty when the package has no library
        or a header-only one.

    Raises:
        errors.SacristError: There is a C++ module among the sources.
    """
    src = package.root / "src"
    sources = []
    for path in sorted(src.rglob("*")):
        relative = path.relative_to(src)
        if any(part.startswith(".") for part in relative.parts):
            continue
        if not path.is_file():
            continue
        if path.suffix == ".cppm":
            raise errors.SacristError(
                f"{path.relative_to(package.root).as_posix()}: "
                "C++ modules are not supported"
            )
        if (
            path.suffix in _SOURCE_SUFFIXES
            and path != package.main
            and relative.parts[0] != "bin"
            and not path.stem.endswith("_test")
        ):
            sources.append(path)
    return sources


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
    binary_target: str | None,
) -> str:
    """Returns the CMake code that defines the library of a package.

    The library is an `INTERFACE` one when it has no sources. The code goes
    after the one that defines the binary.

    Args:
        package: The package.
        sources: The sources of the library.
        output_dir: The directory that the library is written to.
        binary_target: The CMake target of the binary of the package, which
            is linked to the library. None if the package has no binary.

    Returns:
        The CMake code.
    """
    name = target(package)
    src = _quoted((package.root / "src").as_posix())
    include = package.root / "include"
    lines = [""]
    if not sources:
        lines.append(f"add_library({name} INTERFACE)")
        scope = "INTERFACE"
    else:
        if any(source.suffix == ".c" for source in sources):
            lines += [
                'set(CMAKE_C_COMPILER "clang")',
                'set(CMAKE_C_FLAGS "${CMAKE_CXX_FLAGS}")',
                "enable_language(C)",
            ]
        if package.lib_type == "shared":
            lines.append(
                'set(CMAKE_SHARED_LINKER_FLAGS "${CMAKE_EXE_LINKER_FLAGS}")'
            )
        lines.append(f"add_library({name} {package.lib_type.upper()}")
        lines += [f"  {_quoted(source.as_posix())}" for source in sources]
        lines += [
            ")",
            f"set_target_properties({name} PROPERTIES",
            f'  OUTPUT_NAME "{package.name}"',
            f"  ARCHIVE_OUTPUT_DIRECTORY {_quoted(output_dir.as_posix())}",
            f"  LIBRARY_OUTPUT_DIRECTORY {_quoted(output_dir.as_posix())}",
            "  POSITION_INDEPENDENT_CODE ON",
            ")",
            f"target_include_directories({name} PRIVATE {src})",
        ]
        scope = "PUBLIC"
    if include.is_dir():
        lines.append(
            f"target_include_directories({name} {scope} "
            f"{_quoted(include.as_posix())})"
        )
    if binary_target is not None:
        # A static library only gives the binary the objects that something
        # refers to, unless the linker is told to take the whole archive.
        whole = (
            sources and package.whole_archive and package.lib_type == "static"
        )
        linked = f'"$<LINK_LIBRARY:WHOLE_ARCHIVE,{name}>"' if whole else name
        lines += [
            f"target_include_directories({binary_target} PRIVATE {src})",
            f"target_link_libraries({binary_target} PRIVATE {linked})",
        ]
    return "\n".join(lines) + "\n"


def _quoted(text: str) -> str:
    """Returns the text as a quoted argument of a CMake command."""
    for special in ("\\", '"', "$"):
        text = text.replace(special, "\\" + special)
    return f'"{text}"'
