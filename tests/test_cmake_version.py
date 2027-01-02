"""End-to-end tests of the oldest CMake that sacrist accepts.

`test_toolchain.py` has the check of the version. Here is what the version
means for what is built: the generated projects ask for it, and recipes and
libraries still get the policies that they had before.
"""

import os
import pathlib
import re

import helpers
import pytest

_LIBRARY = 'shapes = { git = "../shapes", branch = "main" }'

_MAIN = """\
#include <iostream>

int Sides();

int main() {
  std::cout << Sides() << "\\n";
  return 0;
}
"""


def _new_package(tmp_path: pathlib.Path, recipe: str) -> pathlib.Path:
    """Creates a package with a library that it builds with a recipe.

    Args:
        tmp_path: The directory to create both in.
        recipe: The recipe.

    Returns:
        The root of the package.
    """
    helpers.commit(
        tmp_path / "shapes", {"sides.cpp": "int Sides() { return 4; }\n"}
    )
    package = helpers.new_package(tmp_path, _LIBRARY)
    helpers.write_main(package, _MAIN)
    helpers.write(package, "cmake/shapes.cmake", recipe)
    return package


@pytest.mark.parametrize("command", ["build", "run", "test", "bench"])
def test_an_older_cmake_is_an_error_in_every_command_that_builds(
    tmp_path: pathlib.Path, command: str
) -> None:
    package = _new_package(
        tmp_path, "add_library(shapes ${shapes_SOURCE_DIR}/sides.cpp)\n"
    )
    for directory in ("tests", "bench"):
        helpers.write(package, f"{directory}/some.cpp", _MAIN)
    programs = tmp_path / "programs"
    programs.mkdir()
    old = helpers.script(programs / "cmake", "echo 'cmake version 4.2.2'")
    path = f"{programs}{os.pathsep}{os.environ['PATH']}"

    ran = helpers.sacrist(
        command, cwd=package, env={**os.environ, "PATH": path}
    )

    assert ran.returncode == 1
    assert ran.stdout == ""
    assert ran.stderr == (
        "error: the toolchain cannot build:\n"
        "  CMake 4.2.2 is too old: sacrist needs CMake 4.2.3 or later "
        f"(found `{old}`)\n"
    )
    assert not (package / "build").exists()


def test_the_generated_projects_ask_for_the_oldest_cmake_that_is_accepted(
    tmp_path: pathlib.Path,
) -> None:
    # The project of the recipe reads the recipe, and that of the package
    # reads the config file.
    says = "message(STATUS {}=${{CMAKE_MINIMUM_REQUIRED_VERSION}})\n"
    package = _new_package(
        tmp_path,
        f"""\
add_library(shapes ${{shapes_SOURCE_DIR}}/sides.cpp)
{says.format("recipe")}
file(WRITE ${{shapes_PACKAGE_DIR}}/shapes-config.cmake [[
{says.format("package")}
include(${{CMAKE_CURRENT_LIST_DIR}}/shapes-targets.cmake)
]])
""",
    )

    built = helpers.sacrist("build", "--verbose", cwd=package)

    assert built.returncode == 0, built.stderr
    asked = set(re.findall(r"^-- (\w+=[\d.]+)$", built.stderr, re.MULTILINE))
    assert asked == {"recipe=4.2.3", "package=4.2.3"}


def test_recipes_and_config_files_keep_the_policies_that_they_had(
    tmp_path: pathlib.Path,
) -> None:
    # Both use what CMake only accepts with the policies of an older version.
    package = _new_package(
        tmp_path,
        "add_library(shapes ${shapes_SOURCE_DIR}/sides.cpp)\n"
        "add_custom_command(TARGET shapes COMMAND ${CMAKE_COMMAND} -E true)\n",
    )
    helpers.commit(
        tmp_path / "colors",
        {
            "colors.cpp": "int Colors() { return 3; }\n",
            "colors-config.cmake": "exec_program(true)\n"
            "include(${CMAKE_CURRENT_LIST_DIR}/colors-targets.cmake)\n",
            # The version that a library asks for is not that of its config
            # file, which is read in the project of the package.
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.5)\n"
            "project(colors CXX)\n"
            "add_library(colors colors.cpp)\n"
            "install(TARGETS colors EXPORT colors DESTINATION lib)\n"
            "install(EXPORT colors FILE colors-targets.cmake\n"
            "  NAMESPACE colors:: DESTINATION lib/cmake/colors)\n"
            "install(FILES colors-config.cmake\n"
            "  DESTINATION lib/cmake/colors)\n",
        },
    )
    helpers.set_dependencies(
        package,
        f'{_LIBRARY}\ncolors = {{ git = "../colors", branch = "main" }}',
    )
    helpers.write_main(
        package,
        _MAIN.replace("int Sides();", "int Colors();\nint Sides();").replace(
            "Sides() <<", "Sides() + Colors() <<"
        ),
    )

    assert helpers.run(package) == "7\n"
