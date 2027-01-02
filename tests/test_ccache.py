"""End-to-end tests of builds that use ccache when it is installed.

Each test has a ccache directory of its own: see `conftest.py`.
"""

import itertools
import os
import pathlib
import shutil
import subprocess

import helpers
import pytest

_GREETING_H = """\
#pragma once

inline const char* Greeting() { return "{greeting}"; }
inline const char* HeaderFile() { return __FILE__; }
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
    """Returns a `PATH` with the programs of the current one, except ccache."""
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
    """Returns a `PATH` with ccache in it."""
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


def _path_with_a_ccache_that(
    tmp_path: pathlib.Path, body: str, path_without_ccache: str
) -> str:
    """Returns a `PATH` whose ccache is a shell script.

    Args:
        tmp_path: Where to create the directory of the script.
        body: The body of the script.
        path_without_ccache: The `PATH` of the other programs.

    Returns:
        The `PATH`.
    """
    programs = tmp_path / "programs"
    programs.mkdir()
    script = programs / "ccache"
    script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    script.chmod(0o755)
    return os.pathsep.join([str(programs), path_without_ccache])


def _warnings(printed: str) -> list[str]:
    """Returns the warnings of sacrist in what a build printed."""
    return [
        line for line in printed.splitlines() if line.startswith("warning:")
    ]


def _recording(calls: pathlib.Path) -> str:
    """Returns the script of a ccache that records its calls.

    Args:
        calls: The file to record the calls in.

    Returns:
        The body of a script that writes its arguments, then runs the real
        ccache with them.
    """
    return (
        f"printf '%s\\n' \"$@\" '' >> '{calls}'\nexec '{_real_ccache()}' \"$@\""
    )


def _calls(calls: pathlib.Path) -> list[list[str]]:
    """Returns the arguments of each call that a recording ccache got."""
    if not calls.exists():
        return []
    recorded = calls.read_text(encoding="utf-8").split("\n\n")[:-1]
    return [call.strip("\n").split("\n") for call in recorded]


def _compilations(calls: pathlib.Path) -> list[list[str]]:
    """Returns the calls of a recording ccache that ran the compiler."""
    return [call for call in _calls(calls) if call != ["--version"]]


def _write_greeting(package: pathlib.Path, greeting: str) -> None:
    """Writes the header of a package, with the greeting that it returns."""
    (package / "src" / "greeting.h").write_text(
        _GREETING_H.replace("{greeting}", greeting), encoding="utf-8"
    )


def _new_package(parent: pathlib.Path, preset: str = "default") -> pathlib.Path:
    """Creates a package with a source and a header that it includes.

    Args:
        parent: The directory to create the package in.
        preset: The preset of the package.

    Returns:
        The root of the package.
    """
    parent.mkdir(parents=True, exist_ok=True)
    package = helpers.hello_world(parent, preset=preset)
    helpers.write_main(package, _MAIN_CPP)
    _write_greeting(package, "Hello")
    return package


def _build(package: pathlib.Path, env: dict[str, str], *options: str) -> str:
    """Builds a package, and returns what the build printed.

    Args:
        package: The root of the package.
        env: The environment.
        *options: Options of `sacrist build`, such as `--release`.

    Returns:
        The output of the build.
    """
    built = helpers.sacrist("build", *options, cwd=package, env=env)
    assert built.returncode == 0, built.stderr
    return built.stdout + built.stderr


def _run(package: pathlib.Path, env: dict[str, str], *options: str) -> str:
    """Builds and runs a package, and returns what the program printed.

    Args:
        package: The root of the package.
        env: The environment.
        *options: Options of `sacrist run`, such as `--release`.

    Returns:
        The output of the program.
    """
    ran = helpers.sacrist("run", *options, cwd=package, env=env)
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


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_second_worktree_gets_every_object_from_the_cache(
    tmp_path: pathlib.Path,
    path_with_ccache: str,
    path_without_ccache: str,
    preset: str,
) -> None:
    env = _environment(path_with_ccache)
    first = _new_package(tmp_path / "first", preset)
    second = _new_package(tmp_path / "some" / "where" / "second", preset)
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


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_the_objects_are_the_same_with_and_without_ccache_installed(
    tmp_path: pathlib.Path,
    path_with_ccache: str,
    path_without_ccache: str,
    preset: str,
) -> None:
    package = _new_package(tmp_path, preset)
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
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    calls = tmp_path / "calls"
    path = _path_with_a_ccache_that(
        tmp_path, _recording(calls), path_without_ccache
    )
    cache = tmp_path / "the cache of the user"
    configuration = tmp_path / "ccache.conf"
    settings = f"cache_dir = {cache}\nmax_size = 123M\n"
    configuration.write_text(settings, encoding="utf-8")
    env = _environment(path, CCACHE_CONFIGPATH=str(configuration))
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
    (arguments,) = _compilations(calls)
    assert arguments[:3] == [
        f"base_dir={package}",
        "depend_mode=true",
        "absolute_paths_in_stderr=true",
    ]
    assert pathlib.Path(arguments[3]).name == "clang++"


def test_a_ccache_that_fails_is_left_out_with_one_warning(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    path = _path_with_a_ccache_that(tmp_path, "exit 1", path_without_ccache)
    package = _new_package(tmp_path / "work")

    built = helpers.sacrist("run", cwd=package, env=_environment(path))

    assert built.returncode == 0, built.stderr
    assert built.stdout == _HELLO
    (warning,) = _warnings(built.stderr)
    assert "building without ccache" in warning
    assert f"`{tmp_path}/programs/ccache --version`" in warning


def test_a_ccache_that_does_not_answer_is_left_out_with_one_warning(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    path = _path_with_a_ccache_that(
        tmp_path, "exec /bin/sleep 60", path_without_ccache
    )
    package = _new_package(tmp_path / "work")

    built = helpers.sacrist("run", cwd=package, env=_environment(path))

    assert built.returncode == 0, built.stderr
    assert built.stdout == _HELLO
    (warning,) = _warnings(built.stderr)
    assert "building without ccache" in warning
    assert "ccache --version` did not answer" in warning


def test_a_ccache_that_is_too_old_is_left_out_with_one_warning(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    # The settings that sacrist gives ccache need 4.11: see the design.
    path = _path_with_a_ccache_that(
        tmp_path,
        'if [ "$1" = --version ]; then echo "ccache version 4.10.2"; exit; fi\n'
        "exit 1",
        path_without_ccache,
    )
    package = _new_package(tmp_path / "work")

    built = helpers.sacrist("run", cwd=package, env=_environment(path))

    assert built.returncode == 0, built.stderr
    assert built.stdout == _HELLO
    (warning,) = _warnings(built.stderr)
    assert "building without ccache" in warning
    assert "ccache 4.10.2 is too old" in warning
    assert "ccache 4.11 or later" in warning


def test_the_oldest_supported_ccache_is_used(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    calls = tmp_path / "calls"
    path = _path_with_a_ccache_that(
        tmp_path,
        'if [ "$1" = --version ]; then echo "ccache version 4.11"; exit; fi\n'
        + _recording(calls),
        path_without_ccache,
    )
    package = _new_package(tmp_path / "work")

    printed = _build(package, _environment(path))

    assert _warnings(printed) == []
    assert len(_compilations(calls)) == 1


def test_ccache_is_asked_for_its_version_once_and_not_at_the_next_build(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    calls = tmp_path / "calls"
    env = _environment(
        _path_with_a_ccache_that(
            tmp_path, _recording(calls), path_without_ccache
        )
    )
    package = _new_package(tmp_path / "work")
    _build(package, env)
    assert _calls(calls).count(["--version"]) == 1

    _write_greeting(package, "Goodbye")

    assert _run(package, env) == _GOODBYE
    assert _calls(calls).count(["--version"]) == 1
    assert len(_compilations(calls)) == 2


def test_a_ccache_that_was_left_out_is_not_asked_or_named_again(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    calls = tmp_path / "calls"
    path = _path_with_a_ccache_that(
        tmp_path, f"echo called >> '{calls}'\nexit 1", path_without_ccache
    )
    package = _new_package(tmp_path / "work")
    _build(package, _environment(path))
    asked = calls.read_text(encoding="utf-8")

    _write_greeting(package, "Goodbye")
    built = helpers.sacrist("run", cwd=package, env=_environment(path))

    assert built.returncode == 0, built.stderr
    assert built.stdout == _GOODBYE
    assert _warnings(built.stderr) == []
    assert calls.read_text(encoding="utf-8") == asked


def test_a_ccache_that_was_repaired_is_used_at_the_next_build(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    path = _path_with_a_ccache_that(tmp_path, "exit 1", path_without_ccache)
    package = _new_package(tmp_path / "work")
    _build(package, _environment(path))
    assert _stats() == {"hits": 0, "misses": 0}

    (tmp_path / "programs" / "ccache").unlink()
    (tmp_path / "programs" / "ccache").symlink_to(_real_ccache())
    printed = _build(package, _environment(path))

    assert _warnings(printed) == []
    assert _stats() == {"hits": 0, "misses": 1}


def test_a_setting_that_ccache_refuses_is_reported_by_ccache_itself(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    # ccache takes any value of CCACHE_DISABLE as true, and refuses those
    # that read as false. The check of ccache is about the program, not
    # about its settings: it must not remember this as a broken ccache.
    package = _new_package(tmp_path)
    refused = _environment(path_with_ccache, CCACHE_DISABLE="0")

    built = helpers.sacrist("build", cwd=package, env=refused)

    assert built.returncode == 1
    assert 'invalid boolean environment variable value "0"' in built.stderr
    assert _warnings(built.stderr) == []
    _build(package, _environment(path_with_ccache))
    assert _stats() == {"hits": 0, "misses": 1}


# A source in C alone: `new` is an identifier there, and a keyword in C++.
_WORD_C = """\
const char* Word(void);

const char* Word(void) {
  const char* new = "{word}";
  return new;
}
"""

_WORD_MAIN_CPP = """\
#include <iostream>

extern "C" const char* Word(void);

int main() {
  std::cout << Word() << "\\n";
  return 0;
}
"""


def _write_word(package: pathlib.Path, word: str) -> None:
    """Writes the C source of a package, with the word that it returns."""
    (package / "src" / "word.c").write_text(
        _WORD_C.replace("{word}", word), encoding="utf-8"
    )


def _new_c_package(parent: pathlib.Path) -> pathlib.Path:
    """Creates a package with a binary in C++ and a library source in C.

    Args:
        parent: The directory to create the package in.

    Returns:
        The root of the package.
    """
    package = _new_package(parent)
    helpers.write_main(package, _WORD_MAIN_CPP)
    _write_word(package, "one")
    return package


def test_a_c_source_comes_from_the_cache_too(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_c_package(tmp_path)
    assert _run(package, env) == "one\n"
    # The source of the binary and that of the library.
    assert _stats() == {"hits": 0, "misses": 2}

    shutil.rmtree(package / "build")
    _zero_stats()

    assert _run(package, env) == "one\n"
    assert _stats() == {"hits": 2, "misses": 0}


def test_a_changed_c_source_is_compiled_again_after_a_cached_build(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_c_package(tmp_path)
    _build(package, env)
    shutil.rmtree(package / "build")
    _zero_stats()

    _write_word(package, "two")

    assert _run(package, env) == "two\n"
    assert _stats() == {"hits": 1, "misses": 1}


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_release_build_in_a_second_checkout_comes_from_the_cache(
    tmp_path: pathlib.Path,
    path_with_ccache: str,
    path_without_ccache: str,
    preset: str,
) -> None:
    env = _environment(path_with_ccache)
    first = _new_package(tmp_path / "first", preset)
    second = _new_package(tmp_path / "some" / "where" / "second", preset)
    _build(first, env, "--release")
    objects = _objects(first)
    assert _stats() == {"hits": 0, "misses": len(objects)}

    _zero_stats()
    printed = _run(second, env, "--release")

    assert _stats() == {"hits": len(objects), "misses": 0}
    assert printed == _HELLO
    assert not (second / "build" / "debug").exists()
    # What came from the cache is what the second checkout would have built.
    from_the_cache = _objects(second)
    shutil.rmtree(second / "build")
    _build(second, _environment(path_without_ccache), "--release")
    assert from_the_cache == _objects(second)


def test_the_profiles_do_not_get_the_objects_of_each_other(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path)
    # `release` defines NDEBUG and `debug` does not.
    helpers.write_main(
        package,
        "#include <iostream>\n"
        "\n"
        "int main() {\n"
        "#ifndef NDEBUG\n"
        '  std::cout << "debug\\n";\n'
        "#else\n"
        '  std::cout << "release\\n";\n'
        "#endif\n"
        "  return 0;\n"
        "}\n",
    )

    assert _run(package, env) == "debug\n"
    assert _run(package, env, "--release") == "release\n"
    assert _stats() == {"hits": 0, "misses": 2}

    shutil.rmtree(package / "build")
    _zero_stats()

    assert _run(package, env, "--release") == "release\n"
    assert _run(package, env) == "debug\n"
    assert _stats() == {"hits": 2, "misses": 0}


def test_no_tool_is_asked_again_with_a_c_compiler_and_ccache_together(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    calls = tmp_path / "calls"
    path = _path_with_a_ccache_that(
        tmp_path, _recording(calls), path_without_ccache
    )
    # A C compiler that records what it is asked, then runs the real one.
    asked = tmp_path / "asked"
    cc = tmp_path / "clang"
    cc.write_text(
        "#!/bin/sh\n"
        f"echo \"$1\" >> '{asked}'\n"
        f"exec '{shutil.which('clang')}' \"$@\"\n",
        encoding="utf-8",
    )
    cc.chmod(0o755)
    env = _environment(path, CC=str(cc))
    package = _new_c_package(tmp_path / "work")
    assert _run(package, env) == "one\n"
    assert _calls(calls).count(["--version"]) == 1
    assert len(_compilations(calls)) == 2
    questions = asked.read_text(encoding="utf-8").count("--version")
    assert questions >= 1

    _write_word(package, "two")

    assert _run(package, env) == "two\n"
    assert _calls(calls).count(["--version"]) == 1
    assert len(_compilations(calls)) == 3
    assert asked.read_text(encoding="utf-8").count("--version") == questions


def _new_package_with_binaries(parent: pathlib.Path) -> pathlib.Path:
    """Creates a package with a library and three binaries, one of them in C.

    Args:
        parent: The directory to create the package in.

    Returns:
        The root of the package. Its sources make five objects.
    """
    package = _new_c_package(parent)
    bin_dir = package / "src" / "bin"
    bin_dir.mkdir()
    (bin_dir / "second.cpp").write_text(_WORD_MAIN_CPP, encoding="utf-8")
    (bin_dir / "plain.c").write_text(
        "#include <stdio.h>\n"
        "\n"
        "const char* Word(void);\n"
        "\n"
        "int main(void) {\n"
        "  puts(Word());\n"
        "  return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    (bin_dir / "third").mkdir()
    (bin_dir / "third" / "main.cpp").write_text(
        _WORD_MAIN_CPP, encoding="utf-8"
    )
    return package


def test_every_binary_of_a_second_checkout_comes_from_the_cache(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    first = _new_package_with_binaries(tmp_path / "first")
    second = _new_package_with_binaries(tmp_path / "some" / "where" / "second")
    _build(first, env)
    # The library, the binary of the package and the three of `src/bin/`.
    assert len(_objects(first)) == 5
    assert _stats() == {"hits": 0, "misses": 5}

    _zero_stats()
    _build(second, env)

    assert _stats() == {"hits": 5, "misses": 0}
    assert _objects(second) == _objects(first)
    for binary in ("plain", "second", "third"):
        assert _run(second, env, "--bin", binary) == "one\n"
    assert _stats() == {"hits": 5, "misses": 0}


def test_a_test_runs_the_binaries_of_its_own_checkout(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    packages = [_new_package(tmp_path / name) for name in ("first", "second")]
    for package in packages:
        helpers.write(package, "src/unit_test.cpp", "int main() {}\n")
        helpers.write(
            package,
            "tests/path.cpp",
            "#include <cstdio>\n\n"
            "int main() { return std::puts(SACRIST_BIN_EXE_hello) < 0; }\n",
        )

        _zero_stats()
        tested = helpers.sacrist("test", cwd=package, env=env)

        assert tested.returncode == 0, tested.stderr
        assert tested.stdout == f"{package}/build/debug/hello\n"
    # The binary and the unit tests come from the first one. The integration
    # test does not: the path in it is another.
    assert _stats() == {"hits": 2, "misses": 1}


def test_the_sources_of_every_target_are_compiled_through_ccache(
    tmp_path: pathlib.Path, path_without_ccache: str
) -> None:
    calls = tmp_path / "calls"
    path = _path_with_a_ccache_that(
        tmp_path, _recording(calls), path_without_ccache
    )
    package = _new_package_with_binaries(tmp_path / "work")

    _build(package, _environment(path))

    compiled = {
        pathlib.Path(argument).relative_to(package).as_posix()
        for argument in itertools.chain.from_iterable(_compilations(calls))
        if argument.startswith(f"{package}/src/")
    }
    assert compiled == {
        "src/main.cpp",
        "src/word.c",
        "src/bin/second.cpp",
        "src/bin/plain.c",
        "src/bin/third/main.cpp",
    }


# Refused by `shorten-64-to-32` alone, of all the strict preset.
_NARROWING_MAIN_CPP = """\
namespace {

int Narrow(long value) { return value; }

}  // namespace

int main() { return Narrow(0); }
"""

_STRICT_MANIFEST = (
    '[package]\nname = "hello"\n\n[lints]\npreset = "strict"\ndeny = false\n'
)


def test_a_change_of_the_warnings_is_not_answered_from_the_cache(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path)
    manifest = package / "sacrist.toml"
    helpers.write_main(package, _NARROWING_MAIN_CPP)
    manifest.write_text(_STRICT_MANIFEST, encoding="utf-8")
    warned = _build(package, env)
    assert "[-Wshorten-64-to-32]" in warned

    # On top of the preset, in the manifest: another command line.
    _zero_stats()
    manifest.write_text(
        _STRICT_MANIFEST + 'warnings = ["no-shorten-64-to-32"]\n',
        encoding="utf-8",
    )
    switched_off = _build(package, env)

    assert _stats() == {"hits": 0, "misses": 1}
    assert "warning:" not in switched_off

    # In the list of the preset itself, which the compiler reads from a
    # file. sacrist names the file after what it holds, so here the file is
    # changed behind its back, with the same name and the same source: only
    # a ccache that reads the file can tell this from the first build.
    manifest.write_text(_STRICT_MANIFEST, encoding="utf-8")
    assert "[-Wshorten-64-to-32]" in _build(package, env)
    (response,) = (package / "build").rglob("warnings-*.rsp")
    with response.open("a", encoding="utf-8") as file:
        # Not `no-shorten-64-to-32`: ccache puts what the file holds in
        # place of it, and that would be the command of the build above.
        file.write("-Wno-conversion\n")
    (package / "src" / "main.cpp").touch()
    _zero_stats()
    compiled = subprocess.run(
        ["ninja", "-C", package / "build" / "debug" / ".cmake" / "build"],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )

    assert compiled.returncode == 0, compiled.stdout + compiled.stderr
    assert _stats() == {"hits": 0, "misses": 1}
    assert "warning:" not in compiled.stdout + compiled.stderr


def test_the_preset_comes_from_the_cache_in_a_second_checkout(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    first = _new_package(tmp_path / "first", "strict")
    second = _new_package(tmp_path / "some" / "where" / "second", "strict")
    for package in (first, second):
        manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
        assert 'preset = "strict"' in manifest
    _build(first, env)

    _zero_stats()
    _build(second, env)

    assert _stats() == {"hits": 1, "misses": 0}


_DENYING_MANIFEST = '[package]\nname = "hello"\n\n[lints]\npreset = "strict"\n'


def _refused(package: pathlib.Path, env: dict[str, str]) -> str:
    """Builds a package that must not build, and returns what was printed.

    Args:
        package: The root of the package.
        env: The environment.

    Returns:
        The output of the build, which failed.
    """
    built = helpers.sacrist("build", cwd=package, env=env)
    assert built.returncode != 0, "the build passed:\n" + built.stderr
    return built.stdout + built.stderr


def test_a_source_that_the_warnings_now_refuse_is_not_taken_from_the_cache(
    tmp_path: pathlib.Path, path_with_ccache: str
) -> None:
    env = _environment(path_with_ccache)
    package = _new_package(tmp_path / "first")
    manifest = package / "sacrist.toml"
    helpers.write_main(package, _NARROWING_MAIN_CPP)
    narrowing = "[-Werror,-Wshorten-64-to-32]"

    # A warning comes back to the manifest: the object of the build that
    # did not have it is in the cache, and must stay there.
    manifest.write_text(
        _DENYING_MANIFEST + 'warnings = ["no-shorten-64-to-32"]\n',
        encoding="utf-8",
    )
    assert "warning:" not in _build(package, env)
    manifest.write_text(_DENYING_MANIFEST, encoding="utf-8")
    _zero_stats()

    assert narrowing in _refused(package, env)
    assert _stats()["hits"] == 0

    # A warning becomes an error: the cache has the object and the warning
    # of the build where it was not one.
    manifest.write_text(_STRICT_MANIFEST, encoding="utf-8")
    assert "[-Wshorten-64-to-32]" in _build(package, env)
    manifest.write_text(_DENYING_MANIFEST, encoding="utf-8")
    _zero_stats()

    assert narrowing in _refused(package, env)
    assert _stats()["hits"] == 0

    # The same, from the cache that another checkout filled.
    second = _new_package(tmp_path / "second")
    helpers.write_main(second, _NARROWING_MAIN_CPP)
    (second / "sacrist.toml").write_text(_DENYING_MANIFEST, encoding="utf-8")
    _zero_stats()

    assert narrowing in _refused(second, env)
    assert _stats()["hits"] == 0

    # The list of the preset gains a warning, in a file that keeps its
    # name. sacrist never does that, since it names the file after what it
    # holds, so the file is changed behind its back: built without the
    # warning first, then with the list as sacrist wrote it. Only a ccache
    # that reads the file can tell the two builds apart.
    manifest.write_text(
        _DENYING_MANIFEST + 'warnings = ["no-shorten-64-to-32"]\n',
        encoding="utf-8",
    )
    _build(package, env)
    manifest.write_text(_DENYING_MANIFEST, encoding="utf-8")
    assert narrowing in _refused(package, env)
    (response,) = (package / "build").rglob("warnings-*.rsp")
    written_by_sacrist = response.read_text(encoding="utf-8")
    response.write_text(
        written_by_sacrist + "-Wno-conversion\n", encoding="utf-8"
    )
    build_dir = package / "build" / "debug" / ".cmake" / "build"
    ninja = ["ninja", "-C", str(build_dir)]
    without = subprocess.run(
        ninja, env=env, check=False, capture_output=True, text=True
    )
    assert without.returncode == 0, without.stdout + without.stderr
    response.write_text(written_by_sacrist, encoding="utf-8")
    (package / "src" / "main.cpp").touch()
    _zero_stats()

    again = subprocess.run(
        ninja, env=env, check=False, capture_output=True, text=True
    )

    assert again.returncode != 0, again.stdout + again.stderr
    assert narrowing in again.stdout + again.stderr
    assert _stats()["hits"] == 0
