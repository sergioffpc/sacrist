"""End-to-end tests of `sacrist test`: the unit tests of a package.

There is no network, so a small library stands in for GoogleTest. Its `TEST`
registers a test in a global variable too, and its `main` is in a library of its
own.
"""

import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import threading

import helpers
import pytest

_CHECK_CMAKELISTS = """\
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

_CHECK = (
    'check = { git = "../check", tag = "v1", targets = ["check::check_main"], '
    'for = ["test"] }'
)

_LENGTH_H = """\
#pragma once

int Length();
"""

_LENGTH_CPP = """\
#include "text/length.h"

int Length() { return 3; }
"""

# It includes a header that only `src/` has.
_LENGTH_TEST = """\
#include "text/length.h"

#include "check/check.h"

TEST(Length, IsThree) { EXPECT(Length() == 3); }
"""

_ANOTHER_TEST = """\
#include "check/check.h"

TEST(Another, Passes) { EXPECT(true); }
"""


def _new_package(
    tmp_path: pathlib.Path,
    files: dict[str, str],
    manifest: str = "",
    dev_dependencies: str = _CHECK,
) -> pathlib.Path:
    """Creates a strict package, and the library that its tests use.

    Args:
        tmp_path: The directory to create both in.
        files: The content of each file of the package besides its manifest, by
            its path from the root.
        manifest: What the manifest holds besides `[package]`, the preset and
            `[dev-dependencies]`. It starts inside of `[lints]`.
        dev_dependencies: What `[dev-dependencies]` holds.

    Returns:
        The root of the package.
    """
    library = tmp_path / "check"
    helpers.commit(
        library,
        {
            "CMakeLists.txt": _CHECK_CMAKELISTS,
            "include/check/check.h": _CHECK_H,
            "check.cpp": _CHECK_CPP,
            "main.cpp": _CHECK_MAIN,
        },
    )
    helpers.git(library, "tag", "v1")
    package = tmp_path / "hello"
    _write_manifest(
        package,
        f'[lints]\npreset = "strict"\n{manifest}\n'
        f"[dev-dependencies]\n{dev_dependencies}\n",
    )
    for path, content in files.items():
        helpers.write(package, path, content)
    return package


def _write_manifest(package: pathlib.Path, tables: str) -> None:
    """Writes the manifest of a package: its `[package]`, and other tables."""
    helpers.write(
        package, "sacrist.toml", f'[package]\nname = "hello"\n\n{tables}'
    )


_WITH_A_LIBRARY = {
    "src/text/length.h": _LENGTH_H,
    "src/text/length.cpp": _LENGTH_CPP,
    "src/text/length_test.cpp": _LENGTH_TEST,
    "src/another_test.cpp": _ANOTHER_TEST,
}


def test_every_test_file_goes_in_one_binary_that_is_built_and_run(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WITH_A_LIBRARY)

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert sorted(tested.stdout.splitlines()) == [
        "ok Another.Passes",
        "ok Length.IsThree",
        "run Another.Passes",
        "run Length.IsThree",
    ]
    assert "running build/debug/hello.test\n" in tested.stderr
    assert (package / "build" / "debug" / "hello.test").is_file()


def test_a_test_that_fails_fails_the_command_and_the_others_run(
    tmp_path: pathlib.Path,
) -> None:
    wrong = _LENGTH_TEST.replace("== 3", "== 4")
    package = _new_package(
        tmp_path, _WITH_A_LIBRARY | {"src/text/length_test.cpp": wrong}
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1
    assert "expected Length() == 4\nFAILED Length.IsThree\n" in tested.stdout
    assert "ok Another.Passes\n" in tested.stdout
    assert tested.stderr.endswith(
        "error: test binary build/debug/hello.test failed with status 1\n"
    )


@pytest.mark.parametrize(
    ("end", "error"),
    [
        ("std::_Exit(7)", "failed with status 7"),
        ("std::abort()", "was stopped by SIGABRT"),
        ("static_cast<void>(raise(SIGKILL))", "was stopped by SIGKILL"),
    ],
)
def test_a_test_that_ends_the_program_fails_the_command(
    tmp_path: pathlib.Path, end: str, error: str
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/end_test.cpp": "#include <signal.h>\n\n#include <cstdlib>\n\n"
            '#include "check/check.h"\n\n'
            # The preset asks for [[noreturn]] in what always ends.
            "TEST(End, Ends) {\n"
            "  const volatile bool ends = true;\n"
            f"  if (ends) {{ {end}; }}\n"
            "}\n"
        },
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1, tested.stderr
    assert tested.stdout == "run End.Ends\n"
    assert tested.stderr.endswith(
        f"error: test binary build/debug/hello.test {error}\n"
    )


def test_a_package_with_no_tests_says_so_and_succeeds(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr

    tested = helpers.sacrist("test", cwd=tmp_path / "hello")

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == ""
    assert tested.stderr == (
        "no tests to run: the package has no *_test.cpp in src/\n"
    )
    assert not (tmp_path / "hello" / "build").exists()


def test_a_test_that_does_not_compile_shows_the_error_of_the_compiler(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        _WITH_A_LIBRARY
        | {"src/another_test.cpp": '#include "check/check.h"\n\nTEST(A, B) {'},
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1
    assert tested.stdout == ""
    assert "src/another_test.cpp:3:13: error: expected '}'" in tested.stderr
    assert tested.stderr.endswith("error: the build failed\n")
    # Nothing else of the package needs the tests.
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr


_CONSTRUCTED = """\
#include "text/constructed.h"

namespace {

struct Constructed {
  Constructed() : value(Length()) {}
  int value;
};

const Constructed kConstructed;

}  // namespace

int Value() { return kConstructed.value; }
"""

_GLOBAL_CONSTRUCTOR = "[-Werror,-Wglobal-constructors]"


def _errors(stderr: str) -> list[str]:
    """Returns the errors of the compiler, each as its file and its warning."""
    return [
        f"{line.partition(':')[0].rpartition('/')[2]} {line.rpartition(' ')[2]}"
        for line in stderr.splitlines()
        if ": error: " in line
    ]


@pytest.mark.parametrize("command", ["build", "test"])
def test_a_global_constructor_outside_of_the_tests_is_still_an_error(
    tmp_path: pathlib.Path, command: str
) -> None:
    package = _new_package(
        tmp_path,
        _WITH_A_LIBRARY
        | {
            "src/text/constructed.h": '#pragma once\n\n#include "text/length.h"'
            "\n\nint Value();\n",
            "src/text/constructed.cpp": _CONSTRUCTED,
        },
    )

    refused = helpers.sacrist(command, cwd=package)

    assert refused.returncode == 1
    assert _errors(refused.stderr) == [f"constructed.cpp {_GLOBAL_CONSTRUCTOR}"]


def test_the_tests_have_every_other_warning_of_the_preset(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/lossy_test.cpp": '#include "check/check.h"\n\n'
            "int Cut(long value);\n\n"
            "int Cut(long value) { return value; }\n\n"
            "TEST(Cut, Cuts) { EXPECT(Cut(1) == 1); }\n"
        },
    )

    refused = helpers.sacrist("test", cwd=package)

    assert refused.returncode == 1
    assert _errors(refused.stderr) == [
        "lossy_test.cpp [-Werror,-Wshorten-64-to-32]"
    ]


def test_the_manifest_turns_global_constructors_on_in_the_tests_too(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {"src/another_test.cpp": _ANOTHER_TEST},
        'warnings = ["global-constructors"]\n',
    )

    refused = helpers.sacrist("test", cwd=package)

    assert refused.returncode == 1
    assert _errors(refused.stderr) == [
        f"another_test.cpp {_GLOBAL_CONSTRUCTOR}"
    ]


def test_the_tests_of_a_package_without_the_preset_have_its_warnings(
    tmp_path: pathlib.Path,
) -> None:
    source = (
        '#include "check/check.h"\n\nTEST(Unused, Variable) { int unused = 0; }'
        "\n"
    )
    package = _new_package(tmp_path, {"src/unused_test.cpp": source})
    dev_dependencies = f"[dev-dependencies]\n{_CHECK}\n"
    _write_manifest(package, dev_dependencies)

    warned = helpers.sacrist("test", cwd=package)

    assert warned.returncode == 0, warned.stderr
    assert "warning: unused variable 'unused'" in warned.stderr

    _write_manifest(package, f"[lints]\ndeny = true\n\n{dev_dependencies}")
    refused = helpers.sacrist("test", cwd=package)

    assert refused.returncode == 1
    assert _errors(refused.stderr) == [
        "unused_test.cpp [-Werror,-Wunused-variable]"
    ]


def _builds() -> list[str]:
    """Returns the names of the libraries that were built, in order."""
    return sorted(
        path.name.rpartition("-")[0]
        for path in (helpers.home() / "build").glob("*")
    )


def test_only_the_tests_get_the_dev_dependencies_for_tests(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    greet = 'git = "../greet", tag = "v1"'
    package = _new_package(
        tmp_path,
        _WITH_A_LIBRARY,
        dev_dependencies=f'{_CHECK}\ngreet = {{ {greet}, for = ["bench"] }}',
    )
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    assert _builds() == []

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert _builds() == ["check"]

    # One that is for both reaches the tests, and not the library.
    manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
    helpers.write(
        package, "sacrist.toml", manifest.replace(', for = ["bench"]', "")
    )
    helpers.write(
        package,
        "src/greeting_test.cpp",
        '#include "check/check.h"\n#include "greet/greet.h"\n\n'
        'TEST(Greeting, IsOne) { EXPECT(greet::Greeting() == "one"); }\n',
    )
    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr
    assert "ok Greeting.IsOne\n" in tested.stdout
    assert _builds() == ["check", "greet"]

    helpers.write(
        package,
        "src/text/length.cpp",
        f'#include "greet/greet.h"\n{_LENGTH_CPP}',
    )
    for command in ("build", "test"):
        refused = helpers.sacrist(command, cwd=package)
        assert refused.returncode == 1
        assert "'greet/greet.h' file not found" in refused.stderr


def test_the_tests_are_linked_to_the_dependencies_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(
        tmp_path,
        {
            "src/greeting_test.cpp": '#include "check/check.h"\n'
            '#include "greet/greet.h"\n\n'
            'TEST(Greeting, IsOne) { EXPECT(greet::Greeting() == "one"); }\n',
        },
        '\n[dependencies]\ngreet = { git = "../greet", tag = "v1" }\n',
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "run Greeting.IsOne\nok Greeting.IsOne\n"


def _compiled(stderr: str) -> list[str]:
    """Returns the sources that a build compiled, in order."""
    return sorted(
        line.rpartition("/")[2].removesuffix(".o")
        for line in stderr.splitlines()
        if line.startswith("[") and " Building " in line
    )


def _with_compile_commands(package: pathlib.Path) -> list[str]:
    """Returns the sources that clangd has a command for, in order."""
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return sorted(
        pathlib.Path(command["file"]).relative_to(package / "src").as_posix()
        for command in commands
    )


_WITH_A_BINARY = _WITH_A_LIBRARY | {
    "src/main.cpp": '#include "text/length.h"\n\n'
    "int main() { return Length() - 3; }\n"
}

_SOURCES = [
    "another_test.cpp",
    "main.cpp",
    "text/length.cpp",
    "text/length_test.cpp",
]


def test_build_run_and_test_do_not_undo_the_work_of_each_other(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WITH_A_BINARY)

    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr
    # The tests do not need the binary.
    assert _compiled(tested.stderr) == [
        "another_test.cpp",
        "length.cpp",
        "length_test.cpp",
    ]
    assert _with_compile_commands(package) == _SOURCES

    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    assert _compiled(built.stderr) == ["main.cpp"]

    for command in ("test", "run", "test", "build"):
        again = helpers.sacrist(command, cwd=package)
        assert again.returncode == 0, again.stderr
        assert _compiled(again.stderr) == [], command
        assert "check" not in again.stderr, command
        assert _with_compile_commands(package) == _SOURCES


def test_a_build_before_any_test_keeps_what_it_compiled(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WITH_A_BINARY)
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    assert _compiled(built.stderr) == ["length.cpp", "main.cpp"]

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert _compiled(tested.stderr) == ["another_test.cpp", "length_test.cpp"]

    for command in ("build", "test"):
        again = helpers.sacrist(command, cwd=package)
        assert again.returncode == 0, again.stderr
        assert _compiled(again.stderr) == [], command


def test_a_test_in_c_alone_does_not_have_the_package_built_again(
    tmp_path: pathlib.Path,
) -> None:
    package = tmp_path / "hello"
    _write_manifest(package, '[lints]\npreset = "strict"\n')
    helpers.write(package, "src/main.cpp", "int main() { return 0; }\n")
    helpers.write(package, "src/c_test.c", "int main(void) { return 0; }\n")

    compiled = []
    for command in ("build", "test", "build", "test"):
        done = helpers.sacrist(command, cwd=package)
        assert done.returncode == 0, done.stderr
        compiled.append(_compiled(done.stderr))

    assert compiled == [["main.cpp"], ["c_test.c"], [], []]


def _interrupt(package: pathlib.Path, *lines: str) -> tuple[int, str, str]:
    """Interrupts `sacrist test` as a terminal does, one or more times.

    Args:
        package: The root of the package.
        *lines: What the tests print before each interruption.

    Returns:
        The exit code of sacrist, and what was printed on stdout and on stderr
        after the last interruption. The tests are over by then, as nobody has
        their stdout open.
    """
    with subprocess.Popen(
        [sys.executable, "-m", "sacrist", "test"],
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
                pytest.fail("the tests go on after the interruption")
        finally:
            limit.cancel()
    return process.returncode, stdout, stderr


def _plain_package(
    tmp_path: pathlib.Path, files: dict[str, str]
) -> pathlib.Path:
    """Creates a package with neither the preset nor a dependency.

    Args:
        tmp_path: The directory to create the package in.
        files: The content of each file, by its path from the root.

    Returns:
        The root of the package.
    """
    package = tmp_path / "hello"
    _write_manifest(package, "")
    for path, content in files.items():
        helpers.write(package, path, content)
    return package


def test_an_interruption_stops_the_tests_and_sacrist(
    tmp_path: pathlib.Path,
) -> None:
    package = _plain_package(
        tmp_path,
        {
            "src/slow_test.cpp": "#include <unistd.h>\n\n"
            "#include <iostream>\n\n"
            'int main() { std::cout << "started" << std::endl; sleep(120); }\n',
        },
    )

    status, stdout, stderr = _interrupt(package, "started")

    assert status == -signal.SIGINT
    assert stdout == ""
    assert "Traceback" not in stderr
    assert "error:" not in stderr


def test_the_tests_may_take_their_time_to_end_after_an_interruption(
    tmp_path: pathlib.Path,
) -> None:
    package = _plain_package(
        tmp_path,
        {
            "src/slow_test.cpp": """\
#include <signal.h>
#include <unistd.h>

#include <iostream>

namespace {

volatile sig_atomic_t interruptions = 0;

void Count(int) { interruptions = interruptions + 1; }

void WaitFor(int count) {
  while (interruptions < count) {
    usleep(1000);
  }
  // Longer than Python gives a process by itself.
  for (int i = 0; i < 80; ++i) {
    usleep(10000);
  }
}

}  // namespace

int main() {
  alarm(60);
  signal(SIGINT, Count);
  std::cout << "started" << std::endl;
  WaitFor(1);
  std::cout << "one interruption" << std::endl;
  WaitFor(2);
  std::cout << "cleaned up" << std::endl;
  return 0;
}
""",
        },
    )

    status, stdout, stderr = _interrupt(package, "started", "one interruption")

    assert status == -signal.SIGINT
    assert stdout == "cleaned up\n"
    assert "Traceback" not in stderr


def _release_check(
    package: pathlib.Path, tag: str, files: dict[str, str]
) -> None:
    """Has a package use a new version of the library of its tests.

    Args:
        package: The root of the package.
        tag: The tag of the version.
        files: What changes in the library.
    """
    library = package.parent / "check"
    helpers.commit(library, files)
    helpers.git(library, "tag", tag)
    manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
    helpers.write(
        package,
        "sacrist.toml",
        manifest.replace(
            '"../check", tag = "v1"', f'"../check", tag = "{tag}"'
        ),
    )


def _check_with_config(config: str) -> dict[str, str]:
    """Returns the library of the tests with a config file of its own.

    Args:
        config: What the file has after the targets of the library.
    """
    return {
        "CMakeLists.txt": _CHECK_CMAKELISTS.replace(
            "FILE check-config.cmake", "FILE check-targets.cmake"
        )
        + "install(FILES check-config.cmake DESTINATION lib/cmake/check)\n"
        "install(DIRECTORY lib/ DESTINATION lib/cmake/check OPTIONAL)\n",
        "check-config.cmake": "include(${CMAKE_CURRENT_LIST_DIR}/"
        f"check-targets.cmake)\n{config}",
    }


def test_the_config_of_a_dev_dependency_changes_nothing_but_the_tests(
    tmp_path: pathlib.Path,
) -> None:
    guard = "#ifdef CHECK_IS_HERE\n#error the library has it\n#endif\n"
    package = _new_package(
        tmp_path,
        _WITH_A_BINARY | {"src/text/length.cpp": f"{_LENGTH_CPP}\n{guard}"},
    )
    _release_check(
        package,
        "v2",
        _check_with_config(
            "include_directories(${CMAKE_CURRENT_LIST_DIR}/../../../include)\n"
            "add_compile_definitions(CHECK_IS_HERE)\n"
            # It is for the tests to build, if for anything.
            "add_library(stray STATIC ${CMAKE_CURRENT_LIST_DIR}/stray.cpp)\n"
        )
        | {"lib/stray.cpp": "not C++\n"},
    )

    compiled = []
    for command in ("build", "test", "build", "test"):
        done = helpers.sacrist(command, cwd=package)
        assert done.returncode == 0, done.stderr
        compiled.append(_compiled(done.stderr))
    assert compiled == [
        ["length.cpp", "main.cpp"],
        ["another_test.cpp", "length_test.cpp"],
        [],
        [],
    ]

    # The library still does not find its headers.
    helpers.write(
        package,
        "src/text/length.cpp",
        f'#include "check/check.h"\n{_LENGTH_CPP}',
    )
    for command in ("build", "test"):
        refused = helpers.sacrist(command, cwd=package)
        assert refused.returncode == 1
        assert "'check/check.h' file not found" in refused.stderr


def test_a_dependency_does_not_find_a_dev_dependency(
    tmp_path: pathlib.Path,
) -> None:
    library = helpers.greet(tmp_path)
    cmakelists = (library / "CMakeLists.txt").read_text(encoding="utf-8")
    helpers.commit(
        library,
        {
            "CMakeLists.txt": cmakelists.replace(
                "FILE greet-config.cmake", "FILE greet-targets.cmake"
            )
            + "install(FILES greet-config.cmake"
            " DESTINATION lib/cmake/greet)\n",
            "greet-config.cmake": """\
include(${CMAKE_CURRENT_LIST_DIR}/greet-targets.cmake)
find_package(check CONFIG QUIET)
if(check_FOUND)
  target_compile_definitions(greet::greet INTERFACE CHECK_IS_HERE)
endif()
""",
        },
    )
    helpers.git(library, "tag", "v2")
    package = _new_package(
        tmp_path,
        _WITH_A_BINARY,
        '\n[dependencies]\ngreet = { git = "../greet", tag = "v2" }\n',
    )
    for command in ("build", "test"):
        done = helpers.sacrist(command, cwd=package)
        assert done.returncode == 0, done.stderr

    # Has CMake run again.
    (package / "src" / "another_test.cpp").unlink()
    for command in ("build", "test"):
        done = helpers.sacrist(command, cwd=package)
        assert done.returncode == 0, done.stderr
        assert _compiled(done.stderr) == []


def test_a_dev_dependency_may_need_a_dependency_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(
        tmp_path,
        {
            "src/greeting_test.cpp": '#include "check/check.h"\n'
            '#include "greet/greet.h"\n\n'
            'TEST(Greeting, IsOne) { EXPECT(greet::Greeting() == "one"); }\n',
        },
        '\n[dependencies]\ngreet = { git = "../greet", tag = "v1" }\n',
    )
    _release_check(
        package,
        "v2",
        _check_with_config(
            "include(CMakeFindDependencyMacro)\n"
            "find_dependency(greet)\n"
            "set_property(TARGET check::check APPEND PROPERTY\n"
            "  INTERFACE_LINK_LIBRARIES greet::greet)\n"
        ),
    )
    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "run Greeting.IsOne\nok Greeting.IsOne\n"


def test_clangd_does_not_get_the_old_version_of_a_dev_dependency(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WITH_A_BINARY)
    assert helpers.sacrist("test", cwd=package).returncode == 0
    commands = package / "compile_commands.json"
    (first,) = (helpers.home() / "build").iterdir()
    assert first.name in commands.read_text(encoding="utf-8")

    _release_check(package, "v2", {"README.md": "Another version.\n"})
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert first.name not in commands.read_text(encoding="utf-8")
    assert _with_compile_commands(package) == ["main.cpp", "text/length.cpp"]

    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr
    for command in ("test", "build"):
        assert helpers.sacrist(command, cwd=package).returncode == 0
        assert first.name not in commands.read_text(encoding="utf-8")
        assert _with_compile_commands(package) == _SOURCES


@pytest.mark.parametrize(
    ("options", "body", "error"),
    [
        (
            [],
            (
                "  const volatile int most = std::numeric_limits<int>::max();\n"
                "  EXPECT(most + 1 != 0);\n"
            ),
            "src/mistake_test.cpp:10:3: runtime error: signed integer overflow",
        ),
        (
            ["--release"],
            (
                "  const std::vector<int> none;\n"
                "  const volatile std::size_t index = 1;\n"
                "  EXPECT(none[index] != 0);\n"
            ),
            "error: test binary build/release/hello.test was stopped by SIG",
        ),
    ],
    ids=["debug", "release"],
)
def test_the_hardening_of_the_preset_reaches_the_tests(
    tmp_path: pathlib.Path, options: list[str], body: str, error: str
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/mistake_test.cpp": "#include <cstddef>\n#include <limits>\n"
            "#include <vector>\n\n"
            '#include "check/check.h"\n\n\n'
            f"TEST(Mistake, Stops) {{\n{body}}}\n"
        },
    )

    tested = helpers.sacrist("test", *options, cwd=package)

    assert tested.returncode == 1, tested.stderr
    assert tested.stdout == "run Mistake.Stops\n"
    assert error in tested.stderr


def test_a_test_that_is_a_module_is_refused(tmp_path: pathlib.Path) -> None:
    package = _plain_package(
        tmp_path, {"src/shapes_test.cppm": "export module shapes;\n"}
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1
    assert tested.stderr == (
        "error: src/shapes_test.cppm: C++ modules are not supported\n"
    )


def test_a_test_file_that_comes_or_goes_changes_the_next_run(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WITH_A_LIBRARY)
    binary = package / "build" / "debug" / "hello.test"
    assert helpers.sacrist("test", cwd=package).returncode == 0

    (package / "src" / "another_test.cpp").unlink()
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "run Length.IsThree\nok Length.IsThree\n"

    helpers.write(package, "src/text/another_test.cpp", _ANOTHER_TEST)
    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr
    assert "ok Another.Passes\n" in tested.stdout
    assert _compiled(tested.stderr) == ["another_test.cpp"]

    (package / "src" / "text" / "another_test.cpp").unlink()
    (package / "src" / "text" / "length_test.cpp").unlink()
    assert binary.is_file()
    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0
    assert tested.stderr.startswith("no tests to run")
    assert helpers.sacrist("build", cwd=package).returncode == 0
    assert not binary.exists()


_ADDS = """\
#include "check/check.h"
#include "@"

TEST(Add, Adds) { EXPECT(Add(1, 2) == 3); }
"""


@pytest.mark.parametrize(
    "files",
    [
        # The binary has a main too, and the tests are not linked to it.
        {
            "src/main.cpp": "int main() { return 1; }\n",
            "src/add.h": "#pragma once\n\n"
            "constexpr int Add(int a, int b) { return a + b; }\n",
            "src/add_test.cpp": _ADDS.replace("@", "add.h"),
        },
        # A library of headers alone.
        {
            "include/hello/add.h": "#pragma once\n\n"
            "constexpr int Add(int a, int b) { return a + b; }\n",
            "src/add_test.cpp": _ADDS.replace("@", "hello/add.h"),
        },
        # Nothing but tests, and one of them in the place of the binaries.
        {
            "src/bin/add.h": "#pragma once\n\n"
            "constexpr int Add(int a, int b) { return a + b; }\n",
            "src/bin/add_test.cpp": _ADDS.replace("@", "add.h"),
        },
    ],
    ids=["a binary", "headers", "tests alone"],
)
def test_a_package_without_library_sources_has_tests_too(
    tmp_path: pathlib.Path, files: dict[str, str]
) -> None:
    package = _new_package(tmp_path, files)

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "run Add.Adds\nok Add.Adds\n"


_C_HEADER = """\
#pragma once

#ifdef __cplusplus
extern "C" {
#endif

int Twice(int value);
int Thrice(int value);

#ifdef __cplusplus
}
#endif
"""


def test_the_library_may_be_shared_and_have_c_and_so_may_the_tests(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/twice.h": _C_HEADER,
            "src/twice.c": '#include "twice.h"\n\n'
            "int Twice(int value) { return 2 * value; }\n",
            # What a test needs besides the library, in C.
            "src/thrice_test.c": '#include "twice.h"\n\n'
            "int Thrice(int value) { return Twice(value) + value; }\n",
            "src/twice_test.cc": '#include "check/check.h"\n'
            '#include "twice.h"\n\n'
            "TEST(Twice, Doubles) { EXPECT(Twice(2) == 4); }\n"
            "TEST(Thrice, Triples) { EXPECT(Thrice(2) == 6); }\n",
        },
        '\n[lib]\ntype = "shared"\n',
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert "ok Twice.Doubles\n" in tested.stdout
    assert "ok Thrice.Triples\n" in tested.stdout
    assert (package / "build" / "debug" / "libhello.so").is_file()


def test_two_tests_may_have_the_same_file_name(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        {
            f"src/{name}/add_test.cpp": '#include "check/check.h"\n\n'
            f"TEST({name}, Passes) {{ EXPECT(true); }}\n"
            for name in ("one", "two")
        },
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert "ok one.Passes\n" in tested.stdout
    assert "ok two.Passes\n" in tested.stdout


def test_hidden_files_and_declared_binaries_are_not_tests(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/another_test.cpp": _ANOTHER_TEST,
            "src/.hidden/a_test.cpp": "not C++\n",
            "src/.b_test.cpp": "not C++\n",
            "src/self_test.cpp": "int main() { return 4; }\n",
        },
        '\n[[bin]]\nname = "self"\npath = "src/self_test.cpp"\n',
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "run Another.Passes\nok Another.Passes\n"


def test_the_tests_run_in_the_root_of_the_package_from_anywhere_in_it(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/data_test.cpp": "#include <filesystem>\n\n"
            '#include "check/check.h"\n\n'
            'TEST(Data, IsThere) { EXPECT(std::filesystem::exists("data/a")); }'
            "\n",
            "data/a": "",
        },
    )

    tested = helpers.sacrist("test", cwd=package / "src")

    assert tested.returncode == 0, tested.stdout + tested.stderr


def test_the_options_of_a_build_mean_the_same(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/profile_test.cpp": '#include "check/check.h"\n\n'
            "#ifdef NDEBUG\n"
            "TEST(In, Release) { EXPECT(true); }\n"
            "#else\n"
            "TEST(In, Debug) { EXPECT(true); }\n"
            "#endif\n",
        },
    )

    refused = helpers.sacrist("test", "--locked", cwd=package)
    assert refused.returncode == 1
    assert "which --locked does not allow" in refused.stderr

    debug = helpers.sacrist("test", cwd=package)
    assert debug.stdout == "run In.Debug\nok In.Debug\n", debug.stderr

    release = helpers.sacrist("test", "-v", "-r", "--locked", cwd=package)
    assert release.returncode == 0, release.stderr
    assert release.stdout == "run In.Release\nok In.Release\n"
    assert "running build/release/hello.test\n" in release.stderr
    assert "+ cmake --build " in release.stderr


def test_a_mistake_in_a_dev_dependency_only_fails_the_tests(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        _WITH_A_BINARY,
        dev_dependencies=_CHECK.replace("check_main", "missing"),
    )

    for _ in range(2):
        refused = helpers.sacrist("test", cwd=package)
        assert refused.returncode == 1
        assert refused.stderr.endswith(
            "error: dependency check: the library exports no target to link "
            'named "check::missing" (available: "check::check", '
            '"check::check_main")\n'
        )

        built = helpers.sacrist("build", cwd=package)
        assert built.returncode == 0, built.stderr


def test_a_build_does_not_need_what_the_last_tests_used(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WITH_A_BINARY)
    assert helpers.sacrist("test", cwd=package).returncode == 0

    # As after `sacrist cache --prune`.
    shutil.rmtree(helpers.home() / "build")
    shutil.rmtree(helpers.home() / "git")
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    assert _builds() == []

    tested = helpers.sacrist("test", cwd=package)
    assert tested.returncode == 0, tested.stderr

    # Another target to link, which does not exist.
    manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
    helpers.write(
        package, "sacrist.toml", manifest.replace("check_main", "missing")
    )
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr


def test_a_path_that_cmake_cannot_carry_only_fails_the_tests(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, _WITH_A_BINARY | {"src/a;b_test.cpp": _ANOTHER_TEST}
    )

    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr

    refused = helpers.sacrist("test", cwd=package)
    assert refused.returncode == 1
    assert refused.stderr.endswith(
        "error: src/a;b_test.cpp: the path of a source cannot have ';'\n"
    )
