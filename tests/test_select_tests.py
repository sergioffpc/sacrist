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


def test_the_last_of_several_names_counts(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)

    # As for `--bin` and `--bench`.
    assert _test(package, "--test", "sum", "--test", "copy") == "copy\n"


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
