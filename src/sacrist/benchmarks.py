"""The benchmarks of a package: where they are, their targets and their runs."""

from collections.abc import Mapping, Sequence
import pathlib
import sys

from sacrist import binaries as binaries_lib
from sacrist import errors
from sacrist import library
from sacrist import package as package_lib
from sacrist import process


def find(package: package_lib.Package) -> list[binaries_lib.Binary]:
    """Finds the benchmarks of a package.

    They are in `bench/`, by the rules of the binaries in `src/bin/`: each
    source, and each directory with a `main.cpp`. One may have the name of a
    binary of the package.

    Args:
        package: The package.

    Returns:
        The benchmarks, in the order of their names.

    Raises:
        errors.SacristError: Two benchmarks have the same name, a file or a
            directory has a name that cannot name a benchmark, a source has
            a path that CMake and Ninja cannot carry, or there is a C++
            module in `bench/`.
    """
    directory = package.root / "bench"
    for path in library.files(directory):
        library.refuse_module(package, path)
    benchmarks = binaries_lib.find_in(directory)
    binaries_lib.check_names(package, benchmarks, "benchmark", "benchmarks")
    for benchmark in benchmarks:
        for source in benchmark.sources:
            library.check_path(source.relative_to(package.root).as_posix())
    return sorted(benchmarks, key=lambda benchmark: benchmark.name)


def has_c(package: package_lib.Package) -> bool:
    """Returns whether a benchmark has a C source, even one `find` refuses."""
    return binaries_lib.has_c(binaries_lib.find_in(package.root / "bench"))


def select(
    benchmarks: Sequence[binaries_lib.Binary], name: str | None
) -> list[binaries_lib.Binary]:
    """Chooses the benchmarks of a package to run.

    Args:
        benchmarks: The benchmarks of the package.
        name: The name of the only one that the user asked for, or None.

    Returns:
        The one with the name, or all of them without a name.

    Raises:
        errors.SacristError: None has the name.
    """
    chosen = [each for each in benchmarks if name in (None, each.name)]
    if name is not None and not chosen:
        available = ", ".join(benchmark.name for benchmark in benchmarks)
        raise errors.SacristError(
            f"the package has no benchmark named {name} "
            + (
                f"(available: {available})"
                if available
                else "(bench/ has none)"
            )
        )
    return chosen


def output_name(benchmark: binaries_lib.Binary) -> str:
    """Returns the name of the file that a benchmark is built as.

    No binary has a `.` in its name, so one of the same name is another file.
    """
    return f"{benchmark.name}.bench"


def target(package: package_lib.Package, benchmark: binaries_lib.Binary) -> str:
    """Returns the name of the CMake target of a benchmark."""
    return f"{package.name}.bench.{benchmark.name}"


def cmake(
    package: package_lib.Package,
    benchmarks: Sequence[binaries_lib.Binary],
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines the benchmarks of a package.

    Each one is linked to the library of the package, to its dependencies and
    to the dev-dependencies for benchmarks. Of the headers of the package, it
    only finds the public ones and, with a directory of its own, those there.

    Args:
        package: The package.
        benchmarks: The benchmarks.
        cc: The C compiler. It is only needed for benchmarks with C sources.

    Returns:
        The CMake code. Empty without benchmarks.

    Raises:
        ValueError: A benchmark has C sources and there is no C compiler.
    """
    lines = binaries_lib.enable_c(benchmarks, cc)
    for benchmark in benchmarks:
        lines += binaries_lib.define(
            package,
            benchmark,
            target(package, benchmark),
            output_name(benchmark),
            [],
            package_lib.Purpose.BENCH,
        )
    return "".join(f"{line}\n" for line in lines)


def run(
    package: package_lib.Package,
    benchmarks: Sequence[binaries_lib.Binary],
    outputs: Mapping[str, pathlib.Path],
    arguments: Sequence[str],
) -> None:
    """Runs benchmarks one by one, in the root of the package.

    One that fails does not keep the next ones from running. An interruption
    from the keyboard does, as `process.run` ends sacrist.

    Args:
        package: The package.
        benchmarks: The benchmarks to run.
        outputs: The path of the binary of each one, by the name of the file.
        arguments: The arguments of each one.

    Raises:
        errors.SacristError: A benchmark failed.
    """
    failed = []
    for benchmark in benchmarks:
        binary = outputs[output_name(benchmark)]
        source = benchmark.main.relative_to(package.root).as_posix()
        shown = binary.relative_to(package.root).as_posix()
        _say(f"running {source} ({shown})")
        if ending := process.run([binary, *arguments], package.root):
            problem = f"benchmark {benchmark.name} {ending}"
            if len(benchmarks) == 1:
                raise errors.SacristError(problem)
            _say(f"error: {problem}")
            failed.append(benchmark.name)
    if failed:
        raise errors.SacristError(
            f"{len(failed)} of {len(benchmarks)} benchmarks failed: "
            + ", ".join(failed)
        )


def _say(message: str) -> None:
    """Says something on stderr: stdout belongs to the benchmarks."""
    print(message, file=sys.stderr, flush=True)
