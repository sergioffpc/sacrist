"""End-to-end tests of the targets of a dependency that a package links.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import pathlib

import helpers
import pytest

# A library with two targets, none of them named after it. Whoever links one
# gets its macro.
_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.25)
project(shapes LANGUAGES CXX)
add_library(circle circle.cpp)
target_compile_definitions(circle INTERFACE CIRCLE)
add_library(square square.cpp)
target_compile_definitions(square INTERFACE SQUARE)
install(TARGETS circle square EXPORT shapes-targets)
install(EXPORT shapes-targets
  FILE shapes-config.cmake
  NAMESPACE shapes::
  DESTINATION lib/cmake/shapes)
"""

# Prints which of the targets are linked, and calls what is in them.
_MAIN = """\
#include <iostream>

int Circle();
int Square();

int main() {
#ifdef CIRCLE
  std::cout << "circle " << Circle() << "\\n";
#endif
#ifdef SQUARE
  std::cout << "square " << Square() << "\\n";
#endif
  return 0;
}
"""


def _shapes(tmp_path: pathlib.Path) -> None:
    """Creates the repository of the library with two targets."""
    helpers.commit(
        tmp_path / "shapes",
        {
            "CMakeLists.txt": _CMAKELISTS,
            "circle.cpp": "int Circle() { return 1; }\n",
            "square.cpp": "int Square() { return 4; }\n",
        },
    )


def _new_package(
    tmp_path: pathlib.Path, targets: str | None, preset: str = "default"
) -> pathlib.Path:
    """Creates a package that prints which targets of `shapes` it links.

    Args:
        tmp_path: The directory with the repository, where the package goes.
        targets: The value of `targets`, or None to leave it out.
        preset: The preset of the package.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", "--preset", preset, "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    helpers.write_main(package, _MAIN)
    _set_targets(package, targets)
    return package


def _set_targets(package: pathlib.Path, targets: str | None) -> None:
    """Sets the `targets` of the dependency of a package, or removes them."""
    chosen = "" if targets is None else f", targets = {targets}"
    helpers.set_dependencies(
        package, f'shapes = {{ git = "../shapes", branch = "main"{chosen} }}'
    )


def test_the_targets_to_link_are_chosen(tmp_path: pathlib.Path) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, '["shapes::square"]')

    assert helpers.run(package) == "square 4\n"

    _set_targets(package, '["shapes::square", "shapes::circle"]')
    assert helpers.run(package) == "circle 1\nsquare 4\n"


_ACCEPTED = "an array of the names of CMake targets, with at least one"


@pytest.mark.parametrize(
    ("targets", "error"),
    [
        ("[]", f"is [], but must be {_ACCEPTED}"),
        (
            '"shapes::circle"',
            f'is "shapes::circle", but must be {_ACCEPTED}',
        ),
        (
            '["shapes::circle", 1]',
            f'is ["shapes::circle", 1], but must be {_ACCEPTED}',
        ),
        (
            '["shapes::circle", "shapes::square", "shapes::circle"]',
            'has "shapes::circle" more than once',
        ),
        *(
            (
                f'["shapes::circle", "{name}"]',
                (
                    f'has "{name}", but must have the names of CMake targets, '
                    'such as "fmt::fmt-header-only"'
                ),
            )
            for name in (
                "",
                "shapes circle",
                "shapes;circle",
                "-lshapes",
                "-Wl,--wrap=main",
                "/usr/lib/libshapes.a",
                "$<TARGET_NAME:circle>",
                "${CMAKE_COMMAND}",
                "circle) message(FATAL_ERROR injected",
                "circle # shapes",
                "circle\\n",
                "c\u00edrculo",
            )
        ),
    ],
)
def test_a_mistake_in_the_targets_is_reported(
    tmp_path: pathlib.Path, targets: str, error: str
) -> None:
    package = _new_package(tmp_path, targets)

    assert helpers.errors(package) == [
        f"sacrist.toml: [dependencies.shapes]: targets {error}"
    ]


def _error(package: pathlib.Path) -> str:
    """Builds a package, which must fail.

    Returns:
        All that sacrist says.
    """
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 1, built.stderr
    return built.stderr


def test_a_target_that_is_not_exported_lists_those_that_are(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, '["shapes::circle", "shapes::cone"]')
    error = (
        "error: dependency shapes: the library exports no target to link named "
        '"shapes::cone" (available: "shapes::circle", "shapes::square")\n'
    )
    assert _error(package) == f"cloning shapes\nbuilding shapes\n{error}"
    assert _error(package) == error

    _set_targets(package, '["shapes::circle"]')
    assert helpers.run(package) == "circle 1\n"

    # Without `::`, CMake would take it for a library of the machine.
    _set_targets(package, '["square", "shapes::circle", "circle"]')
    for _ in range(2):
        assert _error(package) == error.replace(
            '"shapes::cone"', '"square" or "circle"'
        )

    _set_targets(package, '["shapes::circle"]')
    assert helpers.run(package) == "circle 1\n"


def test_a_library_without_the_default_target_lists_those_to_choose_from(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, None)

    assert helpers.errors(package) == [
        (
            "dependency shapes: the library exports no target to link named "
            '"shapes::shapes": choose those to link with targets (available: '
            '"shapes::circle", "shapes::square")'
        )
    ]


def _configured(
    tmp_path: pathlib.Path, files: dict[str, str], name: str = "shapes"
) -> None:
    """Creates the repository of a library with a CMake package of its own.

    Args:
        tmp_path: The directory to create the repository in.
        files: The files of the CMake package and the headers of the
            library, by their names.
        name: The name of the library.
    """
    helpers.commit(
        tmp_path / name,
        {
            "CMakeLists.txt": "cmake_minimum_required(VERSION 3.25)\n"
            f"project({name} LANGUAGES NONE)\n"
            f"install(DIRECTORY package/ DESTINATION lib/cmake/{name})\n",
            **{f"package/{path}": text for path, text in files.items()},
        },
    )


def _link(
    tmp_path: pathlib.Path, config: str, *names: str, preset: str = "default"
) -> None:
    """Checks that a package can be linked to targets of a library.

    Args:
        tmp_path: The directory for the library and the package.
        config: The config file of the CMake package of the library.
        *names: The targets, which are linked one at a time.
        preset: The preset of the package.
    """
    _configured(tmp_path, {"shapes-config.cmake": config})
    package = _new_package(tmp_path, None, preset)
    helpers.write_main(package, "int main() { return 0; }\n")
    for name in names:
        _set_targets(package, f'["{name}"]')
        assert helpers.run(package) == "", name


def test_only_what_can_be_linked_is_taken(tmp_path: pathlib.Path) -> None:
    _configured(
        tmp_path,
        {
            "shapes-config.cmake": """\
include(CMakeFindDependencyMacro)
find_dependency(Threads)
include(${CMAKE_CURRENT_LIST_DIR}/parts/more.cmake)
# add_library(shapes::comment INTERFACE IMPORTED)
if(FALSE)
  add_library(shapes::never INTERFACE IMPORTED)
endif()
""",
            "parts/more.cmake": """\
function(add_shape name)
  add_library(${name} ${ARGN})
endfunction()
add_shape(shapes::circle INTERFACE IMPORTED)
add_shape(shapes::plugin MODULE IMPORTED)
set(square shapes::square UNKNOWN IMPORTED "")
ADD_LIBRARY(${square})
add_library(shapes_plain INTERFACE)
add_library(shapes::alias ALIAS shapes_plain)
add_library(shapes::plugin_alias ALIAS shapes::plugin)
add_executable(shapes::tool IMPORTED)
add_executable(shapes::tool_alias ALIAS shapes::tool)
add_custom_target(shapes_docs)
""",
        },
    )
    package = _new_package(tmp_path, None)
    for name in (
        "shapes::cone",
        "shapes::plugin",
        "shapes::plugin_alias",
        "shapes::tool",
        "shapes::tool_alias",
        "shapes_docs",
    ):
        _set_targets(package, f'["{name}"]')
        assert helpers.errors(package) == [
            (
                "dependency shapes: the library exports no target to link "
                f'named "{name}" (available: "shapes::alias", '
                '"shapes::circle", "shapes::square", "shapes_plain")'
            )
        ]


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_target_is_linked_however_it_is_defined(
    tmp_path: pathlib.Path, preset: str
) -> None:
    _link(
        tmp_path,
        """\
include(CMakeFindDependencyMacro)
find_dependency(Threads)
function(add_shape)
  add_library(${ARGV})
endfunction()
add_shape(shapes::circle INTERFACE IMPORTED)
set(square shapes::square INTERFACE IMPORTED)
add_library(${square})
add_library(shapes_plain INTERFACE)
add_library(shapes::alias ALIAS shapes_plain)
add_executable(shapes::host IMPORTED)
set_target_properties(shapes::host PROPERTIES
  ENABLE_EXPORTS ON IMPORTED_LOCATION /bin/sh)
""",
        "shapes::circle",
        "shapes::square",
        "shapes_plain",
        "shapes::alias",
        "shapes::host",
        # The package of the library brings it from elsewhere.
        "Threads::Threads",
        preset=preset,
    )


def test_a_cmake_package_may_hold_a_link_to_nothing(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "shapes" / "package").mkdir(parents=True)
    helpers.git(tmp_path / "shapes", "init", "--initial-branch=main")
    (tmp_path / "shapes" / "package" / "old.cmake").symlink_to("gone.cmake")

    _link(
        tmp_path,
        "add_library(shapes::circle INTERFACE IMPORTED)\n",
        "shapes::circle",
    )


def test_a_target_may_come_from_an_earlier_dependency_and_not_a_later_one(
    tmp_path: pathlib.Path,
) -> None:
    # The package of one library defines the targets of the other.
    _configured(
        tmp_path,
        {
            "colors-config.cmake": "macro(add_color)\n"
            "  add_library(${ARGV} INTERFACE IMPORTED)\n"
            "endmacro()\n"
            "add_color(colors::red)\n"
        },
        name="colors",
    )
    _configured(
        tmp_path,
        {
            "shapes-config.cmake": "if(COMMAND add_color)\n"
            "  add_color(shapes::circle)\n"
            "endif()\n"
        },
    )
    package = _new_package(tmp_path, None)
    helpers.write_main(package, "int main() { return 0; }\n")
    colors = (
        'colors = { git = "../colors", branch = "main", '
        'targets = ["colors::red"] }'
    )
    shapes = 'shapes = { git = "../shapes", branch = "main", targets = ["%s"] }'

    helpers.set_dependencies(package, f"{colors}\n{shapes % 'shapes::circle'}")
    assert helpers.run(package) == ""

    helpers.set_dependencies(package, f"{shapes % 'colors::red'}\n{colors}")
    # There is no target in the package of the library that CMake ran.
    assert helpers.errors(package) == [
        (
            "dependency shapes: the library exports no target to link named "
            '"colors::red" (sacrist found none to list)'
        )
    ]


def test_the_headers_of_any_target_give_no_warnings(
    tmp_path: pathlib.Path,
) -> None:
    define = "add_library({} INTERFACE{})\n"
    include = (
        "target_include_directories({} INTERFACE\n"
        "  ${{CMAKE_CURRENT_LIST_DIR}}/include)\n"
    )
    _configured(
        tmp_path,
        {
            "shapes-config.cmake": define.format("shapes_plain", "")
            + include.format("shapes_plain")
            + "add_library(shapes::alias ALIAS shapes_plain)\n"
            + define.format("shapes::imported", " IMPORTED")
            + include.format("shapes::imported")
            # What the EXPORT_NO_SYSTEM and IMPORTED_NO_SYSTEM of a library
            # leave in its CMake package.
            + define.format("shapes::loud", " IMPORTED")
            + include.format("shapes::loud")
            + "set_target_properties(shapes::loud PROPERTIES\n"
            + "  SYSTEM OFF IMPORTED_NO_SYSTEM ON)\n"
            # One that is two directories below.
            + "add_subdirectory(${CMAKE_CURRENT_LIST_DIR}/one one)\n"
            + define.format("shapes::through", " IMPORTED")
            + "target_link_libraries(shapes::through\n"
            + "  INTERFACE shapes::loud shapes::alias)\n",
            "one/CMakeLists.txt": "add_subdirectory(two)\n",
            "one/two/CMakeLists.txt": define.format("shapes_below", "")
            + include.format("shapes_below").replace("/inc", "/../../inc"),
            # Any preset has a warning for it in the code of the package.
            "include/noisy.h": "inline int Noisy(long value) {\n"
            "  int unused;\n"
            "  return value;\n"
            "}\n",
        },
    )
    package = _new_package(tmp_path, None)
    helpers.write_main(
        package, '#include "noisy.h"\n\nint main() { return Noisy(0L); }\n'
    )

    for name in (
        "shapes_plain",
        "shapes::alias",
        "shapes::imported",
        "shapes::loud",
        "shapes::through",
        "shapes_below",
    ):
        _set_targets(package, f'["{name}"]')
        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 0, f"{name}: {built.stderr}"
        assert "noisy.h" not in built.stderr


def test_a_change_of_the_targets_does_not_build_the_library_again(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, '["shapes::circle"]')
    assert helpers.run(package) == "circle 1\n"

    _set_targets(package, '["shapes::square"]')
    built = helpers.sacrist("run", cwd=package)

    assert built.returncode == 0, built.stderr
    assert built.stdout == "square 4\n"
    assert "building shapes" not in built.stderr
    assert "circle.cpp" not in built.stderr
    assert len(list(helpers.home().glob("build/*"))) == 1


def test_cmake_only_runs_when_something_changed(
    tmp_path: pathlib.Path,
) -> None:
    runs = tmp_path / "runs"
    _configured(
        tmp_path,
        {
            "shapes-config.cmake": f'file(APPEND "{runs}" "x")\n'
            "add_library(shapes::circle INTERFACE IMPORTED)\n"
            "add_library(shapes::square INTERFACE IMPORTED)\n"
        },
    )
    package = _new_package(tmp_path, '["shapes::circle"]')
    helpers.write_main(package, "int main() { return 0; }\n")
    assert helpers.run(package) == ""
    assert runs.read_text(encoding="utf-8") == "x"

    again = helpers.sacrist("build", cwd=package)
    assert again.returncode == 0, again.stderr
    assert again.stderr == "ninja: no work to do.\n"
    assert runs.read_text(encoding="utf-8") == "x"

    _set_targets(package, '["shapes::square"]')
    assert helpers.run(package) == ""
    assert runs.read_text(encoding="utf-8") == "xx"


def test_the_targets_take_the_place_of_the_default_one(
    tmp_path: pathlib.Path,
) -> None:
    _configured(
        tmp_path,
        {
            "shapes-config.cmake": """\
foreach(target shapes circle)
  string(TOUPPER ${target} macro)
  add_library(shapes::${target} INTERFACE IMPORTED)
  target_compile_definitions(shapes::${target} INTERFACE ${macro})
endforeach()
""",
        },
    )
    package = _new_package(tmp_path, None)
    helpers.write_main(
        package,
        "#if defined(SHAPES) == defined(CIRCLE)\n"
        "#error only one of the targets should be linked\n"
        "#endif\n"
        "#include <iostream>\n\n"
        "int main() {\n"
        "#ifdef SHAPES\n"
        '  std::cout << "default\\n";\n'
        "#else\n"
        '  std::cout << "chosen\\n";\n'
        "#endif\n"
        "  return 0;\n"
        "}\n",
    )

    assert helpers.run(package) == "default\n"

    _set_targets(package, '["shapes::circle"]')
    assert helpers.run(package) == "chosen\n"


def test_the_library_of_the_package_is_linked_to_the_targets_too(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, '["shapes::circle", "shapes::square"]')
    helpers.write(
        package, "include/hello/area.h", "#pragma once\n\nint Area();\n"
    )
    helpers.write(
        package,
        "src/area.cpp",
        '#include "hello/area.h"\n\n'
        "#if !defined(CIRCLE) || !defined(SQUARE)\n"
        "#error the library should have both targets\n"
        "#endif\n\n"
        "int Circle();\nint Square();\n\n"
        "int Area() { return Circle() + Square(); }\n",
    )
    helpers.write_main(
        package,
        '#include <iostream>\n\n#include "hello/area.h"\n\n'
        'int main() {\n  std::cout << Area() << "\\n";\n  return 0;\n}\n',
    )

    assert helpers.run(package) == "5\n"


def test_the_targets_are_listed_from_a_home_behind_a_link(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, '["shapes::cone"]')
    (tmp_path / "home").mkdir()
    (tmp_path / "link").symlink_to("home")
    monkeypatch.setenv("SACRIST_HOME", str(tmp_path / "link"))

    (error,) = helpers.errors(package)
    assert error.endswith('(available: "shapes::circle", "shapes::square")')


def test_the_targets_of_a_header_only_package_are_checked(
    tmp_path: pathlib.Path,
) -> None:
    _shapes(tmp_path)
    package = _new_package(tmp_path, '["shapes::cone"]')
    (package / "src" / "main.cpp").unlink()
    helpers.write(package, "include/hello/hello.h", "#pragma once\n")

    assert helpers.errors(package) == [
        (
            "dependency shapes: the library exports no target to link named "
            '"shapes::cone" (available: "shapes::circle", "shapes::square")'
        )
    ]


def test_a_cmake_package_that_fails_shows_what_cmake_says(
    tmp_path: pathlib.Path,
) -> None:
    _configured(
        tmp_path,
        {"shapes-config.cmake": 'message(FATAL_ERROR "no shapes today")\n'},
    )
    package = _new_package(tmp_path, '["shapes::circle"]')

    for _ in range(2):
        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 1
        assert "no shapes today" in built.stderr
        assert built.stderr.endswith(
            "\nerror: CMake could not configure the project\n"
        )


def test_targets_that_were_missing_before_hide_no_other_error(
    tmp_path: pathlib.Path,
) -> None:
    _configured(
        tmp_path,
        {"shapes-config.cmake": 'message(FATAL_ERROR "no shapes today")\n'},
    )
    package = _new_package(tmp_path, '["shapes::circle"]')
    error = "\nerror: CMake could not configure the project\n"
    assert _error(package).endswith(error)

    # What a sacrist that was killed leaves there.
    helpers.write(
        package,
        "build/debug/.cmake/build/missing-targets.txt",
        "shapes;shapes::circle",
    )
    assert _error(package).endswith(error)
