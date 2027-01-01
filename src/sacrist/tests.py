"""The tests of a package: the unit tests, and the integration tests."""

from collections.abc import Sequence

from sacrist import binaries as binaries_lib
from sacrist import package as package_lib
from sacrist import programs
from sacrist import unit_tests

# In a filter of GoogleTest: any text, any character, the separator of the
# patterns, and the start of those to leave out. The name of a test has none,
# unless it is a typed one whose types are named by the user's own code.
_FILTER_SYNTAX = "*?:-"


def find(
    package: package_lib.Package, tolerant: bool = False
) -> list[programs.Program]:
    """Finds the tests of a package.

    Args:
        package: The package.
        tolerant: Whether a mistake in the unit tests, or in the integration
            tests, leaves out all of these in place of being an error.

    Returns:
        The binary of the unit tests, if there are any, and then the
        integration tests in the order of their names.

    Raises:
        errors.SacristError: There is a mistake in the tests, as
            `unit_tests.find` and `programs.check` say.
    """
    return programs.collect(
        package, (unit_tests.find, _find_integration), tolerant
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


def _find_integration(package: package_lib.Package) -> list[programs.Program]:
    """Finds the integration tests of a package.

    They are in `tests/`, by the rules of the binaries in `src/bin/`, but for
    the sources whose name ends in `_test`, which are like any other there. Of
    the headers of the package, a test only finds the public ones and, with a
    directory of its own, those there.

    Args:
        package: The package.

    Returns:
        The tests, in the order of their names.

    Raises:
        errors.SacristError: There is a mistake, as `programs.check` says.
    """
    found = programs.check(package, _integration_binaries(package), "test")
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
