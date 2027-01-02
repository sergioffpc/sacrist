"""End-to-end tests of the integration tests of a package, in `tests/`.

There is no network, so a small library of `helpers` stands in for GoogleTest.
"""

import json
import pathlib
import signal
import subprocess

import helpers
import pytest

_MANIFEST = '[package]\nname = "hello"\n'
_STRICT = '\n[lints]\npreset = "strict"\n'
_WITH_CHECK = f"\n[dev-dependencies]\n{helpers.CHECK}\n"

# A library with a public header, and a private one.
_LIBRARY = {
    "include/hello/length.h": """\
#pragma once

namespace hello {

int Length();

}  // namespace hello
""",
    "src/three.h": "#pragma once\n\nconstexpr int kThree = 3;\n",
    "src/length.cpp": """\
#include "hello/length.h"

#include "three.h"

int hello::Length() { return kThree; }
""",
}

# A test of the public header, which needs the library for tests.
_LENGTH = """\
#include "hello/length.h"

#include "check/check.h"

TEST(Length, IsThree) { EXPECT(hello::Length() == 3); }
"""

# A unit test, which includes the private header.
_UNIT = """\
#include "check/check.h"
#include "three.h"

TEST(Three, IsThree) { EXPECT(kThree == 3); }
"""


def _plain(name: str, status: int = 0) -> str:
    """Returns a test that says its name, and needs no library."""
    return (
        "#include <iostream>\n\n"
        f'int main() {{\n  std::cout << "{name} ran\\n";\n  return {status};\n'
        "}\n"
    )


def _new_package(
    tmp_path: pathlib.Path, files: dict[str, str], manifest: str = ""
) -> pathlib.Path:
    """Creates a package with a library.

    Args:
        tmp_path: The directory to create the package in.
        files: The content of each file besides the library and the manifest,
            by its path from the root.
        manifest: What the manifest has besides the name. With
            `[dev-dependencies]`, the library for tests is created too.

    Returns:
        The root of the package.
    """
    if helpers.CHECK in manifest:
        helpers.check(tmp_path)
    package = tmp_path / "hello"
    helpers.write(package, "sacrist.toml", _MANIFEST + manifest)
    for path, content in (_LIBRARY | files).items():
        helpers.write(package, path, content)
    return package


def _test(package: pathlib.Path, *args: str) -> str:
    """Runs the tests of a package, which must not fail.

    Returns:
        What they print.
    """
    tested = helpers.sacrist("test", *args, cwd=package)
    assert tested.returncode == 0, tested.stderr
    return tested.stdout


def _refusal(package: pathlib.Path) -> str:
    """Runs `sacrist test`, which must fail before any test runs.

    Returns:
        What it says on stderr.
    """
    refused = helpers.sacrist("test", cwd=package)
    assert refused.returncode == 1, refused.stderr
    assert refused.stdout == ""
    assert "Traceback" not in refused.stderr
    return refused.stderr


def test_each_file_in_tests_is_a_test_binary(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/sum.cpp": _plain("sum"),
            # Nothing else in `tests/` ends the name of a test.
            "tests/copy_test.cc": _plain("copy_test"),
        },
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == "copy_test ran\nsum ran\n"
    assert tested.stderr.endswith(
        "running tests/copy_test.cc (build/debug/hello.test.copy_test)\n"
        "running tests/sum.cpp (build/debug/hello.test.sum)\n"
    )


def test_a_directory_in_tests_with_a_main_is_a_test_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/net/main.cpp": '#include <iostream>\n\n#include "data/a.h"\n'
            '\nint main() { std::cout << Data() << " in net\\n"; }\n',
            "tests/net/data/a.h": "#pragma once\n\nint Data();\n",
            # A name that ends in `_test` has no meaning here.
            "tests/net/data/a_test.cpp": '#include "data/a.h"\n\n'
            "int Data() { return 7; }\n",
            # None of these is a test.
            "tests/CMakeLists.txt": "not a test\n",
            "tests/conftest.py": "not a test\n",
            "tests/data/input.txt": "not a test\n",
            "tests/shared/data.cpp": "not a test\n",
            "tests/shared/deep/main.cpp": "not a test\n",
            "tests/shared/shapes.cppm": "not a test\n",
            "tests/.hidden.cpp": "not a test\n",
            "tests/.hidden/main.cpp": "not a test\n",
            "tests/helper.h": "not a test\n",
        },
    )

    assert _test(package) == "7 in net\n"


def test_a_link_to_a_directory_with_a_main_is_a_test_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "shared/net/main.cpp": "int Net();\n\nint main() { Net(); }\n",
            "shared/net/net.cpp": "#include <iostream>\n\n"
            'int Net();\n\nint Net() { std::cout << "net\\n"; return 0; }\n',
        },
    )
    (package / "tests").mkdir()
    (package / "tests" / "net").symlink_to("../shared/net")

    assert _test(package) == "net\n"


def test_tests_may_share_a_header(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/common/say.h": "#pragma once\n\n#include <iostream>\n\n"
            'inline int Say(int i) { std::cout << i << "\\n"; return 0; }\n',
            "tests/a.cpp": '#include "common/say.h"\n\n'
            "int main() { return Say(1); }\n",
            "tests/b/main.cpp": '#include "../common/say.h"\n\n'
            "int main() { return Say(2); }\n",
        },
    )

    assert _test(package) == "1\n2\n"


@pytest.mark.parametrize("lib_type", ["static", "shared"])
def test_the_unit_tests_run_first_and_then_the_others_by_name(
    tmp_path: pathlib.Path, lib_type: str
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(
        tmp_path,
        {
            "src/three_test.cpp": _UNIT,
            "tests/length.cpp": _LENGTH,
            "tests/greeting.cpp": '#include "check/check.h"\n'
            '#include "greet/greet.h"\n\n'
            'TEST(Greeting, IsOne) { EXPECT(greet::Greeting() == "one"); }\n',
        },
        f'\n[lib]\ntype = "{lib_type}"\n\n'
        '[dependencies]\ngreet = { git = "../greet", tag = "v1" }\n'
        f"{_WITH_CHECK}",
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0, tested.stderr
    assert tested.stdout == (
        "run Three.IsThree\nok Three.IsThree\n"
        "run Greeting.IsOne\nok Greeting.IsOne\n"
        "run Length.IsThree\nok Length.IsThree\n"
    )
    # With no failure, there is no summary.
    assert tested.stderr.endswith(
        "running build/debug/hello.test\n"
        "running tests/greeting.cpp (build/debug/hello.test.greeting)\n"
        "running tests/length.cpp (build/debug/hello.test.length)\n"
    )


def test_the_tests_after_one_that_fails_run_too(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/unit_test.cpp": _plain("unit", 1),
            "tests/a.cpp": "#include <csignal>\n\n"
            "int main() { return std::raise(SIGKILL); }\n",
            "tests/b.cpp": _plain("b"),
            "tests/c.cpp": _plain("c", 3),
        },
    )

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1
    assert tested.stdout == "unit ran\nb ran\nc ran\n"
    assert tested.stderr.endswith(
        "running build/debug/hello.test\n"
        "error: test binary build/debug/hello.test failed with status 1\n"
        "running tests/a.cpp (build/debug/hello.test.a)\n"
        "error: test a was stopped by SIGKILL\n"
        "running tests/b.cpp (build/debug/hello.test.b)\n"
        "running tests/c.cpp (build/debug/hello.test.c)\n"
        "error: test c failed with status 3\n"
        "error: 3 of 4 test binaries failed: unit tests, a, c\n"
    )


def test_a_single_test_binary_that_fails_is_one_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, {"tests/a.cpp": _plain("a", 3)})

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 1
    assert tested.stderr.endswith(
        "running tests/a.cpp (build/debug/hello.test.a)\n"
        "error: test a failed with status 3\n"
    )


def test_none_runs_if_one_does_not_compile(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/unit_test.cpp": _plain("unit"),
            "tests/a.cpp": _plain("a"),
            "tests/b.cpp": "#error not finished\n",
        },
    )

    refused = _refusal(package)

    assert "tests/b.cpp:1:2: error: not finished" in refused
    assert "running" not in refused
    assert refused.endswith("error: the build failed\n")


def test_an_interruption_ends_the_tests_and_sacrist(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/a.cpp": "#include <unistd.h>\n\n#include <iostream>\n\n"
            'int main() { std::cout << "started" << std::endl; sleep(60); }\n',
            "tests/b.cpp": _plain("b"),
        },
    )

    status, stdout, stderr = helpers.interrupt(package, "test", "started")

    assert status == -signal.SIGINT
    assert stdout == ""
    assert "Traceback" not in stderr
    assert "error:" not in stderr


@pytest.mark.parametrize("manifest", ["", _STRICT], ids=["default", "strict"])
@pytest.mark.parametrize("path", ["tests/three.cpp", "tests/three/main.cpp"])
def test_a_test_does_not_see_the_private_headers(
    tmp_path: pathlib.Path, manifest: str, path: str
) -> None:
    package = _new_package(
        tmp_path,
        {path: '#include "three.h"\n\nint main() { return kThree - 3; }\n'},
        manifest,
    )

    refused = _refusal(package)

    assert f"{path}:1:10: fatal error: 'three.h' file not found" in refused
    assert refused.endswith("error: the build failed\n")
    # The public ones are there.
    helpers.write(
        package,
        path,
        '#include "hello/length.h"\n\n'
        "int main() { return hello::Length() - 3; }\n",
    )
    assert _test(package) == ""


def test_a_test_may_have_any_name_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/main.cpp": _plain("binary"),
            "src/unit_test.cpp": _plain("unit"),
            "tests/hello.cpp": _plain("test"),
            # What the targets of the package have in their names.
            "tests/test.cpp": _plain("test.test"),
            "tests/lib.cpp": _plain("test.lib"),
            "bench/hello.cpp": _plain("benchmark"),
            "bench/test.cpp": _plain("benchmark test"),
        },
    )
    expected = {
        "hello": "binary ran\n",
        "hello.bench": "benchmark ran\n",
        "hello.test": "unit ran\n",
        "hello.test.hello": "test ran\n",
        "hello.test.lib": "test.lib ran\n",
        "hello.test.test": "test.test ran\n",
        "test.bench": "benchmark test ran\n",
    }

    for command in (["test", "-r"], ["bench"], ["build", "-r"], ["test", "-r"]):
        done = helpers.sacrist(*command, cwd=package)
        assert done.returncode == 0, done.stderr

    release = package / "build" / "release"
    printed = {
        path.name: subprocess.run(
            [path], check=True, capture_output=True, text=True
        ).stdout
        for path in release.iterdir()
        if path.is_file() and path.suffix != ".a"
    }
    assert printed == expected


def test_a_package_may_have_integration_tests_alone(
    tmp_path: pathlib.Path,
) -> None:
    helpers.write(tmp_path, "sacrist.toml", _MANIFEST)
    helpers.write(tmp_path, "tests/a.cpp", _plain("a"))

    assert _test(tmp_path) == "a ran\n"

    assert not (tmp_path / "build" / "debug" / "hello.test").exists()


def test_a_package_may_have_binaries_and_integration_tests_alone(
    tmp_path: pathlib.Path,
) -> None:
    helpers.write(tmp_path, "sacrist.toml", _MANIFEST)
    helpers.write(tmp_path, "src/main.cpp", _plain("binary"))
    helpers.write(
        tmp_path,
        "tests/a.cpp",
        "#include <cstdlib>\n\n"
        "int main() { return std::system(SACRIST_BIN_EXE_hello); }\n",
    )

    # There is no library, but there is a binary to run.
    assert _test(tmp_path) == "binary ran\n"


def test_a_directory_with_no_test_says_that_there_are_none(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, {"tests/common/say.h": "#pragma once\n"})

    tested = helpers.sacrist("test", cwd=package)

    assert tested.returncode == 0
    assert tested.stdout == ""
    assert tested.stderr == (
        "no tests to run: the package has no *_test.cpp in src/ and no test in "
        "tests/\n"
    )
    assert not (package / "build").exists()


@pytest.mark.parametrize(
    ("paths", "error"),
    [
        (
            ["tests/sum.cpp", "tests/sum/main.cpp"],
            "2 tests are named sum: tests/sum.cpp and tests/sum/main.cpp",
        ),
        (
            ["tests/1.c"],
            (
                "tests/1.c: '1' is not a valid test name: it must have only "
                "letters, digits, '-' and '_', and start with a letter"
            ),
        ),
        (
            ["tests/sum/main.cpp", "tests/sum/a$b.cpp"],
            "tests/sum/a$b.cpp: the path of a source cannot have '$'",
        ),
        (
            ["tests/shapes.cppm"],
            "tests/shapes.cppm: C++ modules are not supported",
        ),
        (
            ["tests/sum/main.cpp", "tests/sum/detail/shapes_test.cppm"],
            "tests/sum/detail/shapes_test.cppm: C++ modules are not supported",
        ),
    ],
)
def test_a_file_that_cannot_be_a_test_is_refused(
    tmp_path: pathlib.Path, paths: list[str], error: str
) -> None:
    package = _new_package(
        tmp_path,
        {path: _plain("sum") for path in paths}
        | {"src/unit_test.cpp": _plain("unit")},
    )

    assert _refusal(package) == f"error: {error}\n"
    # It is only a mistake for the tests, and clangd still has the others.
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    assert _sources_of_clangd(package) == [
        "src/length.cpp",
        "src/unit_test.cpp",
    ]


@pytest.mark.parametrize("command", ["build", "run", "bench"])
def test_the_other_commands_do_not_build_the_tests(
    tmp_path: pathlib.Path, command: str
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/main.cpp": _plain("binary"),
            "bench/sum.cpp": _plain("sum"),
            "tests/length.cpp": _LENGTH,
        },
        _WITH_CHECK,
    )
    done = helpers.sacrist(command, cwd=package)
    assert done.returncode == 0, done.stderr
    assert not (helpers.home() / "build").exists()

    # From here on, the generated project has the test.
    for options in ([], ["--release"]):
        _test(package, *options)
    helpers.write(package, "tests/length.cpp", "#error not built\n")
    done = helpers.sacrist(command, cwd=package)

    assert done.returncode == 0, done.stderr
    assert "tests/length.cpp" in _sources_of_clangd(package)


def test_a_declared_binary_in_tests_is_not_a_test(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {"tests/server.cpp": _plain("server"), "tests/a.cpp": _plain("a")},
        '\n[[bin]]\nname = "server"\npath = "tests/server.cpp"\n',
    )

    assert _test(package) == "a ran\n"
    assert helpers.run(package) == "server ran\n"


def test_a_declared_binary_is_in_no_test_of_its_directory(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/net/main.cpp": _plain("net"),
            "tests/net/tool.cpp": _plain("tool"),
            # The directory of a declared main is not a test.
            "tests/server/main.cpp": _plain("server"),
        },
        '\n[[bin]]\nname = "tool"\npath = "tests/net/tool.cpp"\n'
        '\n[[bin]]\nname = "server"\npath = "tests/server/main.cpp"\n',
    )

    assert _test(package) == "net ran\n"

    for name in ("tool", "server"):
        ran = helpers.sacrist("run", "--bin", name, cwd=package)
        assert ran.stdout == f"{name} ran\n", ran.stderr


def test_a_strict_package_may_register_its_tests(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, {"tests/length.cpp": _LENGTH}, _STRICT + _WITH_CHECK
    )

    assert _test(package) == "run Length.IsThree\nok Length.IsThree\n"

    # Every other warning of the preset is still an error.
    helpers.write(
        package,
        "tests/length.cpp",
        f"{_LENGTH}\nint Cut(long value) {{ return value; }}\n",
    )
    refused = _refusal(package)
    assert "[-Werror,-Wshorten-64-to-32]" in refused
    assert "[-Werror,-Wmissing-prototypes]" in refused
    assert "[-Werror,-Wglobal-constructors]" not in refused


@pytest.mark.parametrize(
    ("options", "statement", "error"),
    [
        (
            [],
            "return most + 1 == 0 ? 1 : 0;",
            "tests/mistake.cpp:8:15: runtime error: signed integer overflow",
        ),
        (
            ["--release"],
            "return none[static_cast<std::size_t>(most)];",
            "error: test mistake was stopped by SIG",
        ),
    ],
    ids=["debug", "release"],
)
def test_the_hardening_of_the_preset_reaches_the_tests(
    tmp_path: pathlib.Path, options: list[str], statement: str, error: str
) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/mistake.cpp": "#include <cstddef>\n#include <limits>\n"
            "#include <vector>\n\nint main() {\n"
            "  const std::vector<int> none;\n"
            "  const volatile int most = std::numeric_limits<int>::max();\n"
            f"  {statement}\n}}\n"
        },
        _STRICT,
    )

    tested = helpers.sacrist("test", *options, cwd=package)

    assert tested.returncode == 1
    assert error in tested.stderr


def _sources_of_clangd(package: pathlib.Path) -> list[str]:
    """Returns the sources that clangd has a command for, in order."""
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    return sorted(
        pathlib.Path(command["file"]).relative_to(package).as_posix()
        for command in commands
    )


@pytest.mark.parametrize(
    "commands",
    [
        ["build -r", "test -r", "bench"],
        ["test -r", "bench", "build -r"],
        ["bench", "build -r", "test -r"],
    ],
)
def test_no_command_undoes_the_work_of_another(
    tmp_path: pathlib.Path, commands: list[str]
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/main.cpp": _plain("binary"),
            "src/three_test.cpp": _UNIT,
            "tests/size.cpp": _LENGTH,
            # Nothing else needs the C compiler, but for the dependency.
            "tests/sum.c": "int main(void) { return 0; }\n",
            "bench/sort.cpp": _plain("sort"),
        },
        _WITH_CHECK,
    )
    own = {
        "build -r": [],
        "test -r": ["size.cpp", "sum.c", "three_test.cpp"],
        "bench": ["sort.cpp"],
    }
    # Both build the binary, as an integration test may run it.
    first_with_binary = next(each for each in commands if each != "bench")
    own[first_with_binary] = sorted(["main.cpp", *own[first_with_binary]])

    compiled = []
    for command in [*commands, *commands]:
        done = helpers.sacrist(*command.split(), cwd=package)
        assert done.returncode == 0, done.stderr
        compiled.append(helpers.compiled(done.stderr))

    first, *others = commands
    assert compiled == [
        sorted(["length.cpp", *own[first]]),
        *(own[command] for command in others),
        *([] for _ in commands),
    ]
    assert _sources_of_clangd(package) == [
        "bench/sort.cpp",
        "src/length.cpp",
        "src/main.cpp",
        "src/three_test.cpp",
        "tests/size.cpp",
        "tests/sum.c",
    ]


def test_no_choice_of_tests_undoes_the_work_of_another_command(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # What ccache knows is compiled too, as far as Ninja says.
    monkeypatch.setenv("CCACHE_DISABLE", "1")
    sources = {
        "src/main.cpp": _plain("binary"),
        "src/three_test.cpp": _UNIT,
        "tests/size.cpp": _LENGTH,
        "tests/sum.c": "int main(void) { return 0; }\n",
        "bench/sort.cpp": _plain("sort"),
    }
    package = _new_package(tmp_path, sources, _WITH_CHECK)

    compiled = []
    for command in 2 * (
        "test -r --lib",
        "build -r",
        "test -r --test size",
        "bench",
        "test -r",
    ):
        done = helpers.sacrist(*command.split(), cwd=package)
        assert done.returncode == 0, done.stderr
        compiled.append(helpers.compiled(done.stderr))
        # clangd knows what was not chosen, from the first command on.
        assert _sources_of_clangd(package) == sorted(
            [*sources, "src/length.cpp"]
        )

    assert compiled == [
        ["length.cpp", "three_test.cpp"],
        ["main.cpp"],
        ["size.cpp"],
        ["sort.cpp"],
        ["sum.c"],
        *([] for _ in range(5)),
    ]


def test_a_test_in_c_alone_does_not_have_the_package_built_again(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, {"tests/sum.c": "int main(void) { return 0; }\n"}
    )

    compiled = []
    for command in ("build", "test", "build", "test"):
        done = helpers.sacrist(command, cwd=package)
        assert done.returncode == 0, done.stderr
        compiled.append(helpers.compiled(done.stderr))

    assert compiled == [["length.cpp"], ["sum.c"], [], []]


def test_the_binary_of_a_test_that_is_gone_is_removed(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "src/unit_test.cpp": _plain("unit"),
            "tests/a.cpp": _plain("a"),
            "tests/b.cpp": _plain("b"),
        },
    )
    assert _test(package) == "unit ran\na ran\nb ran\n"

    (package / "src" / "unit_test.cpp").unlink()
    (package / "tests" / "b.cpp").rename(package / "tests" / "c.cpp")

    assert _test(package) == "a ran\nb ran\n"
    left = sorted(
        path.name for path in (package / "build/debug").glob("hello.test*")
    )
    assert left == ["hello.test.a", "hello.test.c"]


def test_the_tests_run_in_the_root_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/where.cpp": "#include <filesystem>\n\nint main() {\n"
            '  return std::filesystem::exists("tests/data/a.txt") ? 0 : 1;\n'
            "}\n",
            "tests/data/a.txt": "",
        },
    )

    assert _test(package / "tests" / "data") == ""


def test_the_options_of_a_build_mean_the_same(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        {
            "tests/profile.cpp": "#include <iostream>\n\nint main() {\n"
            "#ifdef NDEBUG\n"
            '  std::cout << "release\\n";\n'
            "#else\n"
            '  std::cout << "debug\\n";\n'
            "#endif\n}\n",
        },
        _WITH_CHECK,
    )

    refused = helpers.sacrist("test", "--locked", cwd=package)
    assert refused.returncode == 1
    assert "which --locked does not allow" in refused.stderr
    assert _test(package) == "debug\n"

    release = helpers.sacrist("test", "-v", "-r", "--locked", cwd=package)

    assert release.returncode == 0, release.stderr
    assert release.stdout == "release\n"
    assert "--target hello.test.profile --verbose\n" in release.stderr


def test_a_timed_build_has_no_tests(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path, {"tests/broken.cpp": "#error not built\n"})

    timed = helpers.sacrist("build", "--timings", cwd=package)

    assert timed.returncode == 0, timed.stderr
    report = package / "build" / "timings" / "sacrist-timing.html"
    text = report.read_text(encoding="utf-8")
    assert "length.cpp" in text
    assert "broken.cpp" not in text
