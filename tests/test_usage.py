"""End-to-end tests of the help and of the options of the command line."""

import pathlib

import helpers
import pytest

_HELP = """\
Build C++ projects

Usage: sacrist [OPTIONS] <COMMAND>

Options:
  -v, --verbose  Show the commands of the build and all that they print
      --locked   Assert that `sacrist.lock` will remain unchanged
  -h, --help     Print help

Commands:
  new     Create a package in a new directory
  add     Add a dependency to the manifest
  remove  Remove a dependency from the manifest
  build   Build the package and its dependencies
  run     Build the package and run its binary
  test    Build the package and run its tests
  bench   Build the benchmarks in release and run them
  clean   Delete the build directory of the package
  cache   Show the space that cloned and built dependencies take

See 'sacrist <command> --help' for more information on a specific command.
"""

_NEW_HELP = """\
Create a package in a new directory

Usage: sacrist new [OPTIONS] <PATH>

Arguments:
  <PATH>  The directory to create

Options:
      --vcs <VCS>        The repository to create, unless the directory is in \
one [default: git] [possible values: git, none]
      --bin              Use a binary (application) template [default]
      --lib              Use a library template
      --preset <PRESET>  The preset of the warnings and the checks of the \
package [default: default] [possible values: default, strict]
  -h, --help             Print help
"""

_ADD_HELP = """\
Add a dependency to the manifest

Usage: sacrist add [OPTIONS] <DEP> --git <URL>

Arguments:
  <DEP>  The name of the dependency to add

Options:
  -v, --verbose  Show the commands of git and all that they print
  -h, --help     Print help

Source:
      --git <URL>        The URL or the path of the git repository
      --branch <BRANCH>  The branch to build
      --tag <TAG>        The tag to build
      --rev <REV>        The hash of the commit to build

Section:
      --dev  Add to [dev-dependencies]

Manifest Options:
      --locked  Assert that `sacrist.lock` will remain unchanged
"""

_REMOVE_HELP = """\
Remove a dependency from the manifest

Usage: sacrist remove [OPTIONS] <DEP>

Arguments:
  <DEP>  The name of the dependency to remove

Options:
  -h, --help  Print help

Section:
      --dev  Remove from [dev-dependencies]

Manifest Options:
      --locked  Assert that `sacrist.lock` will remain unchanged
"""

_BUILD_HELP = """\
Build the package and its dependencies

Usage: sacrist build [OPTIONS]

Options:
  -v, --verbose  Show the commands of the build and all that they print
  -h, --help     Print help

Compilation Options:
  -r, --release  Build in the release profile, with optimizations
      --timings  Output a build timing report at the end of the build

Manifest Options:
      --locked  Assert that `sacrist.lock` will remain unchanged
"""

_RUN_HELP = """\
Build the package and run its binary

Usage: sacrist run [OPTIONS] [ARGS]...

Arguments:
  [ARGS]...  The arguments of the program

Options:
  -v, --verbose  Show the commands of the build and all that they print
  -h, --help     Print help

Target Selection:
      --bin <NAME>  The binary to run, when the package has several

Compilation Options:
  -r, --release  Build in the release profile, with optimizations

Manifest Options:
      --locked  Assert that `sacrist.lock` will remain unchanged
"""

_TEST_HELP = """\
Build the package and run its tests

Usage: sacrist test [OPTIONS] [FILTER] [-- [ARGS]...]

Arguments:
  [FILTER]   A part of the names of the tests to run, or a GoogleTest filter
  [ARGS]...  The arguments of each test binary

Options:
  -v, --verbose  Show the commands of the build and all that they print
  -h, --help     Print help

Target Selection:
      --lib          Test only this package's library
      --test <NAME>  Test only the specified integration test

Compilation Options:
  -r, --release  Build in the release profile, with optimizations

Manifest Options:
      --locked  Assert that `sacrist.lock` will remain unchanged
"""

_BENCH_HELP = """\
Build the benchmarks in release and run them

Usage: sacrist bench [OPTIONS] [-- [ARGS]...]

Arguments:
  [ARGS]...  The arguments of each benchmark

Options:
  -v, --verbose  Show the commands of the build and all that they print
  -h, --help     Print help

Target Selection:
      --bench <NAME>  Benchmark only the specified benchmark

Manifest Options:
      --locked  Assert that `sacrist.lock` will remain unchanged
"""

_CLEAN_HELP = """\
Delete the build directory of the package

Usage: sacrist clean [OPTIONS]

Options:
  -h, --help  Print help
"""

_CACHE_HELP = """\
Show the space that cloned and built dependencies take

Usage: sacrist cache [OPTIONS]

Options:
      --prune <AGE>  Delete what was not used for this long, such as 12h, 30d \
or 4w
  -h, --help         Print help
"""


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ([], _HELP),
        (["-h"], _HELP),
        (["--help"], _HELP),
        (["new", "--help"], _NEW_HELP),
        (["add", "--help"], _ADD_HELP),
        (["remove", "-h"], _REMOVE_HELP),
        (["build", "--help"], _BUILD_HELP),
        (["run", "-h"], _RUN_HELP),
        (["test", "--help"], _TEST_HELP),
        (["bench", "--help"], _BENCH_HELP),
        (["clean", "--help"], _CLEAN_HELP),
        (["cache", "--help"], _CACHE_HELP),
    ],
)
def test_the_help(
    tmp_path: pathlib.Path, args: list[str], expected: str
) -> None:
    shown = helpers.sacrist(*args, cwd=tmp_path)

    assert shown.returncode == 0
    assert shown.stdout == expected
    assert shown.stderr == ""


@pytest.mark.parametrize(
    ("args", "message", "usage"),
    [
        (
            ["build", "--relase"],
            "unexpected argument '--relase' found",
            "sacrist build [OPTIONS]",
        ),
        # The name of an option is never cut: another one may come to start
        # in the same way.
        (
            ["build", "--rel"],
            "unexpected argument '--rel' found",
            "sacrist build [OPTIONS]",
        ),
        # The one that comes last is the mistake, wherever the path is.
        (
            ["new", "--bin", "--lib", "hello"],
            "argument --lib: not allowed with argument --bin",
            "sacrist new [OPTIONS] <PATH>",
        ),
        (
            ["new", "--lib", "hello", "--bin"],
            "argument --bin: not allowed with argument --lib",
            "sacrist new [OPTIONS] <PATH>",
        ),
        (
            ["add", "greet", "--tag", "v1"],
            "the following arguments are required: --git",
            "sacrist add [OPTIONS] <DEP> --git <URL>",
        ),
        # Without any, it is the default branch. Two are one too many.
        (
            ["add", "greet", "--git", "../greet", "--tag", "v1", "--rev", "1"],
            "argument --rev: not allowed with argument --tag",
            "sacrist add [OPTIONS] <DEP> --git <URL>",
        ),
        (
            ["remove", "greet", "other"],
            "unexpected argument 'other' found",
            "sacrist remove [OPTIONS] <DEP>",
        ),
        (
            ["run", "--bin"],
            "argument --bin: expected one argument",
            "sacrist run [OPTIONS] [ARGS]...",
        ),
        (
            ["run", "--relase", "one"],
            "unexpected argument '--relase' found",
            "sacrist run [OPTIONS] [ARGS]...",
        ),
        *(
            (
                ["test", *args],
                f"unexpected argument '{args[-1]}' found",
                "sacrist test [OPTIONS] [FILTER] [-- [ARGS]...]",
            )
            for args in (
                ["one", "two"],
                # A filter cannot start as an option does, whatever follows.
                ["-Slow"],
                ["-1"],
                ["-Slow one"],
                ["--gtest_filter=one"],
            )
        ),
        (
            ["build", "--", "one"],
            "`sacrist build` takes no arguments after `--`",
            "sacrist build [OPTIONS]",
        ),
    ],
)
def test_a_mistake_shows_the_usage_of_the_command(
    tmp_path: pathlib.Path, args: list[str], message: str, usage: str
) -> None:
    failed = helpers.sacrist(*args, cwd=tmp_path)

    assert failed.returncode == 2
    assert failed.stdout == ""
    assert failed.stderr == (
        f"error: {message}\n\nUsage: {usage}\n\n"
        "For more information, try '--help'.\n"
    )
    assert list(tmp_path.iterdir()) == []


def _new_package(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates a package.

    Returns:
        Its root.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    return tmp_path / "hello"


def test_release_has_a_short_option(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist("build", "-r", cwd=package)

    assert built.returncode == 0, built.stderr
    assert (package / "build" / "release" / "hello").is_file()
    assert not (package / "build" / "debug").exists()


def test_the_options_of_every_build_may_come_before_the_command(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    for args in (["-v", "build"], ["build", "-v"]):
        built = helpers.sacrist(*args, cwd=package)
        assert built.returncode == 0, built.stderr
        assert "+ cmake --build " in built.stderr

    helpers.set_dependencies(package, 'greet = { git = "../greet", tag = "1" }')
    for args in (["--locked", "build"], ["build", "--locked"]):
        built = helpers.sacrist(*args, cwd=package)
        assert built.returncode == 1
        assert "which --locked does not allow" in built.stderr


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["one", "two"], ["one", "two"]),
        # What follows the first argument is for the program, options too.
        (["one", "--release", "-h"], ["one", "--release", "-h"]),
        (["--locked", "one", "--", "two"], ["one", "--", "two"]),
        (["--", "--release", "--", "one"], ["--release", "--", "one"]),
        (["--"], []),
    ],
)
def test_the_arguments_of_the_program(
    tmp_path: pathlib.Path, args: list[str], expected: list[str]
) -> None:
    package = _new_package(tmp_path)
    helpers.write_main(
        package,
        "#include <iostream>\n\n"
        "int main(int argc, char** argv) {\n"
        "#pragma clang unsafe_buffer_usage begin\n"
        '  for (int i = 1; i < argc; ++i) { std::cout << argv[i] << "\\n"; }\n'
        "#pragma clang unsafe_buffer_usage end\n"
        "}\n",
    )

    ran = helpers.sacrist("run", *args, cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines() == expected
    assert not (package / "build" / "release").exists()
