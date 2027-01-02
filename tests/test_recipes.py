"""End-to-end tests of the recipes, for libraries without a CMake package.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import os
import pathlib
import shutil
import subprocess
import sys

import helpers
import pytest

# A library of a single header, as those of stb are, with no CMake at all.
_STB_H = """\
#pragma once

inline int Twice(int value) { return 2 * value; }
"""

_STB = 'stb = { git = "../stb", branch = "main" }'

_STB_RECIPE = """\
add_library(stb INTERFACE)
target_include_directories(stb SYSTEM INTERFACE ${stb_SOURCE_DIR})
add_library(stb::stb ALIAS stb)
"""

_STB_MAIN = """\
#include <iostream>

#include "stb.h"

int main() {
  std::cout << Twice(21) << "\\n";
  return 0;
}
"""


def _stb(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates the repository of the library of a single header.

    Returns:
        Its root.
    """
    helpers.commit(tmp_path / "stb", {"stb.h": _STB_H})
    return tmp_path / "stb"


def _new_package(
    tmp_path: pathlib.Path,
    dependencies: str,
    main: str,
    files: dict[str, str],
    name: str = "hello",
    preset: str = "default",
) -> pathlib.Path:
    """Creates a package with recipes.

    Args:
        tmp_path: The directory to create the package in.
        dependencies: What `[dependencies]` holds.
        main: The source of its program.
        files: The content of each file of the recipes, by its path from
            `cmake/`.
        name: The name of the package.
        preset: The preset of the package.

    Returns:
        The root of the package.
    """
    package = helpers.new_package(tmp_path, dependencies, name, preset)
    helpers.write_main(package, main)
    for path, content in files.items():
        helpers.write(package, f"cmake/{path}", content)
    return package


def test_a_library_without_cmake_is_built_with_a_recipe(
    tmp_path: pathlib.Path,
) -> None:
    _stb(tmp_path)
    package = _new_package(
        tmp_path, _STB, _STB_MAIN, {"stb.cmake": _STB_RECIPE}
    )

    assert helpers.run(package) == "42\n"


# A library with sources and no CMake, whose targets have a prefix. One of them
# needs a file that only the package has, and a header that is generated.
_SHAPES = 'shapes = {{ git = "../shapes", branch = "main", targets = {} }}'

_SHAPES_RECIPE = """\
add_custom_command(OUTPUT ${CMAKE_BINARY_DIR}/generated/side.h
  COMMAND ${CMAKE_CURRENT_LIST_DIR}/shapes/generate.sh
    ${CMAKE_BINARY_DIR}/generated/side.h)
add_library(shapes_square ${shapes_SOURCE_DIR}/square.cpp
  ${CMAKE_BINARY_DIR}/generated/side.h)
target_include_directories(shapes_square
  PRIVATE ${CMAKE_BINARY_DIR}/generated)
add_library(shapes_cube OBJECT ${CMAKE_CURRENT_LIST_DIR}/shapes/cube.cpp)
target_link_libraries(shapes_cube PUBLIC shapes_square)
add_library(shapes_shapes_macros INTERFACE)
add_library(shapes_plugin MODULE ${shapes_SOURCE_DIR}/square.cpp)
add_executable(shapes_tool ${shapes_SOURCE_DIR}/broken.cpp)

sacrist_list_targets(targets)
if(NOT targets STREQUAL "shapes_square;shapes_cube;shapes_shapes_macros")
  message(FATAL_ERROR "the targets are ${targets}")
endif()
foreach(target IN LISTS targets)
  string(REGEX REPLACE "^shapes_(.*)" "\\\\1" name ${target})
  set_target_properties(${target} PROPERTIES EXPORT_NAME ${name})
endforeach()
"""

_SHAPES_MAIN = """\
#include <iostream>

int Square();
int Cube();

int main() {
  std::cout << Square() << " " << Cube() << "\\n";
  return 0;
}
"""


def _shapes(tmp_path: pathlib.Path) -> None:
    """Creates the repository of the library with sources."""
    helpers.commit(
        tmp_path / "shapes",
        {
            "square.cpp": '#include "side.h"\n'
            "int Square() { return SIDE * SIDE; }\n",
            "broken.cpp": "#error not for here\n",
        },
    )


def _shapes_package(tmp_path: pathlib.Path, targets: str) -> pathlib.Path:
    """Creates a package that uses the library with sources.

    Args:
        tmp_path: The directory to create the package in.
        targets: The value of `targets`.

    Returns:
        The root of the package.
    """
    package = _new_package(
        tmp_path,
        _SHAPES.format(targets),
        _SHAPES_MAIN,
        {
            "shapes.cmake": _SHAPES_RECIPE,
            "shapes/cube.cpp": "int Square();\n"
            "int Cube() { return 3 * Square(); }\n",
        },
    )
    helpers.script(
        package / "cmake" / "shapes" / "generate.sh",
        'echo "#define SIDE 3" > "$1"',
    )
    return package


def test_a_recipe_names_its_targets_and_uses_files_of_its_own(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _shapes_package(tmp_path, '["shapes::cube"]')

    assert helpers.run(package) == "9 27\n"


def test_the_targets_of_a_recipe_are_listed_when_one_is_missing(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _shapes_package(tmp_path, '["shapes::shapes_cube"]')
    error = (
        "dependency shapes: the library exports no target to link named "
        '"shapes::shapes_cube" (available: "shapes::cube", '
        '"shapes::shapes_macros", "shapes::square")'
    )

    for _ in range(2):
        assert helpers.errors(package) == [error]


@pytest.mark.parametrize("preset", ["default", "strict"])
@pytest.mark.parametrize(
    ("name", "config"),
    [
        ("stb", "stb-config.cmake"),
        ("stb", "stbConfig.cmake"),
        ("STB", "stb-config.cmake"),
        ("STB", "STBConfig.cmake"),
        # find_package does not look for this one.
        ("STB", "STB-config.cmake"),
    ],
)
def test_a_recipe_writes_its_own_config_file(
    tmp_path: pathlib.Path, name: str, config: str, preset: str
) -> None:
    _stb(tmp_path)
    recipe = f"""\
find_package(Threads REQUIRED)
add_library({name} INTERFACE)
target_include_directories({name} INTERFACE ${{{name}_SOURCE_DIR}})
target_link_libraries({name} INTERFACE Threads::Threads)
configure_file(${{CMAKE_CURRENT_LIST_DIR}}/{name}/config.cmake.in
  ${{{name}_PACKAGE_DIR}}/{config} @ONLY)
"""
    config_file = f"""\
include(CMakeFindDependencyMacro)
find_dependency(Threads)
include(${{CMAKE_CURRENT_LIST_DIR}}/{name}-targets.cmake)
add_library(another::name ALIAS {name}::{name})
"""
    package = _new_package(
        tmp_path,
        _STB.replace("stb =", f"{name} =").replace(
            " }", ', targets = ["another::name"] }'
        ),
        _STB_MAIN,
        {f"{name}.cmake": recipe, f"{name}/config.cmake.in": config_file},
        preset=preset,
    )

    assert helpers.run(package) == "42\n"


def test_a_recipe_without_targets_writes_the_config_file(
    tmp_path: pathlib.Path,
) -> None:
    _stb(tmp_path)
    recipe = """\
file(WRITE ${stb_PACKAGE_DIR}/stb-config.cmake "
add_library(stb::stb INTERFACE IMPORTED)
target_include_directories(stb::stb INTERFACE [[${stb_SOURCE_DIR}]])
")
"""
    package = _new_package(tmp_path, _STB, _STB_MAIN, {"stb.cmake": recipe})

    assert helpers.run(package) == "42\n"


_GREET = 'greet = { git = "../greet", tag = "v1" }'


def test_a_recipe_wins_over_the_cmake_package_of_the_library(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _GREET)
    helpers.write_main(
        package,
        """\
#include <iostream>

#include "greet/greet.h"

#ifndef BY
#define BY "itself"
#endif

int main() {
  std::cout << greet::Greeting() << " by " << BY << "\\n";
  return 0;
}
""",
    )
    assert helpers.run(package) == "one by itself\n"

    # The recipe takes the targets of the library, which still installs them.
    recipe = package / "cmake" / "greet.cmake"
    helpers.write(
        package,
        "cmake/greet.cmake",
        "add_subdirectory(${greet_SOURCE_DIR} upstream)\n"
        'target_compile_definitions(greet PUBLIC BY="recipe")\n',
    )
    assert helpers.run(package) == "one by recipe\n"

    recipe.unlink()
    assert helpers.run(package) == "one by itself\n"


@pytest.mark.parametrize(
    "package_file",
    [
        # Written once the recipe is over.
        (
            "install(TARGETS ex_core EXPORT exTargets)\n"
            "export(EXPORT exTargets NAMESPACE ex::\n"
            "  FILE ${CMAKE_BINARY_DIR}/exConfig.cmake)\n"
        ),
        'file(WRITE ${CMAKE_BINARY_DIR}/exConfig.cmake "# Empty.")\n',
    ],
    ids=["generated", "configured"],
)
@pytest.mark.parametrize("own_config", [False, True])
def test_what_a_library_writes_in_the_build_directory_does_not_count(
    tmp_path: pathlib.Path, package_file: str, own_config: bool
) -> None:
    helpers.commit(
        tmp_path / "ex",
        {
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.25)\n"
            "project(ex LANGUAGES CXX)\n"
            "add_library(ex_core core.cpp)\n" + package_file,
            "core.cpp": "int Core() { return 7; }\n",
        },
    )
    recipe = (
        "add_subdirectory(${ex_SOURCE_DIR} upstream)\n"
        "add_library(ex INTERFACE)\n"
        "target_link_libraries(ex INTERFACE ex_core)\n"
    )
    expected = "7\n"
    if own_config:
        recipe += (
            "file(WRITE ${ex_PACKAGE_DIR}/ex-config.cmake [[\n"
            "include(${CMAKE_CURRENT_LIST_DIR}/ex-targets.cmake)\n"
            "target_compile_definitions(ex::ex INTERFACE OWN)\n"
            "]])\n"
        )
        expected = "own 7\n"
    package = _new_package(
        tmp_path,
        'ex = { git = "../ex", branch = "main" }',
        """\
#include <iostream>

int Core();

int main() {
#ifdef OWN
  std::cout << "own ";
#endif
  std::cout << Core() << "\\n";
  return 0;
}
""",
        {"ex.cmake": recipe},
    )

    assert helpers.run(package) == expected


def _build(package: pathlib.Path, *options: str) -> str:
    """Builds a package, which must work.

    Returns:
        What stderr got.
    """
    built = helpers.sacrist("build", *options, cwd=package)
    assert built.returncode == 0, built.stderr
    return built.stderr


def _entries() -> int:
    """Returns how many builds of libraries the cache has."""
    return len(list((helpers.home() / "build").iterdir()))


def test_a_change_in_a_recipe_builds_the_library_again(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _shapes_package(tmp_path, '["shapes::cube"]')
    files = package / "cmake" / "shapes"
    assert helpers.run(package) == "9 27\n"
    assert _build(package) == "ninja: no work to do.\n"

    helpers.script(files / "generate.sh", 'echo "#define SIDE 2" > "$1"')
    assert helpers.run(package) == "4 12\n"
    assert _entries() == 2

    (package / "cmake" / "shapes.cmake").write_text(
        _SHAPES_RECIPE.replace("square.cpp\n", "square.cpp # Nothing new.\n"),
        encoding="utf-8",
    )
    assert "building shapes\n" in _build(package)
    assert _entries() == 3

    # A file that the recipe does not read: nothing tells sacrist that.
    helpers.write(files, "notes/one.txt", "")
    assert "building shapes\n" in _build(package)
    (files / "notes" / "one.txt").rename(files / "notes" / "two.txt")
    assert "building shapes\n" in _build(package)
    (files / "notes" / "two.txt").chmod(0o755)
    assert "building shapes\n" in _build(package)
    assert _entries() == 6

    # What was there before is still there.
    shutil.rmtree(files / "notes")
    assert "reusing the build of shapes\n" in _build(package)

    # These are of no library of the package.
    helpers.write(package, "cmake/other.cmake", "")
    helpers.write(package, "cmake/other/shapes.cmake", "")
    assert _build(package) == "ninja: no work to do.\n"
    assert _entries() == 6


def test_a_second_project_reuses_an_installed_library_and_a_recipe(
    tmp_path: pathlib.Path,
) -> None:
    # In the place of fmt and of stb.
    helpers.greet(tmp_path)
    _stb(tmp_path)
    main = (
        _STB_MAIN.replace("int main", '#include "greet/greet.h"\n\nint main')
        # Code that only the recipe has.
        .replace("Twice(21)", 'greet::Greeting() << " " << Twice(VALUE)')
    )
    files = {
        "stb.cmake": _STB_RECIPE + "target_include_directories(stb INTERFACE\n"
        "  ${CMAKE_CURRENT_LIST_DIR}/stb)\n"
        "target_compile_options(stb INTERFACE -include value.h)\n",
        "stb/value.h": "#define VALUE 4\n",
    }
    dependencies = f"{_GREET}\n{_STB}"
    first = _new_package(tmp_path, dependencies, main, files, "first")
    second = _new_package(tmp_path, dependencies, main, files, "second")
    printed = _build(first)
    assert "building greet\n" in printed
    assert "building stb\n" in printed

    printed = _build(second)

    assert "building" not in printed
    assert "reusing the build of greet\n" in printed
    assert "reusing the build of stb\n" in printed
    assert _entries() == 2
    # Nothing that the second one uses is in the first one.
    shutil.rmtree(first)
    shutil.rmtree(second / "build")
    assert helpers.run(second) == "one 8\n"


def test_what_a_recipe_writes_to_the_sources_reaches_no_other_build(
    tmp_path: pathlib.Path,
) -> None:
    _stb(tmp_path)
    recipe = (
        "if(CMAKE_PROJECT_NAME STREQUAL stb)\n"
        '  message(FATAL_ERROR "stb_SOURCE_DIR is that of the project")\n'
        "endif()\n"
        "file(GLOB written ${stb_SOURCE_DIR}/written.txt)\n"
        "if(written)\n"
        '  message(FATAL_ERROR "${written} is there")\n'
        "endif()\n"
        "file(WRITE ${stb_SOURCE_DIR}/written.txt once)\n"
    )
    package = _new_package(
        tmp_path, _STB, _STB_MAIN, {"stb.cmake": recipe + _STB_RECIPE}
    )
    _build(package)

    _build(package, "--release")

    assert _entries() == 2


def test_a_recipe_is_built_as_any_other_library(
    tmp_path: pathlib.Path,
) -> None:
    # What the compiler says of each library has to be the same.
    probe = (
        "#include <version>\n"
        "const char* Probe() {\n"
        '  return __FILE_NAME__ " "\n'
        "#ifdef __OPTIMIZE__\n"
        '    "optimized "\n'
        "#endif\n"
        "#ifdef NDEBUG\n"
        '    "no asserts "\n'
        "#endif\n"
        "#ifdef _GLIBCXX_DEBUG\n"
        '    "debug mode "\n'
        "#endif\n"
        "#ifdef __PIC__\n"
        '    "pic "\n'
        "#endif\n"
        "#ifdef __STRICT_ANSI__\n"
        '    "no extensions "\n'
        "#endif\n"
        "#if __cplusplus == 202002L\n"
        '    "20";\n'
        "#else\n"
        '    "another standard";\n'
        "#endif\n"
        "}\n"
    )
    cmakelists = (
        "cmake_minimum_required(VERSION 3.25)\n"
        "project(installed)\n"
        "add_library(installed probe.cpp)\n"
        "install(TARGETS installed EXPORT installed-config)\n"
        "install(EXPORT installed-config NAMESPACE installed::\n"
        "  DESTINATION lib/cmake/installed)\n"
    )
    helpers.commit(
        tmp_path / "installed",
        {
            "CMakeLists.txt": cmakelists,
            "probe.cpp": probe.replace("Probe", "Installed"),
        },
    )
    helpers.commit(
        tmp_path / "recipe", {"probe.cpp": probe.replace("Probe", "Recipe")}
    )
    package = _new_package(
        tmp_path,
        'installed = { git = "../installed", branch = "main" }\n'
        'recipe = { git = "../recipe", branch = "main" }',
        """\
#include <iostream>

const char* Installed();
const char* Recipe();

int main() {
  std::cout << Installed() << "\\n" << Recipe() << "\\n";
  return 0;
}
""",
        {"recipe.cmake": "add_library(recipe ${recipe_SOURCE_DIR}/probe.cpp)"},
    )
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")
    assert "cxx = 23" in text
    manifest.write_text(text.replace("cxx = 23", "cxx = 20"), encoding="utf-8")

    for options, expected in (
        ([], ""),
        (["--release"], "optimized no asserts "),
    ):
        ran = helpers.sacrist("run", *options, cwd=package)
        installed, recipe = ran.stdout.splitlines()
        assert installed == recipe
        assert recipe.startswith(f"probe.cpp {expected}")
        assert recipe.endswith("pic no extensions 20")


def test_a_mistake_in_a_recipe_is_reported(tmp_path: pathlib.Path) -> None:
    _stb(tmp_path)
    package = _new_package(
        tmp_path, _STB, _STB_MAIN, {"stb.cmake": "# Nothing yet.\n"}
    )
    nothing = (
        "dependency stb: the recipe cmake/stb.cmake defines no library that "
        "can be exported, and writes no stb-config.cmake in stb_PACKAGE_DIR"
    )
    # The library is built the second time, and the error is the same.
    assert helpers.errors(package) == [nothing]
    assert helpers.errors(package) == [nothing]

    recipe = package / "cmake" / "stb.cmake"
    recipe.write_text('message(FATAL_ERROR "not today")\n', encoding="utf-8")
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 1
    assert "not today" in built.stderr
    assert built.stderr.endswith(
        "\nerror: dependency stb: CMake could not configure the library with "
        "the recipe cmake/stb.cmake\n"
    )

    recipe.write_text(
        "file(WRITE ${CMAKE_BINARY_DIR}/stb.cpp [[#error not today]])\n"
        "add_library(stb ${CMAKE_BINARY_DIR}/stb.cpp)\n",
        encoding="utf-8",
    )
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 1
    assert "not today" in built.stderr
    assert built.stderr.endswith(
        "\nerror: dependency stb: the build of the library failed\n"
    )

    recipe.unlink()
    recipe.symlink_to("gone.cmake")
    assert helpers.errors(package) == [
        "could not read cmake/stb.cmake: No such file or directory"
    ]


@pytest.mark.parametrize("library", ["INTERFACE IMPORTED", "MODULE"])
def test_a_recipe_with_nothing_to_export_is_reported(
    tmp_path: pathlib.Path, library: str
) -> None:
    helpers.commit(tmp_path / "stb", {"stb.cpp": ""})
    source = "${stb_SOURCE_DIR}/stb.cpp" if library == "MODULE" else ""
    package = _new_package(
        tmp_path,
        _STB,
        _STB_MAIN,
        {"stb.cmake": f"add_library(stb {library} {source})\n"},
    )

    assert helpers.errors(package) == [
        (
            "dependency stb: the recipe cmake/stb.cmake defines no library "
            "that can be exported, and writes no stb-config.cmake in "
            "stb_PACKAGE_DIR"
        )
    ]


def test_only_the_directory_of_the_package_of_a_recipe_is_searched(
    tmp_path: pathlib.Path,
) -> None:
    _stb(tmp_path)
    package = _new_package(
        tmp_path,
        _STB,
        _STB_MAIN,
        {
            "stb.cmake": _STB_RECIPE
            + "file(WRITE ${stb_PACKAGE_DIR}/extra/stb-config.cmake\n"
            '  "message(FATAL_ERROR wrong)")\n'
        },
    )

    assert helpers.run(package) == "42\n"


def test_two_targets_with_the_same_name_are_reported(
    tmp_path: pathlib.Path,
) -> None:
    _stb(tmp_path)
    package = _new_package(
        tmp_path,
        _STB,
        _STB_MAIN,
        {
            "stb.cmake": _STB_RECIPE
            + "add_library(image INTERFACE)\n"
            + "set_target_properties(image PROPERTIES EXPORT_NAME stb)\n"
        },
    )

    # A library that could not be configured is not kept.
    for _ in range(2):
        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 1
        said = " ".join(built.stderr.split())
        assert "stb and image would both be exported as stb::stb" in said
        assert built.stderr.endswith(
            "\nerror: dependency stb: CMake could not configure the library "
            "with the recipe cmake/stb.cmake\n"
        )


def test_what_an_editor_leaves_beside_a_recipe_does_not_count(
    tmp_path: pathlib.Path,
) -> None:
    _stb(tmp_path)
    recipe = (
        "file(GLOB_RECURSE files RELATIVE ${CMAKE_CURRENT_LIST_DIR}/stb\n"
        "  ${CMAKE_CURRENT_LIST_DIR}/stb/*)\n"
        'if(NOT files STREQUAL "parts/one.h")\n'
        '  message(FATAL_ERROR "the files are ${files}")\n'
        "endif()\n"
    )
    package = _new_package(
        tmp_path,
        _STB,
        _STB_MAIN,
        {"stb.cmake": recipe + _STB_RECIPE, "stb/parts/one.h": ""},
    )
    _build(package)
    files = package / "cmake" / "stb"

    for path in (
        ".one.h.swp",
        "parts/one.h~",
        "parts/.cache/index",
        "__pycache__/generate.pyc",
    ):
        helpers.write(files, path, "")
    # The lock of Emacs.
    (files / "parts" / ".#one.h").symlink_to("user@host.1234:5678")

    assert _build(package) == "ninja: no work to do.\n"
    assert _entries() == 1
    # Nor are they in the copy of a new build.
    _build(package, "--release")


@pytest.mark.parametrize("path", ["stb.cmake", "stb/parts/pipe"])
def test_a_recipe_with_something_that_is_not_a_file_is_reported(
    tmp_path: pathlib.Path, path: str
) -> None:
    _stb(tmp_path)
    package = _new_package(
        tmp_path, _STB, _STB_MAIN, {"stb.cmake": _STB_RECIPE}
    )
    pipe = package / "cmake" / path
    pipe.unlink(missing_ok=True)
    pipe.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(pipe)

    # Whoever reads a pipe waits for someone to write to it.
    built = subprocess.run(
        [sys.executable, "-m", "sacrist", "build"],
        cwd=package,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert built.returncode == 1
    assert built.stderr.endswith(f"error: {pipe} is not a regular file\n")
