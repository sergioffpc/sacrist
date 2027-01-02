"""End-to-end tests of the test and the benchmark that `sacrist new` writes.

There is no network, so small libraries stand in for GoogleTest and Google
Benchmark. git is told to find them in place of those on GitHub, and the
package is the one that `sacrist new` writes.
"""

import json
import os
import pathlib
import tomllib

import helpers
import pytest

# Both libraries are one that registers functions and runs them in its `main`.
# Google Benchmark looks for GoogleTest unless its own tests are off.
_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.25)
project(@package@ LANGUAGES CXX)
option(BENCHMARK_ENABLE_TESTING "Build the tests" ON)
if("@package@" STREQUAL "benchmark" AND BENCHMARK_ENABLE_TESTING)
  message(FATAL_ERROR "GoogleTest is missing")
endif()
add_library(@target@ main.cpp)
target_include_directories(@target@ PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
install(TARGETS @target@ EXPORT targets)
install(DIRECTORY include/ DESTINATION include)
install(EXPORT targets
  FILE @package@Config.cmake
  NAMESPACE @package@::
  DESTINATION lib/cmake/@package@)
"""

# As the real one does, it brings names of the C library, and its header is read
# after that of the package.
_GTEST_H = """\
#pragma once

#include <math.h>
#include <signal.h>
#include <time.h>

#include <ostream>

namespace testing {

using Function = void (*)();

const Function* Register(const char* name, Function function);

void Expect(bool condition, const char* text);

}  // namespace testing

#define TEST(suite, name)                                    \\
  static void suite##_##name();                              \\
  [[maybe_unused]] static const ::testing::Function* const   \\
      test_of_##suite##_##name =                             \\
          ::testing::Register(#suite "." #name, suite##_##name); \\
  static void suite##_##name()

#define EXPECT_EQ(left, right) \\
  ::testing::Expect((left) == (right), #left " == " #right)
"""

_GTEST_MAIN = """\
#include <iostream>
#include <string>
#include <utility>
#include <vector>

#include "gtest/gtest.h"

namespace testing {
namespace {

bool failed = false;

std::vector<std::pair<std::string, Function>>& Tests() {
  static auto& tests = *new std::vector<std::pair<std::string, Function>>;
  return tests;
}

}  // namespace

const Function* Register(const char* name, Function function) {
  Tests().emplace_back(name, function);
  return nullptr;
}

void Expect(bool condition, const char* text) {
  if (!condition) {
    failed = true;
    std::cout << "expected " << text << "\\n";
  }
}

}  // namespace testing

int main() {
  for (const auto& [name, function] : testing::Tests()) {
    function();
    std::cout << name << " ran\\n";
  }
  return testing::failed ? 1 : 0;
}
"""

_BENCHMARK_H = """\
#pragma once

namespace benchmark {

class State {
 public:
  struct [[maybe_unused]] Value {};
  struct Iterator {
    int left;
    bool operator!=(const Iterator& other) const { return left != other.left; }
    void operator++() { --left; }
    Value operator*() const { return {}; }
  };

  Iterator begin() { return {3}; }
  Iterator end() { return {0}; }
};

using Function = void (*)(State&);

const Function* Register(const char* name, Function function);

template <typename T>
void DoNotOptimize(T&&) {}

}  // namespace benchmark

#define BENCHMARK(function)                                    \\
  [[maybe_unused]] static const ::benchmark::Function* const   \\
      benchmark_of_##function =                                \\
          ::benchmark::Register(#function, function)
"""

_BENCHMARK_MAIN = """\
#include "benchmark/benchmark.h"

#include <iostream>
#include <string>
#include <utility>
#include <vector>

namespace benchmark {
namespace {

std::vector<std::pair<std::string, Function>>& Benchmarks() {
  static auto& all = *new std::vector<std::pair<std::string, Function>>;
  return all;
}

}  // namespace

const Function* Register(const char* name, Function function) {
  Benchmarks().emplace_back(name, function);
  return nullptr;
}

}  // namespace benchmark

int main() {
  for (const auto& [name, function] : benchmark::Benchmarks()) {
    benchmark::State state;
    function(state);
    std::cout << name << " measured\\n";
  }
  return 0;
}
"""


# Names of a package, the directory of its headers, and the name of its files
# and of its namespace.
_NAMES = (
    # Those that can name a file and a namespace, with a `-` as a `_`.
    ("Hello", "Hello", "Hello"),
    ("test", "test", "test"),
    ("a-b", "a_b", "a_b"),
    # Two `_` together are reserved for the compiler.
    ("a--b", "a__b", "a_b"),
    # The file of the binary, and one that would be a test.
    ("main", "main", "main_lib"),
    ("foo-test", "foo_test", "foo_test_lib"),
    ("foo_test", "foo_test", "foo_test_lib"),
    # Their header would hide that of a library.
    ("gtest", "gtest", "gtest_lib"),
    ("benchmark", "benchmark", "benchmark_lib"),
    # A keyword, another token, and namespaces of others.
    ("class", "class", "class_lib"),
    ("and", "and", "and_lib"),
    ("std", "std", "std_lib"),
    ("testing", "testing", "testing_lib"),
    # Functions and types of the C library, the last one by its form.
    ("log", "log", "log_lib"),
    ("signal", "signal", "signal_lib"),
    ("tm", "tm", "tm_lib"),
    ("time-t", "time_t", "time_t_lib"),
    # What a header of libstdc++ cannot be read with.
    ("flush", "flush", "flush_lib"),
    # Macros.
    ("linux", "linux", "linux_lib"),
    ("errno", "errno", "errno_lib"),
    ("EOF", "EOF", "EOF_lib"),
    # The name of the benchmark would be too long.
    ("a" * 64, "a" * 64, "a" * 54),
    (f"{'a' * 53}-{'b' * 10}", f"{'a' * 53}_{'b' * 10}", "a" * 53),
    (f"{'a' * 49}_tests", f"{'a' * 49}_tests", f"{'a' * 49}_test_lib"),
)

# Those that a library alone is tried with too: both have the same sources.
_LIBRARY_NAMES = (
    *("a-b", "main", "foo-test", "foo_test", "gtest", "benchmark"),
    *("class", "log"),
)


def _redirect_github(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> pathlib.Path:
    """Has git look for what is on GitHub in a directory of the test.

    Returns:
        The directory, which does not exist yet.
    """
    github = tmp_path / "github"
    configuration = tmp_path / "gitconfig"
    configuration.write_text(
        f'[url "{github.as_uri()}/"]\n\tinsteadOf = https://github.com/\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(configuration))
    return github


@pytest.fixture(name="libraries")
def _libraries(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, str]:
    """Puts the small libraries where git looks for the real ones.

    Returns:
        The commit of each one, by the name of the dependency.
    """
    google = _redirect_github(tmp_path, monkeypatch) / "google"
    google.mkdir(parents=True)
    commits = {}
    for name, tag, package, target, files in (
        (
            "googletest",
            "v1.17.0",
            "GTest",
            "gtest_main",
            {"include/gtest/gtest.h": _GTEST_H, "main.cpp": _GTEST_MAIN},
        ),
        (
            "benchmark",
            "v1.9.5",
            "benchmark",
            "benchmark_main",
            {
                "include/benchmark/benchmark.h": _BENCHMARK_H,
                "main.cpp": _BENCHMARK_MAIN,
            },
        ),
    ):
        cmakelists = _CMAKELISTS.replace("@package@", package).replace(
            "@target@", target
        )
        commits[name] = helpers.commit(
            google / name, {"CMakeLists.txt": cmakelists, **files}
        )
        helpers.git(google / name, "tag", tag)
    return commits


def _new(
    parent: pathlib.Path,
    preset: str,
    name: str = "hello",
    template: str = "--bin",
) -> pathlib.Path:
    """Creates a package with `sacrist new`.

    Args:
        parent: The directory to create it in.
        preset: The preset of the package.
        name: The name of the package.
        template: The option that says what the package is: `--bin` or `--lib`.

    Returns:
        Its root.
    """
    created = helpers.sacrist(
        "new", "--preset", preset, template, name, cwd=parent
    )
    assert created.returncode == 0, created.stderr
    return parent / name


def _lock(package: pathlib.Path) -> str:
    """Returns the text of the lockfile of a package."""
    return (package / "sacrist.lock").read_text(encoding="utf-8")


def _with_commits(lock: str, commits: dict[str, str]) -> str:
    """Returns the text of a lockfile with other commits in it.

    Args:
        lock: The text of the lockfile.
        commits: The commit of every dependency in it, by its name.
    """
    packages = tomllib.loads(lock)["package"]
    assert {package["name"] for package in packages} == set(commits)
    for package in packages:
        lock = lock.replace(package["commit"], commits[package["name"]])
    return lock


def _lock_to(package: pathlib.Path, commits: dict[str, str]) -> None:
    """Locks a new package to the commits of the small libraries.

    Nobody can make a commit with the hash of a real one.
    """
    helpers.write(
        package, "sacrist.lock", _with_commits(_lock(package), commits)
    )


def _output(package: pathlib.Path, *args: str) -> str:
    """Runs sacrist with `--locked`, with no error and no warning.

    Returns:
        What it prints on stdout.
    """
    ran = helpers.sacrist(*args, "--locked", cwd=package)
    assert ran.returncode == 0, ran.stderr
    assert "warning" not in ran.stderr
    return ran.stdout


def _check_run(package: pathlib.Path, template: str) -> None:
    """Checks that `sacrist run` greets, or has no binary to run in a library.

    Args:
        package: The root of the package.
        template: The option that the package was created with.
    """
    if template == "--bin":
        assert _output(package, "run") == "Hello, world!\n"
        assert (package / "build" / "debug" / package.name).is_file()
        return
    ran = helpers.sacrist("run", "--locked", cwd=package)
    assert ran.returncode == 1
    assert ran.stdout == ""
    assert "warning" not in ran.stderr
    # It is built all the same.
    assert ran.stderr.endswith(
        "error: the package has no binary to run: there is no src/main.cpp, "
        "no binary in src/bin/ and no [[bin]] in the manifest\n"
    )
    assert (package / "build" / "debug" / f"lib{package.name}.a").is_file()


def _seen_by_clangd(package: pathlib.Path) -> set[str]:
    """Returns the sources that `compile_commands.json` has, from the root."""
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return {
        os.path.relpath(
            pathlib.Path(entry["directory"], entry["file"]), package
        )
        for entry in commands
    }


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_new_package_runs_without_a_network_or_its_dev_dependencies(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, preset: str
) -> None:
    # There is nothing there, so git would fail.
    _redirect_github(tmp_path, monkeypatch)
    package = _new(tmp_path, preset)
    lock = _lock(package)

    assert _output(package, "run") == "Hello, world!\n"
    assert _output(package, "run", "--release") == "Hello, world!\n"

    assert _lock(package) == lock
    assert list(helpers.home().iterdir()) == []


@pytest.mark.parametrize(
    ("template", "library"),
    [
        ("--bin", {"src/hello.cpp", "src/main.cpp"}),
        ("--lib", {"src/hello.cpp"}),
    ],
)
@pytest.mark.parametrize("preset", ["default", "strict"])
def test_the_test_and_the_benchmark_of_a_new_package_run(
    tmp_path: pathlib.Path,
    libraries: dict[str, str],
    preset: str,
    template: str,
    library: set[str],
) -> None:
    package = _new(tmp_path, preset, template=template)
    _lock_to(package, libraries)
    helpers.git(package, "add", "--all")
    test, benchmark = "src/hello_test.cpp", "bench/hello_bench.cpp"

    _check_run(package, template)
    assert _seen_by_clangd(package) == library

    assert _output(package, "test") == "HelloTest.GreetsByName ran\n"
    assert _seen_by_clangd(package) == {*library, test}

    # It is built in release, where the library for the test is not.
    assert _output(package, "bench") == "BM_Hello measured\n"
    assert _seen_by_clangd(package) == {*library, benchmark}

    tested = _output(package, "test", "--release")
    assert tested == "HelloTest.GreetsByName ran\n"
    assert _seen_by_clangd(package) == {*library, test, benchmark}

    assert _output(package, "build", "--release") == ""
    assert (package / "build" / "release" / "libhello.a").is_file()
    _check_run(package, template)
    assert _seen_by_clangd(package) == {*library, test}

    # No command changed what `new` wrote, or left something beside it.
    assert helpers.git(package, "diff", "--name-only") == ""
    untracked = helpers.git(package, "ls-files", "--others", "-X", ".gitignore")
    assert untracked == ""


# The first standard that the sources of the package build in, and the newest.
@pytest.mark.parametrize("cxx", [17, 26])
@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_new_package_may_have_another_standard(
    tmp_path: pathlib.Path, libraries: dict[str, str], preset: str, cxx: int
) -> None:
    package = _new(tmp_path, preset)
    _lock_to(package, libraries)
    manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
    assert "\ncxx = 23\n" in manifest
    helpers.write(
        package,
        "sacrist.toml",
        manifest.replace("\ncxx = 23\n", f"\ncxx = {cxx}\n"),
    )

    assert _output(package, "run") == "Hello, world!\n"
    assert _output(package, "test") == "HelloTest.GreetsByName ran\n"
    assert _output(package, "bench") == "BM_Hello measured\n"


def test_the_test_of_a_new_package_fails_if_the_greeting_changes(
    tmp_path: pathlib.Path, libraries: dict[str, str]
) -> None:
    package = _new(tmp_path, "default")
    _lock_to(package, libraries)
    source = (package / "src" / "hello.cpp").read_text(encoding="utf-8")
    helpers.write(
        package, "src/hello.cpp", source.replace("Hello, ", "Goodbye, ")
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1, tested.stderr
    assert 'expected Hello("world") == "Hello, world!"' in tested.stdout


def test_the_lockfile_of_a_new_package_is_the_one_that_a_build_writes(
    tmp_path: pathlib.Path, libraries: dict[str, str]
) -> None:
    package = _new(tmp_path, "default")
    written_by_new = _lock(package)
    helpers.unlock(package)

    # It finds the commits of the tags that the manifest has.
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _lock(package) == _with_commits(written_by_new, libraries)


@pytest.mark.parametrize(
    ("command", "name"), [("test", "googletest"), ("bench", "benchmark")]
)
@pytest.mark.usefixtures("libraries")
def test_a_new_package_takes_the_commits_it_is_locked_to_and_not_the_tags(
    tmp_path: pathlib.Path, command: str, name: str
) -> None:
    package = _new(tmp_path, "default")
    (commit,) = (
        locked["commit"]
        for locked in tomllib.loads(_lock(package))["package"]
        if locked["name"] == name
    )

    # The library that git finds has the tag, and not the commit.
    refused = helpers.sacrist(command, cwd=package)

    assert refused.returncode == 1
    assert (
        f"error: dependency {name}: the repository does not have the commit "
        f"{commit} of sacrist.lock"
    ) in refused.stderr


@pytest.mark.parametrize(
    ("template", "name", "directory", "library"),
    [
        *(("--bin", *names) for names in _NAMES),
        *(("--lib", *names) for names in _NAMES if names[0] in _LIBRARY_NAMES),
    ],
)
def test_the_library_has_the_name_of_the_package_if_it_can(
    tmp_path: pathlib.Path,
    libraries: dict[str, str],
    name: str,
    directory: str,
    library: str,
    template: str,
) -> None:
    # It has libstdc++, and the strict preset has libc++ and more warnings.
    preset = "default" if name == "flush" else "strict"
    package = _new(tmp_path, preset, name, template)
    _lock_to(package, libraries)

    sources = {
        path.relative_to(package).as_posix(): path.read_text(encoding="utf-8")
        for path in package.rglob("*")
        if path.suffix in (".cpp", ".h")
    }
    main = sources.pop("src/main.cpp", None)
    assert set(sources) == {
        f"include/{directory}/{library}.h",
        f"src/{library}.cpp",
        f"src/{library}_test.cpp",
        f"bench/{library}_bench.cpp",
    }
    if template == "--bin":
        assert main is not None
        assert f'{library}::Hello("world")' in main
    else:
        assert main is None
    _check_run(package, template)
    assert _output(package, "test") == "HelloTest.GreetsByName ran\n"
    assert _output(package, "bench") == "BM_Hello measured\n"


@pytest.mark.parametrize("name", ["shapes", "a-b"])
@pytest.mark.parametrize("preset", ["default", "strict"])
def test_another_package_uses_a_new_library_with_a_recipe(
    tmp_path: pathlib.Path, preset: str, name: str
) -> None:
    library = _new(tmp_path, preset, name, "--lib")
    helpers.git(library, "add", "--all")
    helpers.git(library, "commit", "--message=Create the library")
    helpers.git(library, "tag", "v0.1.0")
    package = helpers.hello_world(tmp_path, preset=preset)
    helpers.set_dependencies(
        package, f'{name} = {{ git = "../{name}", tag = "v0.1.0" }}'
    )
    stem = name.replace("-", "_")
    # The one of the README.
    helpers.write(
        package,
        f"cmake/{name}.cmake",
        f"add_library({name} ${{{name}_SOURCE_DIR}}/src/{stem}.cpp)\n"
        f"target_include_directories({name} PUBLIC "
        f"${{{name}_SOURCE_DIR}}/include)\n",
    )
    helpers.write_main(
        package,
        "#include <iostream>\n\n"
        f'#include "{stem}/{stem}.h"\n\n'
        "int main() {\n"
        f'  std::cout << {stem}::Hello("{name}") << "\\n";\n'
        "  return 0;\n"
        "}\n",
    )

    assert helpers.run(package) == f"Hello, {name}!\n"
