"""End-to-end tests of the choice of the tests that `sacrist test` runs.

There is no network, and so no GoogleTest: the tests here say their names and
print their arguments.
"""

import json
import pathlib

import helpers
import pytest


def _echo(name: str, status: int = 0) -> str:
    """Returns a test that prints its name and each of its arguments."""
    return (
        "#include <iostream>\n\n"
        "int main(int argc, char** argv) {\n"
        f'  std::cout << "{name}";\n'
        "  for (int i = 1; i < argc; ++i) {\n"
        '    std::cout << " [" << argv[i] << "]";\n'
        "  }\n"
        '  std::cout << "\\n";\n'
        f"  return {status};\n"
        "}\n"
    )


# The unit tests and two integration tests.
_ALL = {
    "src/unit_test.cpp": _echo("unit"),
    "tests/copy.cpp": _echo("copy"),
    "tests/sum/main.cpp": _echo("sum"),
}

_NO_UNIT_TESTS = "no tests to run: the package has no *_test.cpp in src/\n"


def _new_package(
    tmp_path: pathlib.Path, files: dict[str, str] | None = None
) -> pathlib.Path:
    """Creates a package with a library.

    Args:
        tmp_path: The directory to create the package in.
        files: The content of each file besides the library and the manifest,
            by its path from the root. Defaults to `_ALL`.

    Returns:
        The root of the package.
    """
    package = tmp_path / "hello"
    helpers.write(package, "sacrist.toml", '[package]\nname = "hello"\n')
    helpers.write(package, "src/length.cpp", "int Length() { return 3; }\n")
    for path, content in (_ALL if files is None else files).items():
        helpers.write(package, path, content)
    return package


def _test(package: pathlib.Path, *args: str) -> str:
    """Runs the tests of a package, which must not fail.

    Returns:
        What they print.
    """
    tested = helpers.sacrist("test", *args, cwd=package)
    assert tested.returncode == 0, tested.stderr
    return tested.stdout


def _refusal(package: pathlib.Path, *args: str) -> str:
    """Runs `sacrist test`, which must fail before anything is built.

    Returns:
        What it says on stderr.
    """
    refused = helpers.sacrist("test", *args, cwd=package)
    assert refused.returncode == 1, refused.stderr
    assert refused.stdout == ""
    assert not (package / "build").exists()
    return refused.stderr


def _nothing(package: pathlib.Path, *args: str) -> str:
    """Runs `sacrist test`, which must succeed and build and run nothing.

    Returns:
        What it says on stderr.
    """
    tested = helpers.sacrist("test", *args, cwd=package)
    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == ""
    assert not (package / "build").exists()
    return tested.stderr


def test_a_name_builds_and_runs_that_test_alone(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/unit_test.cpp": "#error not finished\n",
            "tests/copy.cpp": "#error not finished\n",
            "tests/sum.cpp": _echo("sum"),
        },
    )

    assert _test(package, "--test", "sum") == "sum\n"


def test_an_unknown_name_lists_the_integration_tests(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    # The unit tests have no name, whatever a summary calls them.
    for name in ("sun", "Sum", "unit tests", "hello.test", ""):
        assert _refusal(package, "--test", name) == (
            f"error: the package has no integration test named {name} "
            "(available: copy, sum)\n"
        )


@pytest.mark.parametrize("files", [{}, {"src/unit_test.cpp": _echo("unit")}])
def test_a_name_in_a_package_without_integration_tests_is_an_error(
    tmp_path: pathlib.Path, files: dict[str, str]
) -> None:
    package = _new_package(tmp_path, files)

    assert _refusal(package, "--test", "sum") == (
        "error: the package has no integration test named sum "
        "(tests/ has none)\n"
    )


def test_each_of_several_names_is_built_and_run_once(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, _ALL | {"tests/net.cpp": "#error not finished\n"}
    )
    names = ["--test", "sum", "--test=copy", "--test", "sum"]

    # The order is that of the names, and not that of the command line.
    assert _test(package, *names) == "copy\nsum\n"
    assert _test(package, *names, "--lib", "Adds", "--", "-v") == "".join(
        f"{name} [--gtest_filter=*Adds*] [-v]\n"
        for name in ("unit", "copy", "sum")
    )


def test_an_unknown_name_among_several_is_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    for args, unknown in (
        (["--test", "sum", "--test", "sun"], "sun"),
        (["--test", "sun", "--test", "sum"], "sun"),
        (["--lib", "--test", "sun"], "sun"),
        # All of them are named, once and in the order of the command line.
        (
            [f"--test={name}" for name in ("sun", "sum", "cop", "sun")],
            "sun or cop",
        ),
    ):
        assert _refusal(package, *args) == (
            f"error: the package has no integration test named {unknown} "
            "(available: copy, sum)\n"
        )


def test_the_summary_counts_the_tests_that_are_chosen(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/unit_test.cpp": _echo("unit", 3),
            "tests/a.cpp": _echo("a", 3),
            "tests/b.cpp": _echo("b"),
            "tests/c.cpp": _echo("c", 3),
        },
    )

    for args, error in (
        (
            ["--lib"],
            "test binary build/debug/hello.test failed with status 3",
        ),
        (
            ["--lib", "--test", "b"],
            "1 of 2 test binaries failed: unit tests",
        ),
        (["--test", "b", "--test", "a"], "1 of 2 test binaries failed: a"),
        # The same one twice is a single test.
        (["--test", "a", "--test", "a"], "test a failed with status 3"),
    ):
        tested = helpers.sacrist("test", *args, cwd=package)
        assert tested.returncode == 1
        assert tested.stderr.endswith(f"\nerror: {error}\n")


def test_lib_builds_and_runs_the_unit_tests_alone(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/unit_test.cpp": _echo("unit"),
            # It would only be built for the integration test.
            "src/main.cpp": "#error not finished\n",
            "tests/sum.cpp": "#error not finished\n",
        },
    )

    # Given twice, it means the same, as any option without a value does.
    for args in (["--lib"], ["--lib", "--lib"]):
        assert _test(package, *args) == "unit\n"
    assert _test(package, "--lib", "Adds", "--", "-v") == (
        "unit [--gtest_filter=*Adds*] [-v]\n"
    )
    assert not (package / "build" / "debug" / "hello").exists()


@pytest.mark.parametrize(
    ("files", "error"),
    [
        (
            {"tests/1.cpp": _echo("one"), "tests/sum.cpp": _echo("sum")},
            (
                "tests/1.cpp: '1' is not a valid test name: it must have only "
                "letters, digits, '-' and '_', and start with a letter"
            ),
        ),
        (
            {
                "src/bin/a-b.cpp": _echo("a-b"),
                "src/bin/a_b.cpp": _echo("a_b"),
                "tests/sum.cpp": _echo("sum"),
            },
            (
                "the binaries a-b and a_b have the same macro in the "
                "integration tests, SACRIST_BIN_EXE_a_b: rename all but one of "
                "them"
            ),
        ),
    ],
    ids=["name", "macro"],
)
def test_a_mistake_in_the_integration_tests_is_not_in_the_way_of_lib(
    tmp_path: pathlib.Path, files: dict[str, str], error: str
) -> None:
    package = _new_package(tmp_path, files)
    # Any other choice has a test that the mistake may be in.
    for args in ([], ["--test", "sum"], ["--lib", "--test", "sum"]):
        assert _refusal(package, *args) == f"error: {error}\n"

    # Without unit tests, there is nothing to build.
    assert _nothing(package, "--lib") == _NO_UNIT_TESTS
    helpers.write(package, "src/unit_test.cpp", _echo("unit"))
    assert _test(package, "--lib") == "unit\n"


def test_a_mistake_in_the_unit_tests_is_an_error_with_lib(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, {"src/unit_test.cppm": "export module a;"})

    assert _refusal(package, "--lib") == (
        "error: src/unit_test.cppm: C++ modules are not supported\n"
    )


def test_lib_in_a_package_without_unit_tests_says_so(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, {"tests/sum.cpp": _echo("sum")})

    assert _nothing(package, "--lib", "Adds") == _NO_UNIT_TESTS
    # With a name too, there is something to run.
    assert _test(package, "--lib", "--test", "sum") == "sum\n"


def test_lib_and_a_name_add_up(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)

    for args in (["--lib", "--test", "sum"], ["--test", "sum", "--lib"]):
        assert _test(package, *args) == "unit\nsum\n"
    assert not (package / "build" / "debug" / "hello.test.copy").exists()


def test_a_single_test_that_is_chosen_and_fails_is_one_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, {"tests/a.cpp": _echo("a", 3), "tests/b.cpp": _echo("b")}
    )

    tested = helpers.sacrist("test", "--test", "a", cwd=package)

    assert tested.returncode == 1
    assert tested.stdout == "a\n"
    assert tested.stderr.endswith(
        "running tests/a.cpp (build/debug/hello.test.a)\n"
        "error: test a failed with status 3\n"
    )


def test_the_filter_reaches_every_test_binary(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)

    argument = "[--gtest_filter=*Hello*]"
    assert _test(package, "Hello") == (
        f"unit {argument}\ncopy {argument}\nsum {argument}\n"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # A part of a name.
        ("Sum.AddsTwo", "*Sum.AddsTwo*"),
        ("Typed/0.Adds", "*Typed/0.Adds*"),
        ("", "**"),
        # A filter of GoogleTest, as it is.
        ("Sum.*", "Sum.*"),
        ("Sum.Adds?", "Sum.Adds?"),
        ("Sum.Adds:Copy.Copies", "Sum.Adds:Copy.Copies"),
        ("Sum.Adds-", "Sum.Adds-"),
    ],
)
def test_a_filter_is_a_part_of_a_name_or_a_pattern(
    tmp_path: pathlib.Path, text: str, expected: str
) -> None:
    package = _new_package(tmp_path, {"tests/sum.cpp": _echo("sum")})

    # It may come after an option with a value, and before another.
    printed = _test(package, "--test", "sum", text, "--release")

    assert printed == f"sum [--gtest_filter={expected}]\n"


def test_what_follows_two_hyphens_is_for_every_test_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    args = ["--test", "none", "-v", "", "a b", "--", "--gtest_filter=Me"]
    shown = "".join(f" [{arg}]" for arg in args)

    assert _test(package, "--", *args) == (
        f"unit{shown}\ncopy{shown}\nsum{shown}\n"
    )
    # They come last, so that a flag there wins over the filter.
    assert _test(package, "--test", "sum", "Adds", "--", *args) == (
        f"sum [--gtest_filter=*Adds*]{shown}\n"
    )
    assert _test(package, "--test", "sum", "--") == "sum\n"


def test_a_filter_in_a_package_with_no_tests_is_not_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, {})

    tested = helpers.sacrist("test", "Hello", cwd=package)

    assert tested.returncode == 0
    assert tested.stderr.startswith("no tests to run: ")


def test_compile_commands_has_the_tests_that_are_not_chosen(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    _test(package, "--test", "sum")

    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    assert sorted(
        pathlib.Path(command["file"]).relative_to(package).as_posix()
        for command in commands
    ) == [
        "src/length.cpp",
        "src/unit_test.cpp",
        "tests/copy.cpp",
        "tests/sum/main.cpp",
    ]


def test_a_choice_deletes_no_other_test_and_compiles_none_again(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _test(package)

    chosen = helpers.sacrist("test", "--test", "sum", cwd=package)
    everything = helpers.sacrist("test", cwd=package)

    assert helpers.compiled(chosen.stderr) == []
    assert helpers.compiled(everything.stderr) == []
    assert everything.stdout == "unit\ncopy\nsum\n"


def test_the_options_of_a_build_go_with_a_choice(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _test(package)

    tested = helpers.sacrist(
        "test", "-v", "-r", "--locked", "--test", "sum", "Adds", cwd=package
    )

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "sum [--gtest_filter=*Adds*]\n"
    assert "--target hello.test.sum --verbose\n" in tested.stderr
    assert not (package / "build" / "release" / "hello.test").exists()
