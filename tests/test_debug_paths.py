"""End-to-end tests of the paths in the debug information of a build."""

import pathlib
import subprocess

import helpers
import pytest

# The build of this package has a breakpoint at the line of the comment.
_MAIN_CPP = """\
#include <iostream>

namespace {

int Add(int a, int b) {
  int sum = a + b;  // Built in {marker}.
  return sum;
}

}  // namespace

int main() {
  std::cout << Add(1, 2) << "\\n";
  return 0;
}
"""
_BREAKPOINT_LINE = 6


def _new_package(
    parent: pathlib.Path,
    marker: str = "the package",
    preset: str = "default",
) -> pathlib.Path:
    """Creates and builds a package whose source carries a marker.

    Args:
        parent: The directory to create the package in.
        marker: A text for the comment at the line of the breakpoint.
        preset: The preset of the package.

    Returns:
        The root of the package.
    """
    parent.mkdir(parents=True, exist_ok=True)
    helpers.sacrist("new", "--preset", preset, "hello", cwd=parent)
    package = parent / "hello"
    helpers.write_main(package, _MAIN_CPP.replace("{marker}", marker))
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    return package


def _binary(package: pathlib.Path) -> pathlib.Path:
    """Returns the path of the binary of a built package."""
    return package / "build" / "debug" / "hello"


def _objects(package: pathlib.Path) -> list[bytes]:
    """Returns the contents of the objects of a built package."""
    objects = sorted((package / "build").rglob("*.o"))
    assert objects, "the build left no object"
    return [file.read_bytes() for file in objects]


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


# The sanitizers of a strict package put paths in the objects too.
@pytest.mark.parametrize("preset", ["default", "strict"])
def test_the_debug_information_holds_no_absolute_path_of_the_root(
    tmp_path: pathlib.Path, preset: str
) -> None:
    package = _new_package(tmp_path, preset=preset)

    for built in (*_objects(package), _binary(package).read_bytes()):
        # llvm-dwarfdump reads the file from stdin, so that its output does
        # not name it: CMake puts the objects in a directory named after the
        # absolute path of their source.
        dwarf = subprocess.run(
            ["llvm-dwarfdump", "--all", "-"],
            input=built,
            check=True,
            capture_output=True,
        ).stdout.decode()
        assert "DW_AT_comp_dir" in dwarf, "no debug information"
        assert "main.cpp" in dwarf
        assert str(tmp_path) not in dwarf
        assert str(tmp_path).encode() not in built


def test_lldb_started_in_the_root_stops_at_a_breakpoint_and_shows_the_source(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    shown = _lldb_at_breakpoint(_binary(package), package)

    assert "stop reason = breakpoint" in shown, shown
    assert _source_line("the package") in shown, shown
    assert "warning" not in shown, shown


def test_lldb_shows_the_source_of_the_worktree_it_is_started_in(
    tmp_path: pathlib.Path,
) -> None:
    first = _new_package(tmp_path / "first", "the first worktree")
    second = _new_package(tmp_path / "second", "the second worktree")

    in_first = _lldb_at_breakpoint(_binary(first), first)
    in_second = _lldb_at_breakpoint(_binary(second), second)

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
        _binary(package),
        elsewhere,
        f'settings set target.source-map . "{package}"',
    )

    assert "stop reason = breakpoint" in shown, shown
    assert _source_line("the package") in shown, shown


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_the_objects_do_not_depend_on_where_the_package_is(
    tmp_path: pathlib.Path, preset: str
) -> None:
    first = _new_package(tmp_path / "first", preset=preset)
    second = _new_package(tmp_path / "a" / "deeper" / "second", preset=preset)

    assert _objects(first) == _objects(second)


def test_file_macro_is_relative_to_the_root(tmp_path: pathlib.Path) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    (package / "src" / "greeting.h").write_text(
        "#pragma once\n\ninline const char* HeaderFile() { return __FILE__; }\n"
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
