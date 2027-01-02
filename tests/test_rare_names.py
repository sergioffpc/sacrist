"""End-to-end tests of names that the file system or CMake may refuse."""

import json
import os
import pathlib
import shlex

import helpers
import pytest

# The longest name that is accepted, and one that is not.
_LONGEST = "a" * 64
_TOO_LONG = "a" * 65

_RULE = "must have at most 64 characters"

_MAIN = "int main() { return 0; }\n"


def _write_manifest(
    package: pathlib.Path, text: str, name: str = "hello"
) -> None:
    """Writes the manifest of a package, with text after `[package]`."""
    helpers.write(
        package, "sacrist.toml", f'[package]\nname = "{name}"\n\n{text}'
    )


def _error(package: pathlib.Path, *args: str) -> str:
    """Runs a command that must fail before it makes anything.

    Returns:
        What it says, with the paths from the package root.
    """
    failed = helpers.sacrist(*args, cwd=package)
    assert failed.returncode == 1, failed.stderr
    assert failed.stdout == ""
    assert not (package / "build").exists()
    assert not any(helpers.home().iterdir())
    return failed.stderr.replace(f"{package}/", "")


def _library(tmp_path: pathlib.Path, name: str, target: str) -> None:
    """Creates the repository of a library, `library`, tagged v1.

    Args:
        tmp_path: The directory to create it in.
        name: The name of its CMake package and the namespace of its target.
        target: The name of the target, without the namespace.
    """
    config = helpers.GREET_CMAKELISTS.replace(
        "greet-config.cmake", f"{name}Config.cmake"
    ).replace("NAMESPACE greet::", f"NAMESPACE {name}::")
    repository = tmp_path / "library"
    helpers.commit(
        repository,
        {
            "CMakeLists.txt": config
            + f"set_target_properties(greet PROPERTIES EXPORT_NAME {target})\n",
            "include/greet/greet.h": helpers.GREET_H,
            "greet.cpp": helpers.greet_cpp("hi"),
        },
    )
    helpers.git(repository, "tag", "v1")


@pytest.mark.parametrize("table", ["dependencies", "dev-dependencies"])
# The system has no file with the second one.
@pytest.mark.parametrize("length", [65, 300])
def test_a_dependency_with_a_name_that_is_too_long_is_refused(
    tmp_path: pathlib.Path, table: str, length: int
) -> None:
    name = "a" * length
    _write_manifest(tmp_path, f'[{table}]\n{name} = {{ git = "x" }}\n')
    helpers.write(tmp_path, "src/main.cpp", _MAIN)

    shown = name if length == 65 else f'"{"a" * 120}"... (300 characters)'
    assert _error(tmp_path, "build") == (
        f"error: sacrist.toml: [{table}]: {shown} is not a valid name: it "
        f"{_RULE}\n"
    )


def test_add_refuses_a_dependency_with_a_name_that_is_too_long(
    tmp_path: pathlib.Path,
) -> None:
    _write_manifest(tmp_path, "")
    manifest = (tmp_path / "sacrist.toml").read_bytes()

    assert _error(tmp_path, "add", _TOO_LONG, "--git", "x") == (
        f"error: '{_TOO_LONG}' is not a valid dependency name: it {_RULE}\n"
    )
    assert (tmp_path / "sacrist.toml").read_bytes() == manifest


def test_a_dependency_with_the_longest_name_is_built(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, _LONGEST, _LONGEST)
    package = helpers.new_package(tmp_path, "")
    helpers.set_dependencies(
        package, f'{_LONGEST} = {{ git = "../library", tag = "v1" }}'
    )

    assert helpers.run(package) == "hi\n"


def test_a_package_with_a_name_that_is_too_long_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    _write_manifest(tmp_path, f'[[bin]]\nname = "{_TOO_LONG}"\n', _TOO_LONG)

    assert _error(tmp_path, "build") == (
        f'error: sacrist.toml: [package]: name is "{_TOO_LONG}", but {_RULE}\n'
        f'error: sacrist.toml: [[bin]] #1: name is "{_TOO_LONG}", but {_RULE}\n'
    )


@pytest.mark.parametrize(
    ("command", "path", "kind"),
    [
        ("build", f"src/bin/{_TOO_LONG}.cpp", "binary"),
        ("build", f"src/bin/{_TOO_LONG}/main.cpp", "binary"),
        ("test", f"tests/{_TOO_LONG}.cpp", "test"),
        ("bench", f"bench/{_TOO_LONG}.cpp", "benchmark"),
    ],
)
def test_a_file_that_gives_a_name_that_is_too_long_is_refused(
    tmp_path: pathlib.Path, command: str, path: str, kind: str
) -> None:
    _write_manifest(tmp_path, "")
    helpers.write(tmp_path, path, _MAIN)

    assert _error(tmp_path, command) == (
        f"error: {path.removesuffix('/main.cpp')}: '{_TOO_LONG}' is not a "
        f"valid {kind} name: it {_RULE}\n"
    )


def test_a_file_with_a_long_name_can_be_a_binary_with_another_one(
    tmp_path: pathlib.Path,
) -> None:
    path = f"src/bin/{_TOO_LONG}.cpp"
    _write_manifest(tmp_path, f'[[bin]]\nname = "short"\npath = "{path}"\n')
    helpers.write(tmp_path, path, _MAIN)

    assert helpers.run(tmp_path) == ""


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_package_where_every_name_is_the_longest_is_built(
    tmp_path: pathlib.Path, preset: str
) -> None:
    other = "b" * 64
    _write_manifest(tmp_path, f'[lints]\npreset = "{preset}"\n', _LONGEST)
    for path in (
        "src/main.cpp",
        f"src/bin/{other}/main.cpp",
        "src/some_test.cpp",
        f"tests/{_LONGEST}.cpp",
        f"bench/{_LONGEST}.cpp",
    ):
        helpers.write(tmp_path, path, _MAIN)

    for args in (["run", "--bin", other], ["test"], ["bench"]):
        ran = helpers.sacrist(*args, cwd=tmp_path)

        assert ran.returncode == 0, ran.stderr


# CMake takes a directory with such a name for a variable that was not found.
_NOT_FOUND = "x-NOTFOUND"


def _include_directories(package: pathlib.Path) -> dict[str, list[str]]:
    """Returns the include directories of each source that clangd knows.

    Returns:
        The directories as the compiler gets them, but for the root of the
        package, by the path of the source from there.
    """
    entries = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return {
        os.path.relpath(entry["file"], package): [
            argument.removeprefix(f"-I{package}/")
            for argument in shlex.split(entry["command"])
            if argument.startswith("-I")
        ]
        for entry in entries
    }


@pytest.mark.parametrize("name", [_NOT_FOUND, "x-notfound", "NOTFOUND", "x"])
def test_a_binary_with_a_directory_of_any_name_finds_its_headers(
    tmp_path: pathlib.Path, name: str
) -> None:
    _write_manifest(tmp_path, "")
    for directory in ("src/bin", "tests", "bench"):
        helpers.write(tmp_path, f"{directory}/{name}/own.h", "#pragma once\n")
        helpers.write(
            tmp_path,
            f"{directory}/{name}/main.cpp",
            f'#include "detail/more.h"\n{_MAIN}',
        )
        # Only the include directory leads from here to the other header.
        helpers.write(
            tmp_path,
            f"{directory}/{name}/detail/more.h",
            '#pragma once\n\n#include "own.h"\n',
        )

    for args in (["run", "--bin", name], ["test"], ["bench"]):
        ran = helpers.sacrist(*args, cwd=tmp_path)

        assert ran.returncode == 0, ran.stderr
        # The path is the one that it always was.
        assert _include_directories(tmp_path) == {
            f"src/bin/{name}/main.cpp": ["src", f"src/bin/{name}"],
            f"tests/{name}/main.cpp": [f"tests/{name}"],
            f"bench/{name}/main.cpp": [f"bench/{name}"],
        }


def test_a_package_in_a_directory_named_as_what_is_not_found_is_built(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SACRIST_HOME", str(tmp_path / "home-NOTFOUND"))
    helpers.greet(tmp_path)
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", tag = "v1" }', _NOT_FOUND
    )
    helpers.write(package, "src/some.cpp", "int Some() { return 1; }\n")

    assert helpers.run(package) == "one\n"
    assert (package / "build" / "debug" / f"lib{_NOT_FOUND}.a").is_file()


def test_a_dependency_with_a_target_named_as_what_is_not_found_is_linked(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, _NOT_FOUND, _NOT_FOUND)
    package = helpers.new_package(
        tmp_path, f'{_NOT_FOUND} = {{ git = "../library", tag = "v1" }}'
    )

    assert helpers.run(package) == "hi\n"


# CMake takes each of them for false.
@pytest.mark.parametrize("target", ["a-NOTFOUND", "NOTFOUND", "no", "off", "0"])
def test_a_target_that_is_missing_is_an_error_whatever_its_name(
    tmp_path: pathlib.Path, target: str
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(
        tmp_path,
        f'greet = {{ git = "../greet", tag = "v1", targets = ["{target}"] }}',
    )

    assert helpers.errors(package) == [
        (
            "dependency greet: the library exports no target to link named "
            f'"{target}" (available: "greet::greet")'
        )
    ]
