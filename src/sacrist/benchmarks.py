"""The benchmarks of a package: where they are, and how one is chosen."""

from collections.abc import Sequence

from sacrist import binaries as binaries_lib
from sacrist import errors
from sacrist import package as package_lib
from sacrist import programs


def find(package: package_lib.Package) -> list[programs.Program]:
    """Finds the benchmarks of a package.

    They are in `bench/`, by the rules of the binaries in `src/bin/`: each
    source, and each directory with a `main.cpp`. One may have the name of a
    binary of the package. Of the headers of the package, a benchmark only
    finds the public ones and, with a directory of its own, those there.

    Args:
        package: The package.

    Returns:
        The benchmarks, in the order of their names.

    Raises:
        errors.SacristError: Two benchmarks have the same name, a file or a
            directory has a name that cannot name a benchmark, or a source is
            a C++ module or has a path that CMake and Ninja cannot carry.
    """
    found = programs.check(package, _binaries(package), "benchmark")
    return [
        programs.Program(
            benchmark,
            f"{package.name}.bench.{benchmark.name}",
            f"{benchmark.name}.bench",
            title=f"benchmark {benchmark.name}",
        )
        for benchmark in found
    ]


def has_c(package: package_lib.Package) -> bool:
    """Returns whether a benchmark has a C source, even one `find` refuses."""
    return binaries_lib.has_c(_binaries(package))


def _binaries(package: package_lib.Package) -> list[binaries_lib.Binary]:
    """Returns the benchmarks, without any check."""
    return binaries_lib.find_in(
        package.root / "bench",
        lambda path: (
            programs.may_be_source(path) and not path.stem.endswith("_test")
        ),
    )


def select(
    benchmarks: Sequence[programs.Program], name: str | None
) -> list[programs.Program]:
    """Chooses the benchmarks of a package to run.

    Args:
        benchmarks: The benchmarks of the package.
        name: The name of the only one that the user asked for, or None.

    Returns:
        The one with the name, or all of them without a name.

    Raises:
        errors.SacristError: None has the name.
    """
    chosen = [each for each in benchmarks if name in (None, each.binary.name)]
    if name is not None and not chosen:
        available = ", ".join(each.binary.name for each in benchmarks)
        raise errors.SacristError(
            f"the package has no benchmark named {name} "
            + (
                f"(available: {available})"
                if available
                else "(bench/ has none)"
            )
        )
    return chosen
