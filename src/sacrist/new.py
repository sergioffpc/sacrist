"""`sacrist new`: create a package."""

import enum
import os
import pathlib
import shutil
import subprocess
import sys

from sacrist import editions
from sacrist import errors
from sacrist import git as git_lib
from sacrist import lockfile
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

# The sources of the package, by their path from its root. `@` stands for the
# directory of its public headers in `include/`. That is all that depends on
# the name of the package: a namespace with the name could be a keyword, or
# something that a header of the system declares, such as `log`.
_SOURCES = {
    "include/@/greeting.h": """\
#pragma once

#include <string>
#include <string_view>

namespace greeting {

// Returns the greeting for `name`, such as "Hello, world!".
std::string Hello(std::string_view name);

}  // namespace greeting
""",
    "src/greeting.cpp": """\
#include "@/greeting.h"

#include <string>
#include <string_view>

namespace greeting {

std::string Hello(std::string_view name) {
  return "Hello, " + std::string(name) + "!";
}

}  // namespace greeting
""",
    "src/greeting_test.cpp": """\
#include "@/greeting.h"

#include <gtest/gtest.h>

namespace {

TEST(HelloTest, GreetsByName) {
  EXPECT_EQ(greeting::Hello("world"), "Hello, world!");
}

}  // namespace
""",
    "src/main.cpp": """\
#include <iostream>

#include "@/greeting.h"

int main() {
  std::cout << greeting::Hello("world") << "\\n";
  return 0;
}
""",
    "bench/hello.cpp": """\
#include <benchmark/benchmark.h>

#include "@/greeting.h"

namespace {

void BM_Hello(benchmark::State& state) {
  for (auto _ : state) {
    benchmark::DoNotOptimize(greeting::Hello("world"));
  }
}

BENCHMARK(BM_Hello);

}  // namespace
""",
}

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


def new_package(path: pathlib.Path, vcs: Vcs, preset: str) -> None:
    """Creates a package in a new directory.

    The package has a library with one function, a binary that calls it, a
    unit test and a benchmark of it, and a lockfile. It has the newest
    edition, and its sources pass each preset without a warning. It gets a git
    repository too, unless it is already inside one. If git cannot create it,
    the package is created all the same, with a warning on stderr.

    Args:
        path: The directory to create. Its last component names the package.
        vcs: The repository to create.
        preset: The preset of its `[lints]`, one of `editions.PRESETS`.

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
    headers = path.name.replace("-", "_")
    for source, text in _SOURCES.items():
        file = path / source.replace("@", headers)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text.replace("@", headers), encoding="utf-8")
    (path / ".gitignore").write_text(_GITIGNORE, encoding="utf-8")
    if vcs is Vcs.NONE:
        return
    problem = _create_repository(path)
    if problem is not None:
        print(f"warning: created no git repository: {problem}", file=sys.stderr)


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
