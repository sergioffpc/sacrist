"""End-to-end tests of the choice of a preset, and of the default one.

What the strict preset does is in `test_strict.py` and in the files beside it.
"""

import json
import pathlib
import shlex
import subprocess
import tomllib

import helpers
import pytest

_PACKAGE = '[package]\nname = "hello"\n'

_DEFAULT = '[lints]\npreset = "default"\n'

# An unused variable, which `all` reports, an unused parameter, which `extra`
# does, and a shadowed name, which neither of them does.
_MAIN_WITH_WARNINGS = """\
int Twice(int value, int unused_parameter) { return 2 * value; }

int main() {
  int unused_variable = 0;
  int shadowed = 0;
  {
    int shadowed = 1;
    Twice(shadowed, 0);
  }
  return Twice(shadowed, 0);
}
"""

# Does not compile in a strict package, which has libc++ and no exceptions.
_MAIN_THAT_THROWS = """\
#include <iostream>
#include <stdexcept>

int main() {
#ifdef __GLIBCXX__
  std::cout << "libstdc++\\n";
#endif
  try {
    throw std::runtime_error("exceptions\\n");
  } catch (const std::runtime_error& error) {
    std::cout << error.what();
  }
  return 0;
}
"""


def _write_manifest(package: pathlib.Path, lints: str) -> None:
    """Replaces the manifest of a package.

    Args:
        package: The root of the package.
        lints: What the manifest holds after the `[package]` table.
    """
    helpers.write(package, "sacrist.toml", _PACKAGE + lints)


def _new_package(
    tmp_path: pathlib.Path, lints: str, main: str | None = None
) -> pathlib.Path:
    """Creates a package with a `[lints]` table of its own.

    Args:
        tmp_path: The directory to create the package in.
        lints: What the manifest holds after the `[package]` table.
        main: The source of the binary. Defaults to what `sacrist new`
            writes.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    _write_manifest(package, lints)
    if main is not None:
        helpers.write_main(package, main)
    return package


def _commands(package: pathlib.Path, profile: str) -> list[str]:
    """Returns every command that builds a package in a profile."""
    build_dir = package / "build" / profile / ".cmake" / "build"
    return subprocess.run(
        ["ninja", "-C", build_dir, "-t", "commands"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()


def _warnings(package: pathlib.Path) -> list[str]:
    """Returns the warning flags of the last build, without their `-W`."""
    (entry,) = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return [
        argument.removeprefix("-W")
        for argument in shlex.split(entry["command"])
        if argument.startswith("-W")
    ]


@pytest.mark.parametrize(
    ("options", "preset"),
    [
        ((), "default"),
        (("--preset", "default"), "default"),
        (("--preset", "strict"), "strict"),
    ],
)
def test_new_writes_the_preset_and_the_newest_edition(
    tmp_path: pathlib.Path, options: tuple[str, ...], preset: str
) -> None:
    created = helpers.sacrist("new", *options, "hello", cwd=tmp_path)

    assert created.returncode == 0, created.stderr
    manifest = tomllib.loads(
        (tmp_path / "hello" / "sacrist.toml").read_text(encoding="utf-8")
    )
    assert manifest["package"]["edition"] == "2027"
    assert manifest["lints"] == {"preset": preset}


@pytest.mark.parametrize("preset", ["pedantic", "Strict", ""])
def test_new_refuses_an_unknown_preset_and_creates_nothing(
    tmp_path: pathlib.Path, preset: str
) -> None:
    created = helpers.sacrist("new", "--preset", preset, "hello", cwd=tmp_path)

    assert created.returncode == 2
    error = created.stderr.splitlines()[0]
    assert error.startswith("error: ")
    assert f"'{preset}'" in error
    assert "default" in error
    assert "strict" in error
    assert list(tmp_path.iterdir()) == []


# The same of a strict package is in `test_strict_build.py`.
@pytest.mark.parametrize("profile", ["debug", "release"])
def test_what_new_writes_builds_without_a_warning_and_runs(
    tmp_path: pathlib.Path, profile: str
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    options = ["--release"] if profile == "release" else []

    ran = helpers.sacrist("run", *options, cwd=tmp_path / "hello")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "warning:" not in ran.stderr


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_new_package_has_libstdcxx_and_exceptions_and_is_not_hardened(
    tmp_path: pathlib.Path, profile: str
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    helpers.write_main(package, _MAIN_THAT_THROWS)
    options = ["--release"] if profile == "release" else []

    ran = helpers.sacrist("run", *options, cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "libstdc++\nexceptions\n"
    commands = "\n".join(_commands(package, profile))
    for flag in ("-fsanitize", "-fstack-protector", "-D_GLIBCXX", "-Wl,-z"):
        assert flag not in commands, flag


# With libc++ and `whole-archive`, a strict package gets flags of its own.
@pytest.mark.parametrize("profile", ["debug", "release"])
@pytest.mark.parametrize(
    "rest",
    ["", 'stdlib = "libc++"\n[lib]\ntype = "shared"\nwhole-archive = true\n'],
    ids=["plain", "libc++ and shared"],
)
def test_to_name_the_default_preset_compiles_nothing_again(
    tmp_path: pathlib.Path, rest: str, profile: str
) -> None:
    package = _new_package(tmp_path, rest)
    helpers.write(package, "src/one.cpp", "int One();\nint One() { return 1; }")
    options = ["--release"] if profile == "release" else []
    first = helpers.sacrist("build", *options, cwd=package)
    assert first.returncode == 0, first.stderr
    commands = _commands(package, profile)
    project = package / "build" / profile / ".cmake" / "project"
    found = [p for p in (package / "build").rglob("*.o") if p.is_file()]
    outputs = [*found, package / "build" / profile / "hello"]
    assert len(found) == 2, found
    before = {p: p.stat().st_mtime_ns for p in outputs}

    _write_manifest(package, rest + _DEFAULT)
    second = helpers.sacrist("build", *options, cwd=package)

    assert second.returncode == 0, second.stderr
    assert _commands(package, profile) == commands
    assert {p: p.stat().st_mtime_ns for p in outputs} == before
    assert [file.name for file in project.iterdir()] == ["CMakeLists.txt"]


@pytest.mark.parametrize(
    ("lints", "expected"),
    [
        ("", ["all", "extra"]),
        ('warnings = ["shadow"]\n', ["all", "extra", "shadow"]),
        ('warnings = ["no-unused"]\n', ["all", "extra", "no-unused"]),
        ("warnings = []\n", ["all", "extra"]),
        ("deny = true\n", ["all", "extra", "error"]),
    ],
)
def test_the_lints_of_a_package_add_to_the_default_preset(
    tmp_path: pathlib.Path, lints: str, expected: list[str]
) -> None:
    package = _new_package(tmp_path, _DEFAULT + lints)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _warnings(package) == expected


def test_a_warning_goes_on_top_of_the_default_preset_or_out_of_it(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        _DEFAULT + 'warnings = ["shadow", "no-unused-parameter"]\n',
        _MAIN_WITH_WARNINGS,
    )

    built = helpers.sacrist("build", cwd=package)

    # A warning is not an error.
    assert built.returncode == 0, built.stderr
    assert "[-Wshadow]" in built.stderr
    assert "[-Wunused-variable]" in built.stderr
    assert "unused-parameter" not in built.stderr


def test_deny_makes_the_warnings_of_the_default_preset_errors(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, _DEFAULT + "deny = true\n", _MAIN_WITH_WARNINGS
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    assert "[-Werror,-Wunused-variable]" in built.stderr
    assert "[-Werror,-Wunused-parameter]" in built.stderr


@pytest.mark.parametrize("preset", ["default", "strict"])
@pytest.mark.parametrize("name", ["everything", "no-everything"])
def test_everything_is_refused_beside_each_preset(
    tmp_path: pathlib.Path, name: str, preset: str
) -> None:
    package = _new_package(
        tmp_path, f'[lints]\npreset = "{preset}"\nwarnings = ["{name}"]\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert built.stderr == (
        f"error: {package}/sacrist.toml: [lints]: warnings has "
        f'"{name}", but beside a preset it must name single warnings: this '
        f'would replace the list of "{preset}" by all that the installed '
        "compiler has, or switch it all off\n"
    )
    assert not (package / "build").exists()


def test_a_change_of_preset_leaves_nothing_of_the_strict_one_behind(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "--preset", "strict", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    strict = helpers.sacrist("build", cwd=package)
    assert strict.returncode == 0, strict.stderr

    _write_manifest(package, _DEFAULT)
    helpers.write_main(package, _MAIN_THAT_THROWS)
    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "libstdc++\nexceptions\n"
    assert _warnings(package) == ["all", "extra"]
    project = package / "build" / "debug" / ".cmake" / "project"
    assert [file.name for file in project.iterdir()] == ["CMakeLists.txt"]
