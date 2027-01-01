"""End-to-end tests of the integration tests that run the binaries.

There is no network, and so no GoogleTest: the tests here have their own `main`.
"""

import json
import pathlib
import re
import shlex
import subprocess

import helpers
import pytest

_MANIFEST = '[package]\nname = "hello"\n'

_LIBRARY = {
    "include/hello/length.h": "#pragma once\n\nint Length();\n",
    "src/length.cpp": '#include "hello/length.h"\n\n'
    "int Length() { return 3; }\n",
}


def _says(text: str) -> str:
    """Returns a program that prints a line."""
    return (
        "#include <iostream>\n\n"
        f'int main() {{\n  std::cout << "{text}\\n";\n  return 0;\n}}\n'
    )


def _runs(*macros: str) -> str:
    """Returns a test that fails if one of the binaries that it runs does.

    It is both C and C++. No shell comes between, so the path may have anything
    in it.

    Args:
        *macros: The ends of the macros of the binaries, in order.
    """
    runs = "".join(
        f"  if (Run(SACRIST_BIN_EXE_{macro}) != 0) {{\n    return 1;\n  }}\n"
        for macro in macros
    )
    return (
        "#include <spawn.h>\n#include <stddef.h>\n#include <sys/wait.h>\n\n"
        "static int Run(const char* path) {\n"
        "  char name[] = {'x', '\\0'};\n"
        "  char* arguments[] = {name, NULL};\n"
        "  char* environment[] = {NULL};\n"
        "  pid_t pid = 0;\n"
        "  int status = 0;\n"
        "  if (posix_spawn(&pid, path, NULL, NULL, arguments, environment) "
        "!= 0) {\n    return 1;\n  }\n"
        "  waitpid(pid, &status, 0);\n"
        "  return status;\n"
        "}\n\n"
        f"int main(void) {{\n{runs}  return 0;\n}}\n"
    )


def _write(package: pathlib.Path, files: dict[str, str]) -> None:
    """Writes files of a package, by their paths from its root."""
    for path, content in files.items():
        helpers.write(package, path, content)


def _test(package: pathlib.Path, *args: str) -> str:
    """Runs the tests of a package, which must not fail.

    Returns:
        What they print.
    """
    tested = helpers.sacrist("test", *args, cwd=package)
    assert tested.returncode == 0, tested.stderr
    return tested.stdout


@pytest.mark.parametrize("options", [[], ["--release"]])
def test_a_test_runs_every_binary_of_the_package(
    tmp_path: pathlib.Path, options: list[str]
) -> None:
    _write(
        tmp_path,
        _LIBRARY
        | {
            "sacrist.toml": f"{_MANIFEST}"
            '\n[[bin]]\nname = "report"\npath = "tools/report.cpp"\n'
            '\n[[bin]]\nname = "fake-server"\npath = "tests/fake.cpp"\n',
            "src/main.cpp": _says("main"),
            "src/bin/client.cpp": _says("client"),
            # A name in capitals is another one.
            "src/bin/Client.c": "#include <stdio.h>\n\n"
            'int main(void) { return puts("Client") < 0; }\n',
            "src/bin/port-scan/main.cpp": _says("port-scan"),
            "tools/report.cpp": _says("report"),
            "tests/fake.cpp": _says("fake"),
            "tests/all.cpp": _runs(
                "hello",
                "client",
                "Client",
                "port_scan",
                "report",
                "fake_server",
            ),
            "tests/one/main.cpp": _runs("client"),
        },
    )

    assert _test(tmp_path, *options) == (
        "main\nclient\nClient\nport-scan\nreport\nfake\nclient\n"
    )


def _commands(package: pathlib.Path) -> dict[str, list[str]]:
    """Returns the command that clangd has for each source, by its path."""
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return {
        pathlib.Path(command["file"])
        .relative_to(package)
        .as_posix(): shlex.split(command["command"])
        for command in commands
    }


def test_two_binaries_with_the_same_macro_are_an_error_of_the_tests(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        {
            "sacrist.toml": _MANIFEST,
            "src/bin/a-b.cpp": _says("a-b"),
            "src/bin/a_b.cpp": _says("a_b"),
            "src/unit_test.cpp": _says("unit"),
        },
    )
    # It is no problem for the unit tests, which have no macros.
    assert _test(tmp_path) == "unit\n"
    helpers.write(tmp_path, "tests/one.cpp", _says("one"))

    for args in ([], ["--test", "one"]):
        refused = helpers.sacrist("test", *args, cwd=tmp_path)
        assert refused.returncode == 1
        assert refused.stdout == ""
        assert refused.stderr == (
            "error: the binaries a-b and a_b have the same macro in the "
            "integration tests, SACRIST_BIN_EXE_a_b: rename all but one of "
            "them\n"
        )

    for name in ("a-b", "a_b"):
        ran = helpers.sacrist("run", "--bin", name, cwd=tmp_path)
        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == f"{name}\n"
    assert sorted(_commands(tmp_path)) == [
        "src/bin/a-b.cpp",
        "src/bin/a_b.cpp",
        "src/unit_test.cpp",
    ]


@pytest.mark.parametrize("cxx", [14, 23])
def test_the_path_of_the_package_may_have_characters_that_mean_something(
    tmp_path: pathlib.Path, cxx: int
) -> None:
    # Before C++17, `??/` is a backslash.
    package = tmp_path / "it's a #1 (&) <d> ??" / "x"
    _write(
        package,
        {
            "sacrist.toml": f"{_MANIFEST}cxx = {cxx}\n",
            "src/main.cpp": _says("main"),
            "tests/one.cpp": _runs("hello"),
            "tests/two.c": _runs("hello"),
        },
    )

    assert _test(package) == "main\nmain\n"

    binary = package / "build" / "debug" / "hello"
    literal = str(binary).replace("?", "\\?")
    commands = _commands(package)
    for source in ("tests/one.cpp", "tests/two.c"):
        assert f'-DSACRIST_BIN_EXE_hello="{literal}"' in commands[source]


def test_the_path_of_the_package_may_have_what_a_shell_replaces(
    tmp_path: pathlib.Path,
) -> None:
    package = tmp_path / "$HOME ${b} `c`"
    _write(
        package,
        {
            "sacrist.toml": _MANIFEST,
            "src/main.cpp": _says("main"),
            "tests/one.cpp": _runs("hello"),
        },
    )

    # CMake gives clangd a second `$` for each one, in every flag with a path.
    assert _test(package) == "main\n"


def test_a_changed_binary_is_built_again_and_the_tests_are_not(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        {
            "sacrist.toml": _MANIFEST,
            "src/main.cpp": _says("old"),
            "tests/one.cpp": _runs("hello"),
        },
    )
    assert _test(tmp_path) == "old\n"
    helpers.write_main(tmp_path, _says("new"))

    tested = helpers.sacrist("test", cwd=tmp_path)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "new\n"
    assert helpers.compiled(tested.stderr) == ["main.cpp"]


def test_a_binary_follows_a_change_of_the_library(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        _LIBRARY
        | {
            "sacrist.toml": _MANIFEST,
            "src/main.cpp": "#include <iostream>\n\n"
            '#include "hello/length.h"\n\n'
            'int main() { std::cout << Length() << "\\n"; }\n',
            "tests/one.cpp": _runs("hello"),
        },
    )
    assert _test(tmp_path) == "3\n"
    length = _LIBRARY["src/length.cpp"].replace("return 3", "return 4")
    helpers.write(tmp_path, "src/length.cpp", length)

    assert _test(tmp_path) == "4\n"

    # Started by hand, from anywhere, the test finds the binary too.
    started = subprocess.run(
        [tmp_path / "build" / "debug" / "hello.test.one"],
        check=True,
        cwd="/",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert started.stdout == "4\n"


def test_a_binary_that_comes_or_goes_changes_the_macros(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        {
            "sacrist.toml": _MANIFEST,
            "src/bin/old.cpp": _says("tool"),
            "tests/one.cpp": _runs("old"),
        },
    )
    assert _test(tmp_path) == "tool\n"
    source = tmp_path / "src" / "bin" / "old.cpp"
    source.rename(source.with_name("new.cpp"))

    refused = helpers.sacrist("test", cwd=tmp_path)

    assert refused.returncode == 1
    assert refused.stdout == ""
    assert "undeclared identifier 'SACRIST_BIN_EXE_old'" in refused.stderr
    helpers.write(tmp_path, "tests/one.cpp", _runs("new"))
    assert _test(tmp_path) == "tool\n"


def test_the_binaries_are_only_built_for_an_integration_test(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        _LIBRARY
        | {
            "sacrist.toml": _MANIFEST,
            "src/main.cpp": "#error not finished\n",
            "src/unit_test.cpp": "#ifdef SACRIST_BIN_EXE_hello\n"
            "#error this is for the integration tests\n#endif\n\n"
            f"{_says('unit')}",
        },
    )
    assert _test(tmp_path) == "unit\n"
    helpers.write(tmp_path, "tests/one.cpp", _says("one"))

    # None of the tests runs without the binaries, be it all or that one.
    for args in ([], ["--test", "one"]):
        refused = helpers.sacrist("test", *args, cwd=tmp_path)
        assert refused.returncode == 1
        assert refused.stdout == ""
        assert "src/main.cpp:1:2: error: not finished" in refused.stderr
        assert "\nrunning " not in refused.stderr
        assert refused.stderr.endswith("error: the build failed\n")

    # The unit tests do not have the macros beside an integration test either.
    _write(
        tmp_path,
        {"src/main.cpp": _says("main"), "tests/one.cpp": _runs("hello")},
    )
    assert _test(tmp_path) == "unit\nmain\n"
    (tmp_path / "build" / "debug" / "hello").unlink()
    assert _test(tmp_path, "--test", "one") == "main\n"


def test_every_command_compiles_the_tests_with_the_same_macros(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        _LIBRARY
        | {
            "sacrist.toml": _MANIFEST,
            "src/main.cpp": _says("main"),
            "src/bin/tool.cpp": _says("tool"),
            "src/unit_test.cpp": _says("unit"),
            "tests/one.cpp": _runs("hello", "tool"),
            "bench/sort.cpp": _says("sort"),
        },
    )
    release = tmp_path / "build" / "release"
    macros = [
        f'-DSACRIST_BIN_EXE_hello="{release}/hello"',
        f'-DSACRIST_BIN_EXE_tool="{release}/tool"',
    ]

    compiled = []
    for command in 2 * ("build -r", "test -r", "bench"):
        done = helpers.sacrist(*command.split(), cwd=tmp_path)
        assert done.returncode == 0, done.stderr
        compiled += helpers.compiled(done.stderr)
        assert {
            source: [each for each in arguments if "SACRIST_BIN_EXE" in each]
            for source, arguments in _commands(tmp_path).items()
        } == {
            "bench/sort.cpp": [],
            "src/bin/tool.cpp": [],
            "src/length.cpp": [],
            "src/main.cpp": [],
            "src/unit_test.cpp": [],
            "tests/one.cpp": macros,
        }

    # Each one once, in the two rounds.
    assert sorted(compiled) == [
        "length.cpp",
        "main.cpp",
        "one.cpp",
        "sort.cpp",
        "tool.cpp",
        "unit_test.cpp",
    ]


@pytest.mark.parametrize("options", [[], ["--release"]])
def test_the_macros_have_no_warning_with_the_strict_preset(
    tmp_path: pathlib.Path, options: list[str]
) -> None:
    _write(
        tmp_path,
        {
            "sacrist.toml": f'{_MANIFEST}\n[lints]\npreset = "strict"\n',
            "src/main.cpp": _says("main"),
            # Two `_` together are reserved in C++, and so are the macros that
            # a source defines with them.
            "src/bin/a--b-.cpp": _says("a--b-"),
            "tests/one.cpp": "#include <cstdlib>\n\n"
            "int main() { return std::system(SACRIST_BIN_EXE_a__b_); }\n",
            "tests/two.c": "#include <stdlib.h>\n\n"
            "int main(void) { return system(SACRIST_BIN_EXE_a__b_); }\n",
        },
    )

    tested = helpers.sacrist("test", *options, cwd=tmp_path)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "a--b-\na--b-\n"
    assert "warning:" not in tested.stderr


def test_the_test_of_the_readme_runs_the_binary(tmp_path: pathlib.Path) -> None:
    readme = pathlib.Path(__file__).parent.parent / "README.md"
    (program,) = re.findall(
        r"```cpp\n(// tests/cli\.cpp\n.*?)```",
        readme.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    package = helpers.hello_world(tmp_path)
    helpers.write(package, "tests/cli.cpp", program)

    assert _test(package) == "Hello, world!\n"
    helpers.write_main(package, "int main() { return 3; }\n")
    failed = helpers.sacrist("test", cwd=package)
    assert failed.returncode == 1
    assert failed.stderr.endswith("error: test cli failed with status 1\n")
