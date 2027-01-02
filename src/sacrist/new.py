"""`sacrist new`: create a package."""

from collections.abc import Mapping
import enum
import os
import pathlib
import re
import shutil
import string
import subprocess
import sys

from sacrist import editions
from sacrist import errors
from sacrist import git as git_lib
from sacrist import lockfile
from sacrist import namespaces
from sacrist import package as package_lib

_MANIFEST = """\
[package]
name = "{name}"
version = "0.1.0"
edition = "{edition}"
cxx = {cxx}

[lints]
preset = "{preset}"

[dev-dependencies]
googletest = {{ git = "https://github.com/google/googletest", \
tag = "v1.17.0", provides = ["GTest"], targets = ["GTest::gtest_main"], \
for = ["test"] }}
benchmark = {{ git = "https://github.com/google/benchmark", \
tag = "v1.9.5", targets = ["benchmark::benchmark_main"], \
options = {{ BENCHMARK_ENABLE_TESTING = false }}, for = ["bench"] }}
"""

# The commits of the tags above, for the lockfile. With them, a build that
# needs neither library does not clone it to find its commit. `git ls-remote
# --tags <url> '<tag>*'` shows them: for an annotated tag, the commit is the
# hash of the line that ends in `^{}`.
_COMMITS = {
    "googletest": "52eb8108c5bdec04579160ae17225d66034bd723",
    "benchmark": "192ef10025eb2c4cdd392bc502f0c852196baa48",
}

# The library of a package with its test and its benchmark, by their path from
# the root. `$directory` is that of the public headers in `include/`, and
# `$name` is the name of the files and of the namespace.
_LIBRARY = {
    "include/$directory/$name.h": """\
#pragma once

#include <string>
#include <string_view>

namespace $name {

// Returns the greeting for `name`, such as "Hello, world!".
std::string Hello(std::string_view name);

}  // namespace $name
""",
    "src/$name.cpp": """\
#include "$directory/$name.h"

#include <string>
#include <string_view>

namespace $name {

std::string Hello(std::string_view name) {
  return "Hello, " + std::string(name) + "!";
}

}  // namespace $name
""",
    "src/${name}_test.cpp": """\
#include "$directory/$name.h"

#include <gtest/gtest.h>

namespace $name {
namespace {

TEST(HelloTest, GreetsByName) { EXPECT_EQ(Hello("world"), "Hello, world!"); }

}  // namespace
}  // namespace $name
""",
    "bench/${name}_bench.cpp": """\
#include <benchmark/benchmark.h>

#include "$directory/$name.h"

namespace $name {
namespace {

void BM_Hello(benchmark::State& state) {
  for (auto _ : state) {
    benchmark::DoNotOptimize(Hello("world"));
  }
}

BENCHMARK(BM_Hello);

}  // namespace
}  // namespace $name
""",
}

# The binary, as the library above.
_MAIN = {
    "src/main.cpp": """\
#include <iostream>

#include "$directory/$name.h"

int main() {
  std::cout << $name::Hello("world") << "\\n";
  return 0;
}
""",
}

# The names that the files of a library cannot have, besides those that end as
# the ones of the tests do: `src/main.cpp` is the binary, and the others would
# hide `<gtest/gtest.h>` and the like behind the header of the package.
_TAKEN_FILES = ("benchmark", "gmock", "gtest", "main")

# How much of the name of a package the files of its library have, so that the
# longest one, the benchmark, can still name a binary.
_LONGEST_START = package_lib.LONGEST_NAME - len("_lib_bench")

_GITIGNORE = """\
/build/
/compile_commands.json
"""

# What git says when neither the directory nor one above it has a repository.
_NO_REPOSITORY = "not a git repository (or any "


class Vcs(enum.Enum):
    """The repository of a new package. The value is that of `--vcs`."""

    GIT = "git"
    NONE = "none"


def new_package(
    path: pathlib.Path, vcs: Vcs, preset: str, is_library: bool
) -> None:
    """Creates a package in a new directory.

    The package has a library with one function, a unit test and a benchmark of
    it, a lockfile and, unless it is a library alone, a binary that calls the
    function. It has the newest edition, and its sources pass each preset
    without a warning. It gets a git repository too, unless it is already
    inside one. If git cannot create it, the package is created all the same,
    with a warning on stderr.

    Args:
        path: The directory to create. Its last component names the package.
        vcs: The repository to create.
        preset: The preset of its `[lints]`, one of `editions.PRESETS`.
        is_library: Whether it is a library alone, with no binary.

    Raises:
        errors.SacristError: The path already exists, or its last component
            is not a valid package name.
    """
    # A link that points nowhere exists too.
    if os.path.lexists(path):
        raise errors.SacristError(f"{path} already exists")
    package_lib.check_name(path.name)
    path.mkdir(parents=True)
    (path / "sacrist.toml").write_text(
        _MANIFEST.format(
            name=path.name,
            edition=editions.NEWEST,
            cxx=package_lib.DEFAULT_CXX,
            preset=preset,
        ),
        encoding="utf-8",
    )
    # With the class that writes it after a build, the file is the same.
    package, _ = package_lib.read_package(path)
    lockfile.Lockfile(path).update(package.all_dependencies, _COMMITS)
    _write_sources(path, _LIBRARY if is_library else _LIBRARY | _MAIN)
    (path / ".gitignore").write_text(_GITIGNORE, encoding="utf-8")
    if vcs is Vcs.NONE:
        return
    problem = _create_repository(path)
    if problem is not None:
        print(f"warning: created no git repository: {problem}", file=sys.stderr)


def _write_sources(path: pathlib.Path, sources: Mapping[str, str]) -> None:
    """Writes sources of a new package.

    Args:
        path: The root of the package, whose last component names it.
        sources: The text of each source by its path from the root, both with
            the variables of `_LIBRARY`.
    """
    variables = {
        "directory": path.name.replace("-", "_"),
        "name": _library_name(path.name),
    }
    for source, text in sources.items():
        file = path / string.Template(source).substitute(variables)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(
            string.Template(text).substitute(variables), encoding="utf-8"
        )


def _library_name(package: str) -> str:
    """Returns the name of the files and of the namespace of a library.

    It is that of the package, or the start of a long one, unless it cannot
    name all of them.

    Args:
        package: The name of the package.
    """
    # Two `_` together are reserved for the compiler.
    name = re.sub("[-_]+", "_", package)
    if len(name) > _LONGEST_START:
        name = name[:_LONGEST_START].rstrip("_")
    if (
        name in _TAKEN_FILES
        or name.endswith("_test")
        or namespaces.is_taken(name)
    ):
        return f"{name.rstrip('_')}_lib"
    return name


def _create_repository(path: pathlib.Path) -> str | None:
    """Creates a git repository in a new package, unless it is in one.

    Args:
        path: The root of the package, which sacrist has just created.

    Returns:
        Why git could not create the repository, or None if there is one.
    """
    try:
        found = _git(path, "rev-parse", "--git-dir")
        if not found.returncode:
            return None
        # git also fails in a repository that it refuses to read, such as
        # that of another user. The package is inside it all the same.
        if _NO_REPOSITORY not in found.stderr:
            return _failure(found)
        created = _git(path, "init")
    except FileNotFoundError:
        return "git is not in PATH"
    except OSError as error:
        return str(error)
    if created.returncode:
        # git may fail halfway, and leave what is not a repository yet.
        shutil.rmtree(path / ".git", ignore_errors=True)
        return _failure(created)
    return None


def _git(path: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Runs git in a directory, whatever repository the environment names.

    Args:
        path: The directory.
        *args: The arguments of git.

    Returns:
        The finished process, with its messages in English.

    Raises:
        OSError: git cannot be run.
    """
    return subprocess.run(
        ["git", *args],
        cwd=path,
        check=False,
        env={**git_lib.without_repository(os.environ), "LC_ALL": "C"},
        capture_output=True,
        text=True,
        errors="replace",
    )


def _failure(process: subprocess.CompletedProcess[str]) -> str:
    """Returns why git failed, without the hints that it prints before."""
    message = process.stderr.rpartition("fatal: ")[2].strip()
    return message or f"git failed with status {process.returncode}"
