"""End-to-end tests of `deps`, what a third-party library depends on.

Each library is in a local repository, made by the tests: nothing here uses the
network. A library returns a text that names every library that it was built
with, and what it says of the last one tells which copy that is.
"""

import json
import os
import pathlib
import re
import shutil
import sys

import helpers
import pytest

from sacrist import cache


def _library(
    tmp_path: pathlib.Path,
    name: str,
    find: str = "",
    uses: str = "",
    extra: str = "",
    version: str = "1.2.0",
    says: str = "",
    is_compiled: bool = False,
    config: str = "",
    asks: str | None = None,
) -> pathlib.Path:
    """Creates the repository of a library with a function, `<name>::Name()`.

    Args:
        tmp_path: The directory to create the repository in.
        name: The name of the library.
        find: The CMake code that finds what it uses.
        uses: The name of the library that it uses, if any: it is linked to
            `<uses>::<uses>`, which its headers need too.
        extra: The CMake code at the end.
        version: Its version.
        says: What the function returns, if not the name of the library.
        is_compiled: Whether it has a source to compile, and not only a
            header. That takes longer.
        config: The name of its config file without `.cmake`, if not
            `<name>-config` in lowercase.
        asks: The CMake code at the start of its config file, if not what
            finds the library that it uses.

    Returns:
        Its root.
    """
    include = f"#include <{uses}/{uses}.h>\n" if uses else ""
    value = f'"{says or name}"'
    if uses:
        value = f'{value} + std::string("+") + {uses}::Name()'
    if asks is None:
        asks = f"find_dependency({uses})" if uses else ""
    config = config or f"{name.lower()}-config"
    checks = f"{config}-version"
    if config.endswith("Config"):
        checks = f"{config}Version"
    language, kind, scope = "NONE", "INTERFACE", "INTERFACE"
    body = f"{{ return {value}; }}"
    sources = {}
    if is_compiled:
        language, kind, scope = "CXX", f"{name}.cpp", "PUBLIC"
        sources[f"{name}.cpp"] = (
            f"#include <{name}/{name}.h>\nstd::string {name}::Name() {body}\n"
        )
    function = f"inline std::string Name() {body}"
    if is_compiled:
        function = "std::string Name();"
    helpers.commit(
        tmp_path / name,
        {
            "CMakeLists.txt": f"""\
cmake_minimum_required(VERSION 3.25)
project({name} VERSION {version} LANGUAGES {language})
{find}
add_library({name} {kind})
target_include_directories({name} {scope}
  $<BUILD_INTERFACE:${{CMAKE_CURRENT_SOURCE_DIR}}/include>
  $<INSTALL_INTERFACE:include>)
{f"target_link_libraries({name} {scope} {uses}::{uses})" if uses else ""}
include(CMakePackageConfigHelpers)
write_basic_package_version_file({checks}.cmake
  COMPATIBILITY SameMajorVersion)
file(WRITE ${{CMAKE_CURRENT_BINARY_DIR}}/{config}.cmake [[
include(CMakeFindDependencyMacro)
{asks}
include(${{CMAKE_CURRENT_LIST_DIR}}/{name}-targets.cmake)
]])
install(TARGETS {name} EXPORT {name}-targets)
install(DIRECTORY include/ DESTINATION include)
install(EXPORT {name}-targets NAMESPACE {name}::
  DESTINATION lib/cmake/{name})
install(FILES ${{CMAKE_CURRENT_BINARY_DIR}}/{config}.cmake
  ${{CMAKE_CURRENT_BINARY_DIR}}/{checks}.cmake
  DESTINATION lib/cmake/{name})
{extra}
""",
            f"include/{name}/{name}.h": f"#pragma once\n#include <string>\n"
            f"{include}namespace {name} {{\n{function}\n}}\n",
            **sources,
        },
    )
    return tmp_path / name


def _package(
    tmp_path: pathlib.Path,
    dependencies: str,
    *used: str,
    name: str = "hello",
    preset: str = "default",
) -> pathlib.Path:
    """Creates a package that prints the names of some libraries.

    Args:
        tmp_path: The directory to create the package in.
        dependencies: What `[dependencies]` holds.
        used: The names of the libraries, or none for `logs`.
        name: The name of the package.
        preset: The preset of its `[lints]`.

    Returns:
        Its root.
    """
    used = used or ("logs",)
    package = helpers.new_package(tmp_path, dependencies, name, preset)
    includes = "".join(f"#include <{each}/{each}.h>\n" for each in used)
    prints = "".join(
        f'  std::cout << {each}::Name() << "\\n";\n' for each in used
    )
    helpers.write_main(
        package,
        f"#include <iostream>\n\n{includes}\n"
        f"int main() {{\n{prints}  return 0;\n}}\n",
    )
    return package


def _git(name: str, rest: str = "") -> str:
    """Returns the line of a dependency in the manifest."""
    return f'{name} = {{ git = "../{name}", branch = "main"{rest} }}\n'


_LOGS = _git("logs", ', deps = ["text"]')
_TEXT = _git("text")


def _build_order(stderr: str) -> list[str]:
    """Returns the libraries that a command built, in order."""
    return [
        line.removeprefix("building ")
        for line in stderr.splitlines()
        if line.startswith("building ")
    ]


@pytest.mark.parametrize("preset", ["default", "strict"])
@pytest.mark.parametrize("is_last", [True, False])
def test_a_library_is_built_with_the_dependency_that_deps_names(
    tmp_path: pathlib.Path, is_last: bool, preset: str
) -> None:
    _library(tmp_path, "text", is_compiled=True)
    _library(
        tmp_path,
        "logs",
        "find_package(text REQUIRED)",
        "text",
        is_compiled=True,
    )
    lines = [_LOGS, _TEXT] if is_last else [_TEXT, _LOGS]
    package = _package(tmp_path, "".join(lines), preset=preset)

    built = helpers.sacrist("run", cwd=package)

    assert built.stdout == "logs+text\n", built.stderr
    assert _build_order(built.stderr) == ["text", "logs"]
    lock = (package / "sacrist.lock").read_text(encoding="utf-8")
    assert "deps" not in lock
    again = helpers.sacrist("build", cwd=package)
    assert again.stderr == "ninja: no work to do.\n"


def test_a_change_reaches_every_library_above_it(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "base")
    _library(tmp_path, "text", "find_package(base REQUIRED)", "base")
    _library(tmp_path, "logs", "find_package(text REQUIRED)", "text")
    _library(tmp_path, "other")
    dependencies = (
        _LOGS + _git("other") + _git("text", ', deps = ["base"]') + _git("base")
    )
    package = _package(tmp_path, dependencies)
    built = helpers.sacrist("run", cwd=package)
    assert built.stdout == "logs+text+base\n", built.stderr
    assert _build_order(built.stderr) == ["base", "text", "logs", "other"]

    _library(tmp_path, "base", says="new")
    helpers.unlock(package)
    built = helpers.sacrist("run", cwd=package)

    assert built.stdout == "logs+text+new\n", built.stderr
    assert _build_order(built.stderr) == ["base", "text", "logs"]
    # Another project gets all of them, in whatever order it has them.
    second = _package(
        tmp_path,
        "".join(reversed(dependencies.splitlines(keepends=True))),
        name="second",
    )
    built = helpers.sacrist("run", cwd=second)
    assert built.stdout == "logs+text+new\n", built.stderr
    assert _build_order(built.stderr) == []
    assert built.stderr.count("reusing the build of ") == 4


def test_the_order_of_deps_does_not_matter(tmp_path: pathlib.Path) -> None:
    _library(tmp_path, "base")
    _library(tmp_path, "text")
    _library(
        tmp_path,
        "logs",
        "find_package(base REQUIRED)\nfind_package(text REQUIRED)",
        "text",
    )
    rest = _TEXT + _git("base")
    package = _package(
        tmp_path, _git("logs", ', deps = ["text", "base"]') + rest
    )
    helpers.write(
        package,
        "cmake/logs.cmake",
        "add_subdirectory(${logs_SOURCE_DIR} upstream)\n",
    )
    assert helpers.run(package) == "logs+text\n"

    helpers.set_dependencies(
        package, _git("logs", ', deps = ["base", "text"]') + rest
    )

    built = helpers.sacrist("build", cwd=package)
    assert _build_order(built.stderr) == [], built.stderr


# What no build may use: it stands for a copy of the machine, or for one that
# the library names.
_DECOY = 'message(FATAL_ERROR "this is not the copy of the project")\n'

# What a library may ask for, and how. `text` is the library of the project.
_REQUESTS = (
    "find_package(text REQUIRED HINTS ${decoy})",
    "find_package(text PATHS ${decoy} NO_DEFAULT_PATH)",
    'find_package(text REQUIRED PATHS "C:\\\\text" ${decoy})',
    "set(text_DIR ${decoy})\nfind_package(text REQUIRED)",
    'set(text_DIR ${decoy} CACHE PATH "")\nfind_package(text CONFIG)',
    "set(text_ROOT ${decoy})\nfind_package(text REQUIRED)",
    "list(APPEND CMAKE_PREFIX_PATH ${decoy})\nfind_package(text)",
    # The library has a Findtext.cmake.
    "list(APPEND CMAKE_MODULE_PATH ${decoy})\nfind_package(text)",
    "list(APPEND CMAKE_MODULE_PATH ${decoy})\nfind_package(text MODULE)",
    "find_package(text CONFIGS text-config.cmake PATHS ${decoy})",
    "find_package(Other REQUIRED NAMES other text PATHS ${decoy})",
    # CMake finds text-config.cmake by this name too.
    "find_package(TEXT REQUIRED)",
    "find_package(text 1.1 REQUIRED)",
    "find_package(text 1.2.0 EXACT REQUIRED)",
    "find_package(text 1...<2 REQUIRED)",
    "find_package(text REQUIRED OPTIONAL_COMPONENTS extra)",
    # The second request is answered too.
    "find_package(text)\nset(text_DIR ${decoy})\nfind_package(text)",
    (
        'set(text_FOUND ON CACHE INTERNAL "")\nfind_package(text REQUIRED)\n'
        "if(NOT $CACHE{text_FOUND})\n  message(SEND_ERROR cache)\nendif()"
    ),
    (
        "function(ask)\n  find_package(text REQUIRED)\nendfunction()\nask()\n"
        "set(text_DIR $CACHE{text_DIR})"
    ),
)


def test_a_request_gets_the_copy_of_the_project_wherever_it_looks(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _library(tmp_path, "text")
    helpers.write(tmp_path, "machine/text-config.cmake", _DECOY)
    monkeypatch.setenv("CMAKE_PREFIX_PATH", str(tmp_path / "machine"))
    logs = _library(
        tmp_path,
        "logs",
        # What CMake remembers of one request is not there for the next one.
        "set(decoy ${CMAKE_CURRENT_SOURCE_DIR}/decoy)\n"
        "foreach(number RANGE 1 "
        f"{len(_REQUESTS)})\n"
        "  foreach(name text TEXT Other)\n"
        "    unset(${name}_DIR CACHE)\n"
        "    unset(${name}_FOUND CACHE)\n"
        "  endforeach()\n"
        "  add_subdirectory(request/${number})\n"
        "endforeach()\nfind_package(text REQUIRED)",
        "text",
    )
    files = {
        f"request/{number}/CMakeLists.txt": f"""\
{request}
set(found ${{text_DIR}} ${{TEXT_DIR}} ${{Other_DIR}})
if(NOT TARGET text::text OR NOT EXISTS "${{found}}/text-targets.cmake")
  message(SEND_ERROR "the copy is not in '${{found}}'")
endif()
"""
        for number, request in enumerate(_REQUESTS, 1)
    }
    helpers.commit(
        logs,
        {
            "decoy/text-config.cmake": _DECOY,
            "decoy/Findtext.cmake": _DECOY,
            **files,
        },
    )
    package = _package(tmp_path, _LOGS + _TEXT)

    assert helpers.run(package) == "logs+text\n"


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_library_that_installs_two_packages_finds_its_own(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, preset: str
) -> None:
    helpers.write(tmp_path, "machine/base-config.cmake", _DECOY)
    monkeypatch.setenv("CMAKE_PREFIX_PATH", str(tmp_path / "machine"))
    _library(
        tmp_path,
        "text",
        asks="find_dependency(base)",
        extra="add_library(base INTERFACE)\n"
        "target_link_libraries(text INTERFACE\n"
        "  $<BUILD_INTERFACE:base> $<INSTALL_INTERFACE:base::base>)\n"
        "install(TARGETS base EXPORT base-targets)\n"
        "install(EXPORT base-targets NAMESPACE base::\n"
        "  DESTINATION lib/cmake/base FILE base-config.cmake)\n",
    )
    # The targets of both are there after a fetch.
    used = {
        "finds": "find_package(text REQUIRED)",
        "fetches": f"{_FETCH}if(NOT TARGET base::base)\n"
        "  message(FATAL_ERROR)\nendif()",
        "second": "find_package(base REQUIRED)\nfind_package(text REQUIRED)",
        "recipe": "",
    }
    for name, find in used.items():
        _library(tmp_path, name, find, "text", is_compiled=name == "recipe")
    lines = [_git(name, ', deps = ["text"]') for name in used]
    lines.append(
        _git("text", ', provides = ["text", "base"], targets = ["text::text"]')
    )
    package = _package(tmp_path, "".join(lines), *used, preset=preset)
    helpers.write(
        package, "cmake/recipe.cmake", _RECIPE.replace("logs", "recipe")
    )

    assert helpers.run(package).splitlines() == [
        f"{name}+text" for name in used
    ]


@pytest.mark.parametrize(
    ("config", "is_found"), [("text-config", "1"), ("TextConfig", "0")]
)
def test_a_package_is_only_found_by_a_name_that_cmake_takes(
    tmp_path: pathlib.Path, config: str, is_found: str
) -> None:
    _library(
        tmp_path,
        "Text",
        config=config,
        extra="install(CODE [[file(WRITE\n"
        "  ${CMAKE_INSTALL_PREFIX}/lib/cmake/TEXT/TEXTConfig.cmake\n"
        '  "set(is_other ON)")]])',
    )
    # Without the file in lowercase, nobody has a package named text.
    _library(
        tmp_path,
        "logs",
        f"""\
find_package(text 1.1 QUIET)
if(NOT "${{text_FOUND}}" STREQUAL "{is_found}")
  message(FATAL_ERROR "text_FOUND is ${{text_FOUND}}")
endif()
find_package(TEXT REQUIRED)
if(NOT is_other)
  message(FATAL_ERROR "TEXT is another one")
endif()
find_package(Text 1.1 REQUIRED)
""",
        "Text",
    )
    package = _package(
        tmp_path,
        _git("logs", ', deps = ["Text"]')
        + _git("Text", ', provides = ["Text", "TEXT"]'),
    )

    assert helpers.run(package) == "logs+Text\n"


def test_the_package_gets_the_same_copy_and_not_one_of_the_machine(
    tmp_path: pathlib.Path,
) -> None:
    # CMake has a module that looks for a library with this name on the machine.
    _library(tmp_path, "EXPAT")
    _library(tmp_path, "logs", "find_package(EXPAT REQUIRED)", "EXPAT")
    _library(tmp_path, "top", "find_package(logs REQUIRED)", "logs")
    package = _package(
        tmp_path,
        _git("top", ', deps = ["logs"]')
        + _git("logs", ', deps = ["EXPAT"]')
        + _git("EXPAT"),
        "top",
    )

    assert helpers.run(package) == "top+logs+EXPAT\n"


_FETCH = """\
include(FetchContent)
FetchContent_Declare(text
  GIT_REPOSITORY https://invalid.example/text GIT_TAG v1)
FetchContent_MakeAvailable(text)
"""


# The ways of a library to fetch what it uses, by the name of the library.
_FETCHES = {
    "plain": _FETCH,
    "cased": _FETCH.replace("(text", "(Text"),
    "args": _FETCH.replace(
        "GIT_TAG v1",
        "GIT_TAG v1 FIND_PACKAGE_ARGS 1.2.0 EXACT CONFIG COMPONENTS one\n"
        "    OPTIONAL_COMPONENTS two",
    )
    + "if(NOT text_FOUND)\n  message(FATAL_ERROR)\nendif()\n"
    "get_property(asked GLOBAL PROPERTY asked)\n"
    'if(NOT asked STREQUAL "1.2.0 1 one;two")\n'
    '  message(FATAL_ERROR "asked for ${asked}")\nendif()\n',
    # Nothing of this is code for sacrist.
    "patch": _FETCH.replace(
        "GIT_TAG v1", 'PATCH_COMMAND sed "s/\\\\(a\\\\)$/;/"'
    ),
    "override": _FETCH.replace("GIT_TAG v1", "GIT_TAG v1 OVERRIDE_FIND_PACKAGE")
    + "find_package(text 1.0 REQUIRED)\n",
    "before": _FETCH.replace(
        "GIT_TAG v1", "GIT_TAG v1 OVERRIDE_FIND_PACKAGE"
    ).replace("FetchContent_MakeAvailable(text)", "")
    + "find_package(text REQUIRED)\nFetchContent_MakeAvailable(text)\n",
    # The targets can be used in any directory.
    "directory": (
        "file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/sub/CMakeLists.txt [[\n"
        f"{_FETCH}]])\n"
        "add_subdirectory(${CMAKE_CURRENT_BINARY_DIR}/sub sub)\n"
        "FetchContent_GetProperties(text)\n"
    ),
    "either": (
        f"find_package(text QUIET)\nif(NOT text_FOUND)\n{_FETCH}endif()\n"
        "set(text_SOURCE_DIR ${text_DIR}/../../../../source)\n"
    ),
}


def test_a_library_that_is_fetched_is_the_copy_of_the_project(
    tmp_path: pathlib.Path,
) -> None:
    _library(
        tmp_path,
        "text",
        # A package that the other one says nothing of.
        extra="install(CODE [[file(WRITE\n"
        "  ${CMAKE_INSTALL_PREFIX}/lib/cmake/more/more-config.cmake\n"
        '  "if(NOT TARGET more::more)\\n'
        '  add_library(more::more INTERFACE IMPORTED)\\nendif()")]])',
        asks="set_property(GLOBAL PROPERTY asked\n"
        '  "${text_FIND_VERSION} ${text_FIND_VERSION_EXACT} '
        '${text_FIND_COMPONENTS}")\n'
        "foreach(part one two)\n  set(text_${part}_FOUND ON)\nendforeach()",
    )
    for name, find in _FETCHES.items():
        _library(
            tmp_path,
            name,
            f"""\
{find}
if(NOT EXISTS ${{text_SOURCE_DIR}}/include/text/text.h)
  message(FATAL_ERROR "text_SOURCE_DIR is ${{text_SOURCE_DIR}}")
endif()
if(TARGET text)
  message(FATAL_ERROR "the copy exports no such target")
endif()
if(NOT TARGET text::text OR NOT (TARGET more::more OR {name} STREQUAL either))
  message(FATAL_ERROR "the copy exports more than that")
endif()
""",
            "text",
        )
    package = _package(
        tmp_path,
        "".join(_git(name, ', deps = ["text"]') for name in _FETCHES)
        + _git("text", ', provides = ["text", "more"]'),
        *_FETCHES,
    )

    assert helpers.run(package).splitlines() == [
        f"{name}+text" for name in _FETCHES
    ]


def test_the_config_file_of_a_library_that_fetches_need_not_find_the_copy(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", _FETCH, "text", asks="")
    _library(
        tmp_path,
        "top",
        "find_package(logs REQUIRED)\nif(NOT TARGET text::text)\n"
        '  message(FATAL_ERROR "logs comes without text")\nendif()',
        "logs",
    )
    package = _package(
        tmp_path, _git("top", ', deps = ["logs"]') + _LOGS + _TEXT, "top"
    )

    assert helpers.run(package) == "top+logs+text\n"


def test_provides_gives_the_names_that_a_library_looks_for(
    tmp_path: pathlib.Path,
) -> None:
    ways = {
        "finds": "find_package(text REQUIRED)",
        "fetches": _FETCH,
        "dependency": _FETCH.replace("(text", "(Text_Lib"),
        "names": _FETCH.replace("(text", "(unknown").replace(
            "GIT_TAG v1", "GIT_TAG v1 FIND_PACKAGE_ARGS NAMES text"
        ),
    }
    _library(tmp_path, "text")
    for name, find in ways.items():
        _library(tmp_path, name, find, "text")
    package = _package(
        tmp_path,
        "".join(_git(name, ', deps = ["text_lib"]') for name in ways)
        + 'text_lib = { git = "../text", branch = "main", '
        'provides = ["text"], targets = ["text::text"] }',
        *ways,
    )

    assert helpers.run(package).splitlines() == [
        f"{name}+text" for name in ways
    ]


_RECIPE = """\
add_library(logs ${logs_SOURCE_DIR}/logs.cpp)
target_include_directories(logs PUBLIC ${logs_SOURCE_DIR}/include)
target_link_libraries(logs PUBLIC text::text)
"""


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_recipe_finds_the_deps_of_its_library(
    tmp_path: pathlib.Path, preset: str
) -> None:
    own = _RECIPE.replace("logs", "own")
    recipes = {
        "logs": _RECIPE,
        "own": f"""\
{own}file(WRITE ${{own_PACKAGE_DIR}}/own-config.cmake [[
include(CMakeFindDependencyMacro)
find_dependency(text)
include(${{CMAKE_CURRENT_LIST_DIR}}/own-targets.cmake)
]])
""",
        "added": "add_subdirectory(${added_SOURCE_DIR} upstream)\n",
    }
    _library(tmp_path, "text")
    lines = [_TEXT]
    for name in recipes:
        find = "find_package(text REQUIRED)"
        _library(tmp_path, name, find, "text", is_compiled=True)
        _library(tmp_path, f"top_{name}", f"find_package({name})", name)
        lines += [
            _git(name, ', deps = ["text"]'),
            _git(f"top_{name}", f', deps = ["{name}"]'),
        ]
    tops = [f"top_{name}" for name in recipes]
    package = _package(tmp_path, "".join(lines), *tops, preset=preset)
    for name, recipe in recipes.items():
        helpers.write(package, f"cmake/{name}.cmake", recipe)

    assert helpers.run(package).splitlines() == [
        f"top_{name}+{name}+text" for name in recipes
    ]
    # Here the provider finds text before it is asked to. Whoever else uses the
    # CMake package has nothing but what this file says.
    (config,) = (helpers.home() / "build").glob(
        "logs-*/build/sacrist-package/logs-config.cmake"
    )
    assert "find_dependency(text)" in config.read_text(encoding="utf-8")


def test_what_has_a_recipe_can_be_one_of_the_deps(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(
        tmp_path / "text",
        {
            "text.h": "#pragma once\n#include <string>\nnamespace text {\n"
            'inline std::string Name() { return "recipe"; }\n}\n'
        },
    )
    _library(tmp_path, "logs", _FETCH, "text")
    package = _package(tmp_path, _LOGS + _TEXT)
    # The library includes text/text.h, and not text.h.
    helpers.write(
        package,
        "cmake/text.cmake",
        "file(COPY ${text_SOURCE_DIR}/text.h DESTINATION include/text)\n"
        "add_library(text INTERFACE)\n"
        "target_include_directories(text INTERFACE\n"
        "  ${CMAKE_CURRENT_BINARY_DIR}/include)\n",
    )

    assert helpers.run(package) == "logs+recipe\n"


# What a library asks for, in place of `NAME`, without saying so in `deps`.
_GUARDED = """\
file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/FindNAME.cmake [[
if(NAME_FOUND)
  set(seen again)
  return()
endif()
set(NAME_FOUND ON SCOPE)
]])
list(APPEND CMAKE_MODULE_PATH ${CMAKE_CURRENT_BINARY_DIR})
find_package(NAME)
find_package(NAME)
"""
_UNDECLARED = {
    "once": "find_package(NAME 1.0 REQUIRED)",
    "twice": "find_package(NAME REQUIRED COMPONENTS a)\n"
    "find_package(NAME 1.0 EXACT QUIET COMPONENTS b)",
    "refused": "find_package(NAME REQUIRED)\nfind_package(NAME 2.0 QUIET)",
    "backslash": "find_package(NAME)\n"
    'find_package(NAME REQUIRED HINTS "C:\\\\text" PATHS "a;b")',
    "cached": 'set(NAME_FOUND ON CACHE INTERNAL "")\n'
    "function(ask)\n  find_package(NAME)\nendfunction()\nask()",
    "guarded": _GUARDED.replace(" SCOPE", ""),
    "remembered": _GUARDED.replace("SCOPE", 'CACHE BOOL ""'),
    # The module says nothing of what it found.
    "silent": "file(WRITE ${CMAKE_CURRENT_BINARY_DIR}/FindNAME.cmake\n"
    '  "set(seen silent)")\n'
    "list(APPEND CMAKE_MODULE_PATH ${CMAKE_CURRENT_BINARY_DIR})\n"
    "set(NAME_FOUND ON)\nfind_package(NAME)",
    "disabled": "set(CMAKE_DISABLE_FIND_PACKAGE_NAME ON)\n"
    "set(NAME_FOUND ON)\nfind_package(NAME)",
    "fetched": "include(FetchContent)\n"
    "FetchContent_Declare(NAME URL ${machine}/sources)\n"
    "FetchContent_MakeAvailable(NAME)",
    "override": "include(FetchContent)\n"
    "FetchContent_Declare(NAME URL ${machine}/sources\n"
    "  OVERRIDE_FIND_PACKAGE)\nfind_package(NAME)\nfind_package(NAME)",
}


def test_what_is_not_declared_is_left_to_cmake(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine = tmp_path / "machine"
    helpers.write(machine, "sources/CMakeLists.txt", "set(seen sources)\n")
    for name in _UNDECLARED:
        helpers.write(
            machine,
            f"{name}-config.cmake",
            f'string(APPEND seen "${{{name}_FIND_COMPONENTS}}")\n',
        )
        helpers.write(
            machine,
            f"{name}-config-version.cmake",
            "set(PACKAGE_VERSION 1.0)\n"
            "if(PACKAGE_FIND_VERSION VERSION_LESS_EQUAL 1.0)\n"
            "  set(PACKAGE_VERSION_EXACT ON)\n"
            "  set(PACKAGE_VERSION_COMPATIBLE ON)\nendif()\n",
        )
    monkeypatch.setenv("CMAKE_PREFIX_PATH", str(machine))
    _library(tmp_path, "other")
    logs = _library(
        tmp_path,
        "logs",
        f"set(machine {machine})\n"
        + "".join(f"add_subdirectory({name})\n" for name in _UNDECLARED),
    )
    # What each request leaves behind.
    report = """
if(NAME_FOUND)
  set(NAME_FOUND yes)
endif()
file(APPEND ${CMAKE_BINARY_DIR}/seen.txt "NAME: ${seen}, ${NAME_FOUND}, \
$CACHE{NAME_FOUND}, ${NAME_DIR}, $CACHE{NAME_DIR}, ${NAME_VERSION}, \
${NAME_SOURCE_DIR}\\n")
"""
    helpers.commit(
        logs,
        {
            f"{name}/CMakeLists.txt": f"{find}{report}".replace("NAME", name)
            for name, find in _UNDECLARED.items()
        },
    )

    seen = []
    # Without deps, there is no provider: that is what CMake does by itself.
    for deps in ("", ', deps = ["other"]'):
        package = _package(tmp_path, _git("logs", deps) + _git("other"))
        assert helpers.run(package) == "logs\n"
        (entry,) = (
            each
            for each in (helpers.home() / "build").glob("logs-*")
            if (each / "provider").is_dir() == bool(deps)
        )
        text = (entry / "build" / "seen.txt").read_text(encoding="utf-8")
        seen.append(text.replace(str(entry), "").splitlines())
        shutil.rmtree(package)
    assert seen[0] == seen[1]
    assert len(seen[0]) == len(_UNDECLARED)
    # They do what their names say.
    assert f"twice: ab, yes, , {machine}, {machine}, 1.0, " in seen[0]
    assert "guarded: again, yes, , , , , " in seen[0]


def test_a_library_without_deps_keeps_the_build_that_it_had(
    tmp_path: pathlib.Path,
) -> None:
    # This is the key of 0.3, before there were deps.
    assert json.loads(
        cache.key(tmp_path, None, {}, None, {"linker": "lld"})
    ) == {"sources": str(tmp_path), "recipe": None, "linker": "lld"}


@pytest.mark.parametrize(
    ("find", "asked"),
    [
        ("find_package(text 2.1 REQUIRED)", "text 2.1"),
        ("find_package(text 2.1 QUIET)", "text 2.1"),
        ("find_package(text 1.1 EXACT)", "text 1.1 exactly"),
        ("find_package(text 2...<4)", "text 2...<4"),
        (
            _FETCH.replace("GIT_TAG v1", "GIT_TAG v1 FIND_PACKAGE_ARGS 2.1"),
            "text 2.1",
        ),
    ],
)
def test_a_version_that_the_copy_does_not_have_is_an_error(
    tmp_path: pathlib.Path, find: str, asked: str
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", find, "text")
    package = _package(tmp_path, _LOGS + _TEXT)

    for _ in range(2):
        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 1
        assert built.stderr.splitlines()[-1] == (
            f"error: dependency logs: the library asks for {asked}, and text, "
            "in its deps, is 1.2.0"
        )
        assert "CMake Error" not in built.stderr


def test_a_copy_that_does_not_suit_the_build_is_an_error(
    tmp_path: pathlib.Path,
) -> None:
    _library(
        tmp_path,
        "text",
        extra="install(CODE [[file(WRITE\n"
        "  ${CMAKE_INSTALL_PREFIX}/lib/cmake/text/text-config-version.cmake\n"
        '  "set(PACKAGE_VERSION_UNSUITABLE ON)")]])',
    )
    _library(tmp_path, "logs", "find_package(text)", "text")
    package = _package(tmp_path, _LOGS + _TEXT)

    assert helpers.errors(package) == [
        (
            "dependency logs: the library cannot use text of text, in its "
            "deps: its version file says that it does not suit the build"
        )
    ]


def test_a_recipe_may_say_the_version_of_its_library(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", "find_package(text 1.1 REQUIRED)", "text")
    package = _package(tmp_path, _LOGS + _TEXT)
    recipe = "add_subdirectory(${text_SOURCE_DIR} upstream)\n"
    helpers.write(package, "cmake/text.cmake", recipe)
    assert helpers.errors(package) == [
        (
            "dependency logs: the library asks for text 1.1, and text, in its "
            "deps, does not say its version"
        )
    ]

    helpers.write(
        package,
        "cmake/text.cmake",
        f"{recipe}include(CMakePackageConfigHelpers)\n"
        "write_basic_package_version_file(\n"
        "  ${text_PACKAGE_DIR}/text-config-version.cmake\n"
        "  VERSION 1.2 COMPATIBILITY SameMajorVersion)\n",
    )

    assert helpers.run(package) == "logs+text\n"


_LOGS_HAS = "[dependencies.logs]: deps has"
_ABSENT = "which is in neither [dependencies] nor [dev-dependencies]"


@pytest.mark.parametrize(
    ("dependencies", "errors"),
    [
        (
            _git("logs", ", deps = []"),
            [
                (
                    "[dependencies.logs]: deps is [], but must be an array of "
                    "the names of dependencies, with at least one"
                )
            ],
        ),
        (
            _git("logs", ', deps = ["txt"]') + _TEXT,
            [(f'{_LOGS_HAS} "txt", {_ABSENT}: did you mean text?')],
        ),
        (
            _git("logs", ', deps = ["zlib", "a;b"]') + _TEXT,
            [
                f'{_LOGS_HAS} "zlib", {_ABSENT}',
                f'{_LOGS_HAS} "a;b", {_ABSENT}',
            ],
        ),
        (
            _git("logs", ', deps = ["text", "text"]') + _TEXT,
            [f'{_LOGS_HAS} "text" more than once'],
        ),
        (
            _git("logs", ', deps = ["logs"]'),
            [f'{_LOGS_HAS} "logs", which is its own name'],
        ),
        (
            _git("top", ', deps = ["logs"]')
            + _LOGS
            + _git("text", ', deps = ["base"]')
            + _git("base", ', deps = ["logs"]'),
            [
                (
                    f'{_LOGS_HAS} "text", which needs this one in '
                    "turn: logs -> text -> base -> logs"
                )
            ],
        ),
        (
            f"{_LOGS}\n[dev-dependencies]\n{_TEXT}",
            [
                (
                    f'{_LOGS_HAS} "text", which only tests and '
                    "benchmarks have: move it to [dependencies]"
                )
            ],
        ),
        (
            "\n[dev-dependencies]\n" + _LOGS + _git("text", ', for = ["test"]'),
            [
                (
                    '[dev-dependencies.logs]: deps has "text", which is not '
                    'for "bench" as this one is: add it to the for of '
                    "[dev-dependencies.text]"
                )
            ],
        ),
        # FetchContent would take it without asking.
        (
            _git(
                "logs",
                ', deps = ["text"], options = { FETCHCONTENT_SOURCE_DIR_TEXT '
                '= "a", FETCHCONTENT_SOURCE_DIR_TXT = "b", '
                'FETCHCONTENT_SOURCE_DIR_OTHER = "c" }',
            )
            + _git("text", ', provides = ["txt"]'),
            [
                (
                    "[dependencies.logs]: options has "
                    f"FETCHCONTENT_SOURCE_DIR_{name}, which an option cannot "
                    "set: the library uses text, which is in its deps"
                )
                for name in ("TEXT", "TXT")
            ],
        ),
        # A mistake in the other one is no mistake here.
        (
            _LOGS + 'text = { tag = "v1" }',
            [
                (
                    "[dependencies.text]: git is missing: it must be the URL "
                    "or the path of a git repository"
                )
            ],
        ),
    ],
)
def test_a_mistake_in_deps_is_reported(
    tmp_path: pathlib.Path, dependencies: str, errors: list[str]
) -> None:
    package = _package(tmp_path, dependencies)

    assert helpers.errors(package) == [
        f"sacrist.toml: {error}" for error in errors
    ]
    assert not list(helpers.home().iterdir())


def test_a_dev_dependency_uses_those_of_both_tables(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", "find_package(text REQUIRED)", "text")
    _library(tmp_path, "top", "find_package(logs REQUIRED)", "logs")
    package = _package(
        tmp_path,
        _TEXT
        + "\n[dev-dependencies]\n"
        + _git("top", ', deps = ["logs"], for = ["test"]')
        + _LOGS,
        "text",
    )
    helpers.write(
        package,
        "tests/top.cpp",
        "#include <top/top.h>\n\nint main() {\n"
        '  return top::Name() == "top+logs+text" ? 0 : 1;\n}\n',
    )

    built = helpers.sacrist("run", cwd=package)
    assert _build_order(built.stderr) == ["text"]
    assert built.stdout == "text\n"

    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr
    assert _build_order(tested.stderr) == ["logs", "top"]
    # The next build still has the test in its project.
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    assert _build_order(built.stderr) == []


def test_a_copy_that_was_pruned_alone_is_built_again(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", "find_package(text REQUIRED)", "text")
    package = _package(tmp_path, _LOGS + _TEXT)
    assert helpers.run(package) == "logs+text\n"
    (entry,) = (helpers.home() / "build").glob("text-*")
    os.utime(entry / "lock", (0, 0))

    pruned = helpers.sacrist("cache", "--prune", "30d", cwd=package)

    assert "removed 0 clones and 1 build" in pruned.stdout + pruned.stderr
    built = helpers.sacrist("run", cwd=package)
    assert built.stdout == "logs+text\n", built.stderr
    # It is the same one, in the same place.
    assert _build_order(built.stderr) == ["text"]
    assert entry.is_dir()


def test_a_build_keeps_the_deps_that_it_uses(tmp_path: pathlib.Path) -> None:
    _library(tmp_path, "text")
    prune = helpers.script(
        tmp_path / "prune",
        f'export SACRIST_HOME="{helpers.home()}"\n'
        f'exec "{sys.executable}" -m sacrist cache --prune 0d '
        f'> "{tmp_path}/pruned" 2>&1',
    )
    _library(
        tmp_path,
        "logs",
        f"execute_process(COMMAND {prune})\nfind_package(text REQUIRED)",
        "text",
    )
    package = _package(tmp_path, _LOGS + _TEXT)

    assert helpers.run(package) == "logs+text\n"

    pruned = (tmp_path / "pruned").read_text(encoding="utf-8")
    assert pruned.count("keeping the build text-") == 1
    assert "removed 0 clones and 0 builds" in pruned


def test_a_library_that_the_provider_does_not_reach_is_an_error(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    logs = _library(tmp_path, "logs")
    cmakelists = (logs / "CMakeLists.txt").read_text(encoding="utf-8")
    helpers.commit(
        logs,
        {
            "CMakeLists.txt": cmakelists.replace(
                "project(",
                "set(CMAKE_PROJECT_TOP_LEVEL_INCLUDES own.cmake)\nproject(",
                1,
            ),
            "own.cmake": "",
        },
    )
    package = _package(tmp_path, _LOGS + _TEXT)

    assert helpers.errors(package) == [
        (
            "dependency logs: the library cannot find its deps: it may set "
            "CMAKE_PROJECT_TOP_LEVEL_INCLUDES itself, so it needs a recipe: "
            "write the CMake code that defines its targets in cmake/logs.cmake"
        )
    ]


def test_targets_may_name_those_of_one_of_the_deps(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", "find_package(text REQUIRED)", "text")
    package = _package(
        tmp_path,
        _git(
            "logs",
            ', deps = ["text"], targets = ["logs::logs", "text::text"]',
        )
        + _TEXT,
    )

    assert helpers.run(package) == "logs+text\n"


def test_an_option_that_is_not_used_is_still_a_warning(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(
        tmp_path,
        "logs",
        "option(LOGS_TEXT OFF)\nif(LOGS_TEXT)\n"
        "  find_package(text REQUIRED)\nendif()",
        "text",
    )
    package = _package(
        tmp_path,
        _git(
            "logs",
            ', deps = ["text"], options = { LOGS_TEXT = true, LOGS_TXT = 1 }',
        )
        + _TEXT,
    )

    built = helpers.sacrist("run", "--verbose", cwd=package)

    assert built.stdout.endswith("logs+text\n"), built.stderr
    warnings = [
        line for line in built.stderr.splitlines() if "warning" in line.lower()
    ]
    # The first one comes from CMake, which also names the variables of sacrist.
    assert set(warnings) == {
        "CMake Warning:",
        "warning: dependency logs does not use the option LOGS_TXT",
    }


def test_the_report_has_the_libraries_in_the_order_of_their_builds(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "text")
    _library(tmp_path, "logs", "find_package(text REQUIRED)", "text")
    package = _package(tmp_path, _LOGS + _TEXT)

    built = helpers.sacrist("build", "--timings", cwd=package)

    assert built.returncode == 0, built.stderr
    report = package / "build" / "timings" / "sacrist-timing.html"
    bars = re.findall(
        'data-name="(text|logs)"', report.read_text(encoding="utf-8")
    )
    assert bars[-2:] == ["text", "logs"]
