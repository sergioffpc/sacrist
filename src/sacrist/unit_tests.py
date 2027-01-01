"""The unit tests of a package: their sources, and the binary of them all."""

import pathlib

from sacrist import binaries as binaries_lib
from sacrist import library
from sacrist import package as package_lib
from sacrist import programs


def find(package: package_lib.Package) -> list[programs.Program]:
    """Finds the unit tests of a package.

    They are the sources in `src/` and below whose name ends in `_test`, but
    for the binaries that the manifest declares. Hidden files and directories
    are left out. All of them form one binary, which finds the private headers
    of the package too.

    Args:
        package: The package.

    Returns:
        The binary of the unit tests, or nothing in a package without any.

    Raises:
        errors.SacristError: One is a C++ module, or has a path that CMake and
            Ninja cannot carry.
    """
    sources = _sources(package)
    for source in sources:
        library.refuse_module(package, source)
        library.check_path(source.relative_to(package.root).as_posix())
    if not sources:
        return []
    name = f"{package.name}.test"
    return [
        programs.Program(
            # Any of the sources may have the `main`, or a library.
            binaries_lib.Binary("unit tests", sources[0], tuple(sources)),
            name,
            name,
            (package.root / "src",),
        )
    ]


def has_c(package: package_lib.Package) -> bool:
    """Returns whether a unit test is a C source, even one `find` refuses."""
    return library.has_c(_sources(package))


def _sources(package: package_lib.Package) -> list[pathlib.Path]:
    """Returns the unit tests, and the C++ modules, in a stable order."""
    declared = {binary.path for binary in package.bins}
    return [
        path
        for path in library.files(package.root / "src")
        if path.stem.endswith("_test")
        and path not in declared
        and path.suffix in (*library.SOURCE_SUFFIXES, ".cppm")
    ]
