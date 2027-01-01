"""The unit tests of a package: their sources, their CMake target, their run."""

import pathlib
import sys

from sacrist import binaries as binaries_lib
from sacrist import errors
from sacrist import library
from sacrist import package as package_lib
from sacrist import process


def find(package: package_lib.Package) -> list[pathlib.Path]:
    """Finds the unit tests of a package.

    They are the sources in `src/` and below whose name ends in `_test`, but
    for the binaries that the manifest declares. Hidden files and directories
    are left out.

    Args:
        package: The package.

    Returns:
        The sources, in a stable order.

    Raises:
        errors.SacristError: One is a C++ module, or has a path that CMake and
            Ninja cannot carry.
    """
    sources = _sources(package)
    for source in sources:
        library.refuse_module(package, source)
        library.check_path(source.relative_to(package.root).as_posix())
    return sources


def has_c(package: package_lib.Package) -> bool:
    """Returns whether a unit test is a C source, even one `find` refuses."""
    return library.has_c(_sources(package))


def _sources(package: package_lib.Package) -> list[pathlib.Path]:
    """Returns what `find` does, and the C++ modules, without any check."""
    declared = {binary.path for binary in package.bins}
    return [
        path
        for path in library.files(package.root / "src")
        if path.stem.endswith("_test")
        and path not in declared
        and path.suffix in (*library.SOURCE_SUFFIXES, ".cppm")
    ]


def binary_name(package: package_lib.Package) -> str:
    """Returns the name of the binary of the unit tests, and of its target.

    No other binary can have it: their names have no `.`.
    """
    return f"{package.name}.test"


def cmake(
    package: package_lib.Package,
    sources: list[pathlib.Path],
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines the binary of the unit tests.

    It is linked to the library of the package, to its dependencies and to the
    dev-dependencies for tests.

    Args:
        package: The package.
        sources: The sources of the tests, at least one.
        cc: The C compiler. It is only needed for tests with C sources.

    Returns:
        The CMake code.

    Raises:
        ValueError: There are C sources and there is no C compiler.
    """
    name = binary_name(package)
    # Any of the sources may have the `main`, or a library.
    binary = binaries_lib.Binary(name, sources[0], tuple(sources))
    lines = [
        *binaries_lib.enable_c([binary], cc),
        *binaries_lib.define(
            package,
            binary,
            name,
            name,
            [package.root / "src"],
            package_lib.Purpose.TEST,
        ),
    ]
    return "".join(f"{line}\n" for line in lines)


def run(package: package_lib.Package, binary: pathlib.Path) -> None:
    """Runs the unit tests of a package, in its root.

    Args:
        package: The package.
        binary: The binary of the tests, which is built.

    Raises:
        errors.SacristError: The tests failed: the binary did not end with
            status 0.
    """
    shown = binary.relative_to(package.root).as_posix()
    print(f"running {shown}", file=sys.stderr, flush=True)
    if ending := process.run([binary], package.root):
        raise errors.SacristError(f"test binary {shown} {ending}")


def say_none() -> None:
    """Tells the user that the package has no unit tests."""
    print(
        "no tests to run: the package has no *_test.cpp in src/",
        file=sys.stderr,
    )
