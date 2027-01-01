"""End-to-end tests of `[dev-dependencies]`.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import pathlib
import shutil
import tomllib

import helpers
import pytest

_GREET = 'greet = { git = "../greet", tag = "v1" }'

_EMPTY_MAIN = "int main() { return 0; }\n"


def _set_tables(package: pathlib.Path, tables: str) -> None:
    """Replaces the tables of the dependencies of a package, which come last."""
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8").split("\n# Dependencies\n")[0]
    manifest.write_text(f"{text}\n# Dependencies\n{tables}\n", encoding="utf-8")


def _new_package(
    tmp_path: pathlib.Path, tables: str, main: str = _EMPTY_MAIN
) -> pathlib.Path:
    """Creates a package.

    Args:
        tmp_path: The directory to create the package in.
        tables: The tables of its dependencies, as the manifest has them.
        main: The source of its binary.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    helpers.write_main(package, main)
    _set_tables(package, tables)
    return package


def _locked(package: pathlib.Path) -> dict[str, str]:
    """Returns the commits in the lockfile of a package, by name."""
    lock = (package / "sacrist.lock").read_text(encoding="utf-8")
    return {
        entry["name"]: entry["commit"]
        for entry in tomllib.loads(lock).get("package", [])
    }


def _builds() -> list[str]:
    """Returns the names of the libraries that were built, in order."""
    return sorted(
        path.name.rpartition("-")[0]
        for path in (helpers.home() / "build").glob("*")
    )


@pytest.mark.parametrize("command", ["build", "run"])
def test_a_dev_dependency_is_locked_and_not_built(
    tmp_path: pathlib.Path, command: str
) -> None:
    greet = helpers.greet(tmp_path)
    package = _new_package(tmp_path, f"[dev-dependencies]\n{_GREET}")

    built = helpers.sacrist(command, cwd=package)

    assert built.returncode == 0, built.stderr
    assert "building greet" not in built.stderr
    assert _builds() == []
    assert _locked(package) == {"greet": helpers.git(greet, "rev-parse", "v1")}


@pytest.mark.parametrize("source", ["src/main.cpp", "src/length.cpp"])
def test_neither_the_library_nor_the_binary_gets_a_dev_dependency(
    tmp_path: pathlib.Path, source: str
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(tmp_path, f"[dependencies]\n{_GREET}")
    helpers.write(
        package,
        "src/length.cpp",
        "int Length();\n\nint Length() { return 3; }\n",
    )
    text = (package / source).read_text(encoding="utf-8")
    helpers.write(package, source, f'#include "greet/greet.h"\n\n{text}')
    # A build that had it as an ordinary dependency leaves nothing behind.
    assert helpers.run(package) == ""

    _set_tables(package, f"[dev-dependencies]\n{_GREET}")
    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode == 1
    assert f"{source}:1:" in refused.stderr, refused.stderr
    assert "'greet/greet.h' file not found" in refused.stderr


def test_a_locked_dev_dependency_is_not_cloned(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    greet = helpers.greet(tmp_path)
    package = _new_package(tmp_path, f"[dev-dependencies]\n{_GREET}")
    helpers.run(package)
    lock = (package / "sacrist.lock").read_bytes()

    # As in the clone of someone else, who has no access to the repository.
    shutil.rmtree(greet)
    elsewhere = tmp_path / "another-home"
    monkeypatch.setenv("SACRIST_HOME", str(elsewhere))
    for options in ((), ("--locked",)):
        built = helpers.sacrist("build", *options, cwd=package)

        assert built.returncode == 0, built.stderr
        assert not elsewhere.exists()
        assert (package / "sacrist.lock").read_bytes() == lock


def test_the_lockfile_has_both_kinds_of_dependencies(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    commit = helpers.git(tmp_path / "greet", "rev-parse", "v1")
    helpers.commit(tmp_path / "check", {"README.md": "Not built.\n"})
    package = _new_package(
        tmp_path, f"[dependencies]\n{_GREET}", helpers.GREET_MAIN
    )
    assert helpers.run(package) == "one\n"
    both = (
        f"[dependencies]\n{_GREET}\n\n"
        '[dev-dependencies]\ncheck = { git = "../check", branch = "main" }'
    )
    _set_tables(package, both)
    locked = helpers.sacrist("build", "--locked", cwd=package)
    assert locked.returncode == 1
    assert locked.stderr.endswith(
        '\n  add check, at the branch "main" of "../check"\n'
    )

    assert helpers.run(package) == "one\n"

    first = helpers.git(tmp_path / "check", "rev-parse", "HEAD")
    assert _locked(package) == {"check": first, "greet": commit}
    assert _builds() == ["greet"]

    # The branch has another commit by now, and the lockfile does not.
    helpers.commit(tmp_path / "check", {"README.md": "Later.\n"})
    assert helpers.run(package) == "one\n"
    assert _locked(package) == {"check": first, "greet": commit}

    _set_tables(package, f"[dependencies]\n{_GREET}")
    assert helpers.run(package) == "one\n"
    assert _locked(package) == {"greet": commit}


@pytest.mark.parametrize(
    "purposes", ['["test"]', '["bench"]', '["bench", "test"]']
)
def test_a_dev_dependency_may_be_for_tests_or_for_benchmarks(
    tmp_path: pathlib.Path, purposes: str
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(
        tmp_path, f"[dev-dependencies]\n{_GREET[:-2]}, for = {purposes} }}"
    )

    assert helpers.run(package) == ""

    assert [*_locked(package)] == ["greet"]
    assert _builds() == []


_PURPOSES = 'but must be an array with "test", "bench" or both'


@pytest.mark.parametrize(
    ("tables", "error"),
    [
        *(
            (
                f"[dev-dependencies]\n{_GREET[:-2]}, for = {value} }}",
                f"[dev-dependencies.greet]: for is {value}, {_PURPOSES}",
            )
            for value in (
                '["tests"]',
                '["test", "run"]',
                '["test", "test"]',
                '["test", 1]',
                "[]",
                '"test"',
            )
        ),
        (
            f'[dependencies]\n{_GREET[:-2]}, for = ["test"] }}',
            (
                "[dependencies.greet]: unknown key for: the keys are git, "
                "tag, rev, branch, provides, targets and options"
            ),
        ),
        (
            '[dev-dependencies]\ngreet = { tag = "v1" }',
            (
                "[dev-dependencies.greet]: git is missing: it must be the URL "
                "or the path of a git repository"
            ),
        ),
        (
            f"[dependencies]\n{_GREET}\n\n[dev-dependencies]\n{_GREET}",
            (
                "[dev-dependencies]: greet is in [dependencies] too, which "
                "tests and benchmarks also use: only one of them may have it"
            ),
        ),
    ],
)
def test_a_mistake_in_the_tables_is_reported(
    tmp_path: pathlib.Path, tables: str, error: str
) -> None:
    package = _new_package(tmp_path, tables)

    assert helpers.errors(package) == [f"sacrist.toml: {error}"]
    assert not list(helpers.home().iterdir())
