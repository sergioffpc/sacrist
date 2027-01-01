"""End-to-end tests of what `--verbose` shows of a build."""

import pathlib

import helpers
import pytest

_GREET = {
    "CMakeLists.txt": """\
cmake_minimum_required(VERSION 3.25)
project(greet LANGUAGES CXX)
message(STATUS "greet says hello")
add_library(greet greet.cpp)
install(TARGETS greet EXPORT greet-config)
install(EXPORT greet-config NAMESPACE greet:: DESTINATION lib/cmake/greet)
""",
    "greet.cpp": "int Greet() { return 1; }\n",
}


def _new_package(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates a package.

    Returns:
        Its root.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    return tmp_path / "hello"


def _commands(stderr: str, *words: str) -> list[str]:
    """Returns the lines of a build that have all of the words."""
    return [
        line
        for line in stderr.splitlines()
        if all(word in line for word in words)
    ]


@pytest.mark.parametrize("option", ["-v", "--verbose"])
def test_the_commands_of_a_build_are_shown(
    tmp_path: pathlib.Path, option: str
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist("build", option, cwd=package)

    assert built.returncode == 0, built.stderr
    assert built.stdout == ""
    assert _commands(built.stderr, "+ cmake -S ", " -G Ninja")
    assert _commands(built.stderr, "-- Configuring done")
    # The compiler, and then the linker.
    assert _commands(built.stderr, "clang++", " -std=c++", " -c ", "main.cpp")
    assert _commands(built.stderr, "clang++", " -fuse-ld=lld", " -o ")


def test_the_commands_are_not_shown_without_the_option(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert not _commands(built.stderr, "clang++")
    assert not _commands(built.stderr, "cmake -S")


def test_what_is_shown_stays_out_of_the_output_of_the_program(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    quiet = helpers.sacrist("run", cwd=package)
    assert quiet.returncode == 0, quiet.stderr

    helpers.write_main(package, (package / "src/main.cpp").read_text() + "\n")
    ran = helpers.sacrist("run", "-v", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == quiet.stdout
    assert _commands(ran.stderr, "clang++", " -c ", "main.cpp")


def test_the_option_builds_nothing_again(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    assert helpers.sacrist("build", cwd=package).returncode == 0

    built = helpers.sacrist("build", "-v", cwd=package)

    assert built.returncode == 0, built.stderr
    assert not _commands(built.stderr, "clang++")
    assert _commands(built.stderr, "no work to do")


def _with_greet(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates a package that depends on the library.

    Returns:
        Its root.
    """
    package = _new_package(tmp_path)
    helpers.set_dependencies(
        package, 'greet = { git = "../greet", branch = "main" }'
    )
    return package


def test_the_commands_of_a_dependency_are_shown(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "greet", _GREET)
    package = _with_greet(tmp_path)

    built = helpers.sacrist("build", "-v", cwd=package)

    assert built.returncode == 0, built.stderr
    assert built.stdout == ""
    assert _commands(built.stderr, "+ git ", " clone ")
    assert _commands(built.stderr, "-- greet says hello")
    assert _commands(built.stderr, "clang++", " -c ", "greet.cpp")
    assert _commands(built.stderr, "+ cmake --install ")


def test_the_commands_of_a_dependency_are_not_shown_without_the_option(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "greet", _GREET)
    package = _with_greet(tmp_path)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert not _commands(built.stderr, "greet says hello")
    assert not _commands(built.stderr, "greet.cpp")
    assert not _commands(built.stderr, "+ ")


def test_a_failure_is_shown_once(tmp_path: pathlib.Path) -> None:
    helpers.commit(
        tmp_path / "greet",
        {**_GREET, "greet.cpp": "#error no greeting today\n"},
    )
    package = _with_greet(tmp_path)

    built = helpers.sacrist("build", "-v", cwd=package)

    assert built.returncode == 1
    assert len(_commands(built.stderr, "error: no greeting today")) == 1
    assert built.stderr.endswith(
        "\nerror: dependency greet: the build of the library failed\n"
    )


def test_a_missing_target_is_told_apart_from_the_commands(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "greet", _GREET)
    package = _with_greet(tmp_path)
    helpers.set_dependencies(
        package,
        'greet = { git = "../greet", branch = "main", '
        'targets = ["greet::no"] }',
    )

    built = helpers.sacrist("build", "-v", cwd=package)

    assert built.returncode == 1
    # The commands that only look for the targets to list are not shown.
    assert not _commands(built.stderr, "--trace-expand")
    assert built.stderr.endswith(
        "\nerror: dependency greet: the library exports no target to link "
        'named "greet::no" (available: "greet::greet")\n'
    )
