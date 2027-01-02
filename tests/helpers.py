"""Shared by the end-to-end tests, which run the sacrist command line."""

import os
import pathlib
import shutil
import signal
import subprocess
import sys
import threading

import pytest

# A library that installs a CMake package. It is a shared one, unless whoever
# builds it says otherwise.
GREET_CMAKELISTS = """\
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

GREET_H = """\
#pragma once

#include <string>

namespace greet {

std::string Greeting();

}  // namespace greet
"""

GREET_MAIN = """\
#include <iostream>

#include "greet/greet.h"

int main() {
  std::cout << greet::Greeting() << "\\n";
  return 0;
}
"""

# A library that stands in for GoogleTest, as the tests have no network. Its
# `TEST` registers a test in a global variable too, and its `main` is in a
# library of its own.
CHECK_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.25)
project(check LANGUAGES CXX)
add_library(check check.cpp)
target_include_directories(check PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
add_library(check_main main.cpp)
target_link_libraries(check_main PUBLIC check)
install(TARGETS check check_main EXPORT check-targets)
install(DIRECTORY include/ DESTINATION include)
install(EXPORT check-targets
  FILE check-config.cmake
  NAMESPACE check::
  DESTINATION lib/cmake/check)
"""

_CHECK_H = """\
#pragma once

namespace check {

class Registration {
 public:
  Registration(const char* name, void (*body)());
};

void Expect(bool condition, const char* text);

int RunAll();

}  // namespace check

#define TEST(suite, name)                                       \\
  static void suite##_##name();                                 \\
  static const check::Registration registration_##suite##_##name( \\
      #suite "." #name, suite##_##name);                        \\
  static void suite##_##name()

#define EXPECT(condition) check::Expect(condition, #condition)
"""

_CHECK_CPP = """\
#include "check/check.h"

#include <cstdio>
#include <vector>

namespace check {
namespace {

struct Test {
  const char* name;
  void (*body)();
};

std::vector<Test>& Tests() {
  static auto* const tests = new std::vector<Test>;
  return *tests;
}

bool failed = false;

// Flushed at once: the next test may end the program.
void Print(const char* what, const char* text) {
  std::printf("%s %s\\n", what, text);
  std::fflush(stdout);
}

}  // namespace

Registration::Registration(const char* name, void (*body)()) {
  Tests().push_back({name, body});
}

void Expect(bool condition, const char* text) {
  if (!condition) {
    failed = true;
    Print("expected", text);
  }
}

int RunAll() {
  int failures = 0;
  for (const Test& test : Tests()) {
    failed = false;
    Print("run", test.name);
    test.body();
    Print(failed ? "FAILED" : "ok", test.name);
    failures += failed ? 1 : 0;
  }
  return failures == 0 ? 0 : 1;
}

}  // namespace check
"""

_CHECK_MAIN = """\
#include "check/check.h"

int main() { return check::RunAll(); }
"""

# What `[dev-dependencies]` has for it, in a package beside it.
CHECK = (
    'check = { git = "../check", tag = "v1", targets = ["check::check_main"], '
    'for = ["test"] }'
)


def sacrist(
    *args: str, cwd: pathlib.Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs the sacrist command line.

    Args:
        *args: The arguments of sacrist.
        cwd: The directory to run it in.
        env: The environment. Defaults to that of the tests.

    Returns:
        The finished process, with its exit code, stdout and stderr.
    """
    return subprocess.run(
        [sys.executable, "-m", "sacrist", *args],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def write_main(package: pathlib.Path, source: str) -> None:
    """Replaces the `src/main.cpp` of a package."""
    (package / "src" / "main.cpp").write_text(source, encoding="utf-8")


def write(root: pathlib.Path, path: str, content: str) -> None:
    """Writes a file, given its path from a root."""
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


def real(tool: str) -> str:
    """Returns the path of a tool of the machine that runs the tests."""
    path = shutil.which(tool)
    assert path is not None, f"the tests need {tool}"
    return path


def script(path: pathlib.Path, body: str) -> pathlib.Path:
    """Writes an executable shell script.

    Returns:
        Its path.
    """
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def without_ccache(tmp_path: pathlib.Path) -> dict[str, str]:
    """Returns an environment whose `PATH` has every program but ccache."""
    return without(tmp_path, "ccache")


def without(tmp_path: pathlib.Path, missing: str) -> dict[str, str]:
    """Returns an environment whose `PATH` has every program but one."""
    programs = tmp_path / "programs"
    programs.mkdir()
    for directory in os.environ["PATH"].split(os.pathsep):
        if os.path.isdir(directory):
            for program in pathlib.Path(directory).iterdir():
                link = programs / program.name
                if program.name != missing and not link.is_symlink():
                    link.symlink_to(program)
    return {**os.environ, "PATH": str(programs)}


def git(repository: pathlib.Path, *args: str) -> str:
    """Runs git in a repository and returns what it prints.

    Args:
        repository: The directory to run it in.
        *args: The arguments of git, which must not fail. A commit has the
            author of the tests.

    Returns:
        What it prints, without the spaces around it.
    """
    author = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    finished = subprocess.run(
        ["git", *args],
        cwd=repository,
        env=os.environ | author,
        check=False,
        capture_output=True,
        text=True,
    )
    assert finished.returncode == 0, finished.stderr
    return finished.stdout.strip()


def commit(repository: pathlib.Path, files: dict[str, str]) -> str:
    """Commits files to a repository, which is created if it is not there.

    Args:
        repository: The root of the repository.
        files: The content of each file, by its path from the root.

    Returns:
        The hash of the commit.
    """
    if not repository.exists():
        repository.mkdir()
        git(repository, "init", "--initial-branch=main")
    for path, content in files.items():
        write(repository, path, content)
    git(repository, "add", "--all")
    git(repository, "commit", "--message=Change")
    return git(repository, "rev-parse", "HEAD")


def greet_cpp(text: str) -> str:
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


def greet(tmp_path: pathlib.Path, text: str = "one") -> pathlib.Path:
    """Creates the repository of a library, with one commit tagged v1.

    Returns:
        Its root.
    """
    repository = tmp_path / "greet"
    commit(
        repository,
        {
            "CMakeLists.txt": GREET_CMAKELISTS,
            "include/greet/greet.h": GREET_H,
            "greet.cpp": greet_cpp(text),
        },
    )
    git(repository, "tag", "v1")
    return repository


def hello_world(
    parent: pathlib.Path, name: str = "hello", preset: str = "default"
) -> pathlib.Path:
    """Writes a package with a `src/main.cpp`, which says hello, and no more.

    It is for the tests that are not about `sacrist new`, which also writes a
    library, a test and a benchmark of it, and a lockfile. There is no
    `.gitignore` and no git repository either.

    Args:
        parent: The directory to write the package in.
        name: The name of the package.
        preset: The preset of its `[lints]`, the last table of the manifest.

    Returns:
        The root of the package.
    """
    package = parent / name
    write(
        package,
        "sacrist.toml",
        f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2027"\n'
        f'cxx = 23\n\n[lints]\npreset = "{preset}"\n',
    )
    write(
        package,
        "src/main.cpp",
        "#include <iostream>\n\n"
        "int main() {\n"
        '  std::cout << "Hello, world!\\n";\n'
        "  return 0;\n"
        "}\n",
    )
    return package


def check(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates the repository of the library for tests, tagged v1.

    Returns:
        Its root.
    """
    repository = tmp_path / "check"
    commit(
        repository,
        {
            "CMakeLists.txt": CHECK_CMAKELISTS,
            "include/check/check.h": _CHECK_H,
            "check.cpp": _CHECK_CPP,
            "main.cpp": _CHECK_MAIN,
        },
    )
    git(repository, "tag", "v1")
    return repository


def new_package(
    tmp_path: pathlib.Path,
    dependencies: str,
    name: str = "hello",
    preset: str = "default",
) -> pathlib.Path:
    """Creates a package that prints the greeting of its dependency.

    Args:
        tmp_path: The directory to create the package in.
        dependencies: What `[dependencies]` holds.
        name: The name of the package.
        preset: The preset of its `[lints]`.

    Returns:
        The root of the package.
    """
    package = hello_world(tmp_path, name, preset=preset)
    write_main(package, GREET_MAIN)
    set_dependencies(package, dependencies)
    return package


def set_dependencies(package: pathlib.Path, dependencies: str) -> None:
    """Replaces the `[dependencies]` of a package, which come last."""
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8").split("\n[dependencies]\n")[0]
    manifest.write_text(
        f"{text}\n[dependencies]\n{dependencies}\n", encoding="utf-8"
    )


def unlock(package: pathlib.Path) -> None:
    """Has the next build of a package take the last commit of a branch."""
    (package / "sacrist.lock").unlink()


def home() -> pathlib.Path:
    """Returns the directory that sacrist keeps the dependencies in."""
    return pathlib.Path(os.environ["SACRIST_HOME"])


def run(package: pathlib.Path) -> str:
    """Runs a package, which must build.

    Returns:
        What it prints.
    """
    ran = sacrist("run", cwd=package)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def errors(package: pathlib.Path) -> list[str]:
    """Builds a package, which must fail.

    Returns:
        What the errors say, with the paths from the package root.
    """
    built = sacrist("build", cwd=package)
    assert built.returncode == 1, built.stderr
    assert "Traceback" not in built.stderr
    return [
        line.removeprefix("error: ").replace(f"{package}/", "")
        for line in built.stderr.splitlines()
        if line.startswith("error: ")
    ]


def deletion_that(
    tmp_path: pathlib.Path, action: str, name: str = "stuck"
) -> dict[str, str]:
    """Changes what the deletion of a file or a directory does.

    Permissions would stop nobody when the tests run as root.

    Args:
        tmp_path: The directory to write the code in.
        action: What is done in place of it, in C.
        name: The name of the file or the directory, wherever it is.

    Returns:
        The environment to run sacrist in.
    """
    source, library = tmp_path / "deletion.c", tmp_path / "deletion.so"
    code = """\
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static int is_stuck(const char* path) {
  const char* slash = strrchr(path, '/');
  return strcmp(slash ? slash + 1 : path, "NAME") == 0;
}

int unlinkat(int directory, const char* path, int flags) {
  if (is_stuck(path)) { ACTION }
  int (*real)(int, const char*, int) =
      (int (*)(int, const char*, int))dlsym(RTLD_NEXT, "unlinkat");
  return real(directory, path, flags);
}

int unlink(const char* path) { return unlinkat(AT_FDCWD, path, 0); }

int rmdir(const char* path) { return unlinkat(AT_FDCWD, path, AT_REMOVEDIR); }
"""
    source.write_text(
        code.replace("NAME", name).replace("ACTION", action),
        encoding="utf-8",
    )
    subprocess.run(
        [real("clang"), "-shared", "-fPIC", source, "-o", library, "-ldl"],
        check=True,
    )
    return os.environ | {"LD_PRELOAD": str(library)}


def compiled(stderr: str) -> list[str]:
    """Returns the sources that a build compiled, in order."""
    return sorted(
        line.rpartition("/")[2].removesuffix(".o")
        for line in stderr.splitlines()
        if line.startswith("[") and " Building " in line
    )


def interrupt(
    package: pathlib.Path, command: str, *lines: str
) -> tuple[int, str, str]:
    """Interrupts a command of sacrist as a terminal does, one or more times.

    Args:
        package: The root of the package.
        command: The command, which runs tests or benchmarks.
        *lines: What these print before each interruption.

    Returns:
        The exit code of sacrist, and what was printed on stdout and on stderr
        after the last interruption. They are over by then, as nobody has
        their stdout open.
    """
    with subprocess.Popen(
        [sys.executable, "-m", "sacrist", command],
        cwd=package,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as process:
        # The end of the group also ends the wait for a line.
        limit = threading.Timer(60, os.killpg, (process.pid, signal.SIGKILL))
        limit.start()
        try:
            assert process.stdout is not None
            for line in lines:
                assert process.stdout.readline() == f"{line}\n"
                # A terminal interrupts every process of the group.
                os.killpg(process.pid, signal.SIGINT)
            try:
                stdout, stderr = process.communicate(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                pytest.fail(
                    f"`sacrist {command}` goes on after the interruption"
                )
        finally:
            limit.cancel()
    return process.returncode, stdout, stderr
