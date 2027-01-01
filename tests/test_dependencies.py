"""End-to-end tests of a package with dependencies from git.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import os
import pathlib
import re
import subprocess

import helpers
import pytest

# A library that installs a CMake package. It is a shared one, unless whoever
# builds it says otherwise.
_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.25)
project(greet LANGUAGES CXX)
option(BUILD_SHARED_LIBS "Build a shared library" ON)
add_library(greet greet.cpp)
target_include_directories(greet PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
install(TARGETS greet EXPORT greet-targets)
install(DIRECTORY include/ DESTINATION include)
install(EXPORT greet-targets
  FILE greet-config.cmake
  NAMESPACE greet::
  DESTINATION lib/cmake/greet)
"""

_GREET_H = """\
#pragma once

#include <string>

namespace greet {

std::string Greeting();

}  // namespace greet
"""

_MAIN = """\
#include <iostream>

#include "greet/greet.h"

int main() {
  std::cout << greet::Greeting() << "\\n";
  return 0;
}
"""

# A header that the strict preset and `all` both refuse, if it is taken for
# one of the package.
_NOISY_GREET_H = """\
#pragma once

#include <string>

namespace greet {

std::string Greeting();

inline int Noisy(int count, char *text) {
  int unused;
  unsigned wide = count;
  for (int i = 0; i < wide; i++) text[i] = (char)wide;
  return wide;
}

template <typename T>
int Narrow(T value) {
  int same = value;
  return same;
}

}  // namespace greet
"""


@pytest.fixture(autouse=True)
def _own_git_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keeps git away from the configuration of whoever runs the tests."""
    for variable in os.environ:
        if variable.startswith("GIT_"):
            monkeypatch.delenv(variable)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "test@example.com")


def _git(repository: pathlib.Path, *args: str) -> str:
    """Runs git in a repository and returns what it prints."""
    finished = subprocess.run(
        ["git", *args],
        cwd=repository,
        check=False,
        capture_output=True,
        text=True,
    )
    assert finished.returncode == 0, finished.stderr
    return finished.stdout.strip()


def _commit(repository: pathlib.Path, files: dict[str, str]) -> str:
    """Commits files to a repository, which is created if it is not there.

    Args:
        repository: The root of the repository.
        files: The content of each file, by its path from the root.

    Returns:
        The hash of the commit.
    """
    if not repository.exists():
        repository.mkdir()
        _git(repository, "init", "--initial-branch=main")
    for path, content in files.items():
        helpers.write(repository, path, content)
    _git(repository, "add", "--all")
    _git(repository, "commit", "--message=Change")
    return _git(repository, "rev-parse", "HEAD")


def _greet_cpp(text: str) -> str:
    """Returns the source of a library that greets with a text."""
    return (
        '#include "greet/greet.h"\n'
        "\n"
        "namespace greet {\n"
        "\n"
        # Without -fPIC, a shared library cannot have the code that uses a
        # global variable.
        "int greetings = 0;\n"
        "\n"
        "std::string Greeting() {\n"
        "  ++greetings;\n"
        f'  return "{text}";\n'
        "}\n"
        "\n"
        "}  // namespace greet\n"
    )


def _greet(tmp_path: pathlib.Path, text: str = "one") -> pathlib.Path:
    """Creates the repository of a library, with one commit tagged v1."""
    repository = tmp_path / "greet"
    _commit(
        repository,
        {
            "CMakeLists.txt": _CMAKELISTS,
            "include/greet/greet.h": _GREET_H,
            "greet.cpp": _greet_cpp(text),
        },
    )
    _git(repository, "tag", "v1")
    return repository


def _new_package(
    tmp_path: pathlib.Path, dependencies: str, name: str = "hello"
) -> pathlib.Path:
    """Creates a package that prints the greeting of its dependency.

    Args:
        tmp_path: The directory to create the package in.
        dependencies: What `[dependencies]` holds.
        name: The name of the package.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", name, cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / name
    helpers.write_main(package, _MAIN)
    _set_dependencies(package, dependencies)
    return package


def _set_dependencies(package: pathlib.Path, dependencies: str) -> None:
    """Replaces the `[dependencies]` of a package, which come last."""
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8").split("\n[dependencies]\n")[0]
    manifest.write_text(
        f"{text}\n[dependencies]\n{dependencies}\n", encoding="utf-8"
    )


def _home() -> pathlib.Path:
    """Returns the directory that sacrist keeps the dependencies in."""
    return pathlib.Path(os.environ["SACRIST_HOME"])


def _run(package: pathlib.Path) -> str:
    """Runs a package, which must build, and returns what it prints."""
    ran = helpers.sacrist("run", cwd=package)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def test_a_package_uses_a_library_from_a_tag(tmp_path: pathlib.Path) -> None:
    greet = _greet(tmp_path)
    _commit(greet, {"greet.cpp": _greet_cpp("not tagged")})
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v1" }}'
    )

    assert _run(package) == "one\n"


def test_a_package_uses_a_library_from_a_commit(tmp_path: pathlib.Path) -> None:
    greet = _greet(tmp_path)
    second = _commit(greet, {"greet.cpp": _greet_cpp("two")})
    _commit(greet, {"greet.cpp": _greet_cpp("three")})
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", rev = "{second}" }}'
    )

    assert _run(package) == "two\n"

    # A hash can be cut.
    _set_dependencies(
        package, f'greet = {{ git = "{greet}", rev = "{second[:10]}" }}'
    )
    assert _run(package) == "two\n"


def test_a_package_follows_a_branch(tmp_path: pathlib.Path) -> None:
    greet = _greet(tmp_path)
    _git(greet, "switch", "--create", "next/one")
    _commit(greet, {"greet.cpp": _greet_cpp("next")})
    _git(greet, "switch", "main")
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", branch = "next/one" }}'
    )

    assert _run(package) == "next\n"

    _git(greet, "switch", "next/one")
    _commit(greet, {"greet.cpp": _greet_cpp("newer")})
    assert _run(package) == "newer\n"


def test_a_change_of_the_manifest_takes_effect_on_the_next_build(
    tmp_path: pathlib.Path,
) -> None:
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v1" }}'
    )
    assert _run(package) == "one\n"

    # The tag and the commit are newer than the clone.
    third = _commit(greet, {"greet.cpp": _greet_cpp("three")})
    _commit(greet, {"greet.cpp": _greet_cpp("two")})
    _git(greet, "tag", "--annotate", "--message=Two", "v2")
    for reference, greeting in (
        ('tag = "v2"', "two\n"),
        (f'rev = "{third}"', "three\n"),
        ('tag = "v1"', "one\n"),
    ):
        _set_dependencies(
            package, f'greet = {{ git = "{greet}", {reference} }}'
        )
        assert _run(package) == greeting, reference


def test_the_path_of_a_repository_starts_from_the_package(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = _new_package(tmp_path, 'greet = { git = "../greet", tag = "v1" }')

    ran = helpers.sacrist("run", cwd=package / "src")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "one\n"


def test_the_submodules_of_a_library_are_cloned(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # git only takes a submodule from a local path when it is told to.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "protocol.file.allow")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")
    _commit(tmp_path / "inner", {"text.h": '#define TEXT "from inner"\n'})
    outer = tmp_path / "outer"
    _commit(outer, {"README": "outer\n"})
    # The URL of a submodule may be relative to that of its repository.
    _git(outer, "submodule", "add", "../inner", "inner")
    _git(outer, "commit", "--message=Add inner")
    greet = _greet(tmp_path)
    _git(greet, "submodule", "add", "../outer", "third_party/outer")
    _commit(
        greet,
        {
            "greet.cpp": '#include "third_party/outer/inner/text.h"\n'
            + _greet_cpp("x").replace('"x"', "TEXT")
        },
    )
    _git(greet, "tag", "v2")
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v2" }}'
    )

    assert _run(package) == "from inner\n"


def test_the_clones_and_the_builds_go_to_sacrist_home(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v1" }}'
    )
    user = tmp_path / "user"
    user.mkdir()
    monkeypatch.setenv("HOME", str(user))

    for chosen, home in (
        (str(tmp_path / "chosen home"), tmp_path / "chosen home"),
        # From the directory that sacrist is started in.
        ("../relative", tmp_path / "relative"),
        # Without the variable, and with an empty one.
        (None, user / ".sacrist"),
        ("", user / ".sacrist"),
    ):
        if chosen is None:
            monkeypatch.delenv("SACRIST_HOME")
        else:
            monkeypatch.setenv("SACRIST_HOME", chosen)
        assert _run(package) == "one\n", chosen

        assert sorted(path.name for path in home.iterdir()) == ["build", "git"]
        (clone,) = (home / "git").iterdir()
        assert clone.name.startswith("greet-")
        (build,) = (home / "build").iterdir()
        assert re.fullmatch(r"greet-[0-9a-f]+", build.name)
        # The library is a static one, and the package has no copy of it.
        (library,) = home.rglob("install/lib/libgreet.*")
        assert library.name == "libgreet.a"
        assert not list(package.rglob("libgreet*"))
        if home != user / ".sacrist":
            assert not list(user.iterdir())


def test_a_package_without_dependencies_leaves_the_home_alone(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    _set_dependencies(tmp_path / "hello", "")

    assert _run(tmp_path / "hello") == "Hello, world!\n"
    assert not list(_home().iterdir())


@pytest.mark.parametrize("lib_type", ["static", "shared"])
def test_the_library_and_every_binary_are_linked_to_the_dependency(
    tmp_path: pathlib.Path, lib_type: str
) -> None:
    greet = _greet(tmp_path)
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    with (package / "sacrist.toml").open("a", encoding="utf-8") as file:
        file.write(f'\n[lib]\ntype = "{lib_type}"\n')
    _set_dependencies(package, f'greet = {{ git = "{greet}", tag = "v1" }}')
    # The library is the only one to use the dependency in one binary, and
    # the other binary uses it directly.
    helpers.write(
        package,
        "include/hello/twice.h",
        "#pragma once\n\n#include <string>\n\n"
        "namespace hello {\n\nstd::string Twice();\n\n}  // namespace hello\n",
    )
    helpers.write(
        package,
        "src/twice.cpp",
        '#include "hello/twice.h"\n\n#include "greet/greet.h"\n\n'
        "namespace hello {\n\n"
        "std::string Twice() { return greet::Greeting() + greet::Greeting(); }"
        "\n\n}  // namespace hello\n",
    )
    helpers.write_main(
        package,
        _MAIN.replace("greet/greet.h", "hello/twice.h").replace(
            "greet::Greeting", "hello::Twice"
        ),
    )
    helpers.write(package, "src/bin/direct.cpp", _MAIN)

    for profile in ([], ["--release"]):
        for binary, output in (("hello", "oneone\n"), ("direct", "one\n")):
            ran = helpers.sacrist("run", *profile, "--bin", binary, cwd=package)
            assert ran.returncode == 0, ran.stderr
            assert ran.stdout == output


def test_a_header_only_package_has_a_dependency(tmp_path: pathlib.Path) -> None:
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v1" }}'
    )
    (package / "src" / "main.cpp").unlink()
    helpers.write(
        package,
        "include/hello/again.h",
        '#pragma once\n\n#include "greet/greet.h"\n',
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr


@pytest.mark.parametrize("preset", [True, False])
def test_the_headers_of_a_dependency_give_no_warnings(
    tmp_path: pathlib.Path, preset: bool
) -> None:
    greet = _greet(tmp_path)
    _commit(greet, {"include/greet/greet.h": _NOISY_GREET_H})
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", branch = "main" }}'
    )
    main = _MAIN.replace("return 0;", "return greet::Narrow(0L);")
    helpers.write_main(package, main)
    if not preset:
        manifest = package / "sacrist.toml"
        manifest.write_text(
            manifest.read_text(encoding="utf-8").replace(
                'preset = "strict"', 'warnings = ["everything"]'
            ),
            encoding="utf-8",
        )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "greet.h" not in built.stderr

    # The same header is refused as one of the package.
    helpers.write(package, "src/own.h", _NOISY_GREET_H)
    helpers.write_main(package, main.replace("greet/greet.h", "own.h"))
    built = helpers.sacrist("build", cwd=package)
    assert "own.h" in built.stderr
    assert (built.returncode != 0) == preset


def test_a_dependency_written_in_c_is_linked(tmp_path: pathlib.Path) -> None:
    # A project that names no language has C and C++.
    _commit(
        tmp_path / "count",
        {
            "CMakeLists.txt": _CMAKELISTS.replace(" LANGUAGES CXX", "")
            .replace("greet.cpp", "count.c")
            .replace("greet", "count"),
            "include/count/count.h": "#pragma once\n\n"
            '#ifdef __cplusplus\nextern "C"\n#endif\n'
            "    int Count(void);\n",
            "count.c": '#include "count/count.h"\n\n'
            "int Count(void) { return 3; }\n",
        },
    )
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path,
        f'greet = {{ git = "{greet}", tag = "v1" }}\n'
        f'count = {{ git = "{tmp_path / "count"}", branch = "main" }}',
    )
    helpers.write_main(
        package,
        _MAIN.replace(
            '#include "greet/greet.h"',
            '#include "count/count.h"\n#include "greet/greet.h"',
        ).replace('<< "\\n"', "<< Count() << '\\n'"),
    )

    assert _run(package) == "one3\n"


@pytest.mark.parametrize("stdlib", ["libc++", "libstdc++"])
def test_a_dependency_shares_containers_with_the_package(
    tmp_path: pathlib.Path, stdlib: str
) -> None:
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            "include/greet/greet.h": _GREET_H.replace(
                "#include <string>", "#include <string>\n#include <vector>"
            ).replace(
                "std::string Greeting();",
                "std::string Greeting(const std::vector<std::string>& names);",
            ),
            "greet.cpp": '#include "greet/greet.h"\n\n'
            "std::string greet::Greeting(const std::vector<std::string>& names)"
            " {\n  return names.at(1);\n}\n",
        },
    )
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", branch = "main" }}'
    )
    manifest = package / "sacrist.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "cxx = 23", f'cxx = 23\nstdlib = "{stdlib}"'
        ),
        encoding="utf-8",
    )
    helpers.write_main(
        package, _MAIN.replace("Greeting()", 'Greeting({"zero", "one"})')
    )

    for profile in ([], ["--release"]):
        ran = helpers.sacrist("run", *profile, cwd=package)
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "one\n"


def test_a_dependency_is_built_in_the_profile_and_standard_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            # As many libraries do, this one chooses a build type itself
            # when it is given none.
            "CMakeLists.txt": _CMAKELISTS.replace(
                "add_library(",
                "if(NOT CMAKE_BUILD_TYPE)\n"
                "  set(CMAKE_BUILD_TYPE MinSizeRel)\n"
                "endif()\n"
                "add_library(",
                1,
            ),
            "greet.cpp": """\
#include "greet/greet.h"

#include <string>

std::string greet::Greeting() {
  std::string text = std::to_string(__cplusplus);
#ifdef NDEBUG
  text += " ndebug";
#endif
#ifdef __OPTIMIZE__
  text += " optimized";
#endif
#ifdef __STRICT_ANSI__
  text += " strict";
#endif
  return text;
}
""",
        },
    )
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", branch = "main" }}'
    )

    assert _run(package) == "202302 strict\n"

    released = helpers.sacrist("run", "--release", cwd=package)
    assert released.stdout == "202302 ndebug optimized strict\n"

    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace("cxx = 23", "cxx = 20"), encoding="utf-8")
    assert _run(package) == "202002 strict\n"

    # None of the builds replaced another.
    assert _run(package) == "202002 strict\n"
    manifest.write_text(text, encoding="utf-8")
    assert _run(package) == "202302 strict\n"


def test_the_environment_does_not_reach_the_build_of_a_dependency(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v1" }}'
    )
    # A hook of git runs with the repository in the environment.
    mine = tmp_path / "mine"
    commit = _commit(mine, {"mine.txt": "mine\n"})
    monkeypatch.setenv("GIT_DIR", str(mine / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(mine))
    monkeypatch.setenv("GIT_INDEX_FILE", str(mine / ".git" / "index"))
    monkeypatch.setenv("DESTDIR", str(tmp_path / "elsewhere"))
    for variable in ("CFLAGS", "CXXFLAGS", "LDFLAGS"):
        monkeypatch.setenv(variable, "--no-such-flag")

    assert _run(package) == "one\n"

    assert not (tmp_path / "elsewhere").exists()
    for variable in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(variable)
    assert _git(mine, "rev-parse", "HEAD") == commit
    assert _git(mine, "status", "--porcelain") == ""
    assert _git(mine, "branch", "--list", "--format=%(refname)") == (
        "refs/heads/main"
    )


def test_the_tests_of_a_dependency_are_not_built(
    tmp_path: pathlib.Path,
) -> None:
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            "CMakeLists.txt": _CMAKELISTS
            + "include(CTest)\n"
            + "if(BUILD_TESTING)\n"
            + '  message(FATAL_ERROR "the tests need the network")\n'
            + "endif()\n"
        },
    )
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", branch = "main" }}'
    )

    assert _run(package) == "one\n"


def test_only_what_a_library_installs_is_built(tmp_path: pathlib.Path) -> None:
    # As fmt does, with an option of its own instead of BUILD_TESTING.
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            "CMakeLists.txt": _CMAKELISTS
            + "add_library(words STATIC words.cpp)\n"
            + "target_link_libraries(greet PRIVATE $<BUILD_INTERFACE:words>)\n"
            + "add_executable(greet-test test.cpp)\n",
            "words.cpp": "int Words() { return 1; }\n",
            "test.cpp": "#error this test does not compile\n",
        },
    )
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )

    assert _run(package) == "one\n"


def test_a_header_that_no_target_of_a_library_uses_is_generated(
    tmp_path: pathlib.Path,
) -> None:
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            "CMakeLists.txt": _CMAKELISTS
            + "add_custom_command(OUTPUT text.h\n"
            + "  COMMAND ${CMAKE_COMMAND} -E copy\n"
            + "    ${CMAKE_CURRENT_SOURCE_DIR}/text.in text.h)\n"
            + "add_custom_target(generate ALL DEPENDS text.h)\n"
            + "install(FILES ${CMAKE_CURRENT_BINARY_DIR}/text.h\n"
            + "  DESTINATION include/greet)\n",
            "text.in": '#pragma once\n\n#define TEXT "generated"\n',
        },
    )
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )
    helpers.write_main(
        package,
        _MAIN.replace("greet/greet.h", "greet/text.h").replace(
            "greet::Greeting()", "TEXT"
        ),
    )

    assert _run(package) == "generated\n"


def test_a_build_with_no_changes_compiles_nothing_again(
    tmp_path: pathlib.Path,
) -> None:
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, f'greet = {{ git = "{greet}", tag = "v1" }}'
    )
    first = helpers.sacrist("build", cwd=package)
    assert "cloning greet\n" in first.stderr
    assert "building greet\n" in first.stderr

    again = helpers.sacrist("build", cwd=package)

    assert again.returncode == 0, again.stderr
    assert again.stderr == "ninja: no work to do.\n"


def test_a_compiler_replaced_at_the_same_path_builds_the_dependency_again(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _greet(tmp_path)
    package = _new_package(tmp_path, 'greet = { git = "../greet", tag = "v1" }')
    run_clang = f'exec "{helpers.real("clang++")}" "$@"'
    compiler = helpers.script(tmp_path / "compiler", run_clang)
    monkeypatch.setenv("CXX", str(compiler))
    assert _run(package) == "one\n"

    helpers.script(tmp_path / "compiler", f"# Another one.\n{run_clang}")
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "building greet\n" in built.stderr


def test_a_commit_of_a_new_tag_alone_is_found(tmp_path: pathlib.Path) -> None:
    greet = _greet(tmp_path)
    package = _new_package(tmp_path, 'greet = { git = "../greet", tag = "v1" }')
    assert _run(package) == "one\n"

    # The commit is in no branch, and a tag that the clone has moved.
    _git(greet, "checkout", "--detach")
    tagged = _commit(greet, {"greet.cpp": _greet_cpp("tagged")})
    _git(greet, "tag", "v2")
    _git(greet, "tag", "--force", "v1")
    _git(greet, "switch", "main")
    _set_dependencies(
        package, f'greet = {{ git = "../greet", rev = "{tagged}" }}'
    )
    assert _run(package) == "tagged\n"

    _set_dependencies(package, 'greet = { git = "../greet", tag = "v1" }')
    assert _run(package) == "one\n"


@pytest.mark.parametrize("by_commit", [False, True])
def test_a_branch_takes_the_place_of_a_directory_of_branches(
    tmp_path: pathlib.Path, by_commit: bool
) -> None:
    greet = _greet(tmp_path)
    _git(greet, "branch", "next")
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "next" }'
    )
    assert _run(package) == "one\n"

    _git(greet, "branch", "--delete", "next")
    _git(greet, "switch", "--create", "next/two")
    commit = _commit(greet, {"greet.cpp": _greet_cpp("two")})
    reference = f'rev = "{commit}"' if by_commit else 'branch = "next/two"'
    _set_dependencies(package, f'greet = {{ git = "../greet", {reference} }}')

    assert _run(package) == "two\n"


@pytest.mark.parametrize(
    "setting",
    [
        "clone.defaultRemoteName=upstream",
        "core.autocrlf=true",
        "core.hooksPath={hooks}",
        "fetch.prune=true",
        "fetch.pruneTags=true",
        "fetch.recurseSubmodules=true",
        "init.templateDir={template}",
        "safe.bareRepository=explicit",
        "submodule.recurse=true",
    ],
)
def test_the_git_configuration_of_the_user_does_not_break_a_clone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, setting: str
) -> None:
    inner, middle = tmp_path / "inner", tmp_path / "middle"
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "protocol.file.allow")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "always")
    _commit(inner, {"text.h": '#define TEXT "inner"\n'})
    _commit(middle, {"README": "middle\n"})
    _git(middle, "submodule", "add", "../inner", "inner")
    _git(middle, "commit", "--message=Add inner")
    greet = _greet(tmp_path)
    _git(greet, "submodule", "add", "../middle", "middle")
    source = '#include "middle/inner/text.h"\n' + _greet_cpp("x").replace(
        '"x"', "TEXT"
    )
    check_lines = (
        "file(READ greet.cpp text HEX)\n"
        'if(text MATCHES "0d0a")\n'
        '  message(FATAL_ERROR "the ends of the lines changed")\n'
        "endif()\n"
    )
    _commit(
        greet,
        {"greet.cpp": source, "CMakeLists.txt": _CMAKELISTS + check_lines},
    )
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )
    hooks, template = tmp_path / "hooks", tmp_path / "template"
    for directory in (hooks, template / "hooks"):
        directory.mkdir(parents=True)
        for hook in ("post-checkout", "reference-transaction"):
            helpers.script(directory / hook, "exit 1")
    key, value = setting.format(hooks=hooks, template=template).split("=")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    monkeypatch.setenv("GIT_CONFIG_KEY_1", key)
    monkeypatch.setenv("GIT_CONFIG_VALUE_1", value)

    assert _run(package) == "inner\n"

    # The hooks would stop the commit of the test too.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    _commit(greet, {"greet.cpp": _greet_cpp("newer")})
    _git(greet, "tag", "v2")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    assert _run(package) == "newer\n"
    for tag, greeting in (("v2", "newer\n"), ("v1", "one\n")):
        _set_dependencies(
            package, f'greet = {{ git = "../greet", tag = "{tag}" }}'
        )
        assert _run(package) == greeting


def test_a_library_is_configured_from_scratch_after_a_failure(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            "CMakeLists.txt": _CMAKELISTS
            + "include(CheckIncludeFileCXX)\n"
            + "check_include_file_cxx(of_the_system.h HAS_HEADER)\n"
            + "if(NOT HAS_HEADER)\n"
            + '  message(FATAL_ERROR "the header is missing")\n'
            + "endif()\n"
        },
    )
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )
    system = tmp_path / "system"
    system.mkdir()
    monkeypatch.setenv("CPLUS_INCLUDE_PATH", str(system))
    built = helpers.sacrist("build", cwd=package)
    assert "the header is missing" in built.stderr

    (system / "of_the_system.h").touch()

    assert _run(package) == "one\n"


def test_the_package_registry_of_cmake_is_left_alone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = tmp_path / "user"
    monkeypatch.setenv("HOME", str(user))
    other = tmp_path / "other"
    helpers.write(other, "other-config.cmake", "")
    registered = ".cmake/packages/other/registered"
    helpers.write(user, registered, f"{other}\n")
    search = (
        "find_package(other CONFIG QUIET)\n"
        "if(other_FOUND)\n"
        '  message(FATAL_ERROR "found in the registry")\n'
        "endif()\n"
    )
    greet = _greet(tmp_path)
    _commit(
        greet,
        {
            # The policies of CMake 3.5 have export(PACKAGE) write to it.
            "CMakeLists.txt": _CMAKELISTS.replace(
                "VERSION 3.25", "VERSION 3.5"
            ).replace("FILE greet-config.cmake", "FILE greet-targets.cmake")
            + "install(FILES greet-config.cmake DESTINATION lib/cmake/greet)\n"
            + "export(PACKAGE greet)\n"
            + search,
            # The package that is generated reads this one.
            "greet-config.cmake": "include(\n"
            "  ${CMAKE_CURRENT_LIST_DIR}/greet-targets.cmake)\n" + search,
        },
    )
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )

    assert _run(package) == "one\n"

    assert [path for path in user.rglob("*") if path.is_file()] == [
        user / registered
    ]


def _errors(package: pathlib.Path) -> list[str]:
    """Builds a package, which must fail, and returns what the errors say."""
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 1, built.stderr
    assert "Traceback" not in built.stderr
    return [
        line.removeprefix("error: ").replace(f"{package}/", "")
        for line in built.stderr.splitlines()
        if line.startswith("error: ")
    ]


@pytest.mark.parametrize(
    ("dependency", "error"),
    [
        (
            'greet = { git = "../greet" }',
            (
                "[dependencies.greet]: tag is missing: one of tag, rev and "
                "branch must be set"
            ),
        ),
        (
            'greet = { git = "../greet", tag = "v1", branch = "main" }',
            (
                "[dependencies.greet]: tag is set beside branch: only one of "
                "tag, rev and branch must be set"
            ),
        ),
        (
            (
                'greet = { git = "../greet", branch = "a", rev = "1234567", '
                'tag = "b" }'
            ),
            (
                "[dependencies.greet]: tag is set beside rev and branch: only "
                "one of tag, rev and branch must be set"
            ),
        ),
        (
            'greet = { tag = "v1" }',
            (
                "[dependencies.greet]: git is missing: it must be the URL or "
                "the path of a git repository"
            ),
        ),
        (
            'greet = { git = "", tag = "v1" }',
            (
                '[dependencies.greet]: git is "", but must be the URL or the '
                "path of a git repository"
            ),
        ),
        (
            'greet = { git = "../greet", tag = 1 }',
            "[dependencies.greet]: tag is 1, but must be the name of a tag",
        ),
        (
            'greet = { git = "../greet", branch = "a\\u0000b" }',
            (
                '[dependencies.greet]: branch is "a\\u0000b", but must be the '
                "name of a branch"
            ),
        ),
        (
            'greet = { git = "../greet", rev = "main" }',
            (
                '[dependencies.greet]: rev is "main", but must be the hash of '
                "a commit, with at least 7 digits"
            ),
        ),
        (
            'greet = { git = "../greet", tags = "v1", tag = "v1" }',
            "[dependencies.greet]: unknown key tags: did you mean tag?",
        ),
        (
            'greet = "v1"',
            (
                '[dependencies]: greet is "v1", but must be a table, as in '
                "[dependencies.greet]"
            ),
        ),
        (
            '"gr eet" = { git = "../greet", tag = "v1" }',
            (
                '[dependencies]: "gr eet" is not a valid name: it must have '
                "only letters, digits, '-' and '_', and start with a letter"
            ),
        ),
    ],
)
def test_a_mistake_in_a_dependency_is_reported(
    tmp_path: pathlib.Path, dependency: str, error: str
) -> None:
    package = _new_package(tmp_path, dependency)

    assert _errors(package) == [f"sacrist.toml: {error}"]
    assert not list(_home().iterdir())


def test_dependencies_has_to_be_a_table(tmp_path: pathlib.Path) -> None:
    (tmp_path / "sacrist.toml").write_text(
        'dependencies = ["greet"]\n\n[package]\nname = "hello"\n',
        encoding="utf-8",
    )

    assert _errors(tmp_path) == [
        (
            'sacrist.toml: dependencies is ["greet"], but must be a table, as '
            "in [dependencies]"
        )
    ]


def test_a_clone_that_fails_names_the_dependency(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, 'greet = { git = "../nowhere", tag = "v1" }'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    # What git says comes first.
    assert str(tmp_path / "nowhere") in built.stderr
    assert built.stderr.endswith(
        "\nerror: dependency greet: could not clone the repository\n"
    )

    # Nothing is left of it: the next build clones the repository.
    (tmp_path / "greet").mkdir()
    _greet(tmp_path / "greet").rename(tmp_path / "nowhere")
    assert _run(package) == "one\n"


@pytest.mark.parametrize(
    ("reference", "error"),
    [
        ('tag = "v9"', 'could not get the tag "v9" from the repository'),
        # A branch is not a tag, and the other way around.
        ('tag = "main"', 'could not get the tag "main" from the repository'),
        ('branch = "v1"', 'the repository does not have the branch "v1"'),
        ('branch = "--all"', 'the repository does not have the branch "--all"'),
    ],
)
@pytest.mark.parametrize("cloned", [False, True])
def test_a_reference_that_does_not_exist_names_the_dependency(
    tmp_path: pathlib.Path, reference: str, error: str, cloned: bool
) -> None:
    _greet(tmp_path)
    package = _new_package(tmp_path, 'greet = { git = "../greet", tag = "v1" }')
    if cloned:
        assert _run(package) == "one\n"
    _set_dependencies(package, f'greet = {{ git = "../greet", {reference} }}')

    assert _errors(package) == [f"dependency greet: {error}"]


def test_a_commit_that_does_not_exist_names_the_dependency(
    tmp_path: pathlib.Path,
) -> None:
    _greet(tmp_path)
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", rev = "0123456789" }'
    )

    assert _errors(package) == [
        'dependency greet: the repository does not have the rev "0123456789"'
    ]


def test_a_submodule_that_cannot_be_cloned_names_the_dependency(
    tmp_path: pathlib.Path,
) -> None:
    _commit(tmp_path / "inner", {"text.h": "\n"})
    greet = _greet(tmp_path)
    _git(
        greet,
        *("-c", "protocol.file.allow=always"),
        *("submodule", "add", "../inner", "inner"),
    )
    _commit(greet, {})
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )

    for _ in range(2):
        assert _errors(package) == [
            "dependency greet: could not clone the submodules"
        ]


def test_a_library_that_does_not_build_names_the_dependency(
    tmp_path: pathlib.Path,
) -> None:
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )

    _commit(greet, {"greet.cpp": "#error no greeting today\n"})
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 1
    assert "no greeting today" in built.stderr
    assert built.stderr.endswith(
        "\nerror: dependency greet: the build of the library failed\n"
    )

    _commit(greet, {"CMakeLists.txt": 'message(FATAL_ERROR "no CMake today")'})
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 1
    assert "no CMake today" in built.stderr
    assert built.stderr.endswith(
        "\nerror: dependency greet: CMake could not configure the library\n"
    )


def test_a_library_that_installs_no_cmake_package_needs_a_recipe(
    tmp_path: pathlib.Path,
) -> None:
    recipe = (
        "so it needs a recipe, cmake/greet.cmake, which sacrist does not "
        "support yet"
    )
    no_package = (
        "dependency greet: the library installs no CMake package named greet, "
        + recipe
    )
    greet = _greet(tmp_path)
    package = _new_package(
        tmp_path, 'greet = { git = "../greet", branch = "main" }'
    )

    installs_nothing = _CMAKELISTS.split("install(", maxsplit=1)[0]
    _commit(greet, {"CMakeLists.txt": installs_nothing})
    assert _errors(package) == [no_package]
    # The library is built by now, and the error is the same.
    assert _errors(package) == [no_package]

    # The CMake package has another name.
    another = _CMAKELISTS.replace("greet-config", "salute-config")
    _commit(greet, {"CMakeLists.txt": another})
    assert _errors(package) == [no_package]

    _git(greet, "rm", "CMakeLists.txt")
    _commit(greet, {})
    assert _errors(package) == [
        f"dependency greet: the library has no CMakeLists.txt, {recipe}"
    ]


def test_git_is_only_needed_with_a_dependency(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _greet(tmp_path)
    package = _new_package(tmp_path, "")
    helpers.write_main(package, "int main() { return 0; }\n")
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in ("clang", "clang++", "ld.lld", "cmake", "ninja"):
        (tools / tool).symlink_to(helpers.real(tool))
    monkeypatch.setenv("PATH", str(tools))
    assert _run(package) == ""

    _set_dependencies(package, 'greet = { git = "../greet", tag = "v1" }')
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert built.stderr == (
        "error: the toolchain cannot build:\n"
        "  git was not found: sacrist needs git 2.29 or later, as `git` in "
        "PATH\n"
    )
