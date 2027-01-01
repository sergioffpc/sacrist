"""End-to-end tests of the warning about an option that a dependency ignores.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

from collections.abc import Callable, Iterator
import contextlib
import fcntl
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time

import helpers
import pytest

_WARNING = "warning: dependency greet does not use the option GREET_TYPO"


def _greet_with(options: str) -> str:
    """Returns the dependency with a table of options."""
    return (
        f'greet = {{ git = "../greet", tag = "v1", options = {{ {options} }} }}'
    )


def _greet(tmp_path: pathlib.Path, cmake: str, before: str = "") -> None:
    """Creates the repository of the library.

    Args:
        tmp_path: The directory to create it in.
        cmake: What its `CMakeLists.txt` has after the library.
        before: What it has before its project.
    """
    repository = helpers.greet(tmp_path)
    cmakelists = helpers.GREET_CMAKELISTS.replace(
        "project(", f"{before}project("
    )
    helpers.commit(
        repository,
        {
            "CMakeLists.txt": f"{cmakelists}{cmake}",
            "sub/CMakeLists.txt": 'option(GREET_SUB "" OFF)\n',
            "greet-module.cmake": "if(GREET_MODULE)\nendif()\n",
        },
    )
    helpers.git(repository, "tag", "--force", "v1")


def _warnings(text: str) -> list[str]:
    """Returns the lines of an output that are warnings of sacrist."""
    return [line for line in text.splitlines() if line.startswith("warning: ")]


def _build(package: pathlib.Path, *args: str) -> str:
    """Builds a package, which must not fail.

    Returns:
        What it prints on stderr.
    """
    built = helpers.sacrist("build", *args, cwd=package)
    assert built.returncode == 0, built.stderr
    return built.stderr


def test_an_option_that_the_library_does_not_have_is_a_warning(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path, 'option(GREET_FAST "" OFF)\n')
    package = helpers.new_package(
        tmp_path, _greet_with("GREET_FAST = true, GREET_TYPO = true")
    )

    # Nothing is said of the variables that sacrist sets, such as
    # BUILD_TESTING, which this library does not use either.
    assert _warnings(_build(package)) == [_WARNING]
    assert helpers.run(package) == "one\n"


@pytest.mark.parametrize(
    "cmake",
    [
        'option(GREET_X "" OFF)\n',
        'set(GREET_X "a" CACHE STRING "")\n',
        "if(GREET_X)\nendif()\n",
        'message(STATUS "${GREET_X}")\n',
        'string(APPEND prefix "GREET")\noption(${prefix}_X "" OFF)\n',
        # CMake does not count these as a use.
        "if(NOT DEFINED GREET_X)\nendif()\n",
        "if(DEFINED CACHE{GREET_X})\nendif()\n",
        'if("$CACHE{GREET_X}")\nendif()\n',
        # The library sets it itself, and CMake counts that as a use.
        "set(GREET_X 1)\n",
    ],
)
def test_an_option_that_the_library_uses_is_no_warning(
    tmp_path: pathlib.Path, cmake: str
) -> None:
    _greet(tmp_path, cmake)
    package = helpers.new_package(
        tmp_path, _greet_with("GREET_X = true, GREET_TYPO = true")
    )

    assert _warnings(_build(package)) == [_WARNING]


def test_an_option_may_be_used_in_any_file_of_an_old_library(
    tmp_path: pathlib.Path,
) -> None:
    _greet(
        tmp_path,
        "add_subdirectory(sub)\ninclude(greet-module.cmake)\n"
        'set(GREET_HIDDEN OFF)\noption(GREET_HIDDEN "" OFF)\n',
        before="cmake_minimum_required(VERSION 3.12)\n"
        "if(GREET_BEFORE)\nendif()\n",
    )
    names = ("GREET_BEFORE", "GREET_HIDDEN", "GREET_MODULE", "GREET_SUB")
    options = ", ".join(f"{name} = true" for name in names)
    package = helpers.new_package(
        tmp_path, _greet_with(f"{options}, GREET_TYPO = 1")
    )

    assert _warnings(_build(package)) == [_WARNING]


def test_an_option_under_a_condition_that_is_false_is_a_warning(
    tmp_path: pathlib.Path,
) -> None:
    _greet(
        tmp_path,
        'if(CMAKE_SYSTEM_NAME STREQUAL "None")\n'
        '  option(GREET_X "" OFF)\n'
        "endif()\n",
    )
    package = helpers.new_package(tmp_path, _greet_with("GREET_X = true"))

    assert _warnings(_build(package)) == [
        "warning: dependency greet does not use the option GREET_X"
    ]


def test_several_options_are_in_one_warning(tmp_path: pathlib.Path) -> None:
    _greet(tmp_path, "")
    package = helpers.new_package(
        tmp_path,
        _greet_with('"GREET/b.c+d-e" = 1, BUILD_TESTING = true, A = 1'),
    )

    # BUILD_TESTING is one of the manifest here.
    assert _warnings(_build(package)) == [
        (
            "warning: dependency greet does not use the options A, "
            "BUILD_TESTING, GREET/b.c+d-e"
        )
    ]


def test_a_variable_of_cmake_is_never_in_the_warning(
    tmp_path: pathlib.Path,
) -> None:
    """CMake uses this one, and says that nothing did."""
    _greet(tmp_path, "")
    package = helpers.new_package(
        tmp_path,
        _greet_with("CMAKE_NINJA_FORCE_RESPONSE_FILE = true, GREET_TYPO = 1"),
    )

    built = _build(package, "--verbose")

    assert "\n    CMAKE_NINJA_FORCE_RESPONSE_FILE\n" in built
    assert _warnings(built) == [_WARNING]


def test_what_another_project_does_not_use_is_no_warning(
    tmp_path: pathlib.Path,
) -> None:
    """The library runs CMake while it is configured, as some do."""
    _greet(
        tmp_path,
        'file(WRITE "${CMAKE_BINARY_DIR}/other/CMakeLists.txt"\n'
        '  "cmake_minimum_required(VERSION 3.25)\\nproject(other NONE)\\n")\n'
        "execute_process(COMMAND ${CMAKE_COMMAND} -G Ninja -S other -B out\n"
        "  -DGREET_X=${GREET_X}\n"
        "  WORKING_DIRECTORY ${CMAKE_BINARY_DIR}\n"
        "  COMMAND_ERROR_IS_FATAL ANY)\n",
    )
    package = helpers.new_package(
        tmp_path, _greet_with("GREET_X = true, GREET_TYPO = true")
    )

    built = _build(package, "--verbose")

    # CMake says it of both projects.
    assert built.count("Manually-specified variables were not used") == 2
    assert _warnings(built) == [_WARNING]


def test_the_warning_comes_when_the_package_gets_the_build(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path, "")
    dependency = _greet_with("GREET_TYPO = true")
    package = helpers.new_package(tmp_path, dependency)
    first = _build(package).splitlines()
    assert first[first.index("building greet") + 1] == _WARNING

    # There is nothing new to say.
    assert _build(package) == "ninja: no work to do.\n"

    other = helpers.new_package(tmp_path, dependency, name="other")
    shutil.rmtree(package / "build")
    for each in (other, package):
        built = _build(each).splitlines()
        assert "building greet" not in built
        assert built[built.index("reusing the build of greet") + 1] == _WARNING
        assert _warnings("\n".join(built)) == [_WARNING]


def test_a_build_that_makes_a_report_warns_until_the_usual_one_did(
    tmp_path: pathlib.Path,
) -> None:
    """The warning follows the line that says where the build is from."""
    _greet(tmp_path, "")
    package = helpers.new_package(tmp_path, _greet_with("GREET_TYPO = true"))

    for arguments, line in (
        (("--timings",), "building greet"),
        (("--timings",), "reusing the build of greet"),
        ((), "reusing the build of greet"),
    ):
        built = _build(package, *arguments).splitlines()
        assert built[built.index(line) + 1] == _WARNING

    built = _build(package, "--timings").splitlines()
    assert "reusing the build of greet" not in built
    assert _WARNING not in built


def test_a_build_without_a_record_of_the_options_is_used_as_it_is(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path, "")
    package = helpers.new_package(tmp_path, _greet_with("GREET_TYPO = true"))
    _build(package)
    (record,) = (helpers.home() / "build").glob("greet-*/unused-options")
    record.unlink()
    shutil.rmtree(package / "build")

    built = _build(package)

    assert "reusing the build of greet\n" in built
    assert "building greet\n" not in built
    assert _warnings(built) == []


def test_an_option_that_a_recipe_does_not_use_is_a_warning(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path, 'option(GREET_X "" OFF)\n')
    package = helpers.new_package(
        tmp_path,
        _greet_with("GREET_ASKED = 1, GREET_X = 1, GREET_TYPO = 1, RECIPE = 1"),
    )
    helpers.write(
        package,
        "cmake/greet.cmake",
        "if(RECIPE)\nendif()\nif(DEFINED GREET_ASKED)\nendif()\n"
        "add_subdirectory(${greet_SOURCE_DIR} upstream)\n",
    )

    assert _warnings(_build(package)) == [_WARNING]


def test_an_option_of_a_dev_dependency_is_a_warning_when_it_is_built(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path, "")
    dependency = _greet_with("GREET_TYPO = true")
    package = helpers.new_package(
        tmp_path, f"\n[dev-dependencies]\n{dependency}"
    )
    helpers.write_main(package, "int main() { return 0; }\n")
    helpers.write(package, "bench/greet.cpp", helpers.GREET_MAIN)
    assert _warnings(_build(package)) == []

    for warnings in (
        [_WARNING],
        [],
    ):
        ran = helpers.sacrist("bench", cwd=package)
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "one\n"
        assert _warnings(ran.stderr) == warnings


def test_a_library_that_does_not_compile_has_the_warning_too(
    tmp_path: pathlib.Path,
) -> None:
    """The option that it does not use may be the one that it needs."""
    _greet(tmp_path, "target_compile_options(greet PRIVATE -include no.h)\n")
    package = helpers.new_package(tmp_path, _greet_with("GREET_TYPO = true"))

    for _ in range(2):
        built = helpers.sacrist("build", cwd=package)

        assert built.returncode == 1
        assert _warnings(built.stderr) == [_WARNING]
        assert built.stderr.splitlines()[-1] == (
            "error: dependency greet: the build of the library failed with "
            "the options GREET_TYPO = true"
        )


@pytest.mark.parametrize(
    ("cmake", "recipe", "problem"),
    [
        (
            "if(NOT GREET_INSTALL)\n  return()\nendif()\n",
            "",
            "the library installs no CMake package named greet",
        ),
        ("", "if(GREET_LIBRARY)\nendif()\n", "defines no library"),
    ],
)
def test_a_build_with_no_package_to_use_has_the_warning_each_time(
    tmp_path: pathlib.Path, cmake: str, recipe: str, problem: str
) -> None:
    """The mistake is in the option, and not in the library."""
    repository = helpers.greet(tmp_path)
    helpers.commit(
        repository,
        {
            "CMakeLists.txt": helpers.GREET_CMAKELISTS.replace(
                "install(EXPORT", f"{cmake}install(EXPORT"
            ),
            "NEWS": "",
        },
    )
    helpers.git(repository, "tag", "--force", "v1")
    dependency = _greet_with("GREET_TYPO = true")
    packages = [
        helpers.new_package(tmp_path, dependency, name)
        for name in ("one", "two")
    ]

    for package in (packages[0], *packages):
        if recipe:
            helpers.write(package, "cmake/greet.cmake", recipe)
        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 1
        assert _warnings(built.stderr) == [_WARNING]
        assert problem in built.stderr.splitlines()[-1]


@contextlib.contextmanager
def _stopped_while_it_is_configured(
    tmp_path: pathlib.Path, *args: str
) -> Iterator[tuple[subprocess.Popen[bytes], pathlib.Path, int]]:
    """Builds a package whose library waits in the middle of its configure step.

    Args:
        tmp_path: The directory to create both in.
        *args: The arguments of `sacrist build`.

    Yields:
        The sacrist that runs, the file with its stderr and the process of the
        CMake that waits. It goes on once the file `gate` is there. Whatever
        still runs at the end is killed.
    """
    started = tmp_path / "started"
    step = helpers.script(
        tmp_path / "step",
        f'echo "$PPID" > "{started}.new"\nmv "{started}.new" "{started}"\n'
        f'while [ ! -e "{tmp_path}/gate" ]; do sleep 0.02; done',
    )
    _greet(
        tmp_path,
        f'message(STATUS "GREET waits")\nexecute_process(COMMAND "{step}")\n',
    )
    package = helpers.new_package(tmp_path, _greet_with("GREET_TYPO = true"))
    log = tmp_path / "log"
    with log.open("wb") as file:
        build = subprocess.Popen(
            [sys.executable, "-m", "sacrist", "build", *args],
            cwd=package,
            stdout=file,
            stderr=file,
            start_new_session=True,
        )
    try:
        _wait_until(started.exists)
        yield build, log, int(started.read_text(encoding="utf-8"))
    finally:
        # That ends the step, which may be in no process group of ours.
        (tmp_path / "gate").touch()
        with contextlib.suppress(ProcessLookupError):
            os.killpg(build.pid, signal.SIGKILL)
        build.wait(timeout=60)


def _wait_until(condition: Callable[[], bool]) -> None:
    """Waits for a condition, for a minute at most."""
    deadline = time.monotonic() + 60
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.02)


def _has_ended(pid: int) -> bool:
    """Returns whether a process is gone, or dead with no one to collect it."""
    try:
        stat = pathlib.Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return True
    return stat.rpartition(")")[2].split()[0] == "Z"


def test_verbose_shows_the_output_of_cmake_as_it_comes(
    tmp_path: pathlib.Path,
) -> None:
    with _stopped_while_it_is_configured(tmp_path, "--verbose") as (
        build,
        log,
        _,
    ):
        _wait_until(lambda: b"-- GREET waits\n" in log.read_bytes())
        (tmp_path / "gate").touch()
        assert build.wait(timeout=60) == 0

    assert _warnings(log.read_text(encoding="utf-8")) == [_WARNING]


def test_an_interruption_stops_the_configure_step(
    tmp_path: pathlib.Path,
) -> None:
    with _stopped_while_it_is_configured(tmp_path) as (build, _, cmake):
        assert not _has_ended(cmake)

        # A terminal would send it to CMake too.
        build.send_signal(signal.SIGINT)

        assert build.wait(timeout=60) != 0
        _wait_until(lambda: _has_ended(cmake))


def test_a_configure_step_that_outlives_sacrist_keeps_the_lock(
    tmp_path: pathlib.Path,
) -> None:
    with _stopped_while_it_is_configured(tmp_path) as (build, _, cmake):
        build.kill()
        build.wait(timeout=60)
        assert not _has_ended(cmake)

        (lock,) = (helpers.home() / "build").glob("greet-*/change.lock")
        with lock.open("rb") as file, pytest.raises(BlockingIOError):
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_verbose_shows_the_output_of_cmake_and_the_warning(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path, 'message(STATUS "GREET says á")\n')
    package = helpers.new_package(tmp_path, _greet_with("GREET_TYPO = true"))

    built = _build(package, "--verbose")

    assert built.count("-- GREET says á\n") == 1
    assert built.count("Manually-specified variables were not used") == 1
    assert _warnings(built) == [_WARNING]
    # Once CMake is done with the library, and before the compiler starts.
    assert (
        built.index("Manually-specified variables")
        < built.index("\nwarning: dependency greet")
        < built.index("\n+ cmake --build")
    )


def test_verbose_shows_once_why_cmake_refused_an_option(
    tmp_path: pathlib.Path,
) -> None:
    _greet(
        tmp_path, 'if(GREET_X)\n  message(FATAL_ERROR "GREET no")\nendif()\n'
    )
    package = helpers.new_package(tmp_path, _greet_with("GREET_X = true"))

    built = helpers.sacrist("build", "--verbose", cwd=package)

    assert built.returncode == 1
    assert built.stderr.count("GREET no\n") == 1
    assert built.stderr.splitlines()[-1] == (
        "error: dependency greet: CMake could not configure the library with "
        "the options GREET_X = true"
    )
