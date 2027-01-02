"""What the tests and the benchmarks of a package share: targets and runs."""

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
import contextlib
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
        options: Flags of the compiler, besides those of the package.
    """

    binary: binaries_lib.Binary
    target: str
    output: str
    include: tuple[pathlib.Path, ...] = ()
    title: str | None = None
    options: tuple[str, ...] = ()


def may_be_source(path: pathlib.Path) -> bool:
    """Returns whether a file is a source, or a module for `check` to refuse."""
    return path.suffix in (*library.SOURCE_SUFFIXES, ".cppm")


def check(
    package: package_lib.Package, binaries: list[binaries_lib.Binary], kind: str
) -> list[binaries_lib.Binary]:
    """Checks the programs of a directory where each entry may be one.

    Args:
        package: The package.
        binaries: The programs that `binaries.find_in` finds there.
        kind: What an error calls one of them, such as "benchmark".

    Returns:
        The programs, in the order of their names.

    Raises:
        errors.SacristError: Two programs have the same name, a file or a
            directory has a name that cannot name one, or a source is a C++
            module or has a path that CMake and Ninja cannot carry.
    """
    sources: list[pathlib.Path] = []
    for binary in binaries:
        sources += binary.sources
    for source in sources:
        library.refuse_module(package, source)
    binaries_lib.check_names(package, binaries, kind, f"{kind}s")
    for source in sources:
        library.check_path(source.relative_to(package.root).as_posix())
    return sorted(binaries, key=lambda binary: binary.name)


def collect(
    package: package_lib.Package,
    finders: Iterable[Callable[[package_lib.Package], list[Program]]],
) -> list[Program]:
    """Finds the programs of a package that several functions find.

    Args:
        package: The package.
        finders: The functions.

    Returns:
        What they return, in their order. A mistake in what one of them finds
        leaves that out.
    """
    found = []
    for find in finders:
        with contextlib.suppress(errors.SacristError):
            found += find(package)
    return found


def select(
    programs: Sequence[Program],
    names: Collection[str],
    kind: str,
    directory: str,
) -> list[Program]:
    """Chooses the integration tests or the benchmarks of a package to run.

    Args:
        programs: The integration tests or the benchmarks of the package.
        names: The names of those that the user asked for, if any.
        kind: What an error calls one with a name, such as "benchmark".
        directory: Where those with a name are, such as "bench/".

    Returns:
        Those with the names, or all of them without a name, in the order of
        `programs`.

    Raises:
        errors.SacristError: None has one of the names.
    """
    if not names:
        return list(programs)
    known = [program.binary.name for program in programs]
    # Each one once, however often it was given.
    unknown = [name for name in dict.fromkeys(names) if name not in known]
    if unknown:
        available = ", ".join(known)
        raise errors.SacristError(
            f"the package has no {kind} named {' or '.join(unknown)} "
            + (
                f"(available: {available})"
                if available
                else f"({directory} has none)"
            )
        )
    return [program for program in programs if program.binary.name in names]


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
            program.options,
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
            title = program.title
            source = program.binary.main.relative_to(package.root).as_posix()
            _say(f"running {source} ({path})")
        else:
            title = f"test binary {path}"
            _say(f"running {path}")
        if ending := process.run([binary, *arguments], package.root):
            problem = f"{title} {ending}"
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
