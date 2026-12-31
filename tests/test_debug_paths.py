"""End-to-end tests of the paths in the debug information of a build."""

import os
import pathlib
import shutil
import subprocess

import helpers
import pytest

# The build of this package has a breakpoint at the line of the comment.
_MAIN_CPP = """\
#include <iostream>

int Add(int a, int b) {
  int sum = a + b;  // Built in {marker}.
  return sum;
}

int main() {
  std::cout << Add(1, 2) << "\\n";
  return 0;
}
"""
_BREAKPOINT_LINE = 4


def _new_package(
    parent: pathlib.Path,
    marker: str = "the package",
    env: dict[str, str] | None = None,
) -> pathlib.Path:
    """Creates and builds a package whose source carries a marker.

    Args:
        parent: The directory to create the package in.
        marker: A text for the comment at the line of the breakpoint.
        env: The environment of the build. Defaults to that of the tests.

    Returns:
        The root of the package.
    """
    parent.mkdir(parents=True, exist_ok=True)
    helpers.sacrist("new", "hello", cwd=parent)
    package = parent / "hello"
    helpers.write_main(package, _MAIN_CPP.replace("{marker}", marker))
    built = helpers.sacrist("build", cwd=package, env=env)
    assert built.returncode == 0, built.stderr
    return package


def _objects(package: pathlib.Path) -> list[bytes]:
    """Returns the contents of the objects of a built package."""
    objects = sorted((package / "build").rglob("*.o"))
    assert objects, "the build left no object"
    return [file.read_bytes() for file in objects]


def _environment_with_only(
    directory: pathlib.Path, *tools: str
) -> dict[str, str]:
    """Returns an environment whose `PATH` holds only the tools given.

    Args:
        directory: A directory to create, for links to the tools.
        *tools: The names of the tools, which the `PATH` of the tests has.

    Returns:
        The environment.
    """
    directory.mkdir()
    for tool in tools:
        found = shutil.which(tool)
        assert found, f"{tool} is not installed"
        (directory / tool).symlink_to(found)
    return {**os.environ, "PATH": str(directory)}


def _lldb_at_breakpoint(
    binary: pathlib.Path, cwd: pathlib.Path, *commands: str
) -> str:
    """Runs a binary in lldb up to the breakpoint, and returns what it shows.

    Args:
        binary: The binary to debug.
        cwd: The directory to start lldb in.
        *commands: lldb commands to run before the breakpoint is set.

    Returns:
        The output of lldb.
    """
    arguments = ["lldb", "--batch", "--no-lldbinit"]
    for command in (*commands, "breakpoint set --name Add", "run"):
        arguments += ["-o", command]
    session = subprocess.run(
        [*arguments, str(binary)],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    return session.stdout + session.stderr


def _source_line(marker: str) -> str:
    """Returns the line that lldb shows at the breakpoint."""
    return (
        f"-> {_BREAKPOINT_LINE}   \t  int sum = a + b;  // Built in {marker}."
    )


def test_the_debug_information_holds_no_absolute_path_of_the_root(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    objects = sorted((package / "build").rglob("*.o"))
    assert objects, "the build left no object"

    for file in (*objects, package / "build" / "dev" / "hello"):
        # llvm-dwarfdump reads the file from stdin, so that its output does
        # not name it: CMake puts the objects in a directory named after the
        # absolute path of their source.
        dwarf = subprocess.run(
            ["llvm-dwarfdump", "--all", "-"],
            input=file.read_bytes(),
            check=True,
            capture_output=True,
        ).stdout.decode()
        assert "DW_AT_comp_dir" in dwarf, f"no debug information in {file}"
        assert "main.cpp" in dwarf, file
        assert str(tmp_path) not in dwarf, file
        assert str(tmp_path).encode() not in file.read_bytes(), file


def test_lldb_started_in_the_root_stops_at_a_breakpoint_and_shows_the_source(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    shown = _lldb_at_breakpoint(package / "build" / "dev" / "hello", package)

    assert "stop reason = breakpoint" in shown, shown
    assert _source_line("the package") in shown, shown
    assert "warning" not in shown, shown


def test_lldb_shows_the_source_of_the_worktree_it_is_started_in(
    tmp_path: pathlib.Path,
) -> None:
    first = _new_package(tmp_path / "first", "the first worktree")
    second = _new_package(tmp_path / "second", "the second worktree")

    in_first = _lldb_at_breakpoint(first / "build" / "dev" / "hello", first)
    in_second = _lldb_at_breakpoint(second / "build" / "dev" / "hello", second)

    assert _source_line("the first worktree") in in_first, in_first
    assert "second worktree" not in in_first, in_first
    assert _source_line("the second worktree") in in_second, in_second
    assert "first worktree" not in in_second, in_second


def test_lldb_started_elsewhere_shows_the_source_through_a_source_map(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path / "work")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()

    shown = _lldb_at_breakpoint(
        package / "build" / "dev" / "hello",
        elsewhere,
        f'settings set target.source-map . "{package}"',
    )

    assert "stop reason = breakpoint" in shown, shown
    assert _source_line("the package") in shown, shown


def test_the_objects_do_not_depend_on_where_the_package_is(
    tmp_path: pathlib.Path,
) -> None:
    first = _new_package(tmp_path / "first")
    second = _new_package(tmp_path / "a" / "deeper" / "second")

    assert _objects(first) == _objects(second)


def test_file_macro_is_relative_to_the_root(tmp_path: pathlib.Path) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    (package / "src" / "greeting.h").write_text(
        "#ifndef GREETING_H_\n"
        "#define GREETING_H_\n"
        "\n"
        "inline const char* HeaderFile() { return __FILE__; }\n"
        "\n"
        "#endif  // GREETING_H_\n"
    )
    helpers.write_main(
        package,
        "#include <iostream>\n"
        "\n"
        '#include "greeting.h"\n'
        "\n"
        "int main() {\n"
        '  std::cout << __FILE__ << "\\n" << HeaderFile() << "\\n";\n'
        "  return 0;\n"
        "}\n",
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "src/main.cpp\nsrc/greeting.h\n"


def test_the_objects_are_the_same_with_and_without_ccache_installed(
    tmp_path: pathlib.Path,
) -> None:
    if not shutil.which("ccache"):
        pytest.skip("ccache is not installed")
    toolchain = ("cmake", "ninja", "clang++", "ld", "ld.lld")
    without_ccache = _environment_with_only(tmp_path / "without", *toolchain)
    with_ccache = _environment_with_only(
        tmp_path / "with", *toolchain, "ccache"
    )
    with_ccache["CCACHE_DIR"] = str(tmp_path / "cache")

    plain = _new_package(tmp_path / "plain", env=without_ccache)
    cached = _new_package(tmp_path / "cached", env=with_ccache)

    assert _objects(plain) == _objects(cached)
