"""End-to-end tests of `build`, `test` and `bench` in one build directory.

`build --release`, `test --release` and `bench` share the objects of the
library, and none of them undoes what the others did.
"""

from collections.abc import Sequence
import itertools
import json
import pathlib

import helpers
import pytest

# A library of one function. Its CMake package sets a definition for the whole
# directory that finds it, and says on its target which of the others it found.
_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.25)
project({name} LANGUAGES CXX)
add_library({name} {name}.cpp)
target_include_directories({name} PUBLIC
  $<BUILD_INTERFACE:${{CMAKE_CURRENT_SOURCE_DIR}}/include>
  $<INSTALL_INTERFACE:include>)
install(TARGETS {name} EXPORT {name}-targets)
install(DIRECTORY include/ DESTINATION include)
install(FILES {name}-config.cmake DESTINATION lib/cmake/{name})
install(EXPORT {name}-targets
  NAMESPACE {name}::
  DESTINATION lib/cmake/{name})
"""

_CONFIG = """\
include(${{CMAKE_CURRENT_LIST_DIR}}/{name}-targets.cmake)
add_compile_definitions(SET_BY_{name})
foreach(other IN ITEMS used both tested measured)
  if(NOT other STREQUAL "{name}" AND NOT TARGET ${{other}}::${{other}})
    find_package(${{other}} CONFIG QUIET)
    if(${{other}}_FOUND)
      target_compile_definitions({name}::{name} INTERFACE
        {name}_FOUND_${{other}})
    endif()
  endif()
endforeach()
"""

_BOTH = 'both = { git = "../both", branch = "main" }\n'
_TESTED = 'tested = { git = "../tested", branch = "main", for = ["test"] }\n'
_MEASURED = (
    'measured = { git = "../measured", branch = "main", for = ["bench"] }\n'
)

_COMMANDS = {
    "build": ("build", "--release"),
    "test": ("test", "--release"),
    "bench": ("bench",),
}


def _program(libraries: Sequence[str]) -> str:
    """Returns a program that uses the package and some libraries."""
    includes = "".join(f'#include "{name}/{name}.h"\n' for name in libraries)
    calls = "".join(f" + {name}::Zero()" for name in libraries)
    return (
        f'#include "hello/length.h"\n{includes}\n'
        f"int main() {{ return hello::Length() - 3{calls}; }}\n"
    )


def _new_package(
    tmp_path: pathlib.Path, dependencies: str, dev_dependencies: str
) -> pathlib.Path:
    """Creates a package with a library, a binary, a test and a benchmark.

    Args:
        tmp_path: The directory to create it in, with the libraries it uses.
        dependencies: What `[dependencies]` holds.
        dev_dependencies: What `[dev-dependencies]` holds.

    Returns:
        The root of the package.
    """
    for name in ("used", "both", "tested", "measured"):
        if f"{name} =" in dependencies + dev_dependencies:
            helpers.commit(
                tmp_path / name,
                {
                    "CMakeLists.txt": _CMAKELISTS.format(name=name),
                    f"{name}-config.cmake": _CONFIG.format(name=name),
                    f"include/{name}/{name}.h": "#pragma once\n\n"
                    f"namespace {name} {{\nint Zero();\n}}\n",
                    f"{name}.cpp": f'#include "{name}/{name}.h"\n\n'
                    f"int {name}::Zero() {{ return 0; }}\n",
                },
            )
    package = tmp_path / "hello"
    own = ["used"] if dependencies else []
    both = ["both"] if "both =" in dev_dependencies else []
    tested = ["tested"] if "tested =" in dev_dependencies else []
    measured = ["measured"] if "measured =" in dev_dependencies else []
    for path, content in {
        "sacrist.toml": '[package]\nname = "hello"\n\n'
        f"[dependencies]\n{dependencies}\n"
        f"[dev-dependencies]\n{dev_dependencies}",
        "include/hello/length.h": "#pragma once\n\n"
        "namespace hello {\nint Length();\n}\n",
        "src/length.cpp": '#include "hello/length.h"\n\n'
        "int hello::Length() { return 3; }\n",
        "src/main.cpp": _program(own),
        "src/length_test.cpp": _program(own + both + tested),
        "bench/speed.cpp": _program(own + both + measured),
    }.items():
        helpers.write(package, path, content)
    return package


def _compiled(package: pathlib.Path, command: str) -> list[str]:
    """Runs one of the commands, which must work.

    Returns:
        The names of the sources that it compiled, in order.
    """
    done = helpers.sacrist(*_COMMANDS[command], cwd=package)
    assert done.returncode == 0, done.stderr
    return sorted(
        line.rpartition("/")[2].removesuffix(".o")
        for line in done.stderr.splitlines()
        if line.startswith("[") and " Building " in line
    )


def _commands(package: pathlib.Path) -> dict[str, str]:
    """Returns the command that clangd has for each source, by its name."""
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return {
        pathlib.Path(each["file"]).name: each["command"] for each in commands
    }


@pytest.mark.parametrize("order", list(itertools.permutations(_COMMANDS)))
@pytest.mark.parametrize(
    "dev_dependencies", ["", _BOTH, _BOTH + _TESTED + _MEASURED]
)
def test_the_three_commands_share_what_they_compile(
    tmp_path: pathlib.Path, dev_dependencies: str, order: tuple[str, ...]
) -> None:
    package = _new_package(tmp_path, "", dev_dependencies)
    own = {
        "build": ["main.cpp"],
        "test": ["length_test.cpp"],
        "bench": ["speed.cpp"],
    }

    first, *others = order
    assert _compiled(package, first) == sorted(["length.cpp", *own[first]])
    for command in others:
        assert _compiled(package, command) == own[command], command

    release = package / "build" / "release"
    files = [release / name for name in ("hello", "hello.test", "speed.bench")]
    written = [file.stat().st_mtime_ns for file in files]
    for command in (*order, *reversed(order)):
        assert _compiled(package, command) == [], command
        # Nor was one of them deleted and linked again.
        assert [file.stat().st_mtime_ns for file in files] == written, command
        assert sorted(_commands(package)) == [
            "length.cpp",
            "length_test.cpp",
            "main.cpp",
            "speed.cpp",
        ]


@pytest.mark.parametrize("command", ["test", "bench"])
def test_a_command_builds_only_the_dev_dependencies_for_it(
    tmp_path: pathlib.Path, command: str
) -> None:
    package = _new_package(tmp_path, "", _BOTH + _TESTED + _MEASURED)

    _compiled(package, command)

    built = sorted(
        path.name.rpartition("-")[0]
        for path in (helpers.home() / "build").glob("*")
    )
    assert built == ["both", "tested" if command == "test" else "measured"]


def test_no_library_finds_what_is_for_something_else(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        'used = { git = "../used", branch = "main" }\n',
        _BOTH + _TESTED + _MEASURED,
    )
    for command in _COMMANDS:
        _compiled(package, command)

    # Has CMake run again, when it knows where each of them is.
    helpers.write(package, "src/other.cpp", "int other = 0;\n")
    for command in _COMMANDS:
        assert "length.cpp" not in _compiled(package, command), command
        found = {
            source: sorted(
                word.removeprefix("-D")
                for word in line.split()
                if "_FOUND_" in word or "SET_BY_" in word
            )
            for source, line in _commands(package).items()
        }
        assert found["length.cpp"] == ["SET_BY_used"], command
        assert found["main.cpp"] == ["SET_BY_used"], command
        assert "SET_BY_tested" in found["length_test.cpp"]
        assert "SET_BY_measured" in found["speed.cpp"]
        assert "measured" not in " ".join(found["length_test.cpp"]), command
        assert "tested" not in " ".join(found["speed.cpp"]), command


@pytest.mark.parametrize(
    "sources",
    [["src/c_test.c"], ["bench/c.c"], ["src/c_test.c", "bench/c.c"]],
)
def test_c_in_the_tests_or_the_benchmarks_has_nothing_built_again(
    tmp_path: pathlib.Path, sources: list[str]
) -> None:
    package = tmp_path / "hello"
    helpers.write(package, "sacrist.toml", '[package]\nname = "hello"\n')
    helpers.write(package, "src/main.cpp", "int main() { return 0; }\n")
    for source in sources:
        helpers.write(package, source, "int main(void) { return 0; }\n")

    compiled = [_compiled(package, command) for command in _COMMANDS]

    assert compiled == [
        ["main.cpp"],
        ["c_test.c"] if "src/c_test.c" in sources else [],
        ["c.c"] if "bench/c.c" in sources else [],
    ]
    # What `test` and `bench` refuse does not matter to the others.
    helpers.write(package, "src/a$b_test.c", "#error not built\n")
    helpers.write(package, "bench/1.c", "#error not built\n")
    assert _compiled(package, "build") == []
