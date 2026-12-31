"""End-to-end tests of builds that use ccache when it is installed.

Each test has a ccache directory of its own: see `conftest.py`.
"""

import os
import pathlib
import shutil
import subprocess

import helpers
import pytest

_GREETING_H = """\
#ifndef HELLO_SRC_GREETING_H_
#define HELLO_SRC_GREETING_H_

inline const char* Greeting() { return "{greeting}"; }
inline const char* HeaderFile() { return __FILE__; }

#endif  // HELLO_SRC_GREETING_H_
"""

_MAIN_CPP = """\
#include <iostream>

#include "greeting.h"

int main() {
  std::cout << Greeting() << "\\n";
  std::cout << __FILE__ << "\\n" << HeaderFile() << "\\n";
  return 0;
}
"""

# What the program prints: its greeting, and the `__FILE__` of its source and
# of its header.
_HELLO = "Hello\nsrc/main.cpp\nsrc/greeting.h\n"
_GOODBYE = "Goodbye\nsrc/main.cpp\nsrc/greeting.h\n"


@pytest.fixture(scope="module")
def path_without_ccache(tmp_path_factory: pytest.TempPathFactory) -> str:
    """A `PATH` with every program of the current one, except ccache."""
    programs = tmp_path_factory.mktemp("programs")
    for directory in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(directory):
            continue
        for program in pathlib.Path(directory).iterdir():
            link = programs / program.name
            if program.name != "ccache" and not link.is_symlink():
                link.symlink_to(program)
    return str(programs)


@pytest.fixture(scope="module")
def path_with_ccache(
    tmp_path_factory: pytest.TempPathFactory, path_without_ccache: str
) -> str:
    """A `PATH` with ccache in it."""
    programs = tmp_path_factory.mktemp("ccache-program")
    (programs / "ccache").symlink_to(_real_ccache())
    return os.pathsep.join([str(programs), path_without_ccache])


def _environment(path: str, **variables: str) -> dict[str, str]:
    """Returns the environment of the tests with another `PATH`.

    Args:
        path: The `PATH`.
        **variables: Other variables to set.

    Returns:
        The environment.
    """
    return {**os.environ, "PATH": path, **variables}


def _write_greeting(package: pathlib.Path, greeting: str) -> None:
    """Writes the header of a package, with the greeting that it returns."""
    (package / "src" / "greeting.h").write_text(
        _GREETING_H.replace("{greeting}", greeting), encoding="utf-8"
    )


def _new_package(parent: pathlib.Path) -> pathlib.Path:
    """Creates a package with a source and a header that it includes.

    Args:
        parent: The directory to create the package in.

    Returns:
        The root of the package.
    """
    parent.mkdir(parents=True, exist_ok=True)
    helpers.sacrist("new", "hello", cwd=parent)
    package = parent / "hello"
    helpers.write_main(package, _MAIN_CPP)
    _write_greeting(package, "Hello")
    return package


def _build(package: pathlib.Path, env: dict[str, str]) -> str:
    """Builds a package, and returns what the build printed."""
    built = helpers.sacrist("build", cwd=package, env=env)
    assert built.returncode == 0, built.stderr
    return built.stdout + built.stderr


def _run(package: pathlib.Path, env: dict[str, str]) -> str:
    """Builds and runs a package, and returns what the program printed."""
    ran = helpers.sacrist("run", cwd=package, env=env)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def _objects(package: pathlib.Path) -> list[bytes]:
    """Returns the contents of the objects of a built package."""
    objects = sorted((package / "build").rglob("*.o"))
    assert objects, "the build left no object"
    return [file.read_bytes() for file in objects]


def _real_ccache() -> str:
    """Returns the path of the ccache of the machine that runs the tests."""
    ccache = shutil.which("ccache")
    assert ccache, "these tests need ccache"
    return ccache


def _ccache(option: str, env: dict[str, str] | None = None) -> str:
    """Runs ccache with an option, and returns what it prints.

    Args:
        option: The option.
        env: The environment that says where the cache is. Defaults to that
            of the tests.

    Returns:
        The output of ccache.
    """
    return subprocess.run(
        [_real_ccache(), option],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _stats(env: dict[str, str] | None = None) -> dict[str, int]:
    """Returns the counters of ccache.

    Args:
        env: The environment that says where the cache is. Defaults to that
            of the tests.

    Returns:
        The hits, whatever their kind, and the misses.
    """
    printed = _ccache("--print-stats", env)
    counters = {
        name: int(value)
        for name, value in (line.split("\t") for line in printed.splitlines())
    }
    return {
        "hits": counters["direct_cache_hit"]
        + counters["preprocessed_cache_hit"],
        "misses": counters["cache_miss"],
    }


def _zero_stats() -> None:
    """Sets the counters of ccache back to zero, and keeps what it holds."""
    _ccache("--zero-stats")


def test_a_build_after_the_build_directory_is_deleted_comes_from_the_cache(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path)
    _build(package, env)
    objects = _objects(package)
    assert _stats() == {"hits": 0, "misses": len(objects)}

    shutil.rmtree(package / "build")
    _zero_stats()
    _build(package, env)

    assert _stats() == {"hits": len(objects), "misses": 0}
    assert _objects(package) == objects


def test_a_second_worktree_gets_every_object_from_the_cache(
    tmp_path: pathlib.Path, path_with_ccache: str, path_without_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    first = _new_package(tmp_path / "first")
    second = _new_package(tmp_path / "some" / "where" / "second")
    _build(first, env)
    objects = _objects(first)
    assert _stats() == {"hits": 0, "misses": len(objects)}

    _zero_stats()
    printed = _run(second, env)

    assert _stats() == {"hits": len(objects), "misses": 0}
    assert printed == _HELLO
    # What came from the cache is what the second worktree would have built.
    from_the_cache = _objects(second)
    shutil.rmtree(second / "build")
    _build(second, _environment(path_without_ccache))
    assert from_the_cache == _objects(second)


def test_a_root_with_what_ccache_reads_as_a_variable_is_cached_all_the_same(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path / "a $b")
    _build(package, env)
    assert _stats() == {"hits": 0, "misses": 1}

    shutil.rmtree(package / "build")

    assert _run(package, env) == _HELLO
    assert _stats() == {"hits": 1, "misses": 1}


def test_a_root_with_the_separator_of_paths_is_built_without_ccache(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path / "a:b")

    assert _run(package, env) == _HELLO
    assert _stats() == {"hits": 0, "misses": 0}


def test_a_warning_from_the_cache_names_the_file_in_its_own_worktree(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    first = _new_package(tmp_path / "first")
    second = _new_package(tmp_path / "second")
    for package in (first, second):
        helpers.write_main(
            package, "int main() {\n  int unused = 0;\n  return 0;\n}\n"
        )
    _build(first, env)

    _zero_stats()
    printed = _build(second, env)

    assert _stats() == {"hits": 1, "misses": 0}
    warning = "src/main.cpp:2:7: warning: unused variable 'unused'"
    assert f"{second}/{warning}" in printed, printed
    assert str(first) not in printed, printed


def test_a_changed_header_rebuilds_what_includes_it_after_a_cached_build(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path)
    _build(package, env)
    shutil.rmtree(package / "build")
    _zero_stats()
    assert _run(package, env) == _HELLO
    assert _stats() == {"hits": 1, "misses": 0}

    _write_greeting(package, "Goodbye")

    assert _run(package, env) == _GOODBYE
    assert _stats() == {"hits": 1, "misses": 1}


def test_a_changed_comment_does_not_get_the_object_of_the_old_source(
    tmp_path: pathlib.Path, path_with_ccache: str, path_without_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path)
    _build(package, env)

    helpers.write_main(package, _MAIN_CPP + "// A comment.\n")
    _build(package, env)

    # The debug information has the checksum of the source.
    with_ccache = _objects(package)
    shutil.rmtree(package / "build")
    _build(package, _environment(path_without_ccache))
    assert with_ccache == _objects(package)


def test_without_ccache_the_build_succeeds_and_says_nothing_about_it(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    env = _environment(path_without_ccache)
    assert shutil.which("ccache", path=path_without_ccache) is None
    # The name of this test is in the path of the package.
    package = _new_package(tmp_path / "work")

    printed = _build(package, env)

    assert "ccache" not in printed.replace(str(tmp_path), "").lower()
    assert _run(package, env) == _HELLO
    assert _stats() == {"hits": 0, "misses": 0}


def test_the_objects_are_the_same_with_and_without_ccache_installed(
    tmp_path: pathlib.Path, path_with_ccache: str, path_without_ccache: str
) -> None:
    package = _new_package(tmp_path)
    _build(package, _environment(path_with_ccache))
    with_ccache = _objects(package)
    assert _stats() == {"hits": 0, "misses": len(with_ccache)}

    shutil.rmtree(package / "build")
    _build(package, _environment(path_without_ccache))

    assert _objects(package) == with_ccache


def test_ccache_disable_turns_the_cache_off(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    package = _new_package(tmp_path)
    _build(package, _environment(path_with_ccache))
    shutil.rmtree(package / "build")
    _zero_stats()

    env = _environment(path_with_ccache, CCACHE_DISABLE="1")

    assert _run(package, env) == _HELLO
    assert _stats() == {"hits": 0, "misses": 0}


def test_installing_ccache_takes_effect_on_the_next_build(
    tmp_path: pathlib.Path, path_with_ccache: str, path_without_ccache: str
) -> None:
    package = _new_package(tmp_path)
    _build(package, _environment(path_without_ccache))
    assert _stats() == {"hits": 0, "misses": 0}

    # Nothing changed in the package, and the cache is filled all the same.
    _build(package, _environment(path_with_ccache))

    assert _stats() == {"hits": 0, "misses": len(_objects(package))}


def test_removing_ccache_takes_effect_on_the_next_build(
    tmp_path: pathlib.Path, path_with_ccache: str, path_without_ccache: str
) -> None:
    package = _new_package(tmp_path)
    _build(package, _environment(path_with_ccache))
    _zero_stats()

    _write_greeting(package, "Goodbye")
    env = _environment(path_without_ccache)

    assert _run(package, env) == _GOODBYE
    assert _stats() == {"hits": 0, "misses": 0}


def test_the_cache_and_its_settings_are_those_of_the_user_configuration(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    # A ccache that records its arguments, then runs the real one.
    programs = tmp_path / "programs"
    programs.mkdir()
    calls = tmp_path / "calls"
    recorder = programs / "ccache"
    recorder.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$@\" '' >> '{calls}'\n"
        f"exec '{_real_ccache()}' \"$@\"\n",
        encoding="utf-8",
    )
    recorder.chmod(0o755)
    cache = tmp_path / "the cache of the user"
    configuration = tmp_path / "ccache.conf"
    settings = f"cache_dir = {cache}\nmax_size = 123M\n"
    configuration.write_text(settings, encoding="utf-8")
    env = _environment(
        os.pathsep.join([str(programs), path_with_ccache]),
        CCACHE_CONFIGPATH=str(configuration),
    )
    del env["CCACHE_DIR"]
    package = _new_package(tmp_path / "work")

    _build(package, env)

    assert _stats(env) == {"hits": 0, "misses": 1}
    assert list(cache.rglob("*R")), "no result in the cache of the user"
    assert not pathlib.Path(os.environ["CCACHE_DIR"]).exists()
    assert configuration.read_text(encoding="utf-8") == settings
    # ccache only ran to compile, with the settings that the cache needs to
    # be shared and correct. The directory and the size limit are not among
    # them, so they are those of the configuration.
    (call,) = calls.read_text(encoding="utf-8").split("\n\n")[:-1]
    arguments = call.split("\n")
    assert arguments[:3] == [
        f"base_dir={package}",
        "depend_mode=true",
        "absolute_paths_in_stderr=true",
    ]
    assert pathlib.Path(arguments[3]).name == "clang++"
