"""End-to-end tests of `sacrist bench` and of the benchmarks in `bench/`.

Nothing here uses the network: a small library, in a local repository, stands
for Google Benchmark.
"""

import json
import os
import pathlib
import signal
import subprocess
import sys
import threading

import helpers
import pytest

# A library that runs what was registered with its macro, which leaves a
# global variable behind, as `BENCHMARK` does. Its `main` is a library of its
# own, and prints its arguments first.
_GAUGE = {
    "CMakeLists.txt": """\
cmake_minimum_required(VERSION 3.25)
project(gauge LANGUAGES CXX)
add_library(gauge gauge.cpp)
target_include_directories(gauge PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
add_library(gauge_main main.cpp)
target_link_libraries(gauge_main PUBLIC gauge)
install(TARGETS gauge gauge_main EXPORT gauge-config)
install(DIRECTORY include/ DESTINATION include)
install(EXPORT gauge-config NAMESPACE gauge:: DESTINATION lib/cmake/gauge)
""",
    "include/gauge/gauge.h": """\
#pragma once

namespace gauge {

using Function = void (*)();

const Function* Register(const char* name, Function function);

void RunAll();

}  // namespace gauge

#define GAUGE(function)                                            \\
  [[maybe_unused]] static const ::gauge::Function* const           \\
      gauge_of_##function = ::gauge::Register(#function, function)
""",
    "gauge.cpp": """\
#include "gauge/gauge.h"

#include <iostream>
#include <list>
#include <string>

namespace gauge {
namespace {

struct Gauge {
  std::string name;
  Function function;
};

std::list<Gauge>& Gauges() {
  static auto& gauges = *new std::list<Gauge>;
  return gauges;
}

}  // namespace

const Function* Register(const char* name, Function function) {
  Gauges().push_back({name, function});
  return &Gauges().back().function;
}

void RunAll() {
  for (const Gauge& gauge : Gauges()) {
    gauge.function();
    std::cout << gauge.name << " measured\\n";
  }
}

}  // namespace gauge
""",
    "main.cpp": """\
#include <iostream>

#include "gauge/gauge.h"

int main(int argc, char** argv) {
  for (int i = 1; i < argc; ++i) {
    std::cout << "[" << argv[i] << "]\\n";
  }
  gauge::RunAll();
  return 0;
}
""",
}

_GAUGE_KEYS = (
    'git = "../gauge", branch = "main", '
    'targets = ["gauge::gauge", "gauge::gauge_main"]'
)
_WITH_GAUGE = f"\n[dev-dependencies]\ngauge = {{ {_GAUGE_KEYS} }}\n"

# A benchmark of the library of the package, registered with the macro.
_MEASURES = """\
#include "gauge/gauge.h"
#include "hello/length.h"

namespace {

void MeasuresLength() { static_cast<void>(hello::Length()); }

GAUGE(MeasuresLength);

}  // namespace
"""

_LENGTH_H = """\
#pragma once

namespace hello {

int Length();

}  // namespace hello
"""

_LENGTH_CPP = """\
#include "hello/length.h"

int hello::Length() { return 3; }
"""

_STRICT = '\n[lints]\npreset = "strict"\n'

# A benchmark that says its name, and needs no library.
_PLAIN = """\
#include <iostream>

int main() {{
  std::cout << "{0} ran\\n";
  return 0;
}}
"""


def _new_package(tmp_path: pathlib.Path, manifest: str = "") -> pathlib.Path:
    """Creates a package with a library, a binary and no benchmark.

    Args:
        tmp_path: The directory to create the package in.
        manifest: What its manifest has besides the name.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    helpers.write(
        package, "sacrist.toml", f'[package]\nname = "hello"\n{manifest}'
    )
    helpers.write(package, "include/hello/length.h", _LENGTH_H)
    helpers.write(package, "src/length.cpp", _LENGTH_CPP)
    return package


def _bench(package: pathlib.Path, *args: str) -> str:
    """Runs the benchmarks of a package, which must not fail.

    Returns:
        What they print.
    """
    ran = helpers.sacrist("bench", *args, cwd=package)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def _refusal(package: pathlib.Path, *args: str) -> str:
    """Runs `sacrist bench`, which must fail before any benchmark runs.

    Returns:
        What it says on stderr.
    """
    refused = helpers.sacrist("bench", *args, cwd=package)
    assert refused.returncode == 1, refused.stderr
    assert refused.stdout == ""
    assert "Traceback" not in refused.stderr
    return refused.stderr


def _compiled(stderr: str) -> list[str]:
    """Returns the names of the sources that a verbose build compiled."""
    return [
        pathlib.Path(line.split(" -c ")[1].split()[0]).name
        for line in stderr.splitlines()
        # git takes a `-c` too, in the commands that sacrist shows.
        if " -c " in line and not line.startswith("+ ")
    ]


def _libraries_built() -> list[str]:
    """Returns the names of the dependencies that were built, in order."""
    return sorted(
        path.name.rpartition("-")[0]
        for path in (helpers.home() / "build").glob("*")
    )


def test_each_file_in_bench_is_a_benchmark(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))
    helpers.write(package, "bench/copy.cc", _PLAIN.format("copy"))

    ran = helpers.sacrist("bench", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "copy ran\nsum ran\n"


def test_a_directory_in_bench_with_a_main_is_a_benchmark(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/sort/main.cpp",
        '#include <iostream>\n\n#include "detail/data.h"\n\n'
        'int main() { std::cout << Data() << " items sorted\\n"; }\n',
    )
    helpers.write(
        package, "bench/sort/detail/data.h", "#pragma once\n\nint Data();\n"
    )
    helpers.write(
        package,
        "bench/sort/detail/data.cpp",
        '#include "detail/data.h"\n\nint Data() { return 7; }\n',
    )
    # None of these is a benchmark, by the rules of `src/bin/`.
    for path in (
        "bench/shared/data.cpp",
        "bench/.hidden.cpp",
        "bench/sort_test.cpp",
        "bench/notes.md",
    ):
        helpers.write(package, path, "not a benchmark\n")

    assert _bench(package) == "7 items sorted\n"


def test_a_c_source_in_bench_is_a_benchmark(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/sum.c",
        '#include <stdio.h>\n\nint main(void) { return puts("sum") < 0; }\n',
    )

    assert _bench(package) == "sum\n"


def test_the_benchmarks_are_built_in_release(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/profile.cpp",
        "#include <iostream>\n\n"
        "int main() {\n"
        "#if defined(NDEBUG) && defined(__OPTIMIZE__)\n"
        '  std::cout << "release\\n";\n'
        "#endif\n"
        "}\n",
    )

    assert _bench(package) == "release\n"

    assert (package / "build" / "release" / "profile.bench").is_file()
    assert not (package / "build" / "debug").exists()
    refused = helpers.sacrist("bench", "--release", cwd=package)
    assert refused.returncode == 2
    assert "unexpected argument '--release' found" in refused.stderr


@pytest.mark.parametrize("lib_type", ["static", "shared"])
@pytest.mark.parametrize("purpose", ["", ', for = ["bench"]'])
def test_a_benchmark_gets_the_library_and_the_dev_dependencies(
    tmp_path: pathlib.Path, lib_type: str, purpose: str
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(
        tmp_path,
        f'\n[lib]\ntype = "{lib_type}"\n\n'
        f"[dev-dependencies]\ngauge = {{ {_GAUGE_KEYS}{purpose} }}\n",
    )
    helpers.write(package, "bench/length.cpp", _MEASURES)

    assert _bench(package) == "MeasuresLength measured\n"


def test_a_benchmark_gets_the_dependencies_and_none_for_tests(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(
        tmp_path,
        '\n[dependencies]\ngreet = { git = "../greet", tag = "v1" }\n\n'
        f'[dev-dependencies]\ngauge = {{ {_GAUGE_KEYS}, for = ["test"] }}\n',
    )
    helpers.write(package, "bench/greeting.cpp", helpers.GREET_MAIN)

    assert _bench(package) == "one\n"

    assert _libraries_built() == ["greet"]
    helpers.write(package, "bench/length.cpp", _MEASURES)
    assert "'gauge/gauge.h' file not found" in _refusal(package)


@pytest.mark.parametrize(
    ("source", "args"),
    [("src/length.cpp", ["bench"]), ("src/main.cpp", ["build", "--release"])],
)
def test_nothing_else_gets_the_dev_dependencies(
    tmp_path: pathlib.Path, source: str, args: list[str]
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _WITH_GAUGE)
    helpers.write(package, "bench/length.cpp", _MEASURES)
    _bench(package)

    text = (package / source).read_text(encoding="utf-8")
    helpers.write(package, source, f'#include "gauge/gauge.h"\n\n{text}')
    refused = helpers.sacrist(*args, cwd=package)

    assert refused.returncode == 1
    assert f"{source}:1:" in refused.stderr, refused.stderr
    assert "'gauge/gauge.h' file not found" in refused.stderr


def test_a_benchmark_does_not_see_the_private_headers(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "src/detail.h", "#pragma once\n")
    helpers.write(
        package, "bench/sum.cpp", f'#include "detail.h"\n{_PLAIN.format("sum")}'
    )

    assert "'detail.h' file not found" in _refusal(package)


@pytest.mark.parametrize("command", ["build", "run"])
def test_build_and_run_ignore_the_benchmarks(
    tmp_path: pathlib.Path, command: str
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _WITH_GAUGE)
    helpers.write(package, "bench/broken.cpp", "#error not built\n")
    helpers.write(package, "bench/1.cpp", "#error not built\n")

    built = helpers.sacrist(command, "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _libraries_built() == []


def test_bench_with_a_name_builds_and_runs_that_benchmark_alone(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))
    helpers.write(package, "bench/copy.cpp", "#error not finished\n")

    assert _bench(package, "--bench", "sum") == "sum ran\n"


def test_an_unknown_name_lists_the_benchmarks(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    assert _refusal(package, "--bench", "sun") == (
        "error: the package has no benchmark named sun (bench/ has none)\n"
    )
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))
    helpers.write(package, "bench/copy.cpp", _PLAIN.format("copy"))

    assert _refusal(package, "--bench", "sun") == (
        "error: the package has no benchmark named sun (available: copy, sum)\n"
    )

    # It is known before anything is built.
    assert not (package / "build").exists()


@pytest.mark.parametrize("has_directory", [False, True])
def test_a_package_with_no_benchmarks_says_so(
    tmp_path: pathlib.Path, has_directory: bool
) -> None:
    package = _new_package(tmp_path)
    if has_directory:
        (package / "bench").mkdir()

    ran = helpers.sacrist("bench", cwd=package)

    assert ran.returncode == 0
    assert ran.stdout == ""
    assert ran.stderr == "no benchmarks to run: bench/ has none\n"


def test_the_benchmarks_after_one_that_fails_run_too(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/a.cpp",
        "#include <csignal>\n\nint main() { return std::raise(SIGKILL); }\n",
    )
    helpers.write(package, "bench/b.cpp", "int main() { return 3; }\n")
    helpers.write(package, "bench/c.cpp", _PLAIN.format("c"))

    ran = helpers.sacrist("bench", cwd=package)

    assert ran.returncode == 1
    assert ran.stdout == "c ran\n"
    assert ran.stderr.endswith(
        "running bench/a.cpp (build/release/a.bench)\n"
        "error: benchmark a was stopped by SIGKILL\n"
        "running bench/b.cpp (build/release/b.bench)\n"
        "error: benchmark b failed with status 3\n"
        "running bench/c.cpp (build/release/c.bench)\n"
        "error: 2 of 3 benchmarks failed: a, b\n"
    )


def _interrupt(package: pathlib.Path, *lines: str) -> tuple[int, str, str]:
    """Interrupts `sacrist bench` as a terminal does, one or more times.

    Args:
        package: The root of the package.
        *lines: What the benchmark prints before each interruption.

    Returns:
        The exit code of sacrist, and what was printed on stdout and on stderr
        after the last interruption. All of it ends after a minute.
    """
    with subprocess.Popen(
        [sys.executable, "-m", "sacrist", "bench"],
        cwd=package,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as bench:
        # The end of the group also ends the wait for a line.
        limit = threading.Timer(60, os.killpg, (bench.pid, signal.SIGKILL))
        limit.start()
        try:
            assert bench.stdout is not None
            for line in lines:
                assert bench.stdout.readline() == f"{line}\n"
                # A terminal interrupts every process of the group.
                os.killpg(bench.pid, signal.SIGINT)
            stdout, stderr = bench.communicate(timeout=60)
        finally:
            limit.cancel()
    return bench.returncode, stdout, stderr


def test_a_single_benchmark_that_fails_is_one_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/a.cpp", "int main() { return 3; }\n")
    helpers.write(package, "bench/b.cpp", _PLAIN.format("b"))

    ran = helpers.sacrist("bench", "--bench", "a", cwd=package)

    assert ran.returncode == 1
    assert ran.stderr.endswith(
        "running bench/a.cpp (build/release/a.bench)\n"
        "error: benchmark a failed with status 3\n"
    )


def test_an_interruption_ends_the_benchmarks_and_sacrist(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/a.cpp",
        "#include <unistd.h>\n\n#include <iostream>\n\n"
        'int main() { std::cout << "started" << std::endl; sleep(60); }\n',
    )
    helpers.write(package, "bench/b.cpp", _PLAIN.format("b"))

    status, stdout, stderr = _interrupt(package, "started")

    assert status == -signal.SIGINT
    assert stdout == ""
    assert "Traceback" not in stderr
    assert "error:" not in stderr


def test_a_benchmark_may_take_its_time_to_end_after_an_interruption(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/a.cpp",
        """\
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
  std::cout << "partial results" << std::endl;
  return 0;
}
""",
    )
    helpers.write(package, "bench/b.cpp", _PLAIN.format("b"))

    status, stdout, stderr = _interrupt(package, "started", "one interruption")

    assert status == -signal.SIGINT
    assert stdout == "partial results\n"
    assert "Traceback" not in stderr


def test_what_follows_two_hyphens_is_for_every_benchmark(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _WITH_GAUGE)
    helpers.write(package, "bench/one.cpp", _MEASURES)
    helpers.write(package, "bench/two.cpp", _MEASURES)
    args = ["--bench", "none", "-v", "", "a b", "--", "--gauge_filter=Me*"]

    printed = _bench(package, "--", *args)

    shown = "".join(f"[{arg}]\n" for arg in args)
    assert printed == f"{shown}MeasuresLength measured\n" * 2
    # Without the two hyphens, an argument is not for the benchmarks.
    refused = helpers.sacrist("bench", "one", cwd=package)
    assert refused.returncode == 2
    assert "unexpected argument 'one' found" in refused.stderr


def test_the_benchmarks_run_in_the_root_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package,
        "bench/where.cpp",
        "#include <filesystem>\n#include <iostream>\n\n"
        "int main() {\n"
        "  std::cout << std::filesystem::current_path().string();\n"
        "}\n",
    )

    ran = helpers.sacrist("bench", cwd=package / "src")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == str(package.resolve())


def test_a_benchmark_may_have_the_name_of_a_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/hello.cpp", _PLAIN.format("benchmark"))
    built = helpers.sacrist("run", "--release", cwd=package)
    assert built.stdout == "Hello, world!\n", built.stderr

    assert _bench(package, "--bench", "hello") == "benchmark ran\n"

    # The binary of the package is still there, and is still itself.
    kept = subprocess.run(
        [package / "build" / "release" / "hello"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert kept.stdout == "Hello, world!\n"


def test_a_binary_that_does_not_compile_keeps_no_benchmark_from_running(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write_main(package, "#error not finished\n")
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))

    assert _bench(package) == "sum ran\n"


def test_a_package_may_have_benchmarks_alone(tmp_path: pathlib.Path) -> None:
    helpers.write(tmp_path, "sacrist.toml", '[package]\nname = "hello"\n')
    helpers.write(tmp_path, "bench/sum.cpp", _PLAIN.format("sum"))

    assert _bench(tmp_path) == "sum ran\n"


def test_what_did_not_change_is_not_compiled_again(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _WITH_GAUGE)
    helpers.write(package, "bench/length.cpp", _MEASURES)
    env = os.environ | {"CCACHE_DISABLE": "1"}

    def compiled(*args: str) -> list[str]:
        ran = helpers.sacrist(*args, "-v", cwd=package, env=env)
        assert ran.returncode == 0, ran.stderr
        return sorted(_compiled(ran.stderr))

    # The dependency, the library of the package and the benchmark.
    assert compiled("bench") == [
        "gauge.cpp",
        "length.cpp",
        "length.cpp",
        "main.cpp",
    ]
    assert compiled("build", "--release") == ["main.cpp"]
    for args in (("bench",), ("build", "--release"), ("bench",)):
        assert compiled(*args) == [], args


def _gauge_with_config(config: str) -> dict[str, str]:
    """Returns the library with more CMake code where it is found."""
    return {
        **_GAUGE,
        "CMakeLists.txt": _GAUGE["CMakeLists.txt"]
        .replace(
            "install(EXPORT gauge-config",
            "install(FILES gauge-config.cmake DESTINATION lib/cmake/gauge)\n"
            "install(EXPORT gauge-targets",
        )
        .replace("EXPORT gauge-config)", "EXPORT gauge-targets)"),
        "gauge-config.cmake": (
            f"{config}"
            "include(${CMAKE_CURRENT_LIST_DIR}/gauge-targets.cmake)\n"
        ),
    }


def test_what_a_dev_dependency_sets_reaches_the_benchmarks_alone(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(
        tmp_path / "gauge",
        _gauge_with_config(
            # Each of them is for every target of a directory of CMake, and
            # the first two also for those that were there before.
            "include_directories(${CMAKE_CURRENT_LIST_DIR}/../../../include)\n"
            "add_compile_definitions(FROM_GAUGE=1)\n"
            "add_compile_options(-Wno-gauge)\n"
            'set(CMAKE_CXX_FLAGS "${CMAKE_CXX_FLAGS} -DGAUGE_FLAG")\n'
        ),
    )
    package = _new_package(tmp_path, _WITH_GAUGE)
    helpers.write(
        package,
        "bench/length.cpp",
        f"{_MEASURES}\n#ifndef FROM_GAUGE\n#error not set\n#endif\n",
    )
    env = os.environ | {"CCACHE_DISABLE": "1"}

    def compiled(*args: str) -> list[str]:
        ran = helpers.sacrist(*args, "-v", cwd=package, env=env)
        assert ran.returncode == 0, ran.stderr
        return sorted(_compiled(ran.stderr))

    assert compiled("build", "--release") == ["length.cpp", "main.cpp"]
    # The dependency has two sources, and the benchmark has the other one.
    assert compiled("bench") == ["gauge.cpp", "length.cpp", "main.cpp"]
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    for command in commands:
        is_benchmark = "/bench/" in command["file"]
        assert ("GAUGE" in command["command"]) == is_benchmark, command
    for args in (("build", "--release"), ("bench",)):
        assert compiled(*args) == [], args

    text = (package / "src/length.cpp").read_text(encoding="utf-8")
    helpers.write(
        package, "src/length.cpp", f'#include "gauge/gauge.h"\n\n{text}'
    )
    assert "'gauge/gauge.h' file not found" in _refusal(package)


def test_a_dev_dependency_may_need_a_dependency_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    helpers.commit(
        tmp_path / "gauge",
        _gauge_with_config(
            "include(CMakeFindDependencyMacro)\nfind_dependency(greet CONFIG)\n"
        ),
    )
    package = _new_package(
        tmp_path,
        '\n[dependencies]\ngreet = { git = "../greet", tag = "v1" }\n'
        f"{_WITH_GAUGE}",
    )
    helpers.write_main(package, helpers.GREET_MAIN)
    # The library of the package and a benchmark have C too.
    helpers.write(package, "src/two.c", "int Two(void) { return 2; }\n")
    helpers.write(
        package,
        "bench/two.c",
        "int Two(void);\n\nint main(void) { return Two() - 2; }\n",
    )
    helpers.write(
        package,
        "bench/greeting.cpp",
        '#include <iostream>\n\n#include "gauge/gauge.h"\n'
        '#include "greet/greet.h"\n\n'
        "namespace {\n\n"
        'void Greets() { std::cout << greet::Greeting() << "\\n"; }\n\n'
        "GAUGE(Greets);\n\n"
        "}  // namespace\n",
    )

    assert _bench(package) == "one\nGreets measured\n"
    assert helpers.run(package) == "one\n"


def test_a_c_benchmark_does_not_have_the_library_compiled_again(
    tmp_path: pathlib.Path,
) -> None:
    # Nothing else in the package needs a C compiler.
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.c", "int main(void) { return 0; }\n")
    env = os.environ | {"CCACHE_DISABLE": "1"}

    def compiled(*args: str) -> list[str]:
        ran = helpers.sacrist(*args, "-v", cwd=package, env=env)
        assert ran.returncode == 0, ran.stderr
        return sorted(_compiled(ran.stderr))

    assert compiled("build", "--release") == ["length.cpp", "main.cpp"]
    assert compiled("bench") == ["sum.c"]
    for args in (("build", "--release"), ("bench",)):
        assert compiled(*args) == [], args

    # A name that `bench` refuses does not matter to `build`.
    helpers.write(package, "bench/1.c", "#error not built\n")
    assert compiled("build", "--release") == []


def test_build_leaves_the_benchmarks_of_the_release_profile_alone(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))
    release = package / "build" / "release"
    _bench(package)
    assert (release / "sum.bench").is_file()
    assert "bench/sum.cpp" in _sources_in_compile_commands(package)

    built = helpers.sacrist("build", "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "sum.cpp" not in built.stderr
    assert (release / "sum.bench").is_file()
    assert _sources_in_compile_commands(package) == [
        "bench/sum.cpp",
        "src/length.cpp",
        "src/main.cpp",
    ]


def test_the_binary_of_a_removed_benchmark_is_removed(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))
    helpers.write(package, "bench/copy.cpp", _PLAIN.format("copy"))
    _bench(package)
    (package / "bench" / "copy.cpp").unlink()

    assert _bench(package) == "sum ran\n"

    left = sorted(p.name for p in (package / "build/release").glob("*.bench"))
    assert left == ["sum.bench"]


def _sources_in_compile_commands(package: pathlib.Path) -> list[str]:
    """Returns the sources that clangd knows of, from the root, in order."""
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    root = package.resolve()
    return sorted(
        pathlib.Path(command["file"]).relative_to(root).as_posix()
        for command in commands
    )


def test_compile_commands_has_every_benchmark(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))
    helpers.write(package, "bench/copy.cpp", _PLAIN.format("copy"))

    _bench(package, "--bench", "sum")

    assert _sources_in_compile_commands(package) == [
        "bench/copy.cpp",
        "bench/sum.cpp",
        "src/length.cpp",
        "src/main.cpp",
    ]


def test_locked_refuses_a_lockfile_that_needs_to_change(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _WITH_GAUGE)
    helpers.write(package, "bench/length.cpp", _MEASURES)

    assert "which --locked does not allow" in _refusal(package, "--locked")

    _bench(package)
    assert _bench(package, "--locked") == "MeasuresLength measured\n"


def test_verbose_shows_the_commands_apart_from_what_is_printed(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "bench/sum.cpp", _PLAIN.format("sum"))

    ran = helpers.sacrist("bench", "-v", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "sum ran\n"
    assert "+ cmake --build " in ran.stderr
    assert "sum.cpp" in _compiled(ran.stderr)


@pytest.mark.parametrize(
    ("paths", "error"),
    [
        (
            ["bench/sum.cpp", "bench/sum/main.cpp"],
            (
                "2 benchmarks are named sum: bench/sum.cpp and "
                "bench/sum/main.cpp"
            ),
        ),
        (
            ["bench/1.cpp"],
            (
                "bench/1.cpp: '1' is not a valid benchmark name: it must have "
                "only letters, digits, '-' and '_', and start with a letter"
            ),
        ),
        (
            ["bench/sum/main.cpp", "bench/sum/a$b.cpp"],
            "bench/sum/a$b.cpp: the path of a source cannot have '$'",
        ),
        (
            ["bench/sum.cpp", "bench/shapes.cppm"],
            "bench/shapes.cppm: C++ modules are not supported",
        ),
        (
            ["bench/sum/main.cpp", "bench/sum/detail/shapes.cppm"],
            "bench/sum/detail/shapes.cppm: C++ modules are not supported",
        ),
    ],
)
def test_a_file_that_cannot_be_a_benchmark_is_refused(
    tmp_path: pathlib.Path, paths: list[str], error: str
) -> None:
    package = _new_package(tmp_path)
    for path in paths:
        helpers.write(package, path, _PLAIN.format("sum"))

    assert _refusal(package) == f"error: {error}\n"
    # It is only a mistake for the benchmarks.
    assert helpers.sacrist("build", cwd=package).returncode == 0


def test_a_target_that_a_dev_dependency_lacks_is_named(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(
        tmp_path, _WITH_GAUGE.replace("gauge::gauge_main", "gauge::main")
    )
    helpers.write(package, "bench/length.cpp", _MEASURES)

    assert _refusal(package).endswith(
        "\nerror: dependency gauge: the library exports no target to link "
        'named "gauge::main" (available: "gauge::gauge", "gauge::gauge_main")\n'
    )


def test_the_lints_apply_to_the_benchmarks(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path, '\n[lints]\nwarnings = ["unused-variable"]\n'
    )
    helpers.write(package, "bench/sum.cpp", "int main() { int unused = 0; }\n")

    warned = helpers.sacrist("bench", cwd=package)
    helpers.write(
        package,
        "sacrist.toml",
        '[package]\nname = "hello"\n\n'
        '[lints]\nwarnings = ["unused-variable"]\ndeny = true\n',
    )

    assert warned.returncode == 0, warned.stderr
    assert "[-Wunused-variable]" in warned.stderr
    assert "[-Werror,-Wunused-variable]" in _refusal(package)


def test_a_strict_package_may_register_its_benchmarks(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _STRICT + _WITH_GAUGE)
    helpers.write(package, "bench/length.cpp", _MEASURES)

    assert _bench(package) == "MeasuresLength measured\n"

    # Every other warning of the preset is still an error.
    helpers.write(
        package,
        "bench/length.cpp",
        f"{_MEASURES}\nint Cut(long value) {{ return value; }}\n",
    )
    refused = _refusal(package)
    assert "[-Werror,-Wshorten-64-to-32]" in refused
    assert "[-Werror,-Wmissing-prototypes]" in refused


def test_a_c_benchmark_of_a_strict_package_may_have_a_global_constructor(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _STRICT)
    source = (
        "__attribute__((constructor)) static void Register(void) {}\n\n"
        "int main(void) { return 0; }\n"
    )
    helpers.write(package, "bench/sum.c", source)

    _bench(package)

    helpers.write(package, "src/other.c", source.split("\n", maxsplit=1)[0])
    assert "[-Werror,-Wglobal-constructors]" in _refusal(package)


@pytest.mark.parametrize(
    ("source", "args"),
    [("src/length.cpp", ["bench"]), ("src/main.cpp", ["build", "--release"])],
)
def test_a_global_constructor_elsewhere_is_still_an_error(
    tmp_path: pathlib.Path, source: str, args: list[str]
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(tmp_path, _STRICT + _WITH_GAUGE)
    helpers.write(package, "bench/length.cpp", _MEASURES)
    _bench(package)
    text = (package / source).read_text(encoding="utf-8")
    helpers.write(
        package,
        source,
        f"{text}\nnamespace {{\n"
        "[[maybe_unused]] const int* const kRegistered = new int(3);\n"
        "}  // namespace\n",
    )

    refused = helpers.sacrist(*args, cwd=package)

    assert refused.returncode == 1
    assert source in refused.stderr
    assert "[-Werror,-Wglobal-constructors]" in refused.stderr


def test_global_constructors_in_the_manifest_reach_the_benchmarks(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "gauge", _GAUGE)
    package = _new_package(
        tmp_path,
        f'{_STRICT}warnings = ["global-constructors"]\n{_WITH_GAUGE}',
    )
    helpers.write(package, "bench/length.cpp", _MEASURES)

    refused = _refusal(package)

    assert "bench/length.cpp" in refused
    assert "[-Werror,-Wglobal-constructors]" in refused
