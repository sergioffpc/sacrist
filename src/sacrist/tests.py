"""The tests of a package: the unit tests, and the integration tests."""

import collections
from collections.abc import Sequence
import dataclasses
import pathlib

from sacrist import binaries as binaries_lib
from sacrist import errors
from sacrist import package as package_lib
from sacrist import programs
from sacrist import unit_tests

# In a filter of GoogleTest: any text, any character, the separator of the
# patterns, and the start of those to leave out. The name of a test has none,
# unless it is a typed one whose types are named by the user's own code.
_FILTER_SYNTAX = "*?:-"


def find(
    package: package_lib.Package,
    binaries: Sequence[binaries_lib.Binary],
    tolerant: bool = False,
) -> list[programs.Program]:
    """Finds the tests of a package.

    Args:
        package: The package.
        binaries: The binaries of the package, which the integration tests may
            run.
        tolerant: Whether a mistake in the unit tests, or in the integration
            tests, leaves out all of these in place of being an error.

    Returns:
        The binary of the unit tests, if there are any, and then the
        integration tests in the order of their names.

    Raises:
        errors.SacristError: There is a mistake in the tests, as
            `unit_tests.find` and `programs.check` say, or there are
            integration tests and two binaries with the same macro in them.
    """
    return programs.collect(
        package,
        (unit_tests.find, lambda each: _find_integration(each, binaries)),
        tolerant,
    )


def select(
    tests: Sequence[programs.Program], name: str | None
) -> list[programs.Program]:
    """Chooses the tests of a package to run.

    Args:
        tests: The tests of the package.
        name: The name of the only integration test that the user asked for,
            or None. The unit tests have no name.

    Returns:
        The one with the name, or all of them without a name.

    Raises:
        errors.SacristError: No integration test has the name.
    """
    return programs.select(tests, name, "integration test", "tests/")


def targets(
    package: package_lib.Package,
    tests: Sequence[programs.Program],
    binaries: Sequence[binaries_lib.Binary],
) -> tuple[str, ...]:
    """Returns the CMake targets to build before some tests run.

    Args:
        package: The package.
        tests: The tests to run.
        binaries: The binaries of the package. An integration test may run any
            of them, and the unit tests none.

    Returns:
        The targets of the tests, and those of the binaries if one of the
        tests is an integration test.
    """
    found = [test.target for test in tests]
    if any(map(_is_integration, tests)):
        found += [binaries_lib.target(package, binary) for binary in binaries]
    return tuple(found)


def with_binaries(
    tests: Sequence[programs.Program],
    binaries: Sequence[binaries_lib.Binary],
    output_dir: pathlib.Path,
) -> list[programs.Program]:
    """Tells the integration tests where the binaries of the package are.

    Each test gets a macro for each binary, with its absolute path. They are
    options and not the definitions of CMake, which drops one with a `#`.

    Args:
        tests: The tests of the package.
        binaries: The binaries of the package.
        output_dir: The directory that the binaries are written to.

    Returns:
        The tests. The unit tests are as they were.
    """
    options = tuple(
        f"-D{_macro(binary)}={_literal((output_dir / binary.name).as_posix())}"
        for binary in binaries
    )
    return [
        dataclasses.replace(test, options=options)
        if _is_integration(test)
        else test
        for test in tests
    ]


def filter_argument(text: str) -> str:
    """Returns the argument that has GoogleTest run some of the tests.

    Args:
        text: A part of the names of the tests to run. With any of the
            characters that mean something in a filter of GoogleTest, it is
            such a filter, which has to match the whole name.
    """
    is_pattern = any(character in _FILTER_SYNTAX for character in text)
    return f"--gtest_filter={text if is_pattern else f'*{text}*'}"


def has_c(package: package_lib.Package) -> bool:
    """Returns whether a test has a C source, even one `find` refuses."""
    return unit_tests.has_c(package) or binaries_lib.has_c(
        _integration_binaries(package)
    )


def _is_integration(test: programs.Program) -> bool:
    """Returns whether a test is an integration test: only they have a title."""
    return test.title is not None


def _macro(binary: binaries_lib.Binary) -> str:
    """Returns the macro with the path of a binary in the integration tests."""
    return f"SACRIST_BIN_EXE_{binary.name.replace('-', '_')}"


def _literal(text: str) -> str:
    """Returns a text as a string literal, in C and in every standard of C++.

    Before C++17, `??` and some other characters are one: a trigraph.
    """
    for special in ("\\", '"', "?"):
        text = text.replace(special, f"\\{special}")
    return f'"{text}"'


def _check_macros(binaries: Sequence[binaries_lib.Binary]) -> None:
    """Checks that each binary has a macro of its own.

    Args:
        binaries: The binaries of the package.

    Raises:
        errors.SacristError: Several have the same macro.
    """
    names = collections.defaultdict(list)
    for binary in binaries:
        names[_macro(binary)].append(binary.name)
    for macro, (*others, last) in names.items():
        if others:
            raise errors.SacristError(
                f"the binaries {', '.join(others)} and {last} have the same "
                f"macro in the integration tests, {macro}: rename all but one "
                "of them"
            )


def _find_integration(
    package: package_lib.Package, binaries: Sequence[binaries_lib.Binary]
) -> list[programs.Program]:
    """Finds the integration tests of a package.

    They are in `tests/`, by the rules of the binaries in `src/bin/`, but for
    the sources whose name ends in `_test`, which are like any other there. Of
    the headers of the package, a test only finds the public ones and, with a
    directory of its own, those there.

    Args:
        package: The package.
        binaries: The binaries of the package.

    Returns:
        The tests, in the order of their names.

    Raises:
        errors.SacristError: There is a mistake, as `programs.check` and
            `_check_macros` say.
    """
    found = programs.check(package, _integration_binaries(package), "test")
    if found:
        _check_macros(binaries)
    return [
        programs.Program(
            test,
            # The unit tests are `<package>.test`, and a benchmark is
            # `<name>.bench`. A name has no `.`, so the same is never both.
            f"{package.name}.test.{test.name}",
            f"{package.name}.test.{test.name}",
            title=f"test {test.name}",
        )
        for test in found
    ]


def _integration_binaries(
    package: package_lib.Package,
) -> list[binaries_lib.Binary]:
    """Returns the binaries in `tests/`, without any check.

    A source that the manifest declares as a binary is in none of them.
    """
    declared = {binary.path for binary in package.bins}
    return binaries_lib.find_in(
        package.root / "tests",
        lambda path: programs.may_be_source(path) and path not in declared,
    )
