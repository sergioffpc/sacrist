"""End-to-end tests of `options`, the CMake options of a dependency.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import os
import pathlib
import shlex

import helpers
import pytest

_GREET = 'greet = { git = "../greet", tag = "v1"'

# A library that greets with what its options hold, each in a line.
_OPTIONS = ("GREET_A", "GREET_B", "GREET_C")
_CMAKELISTS = helpers.GREET_CMAKELISTS.replace(
    "add_library",
    'option(GREET_A "The first one" OFF)\n'
    'set(GREET_B "b" CACHE STRING "The second one")\n'
    'set(GREET_C "c" CACHE STRING "The third one")\n'
    "configure_file(greet.cpp.in greet.cpp @ONLY)\n"
    "add_library",
).replace("greet.cpp)", "${CMAKE_CURRENT_BINARY_DIR}/greet.cpp)", 1)


def _greet(tmp_path: pathlib.Path, cmake: str = _CMAKELISTS) -> None:
    """Creates the repository of the library.

    Args:
        tmp_path: The directory to create it in.
        cmake: Its `CMakeLists.txt`.
    """
    shown = "\n".join(f"@{name}@" for name in _OPTIONS)
    helpers.commit(
        tmp_path / "greet",
        {
            "CMakeLists.txt": cmake,
            "include/greet/greet.h": helpers.GREET_H,
            "greet.cpp.in": helpers.greet_cpp("").replace(
                '""', f'R"x({shown})x"'
            ),
        },
    )
    helpers.git(tmp_path / "greet", "tag", "v1")


def test_a_dependency_without_options_has_its_defaults(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = helpers.new_package(tmp_path, f"{_GREET} }}")

    assert helpers.run(package) == "OFF\nb\nc\n"


@pytest.mark.parametrize(
    ("values", "greeting"),
    [
        (("true", "false", '"ON"'), "ON\nOFF\nON\n"),
        (("42", "-7", "0x10"), "42\n-7\n16\n"),
        # A number is often a version, and keeps its last zero.
        (("1.10", "1_000.50", "1e3"), "1.10\n1000.50\n1e3\n"),
        (('""', '"a b"', '"a;b"'), "\na b\na;b\n"),
        # Nothing in a value is CMake code or an option of CMake.
        (
            ("'${GREET_C}$ENV{HOME}'", "'-DX=\"1\"'", "'a\\b\\'"),
            '${GREET_C}$ENV{HOME}\n-DX="1"\na\\b\\\n',
        ),
        # CMake drops what is around such a value in the command line.
        (("\"'a'\"", '" a "', '"\'"'), "'a'\n a \n'\n"),
        (('"@b#"', '"á"', '"a=b:c"'), "@b#\ná\na=b:c\n"),
    ],
)
def test_the_options_reach_the_library(
    tmp_path: pathlib.Path, values: tuple[str, ...], greeting: str
) -> None:
    _greet(tmp_path)
    options = ", ".join(map(" = ".join, zip(_OPTIONS, values, strict=True)))
    package = helpers.new_package(
        tmp_path, f"{_GREET}, options = {{ {options} }} }}"
    )

    assert helpers.run(package) == greeting


def _greet_with(options: str) -> str:
    """Returns the dependency with a table of options."""
    return f"{_GREET}, options = {{ {options} }} }}"


_RULE_OF_VALUES = (
    "but must be true or false, a number of at most 64 bits or a string with "
    "no line break or other control character"
)


@pytest.mark.parametrize("table", ["dependencies", "dev-dependencies"])
@pytest.mark.parametrize(
    ("options", "errors"),
    [
        (
            '"ON"',
            [
                (
                    'options is "ON", but must be a table of CMake options and '
                    "their values"
                )
            ],
        ),
        *(
            (
                f"{{ GREET_A = {value} }}",
                [f"options has GREET_A, which is {shown}, {_RULE_OF_VALUES}"],
            )
            for value, shown in (
                ("[true]", "[true]"),
                ("{ b = 1 }", "a table"),
                ("2027-01-01", "2027-01-01"),
                ('"a\\nb"', '"a\\nb"'),
                ('"a\\u0000b"', '"a\\u0000b"'),
                ('"a\\t"', '"a\\t"'),
                ("0x1_0000_0000_0000_0000", "18446744073709551616"),
            )
        ),
        *(
            (
                f"{{ {name} = true }}",
                [
                    (
                        f"options has {name}, but the name of an option must "
                        "have only letters, digits and the characters "
                        "_ - . + /"
                    )
                ],
            )
            for name in ('""', '"A B"', '"A:BOOL"', '"A=1"', '"${A}"', '"á"')
        ),
        # Every mistake is reported, in the order of the manifest.
        (
            '{ "A B" = 1, GREET_A = [], BUILD_SHARED_LIBS = true }',
            [
                (
                    'options has "A B", but the name of an option must have '
                    "only letters, digits and the characters _ - . + /"
                ),
                f"options has GREET_A, which is [], {_RULE_OF_VALUES}",
                (
                    "options has BUILD_SHARED_LIBS, which an option cannot "
                    "set: dependencies are built as static libraries"
                ),
            ],
        ),
    ],
)
def test_a_mistake_in_options_is_reported(
    tmp_path: pathlib.Path, table: str, options: str, errors: list[str]
) -> None:
    package = helpers.new_package(
        tmp_path, f"[{table}]\n{_GREET}, options = {options} }}"
    )
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        text.replace("[dependencies]\n[", "["), encoding="utf-8"
    )

    assert helpers.errors(package) == [
        f"sacrist.toml: [{table}.greet]: {error}" for error in errors
    ]
    assert not list(helpers.home().iterdir())


def test_an_option_cannot_set_what_sacrist_sets(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    # The dependencies of a strict package are hardened.
    package = helpers.new_package(tmp_path, f"{_GREET} }}", preset="strict")
    built = helpers.sacrist("build", "--release", "--verbose", cwd=package)
    assert built.returncode == 0, built.stderr
    (configure,) = (
        line
        for line in built.stderr.splitlines()
        if line.startswith("+ cmake -S") and str(helpers.home()) in line
    )
    names = {
        argument.removeprefix("-D").partition("=")[0]
        for argument in shlex.split(configure)
        if argument.startswith("-D")
    }
    assert {
        "CMAKE_CXX_COMPILER",
        "CMAKE_INSTALL_PREFIX",
        "CMAKE_PROJECT_TOP_LEVEL_INCLUDES",
    } <= names
    # The tests of a library change nothing for anyone else.
    names.remove("BUILD_TESTING")
    # What would do the same under other names.
    names |= {
        "CMAKE_AR",
        "CMAKE_CXX_COMPILER_LAUNCHER",
        "CMAKE_CXX_FLAGS_INIT",
        "CMAKE_INTERPROCEDURAL_OPTIMIZATION",
        "CMAKE_INTERPROCEDURAL_OPTIMIZATION_DEBUG",
        "CMAKE_LINKER_TYPE",
        "CMAKE_MAKE_PROGRAM",
        "CMAKE_RANLIB",
        "CMAKE_STAGING_PREFIX",
        "CMAKE_SYSROOT",
        "CMAKE_SYSROOT_COMPILE",
        "CMAKE_TOOLCHAIN_FILE",
    }

    options = ", ".join(f'{name} = "x"' for name in sorted(names))
    helpers.set_dependencies(package, _greet_with(options))

    found = helpers.errors(package)
    assert [
        error.partition(", which an option cannot set: ")[0] for error in found
    ] == [
        f"sacrist.toml: [dependencies.greet]: options has {name}"
        for name in sorted(names)
    ]


def test_the_tests_of_a_library_may_be_switched_on(
    tmp_path: pathlib.Path,
) -> None:
    _greet(
        tmp_path,
        _CMAKELISTS.replace(
            "configure_file", "set(GREET_C ${BUILD_TESTING})\nconfigure_file"
        ),
    )
    package = helpers.new_package(tmp_path, _greet_with(""))
    assert helpers.run(package) == "OFF\nb\nOFF\n"

    helpers.set_dependencies(package, _greet_with("BUILD_TESTING = true"))

    assert helpers.run(package) == "OFF\nb\nON\n"


def test_an_option_wins_over_an_old_library_as_in_the_command_line(
    tmp_path: pathlib.Path,
) -> None:
    """With a type in its `-D`, the library would keep its own value."""
    _greet(
        tmp_path,
        _CMAKELISTS.replace("VERSION 3.25", "VERSION 3.12").replace(
            "option(GREET_A", "set(GREET_A OFF)\noption(GREET_A"
        ),
    )
    package = helpers.new_package(tmp_path, _greet_with("GREET_A = true"))

    assert helpers.run(package) == "ON\nb\nc\n"


def test_a_change_of_the_options_builds_the_library_again(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = helpers.new_package(tmp_path, f"{_GREET} }}")

    def build(options: str) -> str:
        helpers.set_dependencies(package, _greet_with(options))
        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 0, built.stderr
        return built.stderr

    assert "building greet\n" in build("GREET_A = true, GREET_B = 1")
    lock = (package / "sacrist.lock").read_bytes()
    # The order means nothing, and CMake gets ON for true.
    for same in ("GREET_B = 1, GREET_A = true", 'GREET_A = "ON", GREET_B = 1'):
        assert build(same) == "ninja: no work to do.\n"
    for other in ("GREET_A = true, GREET_B = 2", "GREET_A = true", ""):
        assert "building greet\n" in build(other)
    assert helpers.run(package) == "OFF\nb\nc\n"

    # The old build is still there.
    again = build("GREET_A = true, GREET_B = 1")

    assert "reusing the build of greet\n" in again
    assert "building greet\n" not in again
    assert helpers.run(package) == "ON\n1\nc\n"
    # The lockfile has nothing of the options.
    assert (package / "sacrist.lock").read_bytes() == lock


def test_no_options_is_the_same_as_an_empty_table(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = helpers.new_package(tmp_path, f"{_GREET} }}")
    helpers.run(package)

    helpers.set_dependencies(package, _greet_with(""))

    built = helpers.sacrist("build", "--locked", cwd=package)
    assert built.returncode == 0, built.stderr
    assert built.stderr == "ninja: no work to do.\n"


def test_options_can_change_with_a_lockfile_that_cannot(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = helpers.new_package(tmp_path, f"{_GREET} }}")
    helpers.run(package)

    helpers.set_dependencies(package, _greet_with("GREET_A = true"))

    ran = helpers.sacrist("run", "--locked", cwd=package)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "ON\nb\nc\n"


def test_a_recipe_gets_the_options(tmp_path: pathlib.Path) -> None:
    _greet(tmp_path)
    package = helpers.new_package(tmp_path, _greet_with("GREET_A = true"))
    # One option is for the recipe, and the other for the library that it adds.
    helpers.write(
        package,
        "cmake/greet.cmake",
        'set(RECIPE_B "none" CACHE STRING "")\n'
        "set(GREET_B ${RECIPE_B})\n"
        "add_subdirectory(${greet_SOURCE_DIR} upstream)\n",
    )
    assert helpers.run(package) == "ON\nnone\nc\n"

    helpers.set_dependencies(
        package, _greet_with('GREET_A = true, RECIPE_B = "a;b"')
    )

    assert helpers.run(package) == "ON\na;b\nc\n"


def test_the_options_of_a_dev_dependency_do_not_change_a_build(
    tmp_path: pathlib.Path,
) -> None:
    """`build` builds no dev-dependency, and the lockfile has no options."""
    _greet(tmp_path)
    package = helpers.new_package(
        tmp_path, f"\n[dev-dependencies]\n{_greet_with('GREET_A = true')}"
    )
    helpers.write_main(package, "int main() { return 0; }\n")
    assert helpers.run(package) == ""
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")
    assert "GREET_A = true" in text

    manifest.write_text(
        text.replace("GREET_A = true", "GREET_B = 2"), encoding="utf-8"
    )

    built = helpers.sacrist("build", "--locked", cwd=package)
    assert built.returncode == 0, built.stderr
    assert built.stderr == "ninja: no work to do.\n"


def test_the_options_of_a_dev_dependency_reach_it(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = helpers.new_package(
        tmp_path, f"\n[dev-dependencies]\n{_greet_with('GREET_A = true')}"
    )
    helpers.write_main(package, "int main() { return 0; }\n")
    helpers.write(package, "bench/greet.cpp", helpers.GREET_MAIN)

    ran = helpers.sacrist("bench", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "ON\nb\nc\n"


@pytest.mark.parametrize(
    ("recipe", "chosen"),
    [
        ("", ""),
        (
            "add_subdirectory(${greet_SOURCE_DIR} upstream)\n",
            "the recipe cmake/greet.cmake and ",
        ),
    ],
)
def test_a_library_that_refuses_its_options_says_which_ones(
    tmp_path: pathlib.Path, recipe: str, chosen: str
) -> None:
    _greet(
        tmp_path,
        _CMAKELISTS.replace(
            "configure_file",
            "if(GREET_A AND GREET_B)\n"
            '  message(FATAL_ERROR "GREET_A excludes GREET_B")\n'
            "endif()\n"
            "configure_file",
        ),
    )
    package = helpers.new_package(
        tmp_path, _greet_with('GREET_B = "1\\"", GREET_A = true')
    )
    if recipe:
        helpers.write(package, "cmake/greet.cmake", recipe)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "GREET_A excludes GREET_B" in built.stderr
    assert built.stderr.splitlines()[-1] == (
        "error: dependency greet: CMake could not configure the library with "
        f'{chosen}the options GREET_A = true, GREET_B = "1\\""'
    )


@pytest.mark.parametrize(
    "name",
    [
        "CMAKE_INSTALL_LIBDIR",
        "CMAKE_INSTALL_INCLUDEDIR",
        "CMAKE_ARCHIVE_OUTPUT_DIRECTORY",
        "CMAKE_RUNTIME_OUTPUT_DIRECTORY_DEBUG",
    ],
)
@pytest.mark.parametrize(
    "path",
    [
        "/outside",
        "~/outside",
        "..",
        "lib/../../outside",
        # CMake reads these as a slash, as an expression and as a variable.
        "..\\outside",
        "$<1:/outside>",
        "${CMAKE_SOURCE_DIR}",
    ],
)
def test_an_option_cannot_lead_out_of_the_cache(
    tmp_path: pathlib.Path, name: str, path: str
) -> None:
    package = helpers.new_package(tmp_path, _greet_with(f"{name} = '{path}'"))

    shown = path.replace("\\", "\\\\")
    assert helpers.errors(package) == [
        (
            f"sacrist.toml: [dependencies.greet]: options has {name}, which is "
            f'"{shown}", but must be a relative path with no "..", of letters, '
            "digits, spaces and the characters _ - . + /: a dependency is "
            "built and installed in the cache"
        )
    ]


def _greet_installed_in(tmp_path: pathlib.Path, destination: str) -> None:
    """Creates the library, which installs its archive in a directory.

    Args:
        tmp_path: The directory to create the repository in.
        destination: The directory, as the `CMakeLists.txt` has it.
    """
    _greet(
        tmp_path,
        _CMAKELISTS.replace(
            "install(TARGETS greet EXPORT greet-targets)",
            "include(GNUInstallDirs)\n"
            "install(TARGETS greet EXPORT greet-targets\n"
            f"  ARCHIVE DESTINATION {destination})",
        ),
    )


@pytest.mark.parametrize("path", ["lib64", "lib/a..b", "lib/some where"])
def test_an_option_can_choose_a_directory_in_the_cache(
    tmp_path: pathlib.Path, path: str
) -> None:
    _greet_installed_in(tmp_path, '"${CMAKE_INSTALL_LIBDIR}"')
    package = helpers.new_package(
        tmp_path, _greet_with(f'CMAKE_INSTALL_LIBDIR = "{path}"')
    )

    assert helpers.run(package) == "OFF\nb\nc\n"
    (install,) = (helpers.home() / "build").glob("greet-*/install")
    assert (install / path / "libgreet.a").is_file()


@pytest.mark.parametrize(
    "start", ["{outside}", "../../{relative}", "$<1:{outside}>"]
)
@pytest.mark.parametrize("by_option", [True, False])
def test_nothing_is_installed_outside_the_cache(
    tmp_path: pathlib.Path, start: str, by_option: bool
) -> None:
    outside = tmp_path / "outside"
    path = start.format(
        outside=outside,
        relative=os.path.relpath(outside, helpers.home() / "build"),
    )
    _greet_installed_in(tmp_path, '"${GREET_C}"' if by_option else f'"{path}"')
    package = helpers.new_package(
        tmp_path, _greet_with(f'GREET_C = "{path}"' if by_option else "")
    )

    chosen = f' with the options GREET_C = "{path}"' if by_option else ""
    assert helpers.errors(package) == [
        (
            "dependency greet: the library would install files outside its "
            f"directory in the cache, in {outside}{chosen}"
        )
    ]
    assert not outside.exists()


def test_a_library_may_install_to_the_whole_path_of_its_directory(
    tmp_path: pathlib.Path,
) -> None:
    _greet_installed_in(tmp_path, '"${CMAKE_INSTALL_FULL_LIBDIR}"')
    package = helpers.new_package(tmp_path, f"{_GREET} }}")

    assert helpers.run(package) == "OFF\nb\nc\n"


def test_a_library_that_installs_nothing_says_with_which_options(
    tmp_path: pathlib.Path,
) -> None:
    _greet(
        tmp_path,
        _CMAKELISTS.replace(
            "install(TARGETS",
            "if(NOT GREET_A)\n  return()\nendif()\ninstall(TARGETS",
        ),
    )
    package = helpers.new_package(tmp_path, _greet_with("GREET_A = false"))

    assert helpers.errors(package) == [
        (
            "dependency greet: the library installs no CMake package named "
            "greet with the options GREET_A = false, so it needs a recipe: "
            "write the CMake code that defines its targets in cmake/greet.cmake"
        )
    ]


def test_a_library_that_does_not_compile_says_with_which_options(
    tmp_path: pathlib.Path,
) -> None:
    _greet(
        tmp_path,
        _CMAKELISTS + "if(GREET_A)\n"
        "  target_compile_options(greet PRIVATE -include missing.h)\n"
        "endif()\n",
    )
    package = helpers.new_package(tmp_path, _greet_with("GREET_A = true"))

    assert helpers.errors(package) == [
        (
            "dependency greet: the build of the library failed with the "
            "options GREET_A = true"
        )
    ]
