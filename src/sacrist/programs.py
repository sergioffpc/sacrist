"""What the tests and the benchmarks of a package share: targets and runs."""

from collections.abc import Mapping, Sequence
import dataclasses
import pathlib
import sys

from sacrist import binaries as binaries_lib
from sacrist import errors
from sacrist import library
from sacrist import package as package_lib
from sacrist import process


@dataclasses.dataclass(frozen=True)
class Program:
    """A binary of tests, or a benchmark.

    Attributes:
        binary: Its name, which the summary of a run has, and its sources.
        target: The name of its CMake target.
        output: The name of the file that it is built as. It has a `.`, so it
            is not that of a binary of the package.
        include: Its include directories, besides its own directory and the
            public headers of the package.
        title: What the user calls it, such as "benchmark sum", or None for
            the unit tests: they have neither a name nor a main source, and go
            by the path of their file.
    """

    binary: binaries_lib.Binary
    target: str
    output: str
    include: tuple[pathlib.Path, ...] = ()
    title: str | None = None


def check(
    package: package_lib.Package,
    directory: pathlib.Path,
    binaries: list[binaries_lib.Binary],
    kind: str,
    plural: str,
) -> list[binaries_lib.Binary]:
    """Checks the programs of a directory where each entry may be one.

    Args:
        package: The package.
        directory: The directory, such as `bench/`. It may not exist.
        binaries: The programs that `binaries.find_in` finds there.
        kind: What an error calls one of them, such as "benchmark".
        plural: What it calls several.

    Returns:
        The programs, in the order of their names.

    Raises:
        errors.SacristError: Two programs have the same name, a file or a
            directory has a name that cannot name one, a source has a path that
            CMake and Ninja cannot carry, or there is a C++ module in the
            directory.
    """
    for path in library.files(directory):
        library.refuse_module(package, path)
    binaries_lib.check_names(package, binaries, kind, plural)
    for binary in binaries:
        for source in binary.sources:
            library.check_path(source.relative_to(package.root).as_posix())
    return sorted(binaries, key=lambda binary: binary.name)


def cmake(
    package: package_lib.Package,
    programs: Sequence[Program],
    purpose: package_lib.Purpose,
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines tests or benchmarks of a package.

    Each one is linked to the library of the package, to its dependencies and
    to the dev-dependencies for the purpose.

    Args:
        package: The package.
        programs: The tests or the benchmarks.
        purpose: What they are for.
        cc: The C compiler. It is only needed for programs with C sources.

    Returns:
        The CMake code. Empty without programs.

    Raises:
        ValueError: A program has C sources and there is no C compiler.
    """
    lines = binaries_lib.enable_c([each.binary for each in programs], cc)
    for program in programs:
        lines += binaries_lib.define(
            package,
            program.binary,
            program.target,
            program.output,
            list(program.include),
            purpose,
        )
    return "".join(f"{line}\n" for line in lines)


def run(
    package: package_lib.Package,
    programs: Sequence[Program],
    outputs: Mapping[str, pathlib.Path],
    arguments: Sequence[str],
    plural: str,
) -> None:
    """Runs tests or benchmarks one by one, in the root of the package.

    One that fails does not keep the next ones from running. An interruption
    from the keyboard does, as `process.run` ends sacrist.

    Args:
        package: The package.
        programs: The programs to run, which are built.
        outputs: The path of the binary of each one, by the name of the file.
        arguments: The arguments of each one.
        plural: What the summary calls several of them, such as "benchmarks".

    Raises:
        errors.SacristError: A program failed: it did not end with status 0.
    """
    failed = []
    for program in programs:
        binary = outputs[program.output]
        path = binary.relative_to(package.root).as_posix()
        if program.title:
            source = program.binary.main.relative_to(package.root).as_posix()
            _say(f"running {source} ({path})")
        else:
            _say(f"running {path}")
        if ending := process.run([binary, *arguments], package.root):
            problem = f"{program.title or f'test binary {path}'} {ending}"
            if len(programs) == 1:
                raise errors.SacristError(problem)
            _say(f"error: {problem}")
            failed.append(program.binary.name)
    if failed:
        raise errors.SacristError(
            f"{len(failed)} of {len(programs)} {plural} failed: "
            + ", ".join(failed)
        )


def _say(message: str) -> None:
    """Says something on stderr: stdout belongs to the programs."""
    print(message, file=sys.stderr, flush=True)
