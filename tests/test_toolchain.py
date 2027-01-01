"""End-to-end tests of the toolchain check that runs before a build.

No tool is uninstalled. A test hides a tool by running sacrist with a `PATH`
that holds links to the other tools only, and stands in for an old or a
foreign tool with a script that prints the version text of one.
"""

import os
import pathlib

import helpers
import pytest

# The names that sacrist looks up in `PATH`. lld is not one of them: Clang
# finds it beside itself.
_TOOLS = ("clang++", "cmake", "ninja")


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
    for tool in {*_TOOLS, *fakes}:
        if tool in fakes:
            helpers.script(bin_dir / tool, fakes[tool])
        elif tool not in without:
            (bin_dir / tool).symlink_to(helpers.real(tool))
    ignored = ("CC", "CXX", "CXXFLAGS", "LDFLAGS")
    env = {k: v for k, v in os.environ.items() if k not in ignored}
    return env | {"PATH": str(bin_dir)} | variables


def _new_package(
    tmp_path: pathlib.Path, preset: str = "default"
) -> pathlib.Path:
    """Creates the hello-world package.

    Returns:
        Its root.
    """
    return helpers.hello_world(tmp_path, preset=preset)


def _clang_without_lld(tmp_path: pathlib.Path) -> pathlib.Path:
    """Returns a Clang that finds no lld, as one installed without it."""
    return helpers.script(
        tmp_path / "clang++-without-lld",
        'case "$*" in *-print-prog-name=ld.lld*) echo ld.lld; exit 0;; esac\n'
        f'exec {helpers.real("clang++")} "$@"',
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
        f'exec {helpers.real("cmake")} "$@"'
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
    other_lld = helpers.script(
        tmp_path / "ld.lld",
        f"echo 'Ubuntu LLD {version} (compatible with GNU linkers)'",
    )
    clang = helpers.script(
        tmp_path / "clang++-with-another-lld",
        f'case "$*" in *-print-prog-name=ld.lld*) echo {other_lld}; exit 0;; '
        f'esac\nexec {helpers.real("clang++")} "$@"',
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
    return helpers.script(
        tmp_path / "recording-clang++",
        f'echo "$@" >> "{log}"\nexec {helpers.real("clang++")} "$@"',
    )


def _foreign_compiler(tmp_path: pathlib.Path) -> pathlib.Path:
    """Returns a compiler that states it is GCC."""
    return helpers.script(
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
    (tmp_path / "toolbox" / "my-clang++").symlink_to(helpers.real("clang++"))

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
    env = _env(tmp_path, CC=helpers.real("clang"))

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
    (package / chosen).symlink_to(helpers.real("clang++"))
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
    return (
        f'# {note}\necho "{tool}: $*" >> "{log}"\n'
        f'exec {helpers.real(tool)} "$@"'
    )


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


@pytest.mark.parametrize("options", [(), ("--locked",)])
def test_git_is_not_needed_when_there_is_nothing_to_clone(
    tmp_path: pathlib.Path, options: tuple[str, ...]
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    env = helpers.without(tmp_path, "git")

    # The lockfile has the commits of the two libraries, and `run` needs none.
    ran = helpers.sacrist("run", *options, cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


@pytest.mark.parametrize("command", ["run", "test", "bench"])
def test_git_is_needed_for_what_may_have_to_be_cloned(
    tmp_path: pathlib.Path, command: str
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    if command == "run":
        # Without the lockfile, `run` clones the libraries for their commits.
        helpers.unlock(package)

    refused = helpers.sacrist(
        command, cwd=package, env=helpers.without(tmp_path, "git")
    )

    assert refused.returncode == 1
    assert "git was not found" in refused.stderr
    assert not (package / "build").exists()


def test_to_need_git_or_not_does_not_have_the_tools_asked_again(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(tmp_path)
    helpers.write(package, "src/main_test.cpp", "int main() { return 0; }\n")
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write(
            '\n[dev-dependencies]\ngreet = { git = "../greet", tag = "v1" }\n'
        )
    log = tmp_path / "calls.log"
    tools = (*_TOOLS, "git")
    env = _env(tmp_path, fakes={tool: _logging(tool, log) for tool in tools})
    env["PATH"] += os.pathsep + os.environ["PATH"]
    tested = helpers.sacrist("test", cwd=package, env=env)
    assert tested.returncode == 0, tested.stderr
    assert "git: --version" in _probes(log)
    log.write_text("")

    for command in ("run", "test", "run"):
        again = helpers.sacrist(command, cwd=package, env=env)
        assert again.returncode == 0, again.stderr

    # The key of a library in the cache has what the compiler says of itself.
    assert set(_probes(log)) <= {"clang++: --version"}


def test_a_tool_that_changed_is_checked_again(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    log = tmp_path / "calls.log"
    env = _env(tmp_path, fakes={tool: _logging(tool, log) for tool in _TOOLS})
    helpers.sacrist("build", cwd=package, env=env)
    log.write_text("")
    helpers.script(tmp_path / "toolbox" / "ninja", "echo 1.10.2")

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
    helpers.script(
        tmp_path / "toolbox" / "clang++",
        _logging("clang++", log, note="Another compiler."),
    )

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 0, ran.stderr
    assert "clang++: --version" in _probes(log)
    # Nothing in the package changed, and it is compiled again all the same.
    assert "main.cpp" in log.read_text()


_STRICT = '[package]\nname = "hello"\n\n[lints]\npreset = "strict"\n'
_STRICT_WITH_LIBSTDCXX = _STRICT.replace(
    "\n\n", '\nstdlib = "libstdc++"\n\n', 1
)
_NOT_STRICT = '[package]\nname = "hello"\n'
_NOT_STRICT_WITH_LIBCXX = _NOT_STRICT + 'stdlib = "libc++"\n'

# The lines of a compiler that finds no headers of libc++, as on a machine
# with none of it, and of one that finds the headers but not the library.
_NO_HEADERS = 'case "$*" in *-stdlib=libc++*) more=-nostdinc++;; esac'
_NO_LIBRARY = (
    'case " $* " in\n'
    '  *" -c "*) ;;\n'
    '  *-stdlib=libc++*) more="-nostdlib++ -lc++-is-missing";;\n'
    "esac"
)

_MISSING_LIBCXX = "libc++ is missing or incomplete"


def _clang_without_libcxx(
    tmp_path: pathlib.Path, lines: str = _NO_HEADERS
) -> str:
    """Returns the path of a Clang that cannot build with libc++.

    Args:
        tmp_path: The directory to write it in.
        lines: What it does before it runs the real Clang, which gets `$more`
            besides its arguments.
    """
    clang = helpers.script(
        tmp_path / "clang++-without-libc++",
        f'more=\n{lines}\nexec {helpers.real("clang++")} $more "$@"',
    )
    return str(clang)


def _write(package: pathlib.Path, path: str, content: str) -> None:
    """Writes a file of a package, given its path from the root."""
    file = package / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


@pytest.mark.parametrize(
    ("lines", "reason"),
    [
        (_NO_HEADERS, "file not found"),
        (_NO_LIBRARY, "unable to find library -lc++-is-missing"),
    ],
    ids=["no headers", "no library"],
)
def test_a_strict_package_is_told_that_libcxx_is_missing_before_the_build(
    tmp_path: pathlib.Path, lines: str, reason: str
) -> None:
    package = _new_package(tmp_path, "strict")
    env = _env(tmp_path, CXX=_clang_without_libcxx(tmp_path, lines))

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert built.stderr.startswith("error: the toolchain cannot build:\n")
    assert _MISSING_LIBCXX in built.stderr
    assert reason in built.stderr
    # What to do about it: install it, or choose the other one.
    assert "`libc++-22-dev`" in built.stderr
    assert "`libc++abi-22-dev`" in built.stderr
    assert 'stdlib = "libstdc++"' in built.stderr
    assert "Traceback" not in built.stderr
    assert "CMake Error" not in built.stderr
    assert not (package / "build").exists()


def test_a_missing_libcxx_is_reported_with_the_other_missing_tools(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "strict")
    env = _env(
        tmp_path,
        without=("cmake", "ninja"),
        CXX=_clang_without_libcxx(tmp_path),
    )

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 1
    assert built.stderr.count("error:") == 1
    for problem in (
        "CMake was not found",
        "Ninja was not found",
        _MISSING_LIBCXX,
    ):
        assert problem in built.stderr


@pytest.mark.parametrize(
    ("manifest", "source", "content"),
    [
        (
            _STRICT_WITH_LIBSTDCXX,
            "src/main.cpp",
            "#include <iostream>\n\nint main() { return 0; }\n",
        ),
        (_STRICT, "src/bin/plain.c", "int main(void) { return 0; }\n"),
        (
            _STRICT,
            "include/hello/zero.h",
            "#pragma once\n\ninline int Zero() { return 0; }\n",
        ),
        # Without the strict preset, libc++ is not looked for: a static library
        # that includes nothing of it builds.
        (
            _NOT_STRICT_WITH_LIBCXX,
            "src/zero.cpp",
            "int Zero() { return 0; }\n",
        ),
        (
            _NOT_STRICT_WITH_LIBCXX + '\n[lints]\npreset = "default"\n',
            "src/zero.cpp",
            "int Zero() { return 0; }\n",
        ),
    ],
    ids=["libstdc++", "C alone", "header-only", "no preset", "default"],
)
def test_a_package_that_does_not_need_libcxx_builds_without_it(
    tmp_path: pathlib.Path, manifest: str, source: str, content: str
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    _write(package, "sacrist.toml", manifest)
    _write(package, source, content)
    # The other tools of the machine are there: CMake looks for `ar`, which
    # makes a static library, in the PATH.
    env = _env(
        tmp_path,
        CXX=_clang_without_libcxx(tmp_path),
        PATH=os.environ["PATH"],
    )

    built = helpers.sacrist("build", cwd=package, env=env)

    assert built.returncode == 0, built.stderr
    assert _MISSING_LIBCXX not in built.stderr


@pytest.mark.parametrize(
    "before",
    [_STRICT_WITH_LIBSTDCXX, _NOT_STRICT],
    ids=["another stdlib", "no preset"],
)
def test_a_check_without_libcxx_does_not_count_for_a_package_that_needs_it(
    tmp_path: pathlib.Path, before: str
) -> None:
    package = _new_package(tmp_path)
    _write(package, "sacrist.toml", before)
    env = _env(tmp_path, CXX=_clang_without_libcxx(tmp_path))
    passed = helpers.sacrist("build", cwd=package, env=env)
    assert passed.returncode == 0, passed.stderr
    _write(package, "sacrist.toml", _STRICT)

    for _ in range(2):
        built = helpers.sacrist("build", cwd=package, env=env)

        assert built.returncode == 1
        assert _MISSING_LIBCXX in built.stderr
        assert "CMake Error" not in built.stderr


@pytest.mark.parametrize("removed", ["libc++.so", "libc++abi.so"])
def test_the_check_of_libcxx_is_remembered_until_a_library_of_it_changes(
    tmp_path: pathlib.Path, removed: str
) -> None:
    package = _new_package(tmp_path, "strict")
    log = tmp_path / "calls.log"
    # They stand in for the libraries: the compiler says that they are
    # there, and links nothing with libc++ without one of them.
    libraries = tmp_path / "libraries"
    libraries.mkdir()
    for name in ("libc++.so", "libc++abi.so"):
        (libraries / name).touch()
    lines = f"""\
echo "$*" >> "{log}"
for library in libc++.so libc++abi.so; do
  if [ ! -e "{libraries}/$library" ]; then
    {_NO_LIBRARY}
  elif [ "$*" = "-print-file-name=$library" ]; then
    echo "{libraries}/$library"
    exit
  fi
done"""
    env = _env(tmp_path, CXX=_clang_without_libcxx(tmp_path, lines))
    first = helpers.sacrist("build", cwd=package, env=env)
    assert first.returncode == 0, first.stderr
    log.write_text("", encoding="utf-8")

    second = helpers.sacrist("run", cwd=package, env=env)

    assert second.returncode == 0, second.stderr
    assert second.stdout == "Hello, world!\n"
    assert log.read_text(encoding="utf-8") == ""

    (libraries / removed).unlink()
    without = helpers.sacrist("build", cwd=package, env=env)

    assert without.returncode == 1
    assert _MISSING_LIBCXX in without.stderr
