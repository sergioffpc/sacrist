"""End-to-end tests of the toolchain check that runs before a build.

No tool is uninstalled. A test hides a tool by running sacrist with a `PATH`
that holds links to the other tools only, and stands in for an old or a
foreign tool with a script that prints the version text of one.
"""

import os
import pathlib
import shutil

import helpers
import pytest

# The names that sacrist looks up in `PATH`. lld is not one of them: Clang
# finds it beside itself.
_TOOLS = ("clang++", "cmake", "ninja")


def _real(tool: str) -> str:
    """Returns the path of a tool of the machine that runs the tests."""
    path = shutil.which(tool)
    assert path is not None, f"the tests need {tool}"
    return path


def _script(path: pathlib.Path, body: str) -> pathlib.Path:
    """Writes an executable shell script and returns its path."""
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _env(
    tmp_path: pathlib.Path,
    *,
    without: tuple[str, ...] = (),
    fakes: dict[str, str] | None = None,
    **variables: str,
) -> dict[str, str]:
    """Returns an environment whose `PATH` holds a chosen set of tools.

    Args:
        tmp_path: Where to create the directory that `PATH` points to.
        without: The tools to leave out.
        fakes: Shell script bodies to install in place of tools, by tool.
        **variables: Other variables to set.

    Returns:
        The environment, with no variable that the toolchain check reads
        other than those given.
    """
    fakes = fakes or {}
    bin_dir = tmp_path / "toolbox"
    bin_dir.mkdir()
    for tool in _TOOLS:
        if tool in fakes:
            _script(bin_dir / tool, fakes[tool])
        elif tool not in without:
            (bin_dir / tool).symlink_to(_real(tool))
    ignored = ("CC", "CXX", "CXXFLAGS", "LDFLAGS")
    env = {k: v for k, v in os.environ.items() if k not in ignored}
    return env | {"PATH": str(bin_dir)} | variables


def _new_package(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates the hello-world package and returns its root."""
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    return tmp_path / "hello"


def _clang_without_lld(tmp_path: pathlib.Path) -> pathlib.Path:
    """Returns a Clang that finds no lld, as one installed without it."""
    return _script(
        tmp_path / "clang++-without-lld",
        'case "$*" in *-print-prog-name=ld.lld*) echo ld.lld; exit 0;; esac\n'
        f'exec {_real("clang++")} "$@"',
    )


def test_the_tools_alone_in_the_path_are_enough(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)

    ran = helpers.sacrist("run", cwd=package, env=_env(tmp_path))

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "warning" not in ran.stderr


@pytest.mark.parametrize(
    ("tool", "name", "minimum"),
    [
        ("clang++", "Clang", "sacrist needs Clang 22"),
        ("cmake", "CMake", "CMake 3.25 or later"),
        ("ninja", "Ninja", "Ninja 1.11 or later"),
    ],
)
def test_a_missing_tool_is_named_with_its_minimum_version(
    tmp_path: pathlib.Path, tool: str, name: str, minimum: str
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist(
        "build", cwd=package, env=_env(tmp_path, without=(tool,))
    )

    assert built.returncode == 1
    assert f"{name} was not found" in built.stderr
    assert minimum in built.stderr
    assert "Traceback" not in built.stderr
    assert "CMake Error" not in built.stderr
    assert not (package / "build").exists()


def test_a_missing_lld_is_named_with_its_minimum_version(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path, CXX=str(_clang_without_lld(tmp_path)))

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert "lld was not found" in built.stderr
    assert "sacrist needs lld 22" in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


def test_every_missing_tool_is_reported_in_one_message(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist(
        "build", cwd=package, env=_env(tmp_path, without=_TOOLS)
    )

    assert built.returncode == 1
    assert built.stderr.count("error:") == 1
    for name in ("Clang", "lld", "CMake", "Ninja"):
        assert f"{name} was not found" in built.stderr


@pytest.mark.parametrize(
    ("tool", "version_text", "found", "needed"),
    [
        (
            "cmake",
            "cmake version 3.24.4",
            "CMake 3.24.4 is too old",
            "CMake 3.25 or later",
        ),
        (
            "clang++",
            "Ubuntu clang version 21.1.8 (0ubuntu4)",
            "Clang 21.1.8 is too old",
            "sacrist needs Clang 22",
        ),
        (
            "clang++",
            "Ubuntu clang version 23.1.0 (1)",
            "Clang 23.1.0 is too new",
            "sacrist needs Clang 22",
        ),
        ("ninja", "1.10.2", "Ninja 1.10.2 is too old", "Ninja 1.11 or later"),
    ],
)
def test_a_tool_of_an_unsupported_version_is_reported_with_both_versions(
    tmp_path: pathlib.Path,
    tool: str,
    version_text: str,
    found: str,
    needed: str,
) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path, fakes={tool: f"echo '{version_text}'"})

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert found in built.stderr
    assert needed in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


def test_the_oldest_supported_cmake_passes_the_check(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    # The real CMake, but for the version that it states.
    oldest = (
        'case "$1" in --version) echo "cmake version 3.25.0"; exit 0;; esac\n'
        f'exec {_real("cmake")} "$@"'
    )

    ran = helpers.sacrist(
        "run", cwd=package, env=_env(tmp_path, fakes={"cmake": oldest})
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


@pytest.mark.parametrize(
    ("version", "found"),
    [
        ("21.1.8", "lld 21.1.8 is too old"),
        ("23.1.0", "lld 23.1.0 is too new"),
    ],
)
def test_an_lld_of_an_unsupported_version_is_reported_with_both_versions(
    tmp_path: pathlib.Path, version: str, found: str
) -> None:
    package = _new_package(tmp_path)
    other_lld = _script(
        tmp_path / "ld.lld",
        f"echo 'Ubuntu LLD {version} (compatible with GNU linkers)'",
    )
    clang = _script(
        tmp_path / "clang++-with-another-lld",
        f'case "$*" in *-print-prog-name=ld.lld*) echo {other_lld}; exit 0;; '
        f'esac\nexec {_real("clang++")} "$@"',
    )

    built = helpers.sacrist(
        "build", cwd=package, env=_env(tmp_path, CXX=str(clang))
    )

    assert built.returncode == 1
    assert found in built.stderr
    assert "sacrist needs lld 22" in built.stderr
    assert not (package / "build").exists()


def test_a_tool_that_does_not_answer_is_reported(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path, fakes={"cmake": "exec /bin/sleep 60"})

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert "cmake --version` did not answer" in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


def test_the_tools_are_not_needed_to_create_a_package(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist(
        "new", "hello", cwd=tmp_path, env=_env(tmp_path, without=_TOOLS)
    )

    assert created.returncode == 0, created.stderr


def _recording_clang(tmp_path: pathlib.Path, log: pathlib.Path) -> pathlib.Path:
    """Returns a Clang that adds its arguments to a file on each run."""
    return _script(
        tmp_path / "recording-clang++",
        f'echo "$@" >> "{log}"\nexec {_real("clang++")} "$@"',
    )


def _foreign_compiler(tmp_path: pathlib.Path) -> pathlib.Path:
    """Returns a compiler that states it is GCC."""
    return _script(
        tmp_path / "g++",
        "echo 'g++ (Ubuntu 15.2.0-4ubuntu4) 15.2.0'\n"
        "echo 'Copyright (C) 2025 Free Software Foundation, Inc.'",
    )


def test_cxx_chooses_the_compiler(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    log = tmp_path / "compiler.log"
    # The default compiler is left out: only the chosen one can build.
    env = _env(
        tmp_path,
        without=("clang++",),
        CXX=str(_recording_clang(tmp_path, log)),
    )

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "main.cpp" in log.read_text()


def test_cxx_chooses_the_compiler_of_a_package_that_is_already_built(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    log = tmp_path / "compiler.log"
    env = _env(tmp_path)
    helpers.sacrist("build", cwd=package, env=env)
    helpers.write_main(package, "int main() { return 3; }\n")
    recording = _recording_clang(tmp_path, log)

    ran = helpers.sacrist("run", cwd=package, env=env | {"CXX": str(recording)})

    assert ran.returncode == 3, ran.stderr
    assert "main.cpp" in log.read_text()


def test_cxx_is_looked_up_in_the_path_when_it_is_a_name(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path, without=("clang++",), CXX="my-clang++")
    (tmp_path / "toolbox" / "my-clang++").symlink_to(_real("clang++"))

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


@pytest.mark.parametrize("variable", ["CC", "CXX"])
def test_a_compiler_that_is_not_clang_is_an_error(
    tmp_path: pathlib.Path, variable: str
) -> None:
    package = _new_package(tmp_path)
    foreign = str(_foreign_compiler(tmp_path))
    env = _env(tmp_path) | {variable: foreign}

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert f"{variable} is set to `{foreign}`" in built.stderr
    assert "is not Clang" in built.stderr
    assert "sacrist needs Clang 22" in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


@pytest.mark.parametrize("variable", ["CC", "CXX"])
def test_a_chosen_compiler_that_does_not_exist_is_an_error(
    tmp_path: pathlib.Path, variable: str
) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path) | {variable: "no-such-compiler"}

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert f"{variable} is set to `no-such-compiler`" in built.stderr
    assert "was not found" in built.stderr
    assert not (package / "build").exists()


def test_a_cc_that_is_clang_is_accepted(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path, CC=_real("clang"))

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


_PRINTS_WHETHER_A_MACRO_IS_DEFINED = """\
#include <cstdio>

int main() {
#ifdef FROM_THE_ENVIRONMENT
  std::puts("the flag took effect");
#else
  std::puts("the flag was ignored");
#endif
  return 0;
}
"""


@pytest.mark.parametrize(
    ("variable", "flags"),
    [
        ("CXXFLAGS", "-DFROM_THE_ENVIRONMENT"),
        # A linker that got this flag would fail.
        ("LDFLAGS", "-Wl,--no-such-linker-option"),
    ],
)
def test_flags_from_the_environment_are_ignored_with_a_warning(
    tmp_path: pathlib.Path, variable: str, flags: str
) -> None:
    package = _new_package(tmp_path)
    helpers.write_main(package, _PRINTS_WHETHER_A_MACRO_IS_DEFINED)

    ran = helpers.sacrist(
        "run", cwd=package, env=_env(tmp_path) | {variable: flags}
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "the flag was ignored\n"
    assert f"warning: {variable} is set" in ran.stderr
    assert "ignored" in ran.stderr


@pytest.mark.parametrize("chosen", ["./my-clang++", "tools/my-clang++"])
def test_cxx_may_be_relative_to_the_directory_sacrist_is_started_in(
    tmp_path: pathlib.Path, chosen: str
) -> None:
    package = _new_package(tmp_path)
    (package / "tools").mkdir()
    (package / chosen).symlink_to(_real("clang++"))
    env = _env(tmp_path, without=("clang++",), CXX=chosen)

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


@pytest.mark.parametrize("variable", ["CC", "CXX"])
@pytest.mark.parametrize("chosen", ["ccache clang++", "clang++ -v"])
def test_a_compiler_given_with_arguments_is_an_error_that_says_so(
    tmp_path: pathlib.Path, variable: str, chosen: str
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist(
        "build", cwd=package, env=_env(tmp_path) | {variable: chosen}
    )

    assert built.returncode == 1
    assert f"{variable} is set to `{chosen}`" in built.stderr
    assert "a single program, without arguments" in built.stderr
    assert "which was not found" not in built.stderr
    assert not (package / "build").exists()


def _logging(tool: str, log: pathlib.Path, note: str = "") -> str:
    """Returns the script of a tool that logs each of its calls.

    Args:
        tool: The real tool to run.
        log: The file that gets a line per call: the tool and its arguments.
        note: A comment, to make a script that differs from another one.
    """
    return f'# {note}\necho "{tool}: $*" >> "{log}"\nexec {_real(tool)} "$@"'


def _probes(log: pathlib.Path) -> list[str]:
    """Returns the logged calls that ask a tool about itself."""
    return [
        line
        for line in log.read_text().splitlines()
        if line.endswith((": --version", ": -print-prog-name=ld.lld"))
    ]


def test_a_second_build_does_not_ask_the_tools_again(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    log = tmp_path / "calls.log"
    env = _env(tmp_path, fakes={tool: _logging(tool, log) for tool in _TOOLS})
    first = helpers.sacrist("build", cwd=package, env=env)
    assert first.returncode == 0, first.stderr
    for tool in _TOOLS:
        assert f"{tool}: --version" in _probes(log)
    log.write_text("")

    second = helpers.sacrist("run", cwd=package, env=env)

    assert second.returncode == 0, second.stderr
    assert second.stdout == "Hello, world!\n"
    assert "cmake: --build" in log.read_text()
    assert _probes(log) == []


def test_a_tool_that_changed_is_checked_again(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    log = tmp_path / "calls.log"
    env = _env(tmp_path, fakes={tool: _logging(tool, log) for tool in _TOOLS})
    helpers.sacrist("build", cwd=package, env=env)
    log.write_text("")
    _script(tmp_path / "toolbox" / "ninja", "echo 1.10.2")

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert "Ninja 1.10.2 is too old" in built.stderr


def test_a_failed_check_is_not_remembered(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path, fakes={"ninja": "echo 1.10.2"})
    helpers.sacrist("build", cwd=package, env=env)

    again = helpers.sacrist("build", cwd=package, env=env)

    assert again.returncode == 1
    assert "Ninja 1.10.2 is too old" in again.stderr


def test_a_change_of_the_environment_is_checked_again(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    env = _env(tmp_path)
    helpers.sacrist("build", cwd=package, env=env)

    built = helpers.sacrist(
        "build", cwd=package, env=env | {"CC": str(_foreign_compiler(tmp_path))}
    )

    assert built.returncode == 1
    assert "is not Clang" in built.stderr


def test_a_compiler_replaced_at_the_same_path_builds_from_scratch(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    log = tmp_path / "calls.log"
    env = _env(tmp_path, fakes={"clang++": _logging("clang++", log)})
    helpers.sacrist("build", cwd=package, env=env)
    log.write_text("")
    _script(
        tmp_path / "toolbox" / "clang++",
        _logging("clang++", log, note="Another compiler."),
    )

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert "clang++: --version" in _probes(log)
    # Nothing in the package changed, and it is compiled again all the same.
    assert "main.cpp" in log.read_text()
