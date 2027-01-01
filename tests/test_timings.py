"""End-to-end tests of the report of `sacrist build --timings`."""

import html.parser
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time

import helpers
import pytest

# It takes Clang more than the half millisecond below which it says nothing,
# and so does the template.
_TOWER_H = """\
#pragma once

#include <map>

template <int N>
struct Tower : Tower<N - 1> {
  std::map<Tower<N - 1>*, int> rooms;
  int floor = N;
};

template <>
struct Tower<0> {};

inline int Height() { return Tower<20>().floor; }
"""

# Too small for the trace of Clang, which only lists what takes long.
_TINY_H = "#pragma once\n"

# Leaves `output` out of the `compile_commands.json` that CMake wrote, as the
# oldest CMake that sacrist supports does. Its arguments are those of CMake.
_OLD_COMPILE_COMMANDS = """\
import json
import pathlib
import sys

if "-B" in sys.argv:
    build_dir = pathlib.Path(sys.argv[sys.argv.index("-B") + 1])
    file = build_dir / "compile_commands.json"
    if file.is_file():
        commands = json.loads(file.read_text(encoding="utf-8"))
        for command in commands:
            command.pop("output", None)
        file.write_text(json.dumps(commands), encoding="utf-8")
"""

_SAVED = re.compile(r"timing report saved to (.+)\n")


class _Report(html.parser.HTMLParser):
    """What a report says.

    Attributes:
        text: All the text that is shown.
        tables: The rows of each table, by its id. Each row has the text of
            its cells, and the first one is the header.
        bars: The names of what the timeline has.
        references: What the page would load or link to.
    """

    def __init__(self, path: pathlib.Path) -> None:
        """Reads a report."""
        super().__init__()
        self.text = ""
        self.tables: dict[str, list[list[str]]] = {}
        self.bars: list[str] = []
        self.references: list[str] = []
        self._table: list[list[str]] = []
        self._is_cell = False
        self._is_shown = True
        self.feed(path.read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        """Opens a table, a row, a cell or a bar."""
        attributes = dict(attrs)
        self.references += [
            value or ""
            for name, value in attrs
            if name in ("src", "href", "action")
        ]
        if tag == "table":
            self._table = self.tables[attributes["id"] or ""] = []
        elif tag == "tr":
            self._table.append([])
        elif tag in ("td", "th"):
            self._table[-1].append("")
            self._is_cell = True
        elif "data-name" in attributes:
            self.bars.append(attributes["data-name"] or "")
        elif tag in ("script", "style"):
            self._is_shown = False

    def handle_endtag(self, tag: str) -> None:
        """Closes a cell, or what is not shown."""
        if tag in ("td", "th"):
            self._is_cell = False
        elif tag in ("script", "style"):
            self._is_shown = True

    def handle_data(self, data: str) -> None:
        """Adds text to the page, and to the cell that is open."""
        if self._is_shown:
            self.text += data
        if self._is_cell:
            self._table[-1][-1] += data

    def column(self, table: str, name: str) -> dict[str, str]:
        """Returns the cells of a column, by the first cell of each row."""
        header, *rows = self.tables[table]
        return {row[0]: row[header.index(name)] for row in rows}


def _new_package(
    tmp_path: pathlib.Path, preset: str = "default"
) -> pathlib.Path:
    """Creates a package with a library, in C++ and C, and a binary.

    Returns:
        Its root.
    """
    created = helpers.sacrist("new", "--preset", preset, "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    helpers.write(package, "src/tower.h", _TOWER_H)
    helpers.write(package, "src/tiny.h", _TINY_H)
    helpers.write(
        package,
        "src/one.cpp",
        '#include "tiny.h"\n#include "tower.h"\n\n'
        "int One();\nint One() { return Height(); }\n",
    )
    helpers.write(
        package, "src/two.c", "int Two(void);\nint Two(void) { return 2; }\n"
    )
    helpers.write_main(
        package,
        '#include "tiny.h"\n#include "tower.h"\n\n'
        "int One();\n\n"
        "int main() { return One() - Height(); }\n",
    )
    return package


def _saved(built: subprocess.CompletedProcess[str]) -> pathlib.Path:
    """Returns the path of the report that a build says it wrote."""
    saved = _SAVED.search(built.stderr)
    assert saved is not None, built.stderr
    return pathlib.Path(saved[1])


def _time(package: pathlib.Path, *options: str) -> _Report:
    """Builds a package with `--timings`, which must work.

    Returns:
        The report.
    """
    built = helpers.sacrist("build", "--timings", *options, cwd=package)
    assert built.returncode == 0, built.stderr
    assert built.stdout == ""
    return _Report(_saved(built))


def _seconds(cells: dict[str, str]) -> list[float]:
    """Returns the numbers of a column of times."""
    return [float(cell.removesuffix(" s")) for cell in cells.values()]


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_the_report_lists_what_was_compiled_and_linked(
    tmp_path: pathlib.Path, preset: str
) -> None:
    package = _new_package(tmp_path, preset)

    built = helpers.sacrist("build", "--timings", cwd=package)

    assert built.returncode == 0, built.stderr
    path = _saved(built)
    assert path.parent == package / "build" / "timings"
    # The last report is always at the same place too.
    latest = path.parent / "sacrist-timing.html"
    assert latest.read_bytes() == path.read_bytes()
    assert {file.name for file in path.parent.iterdir()} == {
        path.name,
        latest.name,
    }
    report = _Report(path)
    assert "hello" in report.text
    assert "debug" in report.text
    kinds = report.column("files", "Kind")
    assert kinds == {
        "src/main.cpp": "Compile",
        "src/one.cpp": "Compile",
        "src/two.c": "Compile",
        "libhello.a": "Link",
        "hello": "Link",
    }
    times = _seconds(report.column("files", "Time"))
    assert times == sorted(times, reverse=True)
    assert times[0] > 0
    # Each of them has its place in the timeline.
    assert set(kinds) <= set(report.bars)
    starts = report.column("files", "Start")
    assert float(starts["hello"].removesuffix(" s")) > float(
        starts["src/main.cpp"].removesuffix(" s")
    )


@pytest.mark.parametrize("options", [(), ("--release",)])
@pytest.mark.parametrize("preset", ["default", "strict"])
def test_the_report_needs_only_what_the_oldest_cmake_writes(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    preset: str,
    options: tuple[str, ...],
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", tag = "v1" }', preset=preset
    )
    helpers.write(
        package,
        'src/it\'s a "c".c',
        "int C(void);\nint C(void) { return 2; }\n",
    )
    helpers.write(
        package,
        'src/it\'s a "cpp".cpp',
        "int Cpp();\nint Cpp() { return 2; }\n",
    )
    # Both binaries have extra.cpp, and only one takes its `main`.
    helpers.write(
        package, "src/bin/tool/main.cpp", "int main() { return 0; }\n"
    )
    helpers.write(
        package,
        "src/bin/tool/extra.cpp",
        "[[gnu::weak]] int main() { return 0; }\n",
    )
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write(
            '\n[[bin]]\nname = "extra"\npath = "src/bin/tool/extra.cpp"\n'
        )
    programs = tmp_path / "programs"
    programs.mkdir()
    old = tmp_path / "old.py"
    old.write_text(_OLD_COMPILE_COMMANDS, encoding="utf-8")
    helpers.script(
        programs / "cmake",
        f'"{helpers.real("cmake")}" "$@" && '
        f'exec "{sys.executable}" "{old}" "$@"',
    )
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")

    report = _time(package, *options)

    _, *files = report.tables["files"]
    assert sorted((name, kind) for name, kind, *_ in files) == [
        ("extra", "Link"),
        ("hello", "Link"),
        ("libhello.a", "Link"),
        ("src/bin/tool/extra.cpp", "Compile"),
        ("src/bin/tool/extra.cpp", "Compile"),
        ("src/bin/tool/main.cpp", "Compile"),
        ('src/it\'s a "c".c', "Compile"),
        ('src/it\'s a "cpp".cpp', "Compile"),
        ("src/main.cpp", "Compile"),
        ("tool", "Link"),
    ]
    assert list(report.column("dependencies", "Build")) == ["greet"]


def test_the_report_lists_headers_and_templates_of_all_the_sources(
    tmp_path: pathlib.Path,
) -> None:
    report = _time(_new_package(tmp_path))

    headers = report.column("headers", "Sources")
    assert headers["src/tower.h"] == "2"
    assert any(name.endswith("/map") for name in headers)
    # The sources themselves are in the other table.
    assert not {"src/main.cpp", "src/one.cpp"} & set(headers)
    templates = report.column("templates", "Sources")
    assert templates["Tower<20>"] == "2"
    for table in ("headers", "templates"):
        times = _seconds(report.column(table, "Time"))
        assert times == sorted(times, reverse=True)


def test_a_header_counts_in_the_sources_where_it_takes_no_time(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    # It takes long in one source, and nothing in the other.
    helpers.write(
        package, "src/quick.h", "#ifndef FULL\n#else\n#include <map>\n#endif\n"
    )
    helpers.write(package, "src/full.cpp", '#define FULL\n#include "quick.h"\n')
    helpers.write(package, "src/empty.cpp", '#include "quick.h"\n')

    report = _time(package)

    assert report.column("headers", "Sources")["src/quick.h"] == "2"


def test_the_report_is_one_file_that_loads_nothing(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist("build", "--timings", cwd=package)

    path = _saved(built)
    assert _Report(path).references == []
    page = path.read_text(encoding="utf-8")
    for loader in ("://", "@import", "url(", "fetch(", "import("):
        assert loader not in page


def test_the_report_says_which_dependencies_were_built(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", tag = "v1" }'
    )

    first = _time(package)
    second = _time(package)

    assert _seconds(first.column("dependencies", "Build"))[0] > 0
    assert "greet" in first.bars
    assert second.column("dependencies", "Build") == {"greet": "from the cache"}
    assert "greet" not in second.bars
    # The usual build takes what this one left in the cache, and says so once.
    built = helpers.sacrist("build", cwd=package)
    assert "reusing the build of greet" in built.stderr
    again = helpers.sacrist("build", "--timings", cwd=package)
    assert "reusing the build of greet" not in again.stderr


def test_the_usual_build_is_left_alone(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    objects = {
        path: path.stat().st_mtime_ns
        for path in (package / "build" / "debug").rglob("*")
        if path.is_file()
    }
    link = os.readlink(package / "compile_commands.json")

    _time(package)

    assert os.readlink(package / "compile_commands.json") == link
    again = helpers.sacrist("build", cwd=package)
    assert "no work to do" in again.stderr + again.stdout
    for path, written in objects.items():
        if path.suffix == ".o":
            assert path.stat().st_mtime_ns == written
    # The cache of the compiler has what the first build put there.
    shutil.rmtree(package / "build")
    subprocess.run([helpers.real("ccache"), "--zero-stats"], check=True)
    rebuilt = helpers.sacrist("build", cwd=package)
    assert rebuilt.returncode == 0, rebuilt.stderr
    stats = subprocess.run(
        [helpers.real("ccache"), "--print-stats"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert re.search(r"^cache_miss\s+0$", stats, re.MULTILINE), stats


def test_the_tests_and_the_benchmarks_are_not_in_the_report(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "sacrist.toml",
        '[package]\nname = "hello"\n\n[dev-dependencies]\n'
        'greet = { git = "../greet", tag = "v1" }\n',
    )
    for source in ("src/greet_test.cpp", "bench/greet.cpp"):
        helpers.write(package, source, helpers.GREET_MAIN)
    for command in (("test", "--release"), ("bench",)):
        done = helpers.sacrist(*command, cwd=package)
        assert done.returncode == 0, done.stderr
    release = package / "build" / "release"
    records = {
        path: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in (release / ".cmake").glob("*.json")
    }
    assert {"test.json", "bench.json"} <= {path.name for path in records}

    report = _time(package, "--release")

    assert sorted(report.column("files", "Kind")) == [
        "hello",
        "libhello.a",
        "src/main.cpp",
        "src/one.cpp",
        "src/two.c",
    ]
    assert "greet" not in report.text
    for path, written in records.items():
        assert (path.read_bytes(), path.stat().st_mtime_ns) == written
    for command in (("test", "--release"), ("bench",)):
        again = helpers.sacrist(*command, cwd=package)
        assert again.returncode == 0, again.stderr
        assert " Building " not in again.stderr


def test_each_report_is_of_a_whole_build(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)

    first = _time(package)
    # What an interrupted build would leave.
    helpers.write(package, "build/timings/.build/.cmake/build/left", "")
    second = _time(package, "--release")

    assert set(first.column("files", "Kind")) == set(
        second.column("files", "Kind")
    )
    assert "release" in second.text
    assert not (package / "build" / "timings" / ".build").exists()
    assert not (package / "compile_commands.json").is_symlink()


def test_a_build_that_fails_has_a_report_of_what_was_compiled(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    # Every source compiles, and the binary does not link.
    helpers.write(package, "src/one.cpp", '#include "tower.h"\n')

    built = helpers.sacrist("build", "--timings", cwd=package)

    assert built.returncode == 1
    assert "error: the build failed\n" in built.stderr
    report = _Report(_saved(built))
    assert "The build failed" in report.text
    kinds = report.column("files", "Kind")
    assert kinds["src/main.cpp"] == "Compile"
    assert "hello" not in kinds


def test_a_dependency_that_fails_leaves_a_report_of_those_before(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    helpers.commit(
        tmp_path / "broken",
        {"CMakeLists.txt": 'message(FATAL_ERROR "no")\n'},
    )
    package = helpers.new_package(
        tmp_path,
        'greet = { git = "../greet", tag = "v1" }\n'
        'broken = { git = "../broken", branch = "main" }',
    )

    built = helpers.sacrist("build", "--timings", cwd=package)

    assert built.returncode == 1
    report = _Report(_saved(built))
    assert "The build failed" in report.text
    assert list(report.column("dependencies", "Build")) == ["greet"]


def test_a_package_of_headers_has_a_report_too(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    shutil.rmtree(package / "src")
    helpers.write(package, "include/hello/hello.h", "#pragma once\n")

    report = _time(package)

    assert "The build failed" not in report.text
    assert report.bars == ["CMake"]
    assert "files" not in report.tables


def test_an_interrupted_build_has_no_report_and_leaves_nothing(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    started = tmp_path / "started"
    # The first thing that Ninja has to do takes longer than the test waits.
    compiler = helpers.script(
        tmp_path / "clang++",
        f'case "$*" in *src/one.cpp*) touch "{started}"; sleep 30;; esac\n'
        f'exec "{helpers.real("clang++")}" "$@"',
    )
    with subprocess.Popen(
        [sys.executable, "-m", "sacrist", "build", "--timings"],
        cwd=package,
        env=os.environ | {"CXX": str(compiler)},
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as build:
        deadline = time.monotonic() + 60
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        os.killpg(build.pid, signal.SIGINT)
        _, stderr = build.communicate(timeout=20)

    assert started.exists(), stderr
    assert build.returncode != 0
    assert _SAVED.search(stderr) is None
    assert list((package / "build" / "timings").iterdir()) == []


def test_the_last_report_does_not_follow_a_link(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    mine = tmp_path / "mine.html"
    mine.write_text("mine", encoding="utf-8")
    latest = package / "build" / "timings" / "sacrist-timing.html"
    latest.parent.mkdir(parents=True)
    latest.symlink_to(mine)

    _time(package)

    assert mine.read_text(encoding="utf-8") == "mine"
    assert not latest.is_symlink()
    assert latest.is_file()


@pytest.mark.parametrize(
    ("path", "content"),
    [("sacrist.toml", "[package]\n"), ("src/main.cppm", "")],
)
def test_a_build_that_did_nothing_has_no_report(
    tmp_path: pathlib.Path, path: str, content: str
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, path, content)

    built = helpers.sacrist("build", "--timings", cwd=package)

    assert built.returncode == 1
    assert "error: " in built.stderr
    assert _SAVED.search(built.stderr) is None
    assert not list((package / "build").rglob("*.html"))


def test_a_dependency_from_the_cache_alone_makes_no_report(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    greet = 'greet = { git = "../greet", tag = "v1"'
    package = helpers.new_package(tmp_path, f"{greet} }}")
    helpers.run(package)
    helpers.set_dependencies(package, f'{greet}, targets = ["greet::no"] }}')

    built = helpers.sacrist("build", "--timings", cwd=package)

    assert built.returncode == 1
    assert "greet::no" in built.stderr
    assert _SAVED.search(built.stderr) is None


def test_clean_deletes_the_reports(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    _time(package)

    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 0, cleaned.stderr
    assert not (package / "build").exists()
