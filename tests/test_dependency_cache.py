"""End-to-end tests of the builds of dependencies that projects share.

The repositories are local ones, made by the tests: nothing here uses the
network. Each test has a cache of its own: see `conftest.py`.
"""

import collections
from collections.abc import Callable, Iterator
import contextlib
import fcntl
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time

import helpers
import pytest

_TAG = 'greet = { git = "../greet", tag = "v1" }'

_BUILDING = "building greet\n"
_REUSING = "reusing the build of greet\n"
_WAITING = "waiting for another sacrist to build greet\n"

# The steps of the build of a library that `_slow_greet` can stop at.
_STEPS = ("configure", "compile", "install")


def _build(package: pathlib.Path, *options: str) -> str:
    """Builds a package, which must work.

    Returns:
        What stderr got.
    """
    built = helpers.sacrist("build", *options, cwd=package)
    assert built.returncode == 0, built.stderr
    return built.stderr


def _record_calls(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, *tools: str
) -> pathlib.Path:
    """Puts tools in `PATH` that record their arguments before they run.

    Args:
        tmp_path: Where to create the directory of the tools.
        monkeypatch: What sets `PATH`.
        *tools: The names of the tools.

    Returns:
        The file with the calls, one in each line.
    """
    programs, calls = tmp_path / "programs", tmp_path / "calls"
    programs.mkdir()
    calls.touch()
    for tool in tools:
        helpers.script(
            programs / tool,
            f'echo "{tool} $*" >> "{calls}"\nexec "{helpers.real(tool)}" "$@"',
        )
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    return calls


def test_a_second_project_reuses_the_build_of_the_first(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helpers.greet(tmp_path)
    first = helpers.new_package(tmp_path, _TAG, "first")
    second = helpers.new_package(tmp_path, _TAG, "second")
    calls = _record_calls(tmp_path, monkeypatch, "cmake", "ninja")
    assert _BUILDING in _build(first)
    assert str(helpers.home()) in calls.read_text(encoding="utf-8")
    calls.write_text("", encoding="utf-8")

    printed = _build(second)

    assert printed.count(_REUSING) == 1
    assert _BUILDING not in printed
    # Nothing but the package itself is configured or built.
    ran = calls.read_text(encoding="utf-8")
    assert str(second) in ran
    assert str(helpers.home()) not in ran
    assert helpers.run(second) == "one\n"


def test_a_reused_build_is_only_news_to_a_project_once(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    assert _REUSING not in _build(package)
    assert _build(package) == "ninja: no work to do.\n"

    shutil.rmtree(package / "build")

    printed = _build(package)
    assert printed.count(_REUSING) == 1
    assert _BUILDING not in printed
    assert _build(package) == "ninja: no work to do.\n"


def _replace(file: pathlib.Path, old: str, new: str) -> None:
    """Replaces a text that a file has."""
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8")


def _configurable_compiler(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> pathlib.Path:
    """Chooses compilers whose files stay the same when Clang changes.

    Args:
        tmp_path: Where to create them.
        monkeypatch: What sets `CC` and `CXX`.

    Returns:
        A directory with what can change: `target`, the target that Clang
        builds for, `version`, what Clang says it is, `clang.cfg`, its
        configuration file, `ld.lld`, its linker, and the directory `include`,
        which comes before those of the standard library.
    """
    clang = tmp_path / "clang"
    helpers.write(clang, "target", f"{os.uname().machine}-pc-linux-gnu")
    helpers.write(clang, "version", "clang version 22.1.2")
    (clang / "include").mkdir()
    helpers.write(clang, "clang.cfg", "-DONE\n")
    helpers.script(clang / "ld.lld", f'exec "{helpers.real("ld.lld")}" "$@"')
    # Clang only finds GCC by itself for some names of a target, and not for
    # the same ones on every architecture.
    libgcc = subprocess.run(
        [
            helpers.real("clang++"),
            "--rtlib=libgcc",
            "-print-libgcc-file-name",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    gcc = pathlib.Path(libgcc).parent
    for variable, tool in (("CC", "clang"), ("CXX", "clang++")):
        compiler = helpers.script(
            clang / tool,
            'case "$*" in *-print-prog-name=ld.lld*)\n'
            f'  echo "{clang}/ld.lld"; exit 0 ;;\n'
            "esac\n"
            f'set -- "--gcc-install-dir={gcc}" "$@"\n'
            f'set -- "--config={clang}/clang.cfg" "$@"\n'
            f'set -- "--target=$(cat "{clang}/target")" "$@"\n'
            'if [ "$4" = --version ]; then\n'
            f'  cat "{clang}/version"; echo\n'
            f'  exec "{helpers.real(tool)}" "$@" | tail -n +2\n'
            "fi\n"
            f'exec "{helpers.real(tool)}" -isystem "{clang}/include" "$@"',
        )
        monkeypatch.setenv(variable, str(compiler))
    return clang


@pytest.mark.parametrize(
    "part",
    [
        "commit",
        "profile",
        "standard",
        "standard library",
        "hardening",
        "version of the standard library",
        "version of Clang",
        "target of Clang",
        "configuration file of Clang",
        "linker",
    ],
)
def test_a_change_in_what_a_build_depends_on_gives_another_entry(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, part: str
) -> None:
    greet = helpers.greet(tmp_path)
    helpers.commit(greet, {"greet.cpp": helpers.greet_cpp("two")})
    helpers.git(greet, "tag", "v2")
    clang = _configurable_compiler(tmp_path, monkeypatch)
    package = helpers.new_package(tmp_path, _TAG)
    manifest = package / "sacrist.toml"
    if part == "version of the standard library":
        # The headers of libc++ do not take another version for theirs.
        _replace(manifest, "cxx = 23", 'cxx = 23\nstdlib = "libstdc++"')
    assert _BUILDING in _build(package)
    options = []

    match part:
        case "commit":
            _replace(manifest, 'tag = "v1"', 'tag = "v2"')
        case "profile":
            options = ["--release"]
        case "standard":
            _replace(manifest, "cxx = 23", "cxx = 20")
        case "standard library":
            _replace(manifest, "cxx = 23", 'cxx = 23\nstdlib = "libstdc++"')
        case "hardening":
            _replace(
                manifest,
                "[dependencies]",
                '[profile.debug]\nhardening = "fast"\n\n[dependencies]',
            )
        case "version of the standard library":
            helpers.write(
                clang,
                "include/version",
                "#include_next <version>\n"
                "#undef __GLIBCXX__\n"
                "#define __GLIBCXX__ 20990101\n",
            )
        case "version of Clang":
            helpers.write(clang, "version", "clang version 22.1.99")
        case "target of Clang":
            target = f"{os.uname().machine}-unknown-linux-gnu"
            helpers.write(clang, "target", target)
        case "configuration file of Clang":
            # A flag that shows in no macro.
            helpers.write(clang, "clang.cfg", "-DONE\n-fno-plt\n")
        case "linker":
            _replace(clang / "ld.lld", "exec", "# Another one.\nexec")

    printed = _build(package, *options)
    assert _BUILDING in printed
    assert _REUSING not in printed
    assert len(list((helpers.home() / "build").iterdir())) == 2
    assert _BUILDING not in _build(package, *options)


@pytest.mark.parametrize(
    "variable",
    [
        "CPATH",
        "C_INCLUDE_PATH",
        "CPLUS_INCLUDE_PATH",
        "LIBRARY_PATH",
        "SOURCE_DATE_EPOCH",
        "CLANG_NO_DEFAULT_CONFIG",
        "CMAKE_PREFIX_PATH",
        "CMAKE_INCLUDE_PATH",
        "CMAKE_LIBRARY_PATH",
        "CMAKE_PROGRAM_PATH",
        "CMAKE_POLICY_VERSION_MINIMUM",
        "PKG_CONFIG_PATH",
        "PKG_CONFIG_LIBDIR",
        "LD_LIBRARY_PATH",
        "HOME",
        "XDG_CONFIG_HOME",
    ],
)
def test_a_variable_that_changes_a_build_gives_another_entry(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _build(package)
    before = os.environ.get(variable)

    values = ("4", "5") if variable == "SOURCE_DATE_EPOCH" else ("4.0", "4.1")
    for value in values:
        monkeypatch.setenv(variable, value)
        assert _BUILDING in _build(package)

    if before is None:
        monkeypatch.delenv(variable)
    else:
        monkeypatch.setenv(variable, before)
    printed = _build(package)
    assert _BUILDING not in printed
    assert printed.count(_REUSING) == 1


def test_the_other_variables_give_the_same_entry(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _build(package)

    programs = tmp_path / "programs"
    programs.mkdir()
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    for variable, value in {
        "CFLAGS": "-O1",
        "CLAUDE_CODE_CHILD_NOTES_DIR": "/tmp/session",
        "CMAKE_BUILD_PARALLEL_LEVEL": "3",
        "CMAKE_BUILD_TYPE": "MinSizeRel",
        "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
        "CMAKE_TOOLCHAIN_FILE": "/nowhere",
        "DEVENV_ROOT": str(tmp_path),
        "DIRENV_DIR": str(tmp_path),
        "LANG": "pt_PT.UTF-8",
        "PIXI_PROJECT_ROOT": str(tmp_path),
        "PYENV_DIR": str(tmp_path),
        "TMPDIR": str(programs),
        "VIRTUAL_ENV": str(tmp_path),
        "XDG_RUNTIME_DIR": str(tmp_path),
        "https_proxy": "http://localhost:1",
    }.items():
        monkeypatch.setenv(variable, value)
        assert _BUILDING not in _build(package), variable


def test_a_library_gets_no_variable_that_is_not_on_the_list(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            # CMake sets variables of its own later.
            "CMakeLists.txt": "execute_process(\n"
            "  COMMAND ${CMAKE_COMMAND} -E environment\n"
            f'  OUTPUT_FILE "{tmp_path}/environment")\n'
            + helpers.GREET_CMAKELISTS
        },
    )
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )
    for variable in os.environ:
        if not variable.startswith(("PATH", "HOME", "SACRIST_", "GIT_")):
            monkeypatch.delenv(variable)
    on_the_list = {
        *("CMAKE_BUILD_PARALLEL_LEVEL", "CMAKE_PREFIX_PATH", "CPATH", "TMPDIR")
    }
    off_the_list = {
        *("ASMFLAGS", "CFLAGS", "CPPFLAGS", "CXXFLAGS", "LDFLAGS"),
        *("DESTDIR", "CMAKE_INSTALL_MODE", "CMAKE_CXX_COMPILER_LAUNCHER"),
        *("other_DIR", "other_ROOT", "OPENSSL_ROOT_DIR", "VIRTUAL_ENV"),
        *("CCC_OVERRIDE_OPTIONS", "SOME_VARIABLE"),
    }
    for variable in on_the_list | off_the_list:
        monkeypatch.setenv(variable, str(tmp_path))
    monkeypatch.setenv("CMAKE_BUILD_PARALLEL_LEVEL", "3")
    monkeypatch.setenv("CCC_OVERRIDE_OPTIONS", "#")
    # The package itself is compiled through this one.
    monkeypatch.setenv("CMAKE_CXX_COMPILER_LAUNCHER", helpers.real("env"))

    _build(package)

    text = (tmp_path / "environment").read_text(encoding="utf-8")
    got = {line.split("=")[0] for line in text.splitlines()}
    always = {"PATH", "HOME", "LC_ALL", "CCACHE_DISABLE", "CCACHE_CONFIGPATH"}
    assert got == on_the_list | always


def test_a_library_finds_no_program_that_only_path_has(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    programs = tmp_path / "programs"
    programs.mkdir()
    helpers.script(programs / "some-tool", "echo one")
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": helpers.GREET_CMAKELISTS
            + "execute_process(COMMAND some-tool RESULT_VARIABLE failed)\n"
            + "find_program(TOOL some-tool)\n"
            + "if(failed OR NOT TOOL)\n"
            + '  message(FATAL_ERROR "no tool")\n'
            + "endif()\n"
        },
    )
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )
    path = os.environ["PATH"]
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{path}")
    built = helpers.sacrist("build", cwd=package)
    assert "no tool" in built.stderr

    # This variable is in the key.
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("CMAKE_PROGRAM_PATH", str(programs))
    assert _BUILDING in _build(package)


def test_the_build_of_a_dependency_does_not_use_ccache(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ccache = helpers.real("ccache")
    # Without the settings of the tests, the cache would be here.
    user = tmp_path / "user"
    monkeypatch.setenv("HOME", str(user))
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    calls = tmp_path / "calls"
    calls.touch()
    launcher = helpers.script(
        tmp_path / "launcher", f'echo "$*" >> "{calls}"\nexec "$@"'
    )
    greet = helpers.greet(tmp_path)
    # The second version finds ccache by itself, as some libraries do.
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": f'set(CMAKE_CXX_COMPILER_LAUNCHER "{ccache}")\n'
            + helpers.GREET_CMAKELISTS
        },
    )
    helpers.git(greet, "tag", "v2")
    package = helpers.new_package(tmp_path, _TAG)
    for language in ("C", "CXX"):
        monkeypatch.setenv(f"CMAKE_{language}_COMPILER_LAUNCHER", str(launcher))

    for tag in ("v1", "v2"):
        helpers.set_dependencies(
            package, f'greet = {{ git = "../greet", tag = "{tag}" }}'
        )
        assert _BUILDING in _build(package)

    assert "greet.cpp" not in calls.read_text(encoding="utf-8")
    stats = subprocess.run(
        [ccache, "--print-stats"], check=True, capture_output=True, text=True
    ).stdout
    # Only the source of the package went through it, at each of the builds.
    counted = dict(line.split("\t") for line in stats.splitlines())
    assert int(counted["cache_miss"]) == 2
    assert not list(user.rglob("*ccache*"))


def test_a_relative_path_in_a_variable_does_not_start_from_the_project(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two projects have the same value, and not the same directory.
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": helpers.GREET_CMAKELISTS
            + "find_package(other CONFIG QUIET)\n"
            + "if(other_FOUND)\n"
            + '  message(FATAL_ERROR "found in the project")\n'
            + "endif()\n"
        },
    )
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )
    helpers.write(package, "deps/other-config.cmake", "")
    monkeypatch.setenv("CMAKE_PREFIX_PATH", "deps")

    _build(package)


class _Steps:
    """The steps of the builds of the library that `_slow_greet` creates.

    Attributes:
        directory: The directory that the steps and the test share.
    """

    def __init__(self, directory: pathlib.Path) -> None:
        self.directory = directory

    def taken(self) -> dict[str, int]:
        """Returns how many times each step started."""
        log = self.directory / "log"
        steps = log.read_text(encoding="utf-8") if log.exists() else ""
        return collections.Counter(steps.split())

    def stop_at(self, step: str) -> None:
        """Has every build stop at a step, until `go_on`."""
        (self.directory / "stop-at").write_text(step, encoding="utf-8")

    def go_on(self) -> None:
        """Lets a step that stopped finish, and every later one."""
        (self.directory / "gate").touch()


def _slow_greet(tmp_path: pathlib.Path) -> _Steps:
    """Creates the library, whose build can stop at a step.

    The library does not build in a directory where it was built before.

    Returns:
        What makes the build stop and go on.
    """
    steps = _Steps(tmp_path / "steps")
    steps.directory.mkdir()
    steps.stop_at("")
    step = helpers.script(
        steps.directory / "step",
        f'echo "$1" >> "{steps.directory}/log"\n'
        f'if [ "$(cat "{steps.directory}/stop-at")" = "$1" ]; then\n'
        f'  while [ ! -e "{steps.directory}/gate" ]; do sleep 0.02; done\n'
        "fi",
    )
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": "foreach(directory IN ITEMS\n"
            "    ${CMAKE_BINARY_DIR} ${CMAKE_INSTALL_PREFIX})\n"
            "  if(EXISTS ${directory}/used)\n"
            '    message(FATAL_ERROR "${directory} was used")\n'
            "  endif()\n"
            "endforeach()\n"
            "file(TOUCH ${CMAKE_BINARY_DIR}/used)\n"
            f"execute_process(COMMAND {step} configure)\n"
            + helpers.GREET_CMAKELISTS
            + "add_custom_command(TARGET greet PRE_LINK\n"
            + f"  COMMAND {step} compile)\n"
            + 'install(CODE "file(TOUCH ${CMAKE_INSTALL_PREFIX}/used)")\n'
            + f'install(CODE "execute_process(COMMAND {step} install)")\n'
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    return steps


class _Process:
    """A sacrist that runs beside the test, with its output in a file."""

    def __init__(
        self, package: pathlib.Path, log: pathlib.Path, *args: str
    ) -> None:
        self._log = log
        with log.open("wb") as file:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "sacrist", *args],
                cwd=package,
                stdout=file,
                stderr=file,
                # Its programs can then be stopped with it.
                start_new_session=True,
            )

    def printed(self) -> str:
        """Returns what the process printed until now."""
        return self._log.read_text(encoding="utf-8")

    def wait_until(self, condition: Callable[[], object]) -> None:
        """Waits for a condition, for as long as the process runs."""
        deadline = time.monotonic() + 60
        while not condition():
            assert self.process.poll() is None, self.printed()
            assert time.monotonic() < deadline, self.printed()
            time.sleep(0.02)

    def finish(self) -> str:
        """Waits for the end, which must be good.

        Returns:
            The output.
        """
        assert self.process.wait(timeout=60) == 0, self.printed()
        return self.printed()

    def kill(self, with_its_programs: bool) -> None:
        """Kills the process, alone or with whatever it runs."""
        self.process.kill()
        self.process.wait()
        while with_its_programs and (programs := self._programs()):
            for program in programs:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(program, signal.SIGKILL)
            time.sleep(0.02)

    def _programs(self) -> list[int]:
        """Returns what runs in the session of the process.

        Ninja gives each command a process group of its own.
        One that is dead does not count: in a container, nobody may be there
        to collect it.
        """
        programs = []
        for entry in pathlib.Path("/proc").iterdir():
            if entry.name.isdecimal():
                with contextlib.suppress(OSError):
                    stat = (entry / "stat").read_text(encoding="utf-8")
                    # The name is in parentheses, and may have some itself.
                    state, _, _, session = stat.rpartition(")")[2].split()[:4]
                    if state != "Z" and int(session) == self.process.pid:
                        programs.append(int(entry.name))
        return programs


@contextlib.contextmanager
def _started(package: pathlib.Path, *args: str) -> Iterator[_Process]:
    """Starts sacrist in a package, and leaves nothing of it behind.

    Args:
        package: The package.
        *args: The arguments of sacrist.

    Yields:
        The process.
    """
    started = _Process(package, package.with_suffix(".log"), *args)
    try:
        yield started
    finally:
        started.kill(with_its_programs=True)


def test_two_processes_build_a_library_once(tmp_path: pathlib.Path) -> None:
    steps = _slow_greet(tmp_path)
    first = helpers.new_package(tmp_path, _TAG, "first")
    second = helpers.new_package(tmp_path, _TAG, "second")

    steps.stop_at("compile")
    with _started(first, "build") as one:
        one.wait_until(lambda: steps.taken()["compile"])
        with _started(second, "build") as two:
            two.wait_until(lambda: _WAITING in two.printed())
            steps.go_on()
            assert _BUILDING in one.finish()
            printed = two.finish()

    assert _BUILDING not in printed
    assert printed.count(_REUSING) == 1
    assert steps.taken() == dict.fromkeys(_STEPS, 1)
    assert helpers.run(first) == helpers.run(second) == "one\n"


@pytest.mark.parametrize("step", _STEPS)
def test_an_interrupted_build_is_not_reused(
    tmp_path: pathlib.Path, step: str
) -> None:
    steps = _slow_greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    steps.stop_at(step)
    with _started(package, "build") as interrupted:
        interrupted.wait_until(lambda: steps.taken()[step])
        interrupted.kill(with_its_programs=True)
    steps.stop_at("")

    # It starts from nothing, or the library would not build.
    printed = _build(package)

    assert _BUILDING in printed
    assert _WAITING not in printed
    assert steps.taken()["configure"] == 2
    assert helpers.run(package) == "one\n"


def test_what_a_killed_process_left_running_is_waited_for(
    tmp_path: pathlib.Path,
) -> None:
    steps = _slow_greet(tmp_path)
    first = helpers.new_package(tmp_path, _TAG, "first")
    second = helpers.new_package(tmp_path, _TAG, "second")

    steps.stop_at("compile")
    with _started(first, "build") as one:
        one.wait_until(lambda: steps.taken()["compile"])
        one.kill(with_its_programs=False)
        with _started(second, "build") as two:
            two.wait_until(lambda: _WAITING in two.printed())
            steps.go_on()
            assert _BUILDING in two.finish()

    assert helpers.run(second) == "one\n"


def test_processes_do_not_disturb_each_other_in_a_clone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    greet = helpers.greet(tmp_path)
    packages = [
        helpers.new_package(
            tmp_path, 'greet = { git = "../greet", branch = "main" }', name
        )
        for name in ("one", "two", "three", "four", "five", "six")
    ]

    def run_all(text: str, clones: bool) -> None:
        with contextlib.ExitStack() as stack:
            started = [
                stack.enter_context(_started(package, "run"))
                for package in packages
            ]
            printed = [process.finish() for process in started]
        assert all(output.endswith(f"{text}\n") for output in printed)
        built = [_BUILDING in output for output in printed]
        assert built.count(True) == 1
        cloned = ["cloning greet\n" in output for output in printed]
        assert cloned.count(True) == clones

    # The first time they all clone the repository, and then they fetch.
    for text in ("first", "second", "third"):
        helpers.commit(greet, {"greet.cpp": helpers.greet_cpp(text)})
        for number in range(200):
            helpers.git(greet, "branch", f"{text}-{number}")
        run_all(text, clones=text == "first")
        locks = [(package / "sacrist.lock").read_text() for package in packages]
        assert len(set(locks)) == 1
        for package in packages:
            helpers.unlock(package)

    # With a lockfile, they all look for the same commit.
    for package, lock in zip(packages, locks, strict=True):
        helpers.write(package, "sacrist.lock", lock)
    helpers.commit(greet, {"greet.cpp": helpers.greet_cpp("fourth")})
    monkeypatch.setenv("SACRIST_HOME", str(tmp_path / "another-home"))
    run_all("third", clones=True)


def test_a_locked_project_reuses_a_build_without_the_repository(
    tmp_path: pathlib.Path,
) -> None:
    greet = helpers.greet(tmp_path)
    dependency = 'greet = { git = "../greet", branch = "main" }'
    first = helpers.new_package(tmp_path, dependency, "first")
    second = helpers.new_package(tmp_path, dependency, "second")
    _build(first)
    shutil.copy(first / "sacrist.lock", second)
    greet.rename(tmp_path / "moved")

    printed = _build(second, "--locked")

    assert printed.count(_REUSING) == 1
    assert _BUILDING not in printed
    assert helpers.run(second) == "one\n"


def test_a_locked_commit_does_not_wait_for_a_fetch(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _build(package)
    (clone,) = (helpers.home() / "git").iterdir()

    # As a process that fetches from a slow server does.
    with (clone / "change.lock").open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with _started(package, "build") as locked:
            locked.finish()
        assert locked.printed() == "ninja: no work to do.\n"

        # One that has to look in the clone waits.
        helpers.unlock(package)
        with _started(package, "build") as unlocked:
            unlocked.wait_until(
                lambda: (
                    "waiting for another sacrist to fetch greet\n"
                    in unlocked.printed()
                )
            )
            fcntl.flock(file, fcntl.LOCK_UN)
            unlocked.finish()


def _entries() -> list[pathlib.Path]:
    """Returns the directories of the clones and of the builds."""
    home = helpers.home()
    return [*(home / "git").iterdir(), *(home / "build").iterdir()]


@contextlib.contextmanager
def _deleting(entry: pathlib.Path) -> Iterator[None]:
    """Locks an entry as whoever deletes it must, without waiting.

    Raises:
        BlockingIOError: A process uses the entry.
    """
    with (entry / "lock").open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def test_what_a_build_uses_is_locked_until_it_ends(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = _slow_greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    compiler = helpers.script(
        tmp_path / "compiler",
        'case "$*" in\n'
        f'  *src/main.cpp*) "{steps.directory}/step" package ;;\n'
        "esac\n"
        f'exec "{helpers.real("clang++")}" "$@"',
    )
    monkeypatch.setenv("CXX", str(compiler))

    steps.stop_at("package")
    with _started(package, "build") as started:
        started.wait_until(lambda: steps.taken()["package"])
        assert len(_entries()) == 2
        for entry in _entries():
            with pytest.raises(BlockingIOError), _deleting(entry):
                pass
        steps.go_on()
        started.finish()

    for entry in _entries():
        with _deleting(entry):
            pass


def test_an_entry_says_when_it_was_last_used(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _build(package)
    assert len(_entries()) == 2
    for entry in _entries():
        os.utime(entry / "lock", (0, 0))

    _build(package)

    for entry in _entries():
        assert time.time() - (entry / "lock").stat().st_mtime < 60


@pytest.mark.parametrize("kind", ["git", "build"])
def test_an_entry_that_is_deleted_as_it_is_asked_for_is_made_again(
    tmp_path: pathlib.Path, kind: str
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _build(package)
    (entry,) = (helpers.home() / kind).iterdir()

    with contextlib.ExitStack() as stack:
        with _deleting(entry):
            started = stack.enter_context(_started(package, "run"))
            waiting = re.compile(
                rf"-> FLOCK +ADVISORY +READ +{started.process.pid} "
            )
            started.wait_until(
                lambda: waiting.search(
                    pathlib.Path("/proc/locks").read_text(encoding="utf-8")
                )
            )
            shutil.rmtree(entry)
        assert started.finish().endswith("one\n")

    assert (_BUILDING in started.printed()) == (kind == "build")
    assert ("cloning greet\n" in started.printed()) == (kind == "git")
    # The lock that the process had is the one that others find.
    assert (entry / "lock").is_file()


def _greet_with_its_build_type(tmp_path: pathlib.Path) -> _Steps:
    """Creates a library that writes a header into its own sources.

    Returns:
        What makes its build stop and go on.
    """
    steps = _slow_greet(tmp_path)
    greet = tmp_path / "greet"
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": helpers.GREET_CMAKELISTS.replace(
                "add_library(",
                "set(type ${CMAKE_CURRENT_SOURCE_DIR}/type.h)\n"
                "if(NOT EXISTS ${type})\n"
                "  file(WRITE ${type}\n"
                '    "#define TYPE \\"${CMAKE_BUILD_TYPE}\\"\\n")\n'
                "endif()\n"
                f"execute_process(COMMAND {steps.directory}/step\n"
                "  ${CMAKE_BUILD_TYPE})\n"
                "add_library(",
                1,
            ),
            "greet.cpp": '#include "type.h"\n'
            + helpers.greet_cpp("").replace('""', "TYPE"),
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    return steps


@pytest.mark.parametrize("at_once", [False, True])
def test_what_a_library_writes_to_its_sources_reaches_no_other_build(
    tmp_path: pathlib.Path, at_once: bool
) -> None:
    steps = _greet_with_its_build_type(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)

    steps.stop_at("Debug" if at_once else "")
    with _started(package, "run") as debug:
        if at_once:
            debug.wait_until(lambda: steps.taken()["Debug"])
        else:
            debug.finish()
        released = helpers.sacrist("run", "--release", cwd=package)
        steps.go_on()
        assert debug.finish().endswith("Debug\n")

    assert released.returncode == 0, released.stderr
    assert released.stdout == "Release\n"


def test_a_build_without_what_it_installed_is_not_reused(
    tmp_path: pathlib.Path,
) -> None:
    steps = _slow_greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _build(package)
    (entry,) = (helpers.home() / "build").iterdir()
    shutil.rmtree(entry / "install")

    # Nor is what is there when it is interrupted in turn.
    steps.stop_at("install")
    with _started(package, "build") as interrupted:
        interrupted.wait_until(lambda: steps.taken()["install"] == 2)
        interrupted.kill(with_its_programs=True)
    steps.stop_at("")

    assert _BUILDING in _build(package)
    assert helpers.run(package) == "one\n"


@pytest.mark.parametrize("fails", [False, True])
def test_a_program_that_a_library_leaves_running_keeps_no_one_waiting(
    tmp_path: pathlib.Path, fails: bool
) -> None:
    gate = tmp_path / "gate"
    daemon = helpers.script(
        tmp_path / "daemon",
        f'(while [ ! -e "{gate}" ]; do sleep 0.02; done) > "{tmp_path}/out" '
        "2>&1 &",
    )
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": f"execute_process(COMMAND {daemon})\n"
            + helpers.GREET_CMAKELISTS
            + ("bad()\n" if fails else "")
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG)

    try:
        built = helpers.sacrist("build", cwd=package)
        assert bool(built.returncode) == fails, built.stderr
        with _started(package, "build") as again:
            again.process.wait(timeout=60)
            assert _WAITING not in again.printed()
        # Nor is the entry in use any more.
        for entry in _entries():
            with _deleting(entry):
                pass
    finally:
        gate.touch()


def test_a_file_system_without_locks_is_reported(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    source, library = tmp_path / "flock.c", tmp_path / "flock.so"
    source.write_text(
        "#include <errno.h>\n"
        "int flock(int file, int operation) { errno = ENOLCK; return -1; }\n",
        encoding="utf-8",
    )
    subprocess.run(
        [helpers.real("clang"), "-shared", "-fPIC", source, "-o", library],
        check=True,
    )
    monkeypatch.setenv("LD_PRELOAD", str(library))

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    (entry,) = (helpers.home() / "git").iterdir()
    assert built.stderr == (
        f"error: could not lock {entry}/lock: No locks available. Set "
        "SACRIST_HOME to a directory of a file system that has locks, such as "
        "a local one\n"
    )
