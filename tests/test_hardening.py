"""End-to-end tests of the hardening of the strict preset."""

import json
import os
import pathlib
import platform
import re
import shlex
import shutil
import subprocess
import sys

import helpers
import pytest

_STDLIBS = ("libc++", "libstdc++")

# What the programs share: values that the compiler cannot see through, so
# that neither a warning nor the optimizer finds the mistake first.
_START = """\
#include <climits>
#include <cstddef>
#include <iostream>
#include <span>
#include <vector>

namespace {

int Opaque(int value) {
  const volatile int hidden = value;
  return hidden;
}

}  // namespace

int main(int argc, char**) {
  std::cout << "before" << std::endl;
  static_cast<void>(Opaque(argc));
"""

_END = """\
  std::cout << "after" << std::endl;
  return 0;
}
"""


def _program(body: str) -> str:
    """Returns a program that says when it reaches the body and passes it."""
    return _START + body + _END


# An access that is out of the bounds of the container, but not of the
# memory behind it: without a check, the program goes on.
_VECTOR = _program("""\
  std::vector<int> values;
  values.reserve(8);
  values.push_back(Opaque(1));
  std::cout << (values[static_cast<std::size_t>(Opaque(5))] == 7) << '\\n';
""")
_SPAN = _program("""\
  const std::vector<int> values(8, Opaque(1));
  const std::span<const int> some = std::span(values).first(3);
  std::cout << some[static_cast<std::size_t>(Opaque(5))] << '\\n';
""")
_SIGNED_OVERFLOW = _program("""\
  std::cout << Opaque(INT_MAX) + Opaque(1) << '\\n';
""")
_UNSIGNED_OVERFLOW = _program("""\
  std::cout << static_cast<unsigned>(Opaque(-1)) + 1U << '\\n';
""")
# `implicit-int-conversion` finds this one at compile time: the tests that
# use it switch the warning off.
_LOSSY_CONVERSION = _program("""\
  const signed char narrow = Opaque(300);
  std::cout << static_cast<int>(narrow) << '\\n';
""")
_NULL_DEREFERENCE = _program("""\
  const std::vector<const int*> pointers(1);
  std::cout << *pointers.front() << '\\n';
""")

# The line of the first statement of a body.
_LINE = _START.count("\n") + 1

_NO_NARROWING = 'warnings = ["no-implicit-int-conversion"]\n'


def _new_package(
    tmp_path: pathlib.Path,
    main: str,
    stdlib: str = "libstdc++",
    preset: bool = True,
    extra: str = "",
) -> pathlib.Path:
    """Creates a package with one binary.

    Args:
        tmp_path: The directory to create the package in.
        main: The source of the binary.
        stdlib: The standard library.
        preset: Whether the package has the strict preset.
        extra: What the manifest has after its `[lints]`.

    Returns:
        The root of the package.
    """
    package = tmp_path / "hello"
    (package / "src").mkdir(parents=True)
    _write_manifest(package, stdlib, preset, extra)
    helpers.write_main(package, main)
    return package


def _write_manifest(
    package: pathlib.Path, stdlib: str, preset: bool = True, extra: str = ""
) -> None:
    """Writes the manifest of a package, as `_new_package` describes it."""
    lints = 'preset = "strict"\n' if preset else ""
    (package / "sacrist.toml").write_text(
        f'[package]\nname = "hello"\ncxx = 20\nstdlib = "{stdlib}"\n\n'
        f"[lints]\n{lints}{extra}",
        encoding="utf-8",
    )


def _build_dir(package: pathlib.Path, profile: str) -> pathlib.Path:
    """Returns the build directory of CMake in a profile of a package."""
    return package / "build" / profile / ".cmake" / "build"


def _commands(package: pathlib.Path, profile: str) -> list[list[str]]:
    """Returns the commands that build a package, each as its arguments."""
    listed = subprocess.run(
        ["ninja", "-C", _build_dir(package, profile), "-t", "commands"],
        check=True,
        capture_output=True,
        text=True,
    )
    return [
        shlex.split(line)
        for line in listed.stdout.splitlines()
        if "clang" in line
    ]


def _compilation(
    package: pathlib.Path, profile: str, source: str = "src/main.cpp"
) -> list[str]:
    """Returns the arguments of the command that compiles a source."""
    (command,) = [
        c
        for c in _commands(package, profile)
        if "-c" in c and c[-1].endswith(f"/{source}")
    ]
    return command


def _link(package: pathlib.Path, profile: str, output: str) -> list[str]:
    """Returns the arguments of the command that links an output."""
    (command,) = [
        c
        for c in _commands(package, profile)
        if "-c" not in c
        and "-o" in c
        and c[c.index("-o") + 1].endswith(f"/{output}")
    ]
    return command


def _run(
    package: pathlib.Path,
    *options: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Runs the binary of a package, which must build.

    Returns:
        The finished program.
    """
    ran = helpers.sacrist("run", *options, cwd=package, env=env)
    assert "error: the build failed" not in ran.stderr, ran.stderr
    return ran


@pytest.mark.parametrize("stdlib", _STDLIBS)
@pytest.mark.parametrize(
    ("main", "message"),
    [
        # The checks of a container are in its header.
        (_VECTOR, r"/vector(\.h)?:\d+:.*out.of.bounds"),
        (_SPAN, r"/span:\d+:.*(out of bounds|__idx < size\(\))"),
        (
            _SIGNED_OVERFLOW,
            rf"^src/main\.cpp:{_LINE}:\d+: .*signed integer overflow",
        ),
        (
            _UNSIGNED_OVERFLOW,
            rf"^src/main\.cpp:{_LINE}:\d+: .*unsigned integer overflow",
        ),
        (
            _LOSSY_CONVERSION,
            rf"^src/main\.cpp:{_LINE}:\d+: .*implicit conversion",
        ),
        (
            _NULL_DEREFERENCE,
            rf"^src/main\.cpp:{_LINE + 1}:\d+: .*null pointer",
        ),
    ],
    ids=[
        "vector",
        "span",
        "signed-overflow",
        "unsigned-overflow",
        "lossy-conversion",
        "null-dereference",
    ],
)
def test_debug_stops_at_an_error_and_names_a_line(
    tmp_path: pathlib.Path, stdlib: str, main: str, message: str
) -> None:
    package = _new_package(tmp_path, main, stdlib, extra=_NO_NARROWING)

    ran = _run(package)

    assert ran.returncode != 0
    assert ran.stdout == "before\n"
    assert re.search(message, ran.stderr, re.MULTILINE | re.DOTALL), ran.stderr


@pytest.mark.parametrize("stdlib", _STDLIBS)
@pytest.mark.parametrize("main", [_VECTOR, _SPAN], ids=["vector", "span"])
def test_release_stops_at_an_access_out_of_bounds(
    tmp_path: pathlib.Path, stdlib: str, main: str
) -> None:
    package = _new_package(tmp_path, main, stdlib)

    ran = _run(package, "--release")

    assert ran.returncode != 0
    assert ran.stdout == "before\n"


@pytest.mark.parametrize(
    "option", [(), ("--release",)], ids=["debug", "release"]
)
def test_a_package_without_the_preset_is_not_stopped(
    tmp_path: pathlib.Path, option: tuple[str, ...]
) -> None:
    # Without optimization libstdc++ checks its containers by itself, so the
    # accesses out of bounds are those of libc++.
    package = _new_package(tmp_path, "", "libc++", preset=False)

    for main in (
        _VECTOR,
        _SPAN,
        _SIGNED_OVERFLOW,
        _UNSIGNED_OVERFLOW,
        _LOSSY_CONVERSION,
    ):
        helpers.write_main(package, main)
        ran = _run(package, *option)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout.startswith("before\n")
        assert ran.stdout.endswith("after\n")


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_package_without_the_preset_gets_the_flags_it_always_got(
    tmp_path: pathlib.Path, profile: str
) -> None:
    package = _new_package(tmp_path, _VECTOR, preset=False)
    option = ("--release",) if profile == "release" else ()

    built = helpers.sacrist("build", *option, cwd=package)

    assert built.returncode == 0, built.stderr
    flags = {
        "debug": ["-O0", "-g", "-stdlib=libstdc++", "-std=c++20"],
        "release": ["-O3", "-DNDEBUG", "-stdlib=libstdc++", "-std=c++20"],
    }[profile]
    compilation = _compilation(package, profile)
    start = compilation.index(flags[0])
    # What follows is the flags for the paths, the warnings, and what CMake
    # and Ninja track the dependencies with.
    assert compilation[start : start + 4] == flags
    assert [
        f
        for f in compilation[start + 4 :]
        if f.startswith("-") and not f.startswith(("-fdebug-", "-fmacro-"))
    ] == ["-Wall", "-Wextra", "-MD", "-MT", "-MF", "-o", "-c"]
    link = _link(package, profile, "hello")
    assert [a for a in link if a.startswith(("-f", "-Wl", "-pie"))] == [
        "-fuse-ld=lld"
    ]


# What uses unsigned numbers that wrap around, and shifts and conversions
# that lose bits, inside the standard library.
_STANDARD_LIBRARY = """\
#include <array>
#include <charconv>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <limits>
#include <memory>
#include <random>
#include <string>
#include <string_view>
#include <system_error>
#include <unordered_map>

namespace {

double Random() {
  std::seed_seq seed{1, 2, 3};
  std::mt19937 engine(seed);
  std::mt19937_64 wide(5);
  std::minstd_rand linear(3);
  std::ranlux24 lagged(7);
  std::uniform_int_distribution<std::int64_t> integers(
      std::numeric_limits<std::int64_t>::min(),
      std::numeric_limits<std::int64_t>::max());
  std::uniform_int_distribution<int> dice(1, 6);
  std::normal_distribution<double> normal;
  std::poisson_distribution<int> poisson(4.5);
  double sum = 0;
  for (int i = 0; i < 1000; ++i) {
    sum += static_cast<double>(integers(wide)) * 1e-18;
    sum += dice(engine) + dice(linear) + dice(lagged);
    sum += normal(engine) + poisson(wide);
  }
  return sum;
}

template <typename T>
bool RoundTrip(T value) {
  std::array<char, 64> buffer{};
  char* const begin = buffer.data();
  const std::to_chars_result written =
      std::to_chars(begin, std::to_address(buffer.end()), value);
  T read{};
  const std::from_chars_result result =
      std::from_chars(begin, written.ptr, read);
  return result.ec == std::errc() && !(read < value) && !(value < read);
}

bool TooLarge(std::string_view text) {
  unsigned value = 0;
  return std::from_chars(text.data(), std::to_address(text.end()), value).ec ==
         std::errc::result_out_of_range;
}

bool Dates() {
  const std::chrono::sys_days day =
      std::chrono::year{1901} / std::chrono::February / 3;
  const std::chrono::year_month_day date{day};
  const auto now = std::chrono::system_clock::now();
  const std::chrono::year_month_day today{
      std::chrono::floor<std::chrono::days>(now)};
  const auto start = std::chrono::steady_clock::now();
  const auto elapsed = std::chrono::duration_cast<std::chrono::nanoseconds>(
      std::chrono::steady_clock::now() - start);
  return std::chrono::weekday{day} == std::chrono::Sunday &&
         date.day() == std::chrono::day{3} &&
         today.year() > std::chrono::year{2000} && elapsed.count() >= 0;
}

std::size_t Hashes() {
  std::unordered_map<std::string, int> numbers;
  for (int i = 0; i < 1000; ++i) {
    numbers[std::to_string(i)] = i;
  }
  return numbers.size();
}

}  // namespace

int main() {
  const double sum = Random();
  const bool numbers = RoundTrip(std::numeric_limits<std::int64_t>::min()) &&
                       RoundTrip(std::numeric_limits<std::uint64_t>::max()) &&
                       RoundTrip(-1) && RoundTrip(1.0 / 3.0) &&
                       TooLarge("4294967296");
  std::cout << (sum > 0) << numbers << Dates() << Hashes() << '\\n';
  return 0;
}
"""


@pytest.mark.parametrize("stdlib", _STDLIBS)
def test_the_checks_do_not_fire_inside_the_standard_library(
    tmp_path: pathlib.Path, stdlib: str
) -> None:
    package = _new_package(tmp_path, _STANDARD_LIBRARY, stdlib)

    for option in ((), ("--release",)):
        ran = _run(package, *option)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "1111000\n"
        assert "runtime error" not in ran.stderr


# Both ways that the README gives to write a wrap-around that is intended.
_WRAPPING = """\
#include <cstdint>
#include <iostream>
#include <string_view>

namespace {

// One operation.
std::uint32_t Next(std::uint32_t sequence) {
  std::uint32_t next = 0;
  static_cast<void>(__builtin_add_overflow(sequence, 1U, &next));
  return next;
}

// A whole function: the FNV-1a hash.
[[clang::no_sanitize("unsigned-integer-overflow", "unsigned-shift-base")]]
std::uint32_t Hash(std::string_view text) {
  std::uint32_t hash = 2166136261U;
  for (const char character : text) {
    hash ^= static_cast<unsigned char>(character);
    hash *= 16777619U;
  }
  return hash;
}

}  // namespace

int main() {
  std::cout << Next(4294967295U) << ' ' << Hash("foobar") << '\\n';
  return 0;
}
"""


def test_an_intended_wrap_around_can_be_written(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _WRAPPING)

    for option in ((), ("--release",)):
        ran = _run(package, *option)

        assert ran.returncode == 0, ran.stderr
        # 0xbf9cf968 is in the test vectors of the authors of FNV.
        assert ran.stdout == f"0 {0xBF9CF968}\n"


# A shift that loses bits is a check of its own. The rotation is there to
# pass in every variant.
_XORSHIFT = """\
#include <bit>
#include <cstdint>
#include <iostream>

namespace {

@ATTRIBUTE@
std::uint32_t Next(std::uint32_t x) {
  x ^= x << 13U;
  x ^= x >> 17U;
  x ^= x << 5U;
  return x;
}

}  // namespace

int main() {
  const volatile std::uint32_t bits = 0x80000001U;
  std::cout << std::rotl(std::uint32_t{bits}, 1) << std::endl;
  std::cout << Next(2463534242U) << std::endl;
  return 0;
}
"""


@pytest.mark.parametrize("stdlib", _STDLIBS)
def test_an_intended_shift_that_loses_bits_can_be_written(
    tmp_path: pathlib.Path, stdlib: str
) -> None:
    package = _new_package(tmp_path, "", stdlib)

    for attribute in (
        "",
        '[[clang::no_sanitize("unsigned-integer-overflow")]]',
    ):
        helpers.write_main(package, _XORSHIFT.replace("@ATTRIBUTE@", attribute))
        stopped = _run(package)

        assert stopped.returncode != 0, attribute
        assert stopped.stdout == "3\n"
        assert re.search(
            r"^src/main\.cpp:9:\d+: .*left shift of 2463534242 by 13",
            stopped.stderr,
            re.MULTILINE,
        ), stopped.stderr

    helpers.write_main(
        package,
        _XORSHIFT.replace(
            "@ATTRIBUTE@",
            "[[clang::no_sanitize("
            '"unsigned-integer-overflow", "unsigned-shift-base")]]',
        ),
    )
    for option in ((), ("--release",)):
        ran = _run(package, *option)

        assert ran.returncode == 0, ran.stderr
        # The first number of xorshift32 from the seed of Marsaglia's paper.
        assert ran.stdout == "3\n723471715\n"


def test_the_checks_reach_the_public_headers_of_the_package(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        "#include <climits>\n#include <iostream>\n\n"
        '#include "hello/next.h"\n\n'
        "int main() {\n"
        "  std::cout << hello::Next(41) << std::endl;\n"
        "  std::cout << hello::Next(INT_MAX) << std::endl;\n"
        "  return 0;\n"
        "}\n",
    )
    header = package / "include" / "hello" / "next.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "#pragma once\n\nnamespace hello {\n\n"
        "inline int Next(int value) { return value + 1; }\n\n"
        "}  // namespace hello\n",
        encoding="utf-8",
    )

    # Without ccache the compiler gets the absolute path of the header, and
    # with it a relative one: the ignore list must match neither.
    for env in (None, _without_ccache(tmp_path)):
        shutil.rmtree(package / "build", ignore_errors=True)
        ran = _run(package, env=env)

        assert ran.returncode != 0
        assert ran.stdout == "42\n"
        assert "\ninclude/hello/next.h:5:" in ran.stderr, ran.stderr


# Says which mode the headers of the standard library were compiled in, and
# then reads out of bounds.
_MODE = _program("""\
#if defined(_LIBCPP_VERSION)
#if _LIBCPP_HARDENING_MODE == _LIBCPP_HARDENING_MODE_NONE
  std::cout << "none" << std::endl;
#elif _LIBCPP_HARDENING_MODE == _LIBCPP_HARDENING_MODE_FAST
  std::cout << "fast" << std::endl;
#elif _LIBCPP_HARDENING_MODE == _LIBCPP_HARDENING_MODE_EXTENSIVE
  std::cout << "extensive" << std::endl;
#elif _LIBCPP_HARDENING_MODE == _LIBCPP_HARDENING_MODE_DEBUG
  std::cout << "debug" << std::endl;
#endif
#elif defined(_GLIBCXX_DEBUG)
  std::cout << "containers of the debug mode" << std::endl;
#elif defined(_GLIBCXX_ASSERTIONS)
  std::cout << "assertions" << std::endl;
#else
  std::cout << "nothing" << std::endl;
#endif
  std::vector<int> values;
  values.reserve(8);
  values.push_back(Opaque(1));
  std::cout << (values[static_cast<std::size_t>(Opaque(5))] == 7) << '\\n';
""")

# The mode that each standard library uses for each value of `hardening`.
_MODES = {
    "libc++": {
        "none": "none",
        "fast": "fast",
        "extensive": "extensive",
        "debug": "debug",
    },
    "libstdc++": {
        "none": "nothing",
        "fast": "assertions",
        "extensive": "assertions",
        "debug": "containers of the debug mode",
    },
}


@pytest.mark.parametrize("stdlib", _STDLIBS)
@pytest.mark.parametrize("profile", ["debug", "release"])
def test_hardening_sets_the_mode_of_the_standard_library(
    tmp_path: pathlib.Path, stdlib: str, profile: str
) -> None:
    package = _new_package(tmp_path, _MODE, stdlib)
    option = ("--release",) if profile == "release" else ()
    default = {"debug": "debug", "release": "extensive"}[profile]
    other = {"debug": "release", "release": "debug"}[profile]

    ran = _run(package, *option)

    assert ran.stdout.splitlines()[1] == _MODES[stdlib][default]
    assert ran.returncode != 0

    # Each change takes effect on the next build, and that of the other
    # profile changes nothing.
    for mode, expected in _MODES[stdlib].items():
        _write_manifest(
            package,
            stdlib,
            extra=f'\n[profile.{profile}]\nhardening = "{mode}"\n'
            f'\n[profile.{other}]\nhardening = "fast"\n',
        )
        ran = _run(package, *option)

        assert ran.stdout.splitlines()[1] == expected
        stopped = mode != "none"
        assert (ran.returncode != 0) == stopped, (mode, ran.stderr)
        assert ("after" in ran.stdout) != stopped, mode


def test_hardening_works_without_the_preset(tmp_path: pathlib.Path) -> None:
    package = _new_package(
        tmp_path,
        _MODE,
        "libc++",
        preset=False,
        extra='\n[profile.release]\nhardening = "fast"\n',
    )

    ran = _run(package, "--release")

    assert ran.returncode != 0
    assert ran.stdout == "before\nfast\n"
    # It switches on nothing else of the preset.
    assert "-fstack-protector-strong" not in _compilation(package, "release")


# What issue #60 asks of the compiler: in both profiles, then in each one.
_COMPILER_FLAGS = (
    "-ffp-contract=on",
    "-fno-math-errno",
    "-fno-trapping-math",
    "-fstrict-flex-arrays=3",
    "-fstack-protector-strong",
    "-fstack-clash-protection",
    "-fzero-call-used-regs=used-gpr",
    "-fPIE",
    {
        "x86_64": "-fcf-protection=full",
        "aarch64": "-mbranch-protection=standard",
    }[platform.machine()],
)
_DEBUG_FLAGS: tuple[str, ...] = (
    "-ftrivial-auto-var-init=pattern",
    (
        "-fsanitize=undefined,integer,implicit-conversion,nullability,"
        "local-bounds,float-divide-by-zero"
    ),
    "-fno-sanitize-recover=all",
)
_RELEASE_FLAGS: tuple[str, ...] = (
    "-ftrivial-auto-var-init=zero",
    "-fno-delete-null-pointer-checks",
    "-fno-strict-overflow",
    "-fno-strict-aliasing",
    "-U_FORTIFY_SOURCE",
    "-D_FORTIFY_SOURCE=3",
)
_LIBRARY_FLAGS = {
    ("libc++", "debug"): (
        "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_DEBUG",
    ),
    ("libc++", "release"): (
        "-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_EXTENSIVE",
    ),
    ("libstdc++", "debug"): ("-D_GLIBCXX_ASSERTIONS", "-D_GLIBCXX_DEBUG"),
    ("libstdc++", "release"): ("-D_GLIBCXX_ASSERTIONS",),
}
_LINKER_FLAGS = (
    "-Wl,-z,relro",
    "-Wl,-z,now",
    "-Wl,-z,noexecstack",
    "-Wl,--as-needed",
    "-Wl,--no-copy-dt-needed-entries",
)

_ANSWER_H = """\
#pragma once

#ifdef __cplusplus
extern "C" {
#endif

int Next(int value);

#ifdef __cplusplus
}
#endif
"""
# C++ and C alike.
_ANSWER_SOURCE = """\
#include "hello/next.h"

int Next(int value) { return value + 1; }
"""
_ANSWER_MAIN = """\
#include <climits>
#include <iostream>

#include "hello/next.h"

int main() {
  std::cout << Next(41) << std::endl;
  std::cout << Next(INT_MAX) << std::endl;
  return 0;
}
"""


def _new_package_with_a_library(
    tmp_path: pathlib.Path, stdlib: str, source: str, lib: str = "shared"
) -> pathlib.Path:
    """Creates a package with a binary that calls a library.

    Args:
        tmp_path: The directory to create the package in.
        stdlib: The standard library.
        source: The name of the source of the library, in `src/`.
        lib: The type of the library.

    Returns:
        The root of the package.
    """
    package = _new_package(
        tmp_path, _ANSWER_MAIN, stdlib, extra=f'\n[lib]\ntype = "{lib}"\n'
    )
    (package / "include" / "hello").mkdir(parents=True)
    (package / "include" / "hello" / "next.h").write_text(
        _ANSWER_H, encoding="utf-8"
    )
    (package / "src" / source).write_text(_ANSWER_SOURCE, encoding="utf-8")
    return package


@pytest.mark.parametrize("stdlib", _STDLIBS)
@pytest.mark.parametrize("profile", ["debug", "release"])
def test_each_profile_has_its_flags_and_the_compiler_takes_them_all(
    tmp_path: pathlib.Path, stdlib: str, profile: str
) -> None:
    package = _new_package_with_a_library(tmp_path, stdlib, "next.c")
    (package / "src" / "bin").mkdir()
    (package / "src" / "bin" / "plain.c").write_text(
        "int main(void) { return 0; }\n", encoding="utf-8"
    )
    option = ("--release",) if profile == "release" else ()

    built = helpers.sacrist("build", *option, cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning" not in built.stderr
    own, others = {
        "debug": (_DEBUG_FLAGS, _RELEASE_FLAGS),
        "release": (_RELEASE_FLAGS, _DEBUG_FLAGS),
    }[profile]
    for source in ("src/main.cpp", "src/next.c", "src/bin/plain.c"):
        flags = _compilation(package, profile, source)
        expected = [*_COMPILER_FLAGS, *own]
        if source == "src/next.c":
            expected[expected.index("-fPIE")] = "-fPIC"
        assert [f for f in expected if f not in flags] == [], source
        assert [f for f in others if f in flags] == [], source
        assert not [f for f in flags if "fast" in f.lower()], source
        macros = [f for f in flags if f in _LIBRARY_FLAGS[stdlib, profile]]
        if source.endswith(".cpp"):
            assert tuple(macros) == _LIBRARY_FLAGS[stdlib, profile]
        else:
            assert macros == []
        if profile == "release":
            undefined = flags.index("-U_FORTIFY_SOURCE")
            assert undefined < flags.index("-D_FORTIFY_SOURCE=3"), source
    for output in ("hello", "plain", "libhello.so"):
        flags = _link(package, profile, output)
        assert [f for f in _LINKER_FLAGS if f not in flags] == [], output
        only_binaries = {"-pie", "-Wl,-z,nodlopen"} & set(flags)
        assert len(only_binaries) == (0 if output == "libhello.so" else 2)


def _dynamic_section(path: pathlib.Path) -> str:
    """Returns what the dynamic linker reads of a file, and its segments."""
    return subprocess.run(
        ["readelf", "--dynamic", "--program-headers", "--wide", path],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_the_linker_hardens_what_it_writes(
    tmp_path: pathlib.Path, profile: str
) -> None:
    package = _new_package_with_a_library(tmp_path, "libstdc++", "next.cpp")
    option = ("--release",) if profile == "release" else ()

    built = helpers.sacrist("build", *option, cwd=package)

    assert built.returncode == 0, built.stderr
    binary = _dynamic_section(package / "build" / profile / "hello")
    shared = _dynamic_section(package / "build" / profile / "libhello.so")
    for section in (binary, shared):
        assert "GNU_RELRO" in section
        assert re.search(r"FLAGS_1.*\bNOW\b", section)
        assert re.search(r"GNU_STACK .* RW +0", section)
    assert re.search(r"FLAGS_1.*\bNOOPEN\b.*\bPIE\b", binary)
    assert "NOOPEN" not in shared


@pytest.mark.parametrize("stdlib", _STDLIBS)
@pytest.mark.parametrize("source", ["next.cpp", "next.c"])
def test_a_shared_library_can_be_loaded_by_any_program(
    tmp_path: pathlib.Path, stdlib: str, source: str
) -> None:
    package = _new_package_with_a_library(tmp_path, stdlib, source)

    def load(profile: str, value: int) -> subprocess.CompletedProcess[str]:
        # Python loads the library with `dlopen`, and was not built with the
        # flags of the preset.
        path = package / "build" / profile / "libhello.so"
        return subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    f"import ctypes; print(ctypes.CDLL({str(path)!r})"
                    f".Next({value}))"
                ),
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )

    for profile, option in (("debug", ()), ("release", ("--release",))):
        built = helpers.sacrist("build", *option, cwd=package)
        assert built.returncode == 0, built.stderr

        loaded = load(profile, 41)

        assert loaded.stdout == "42\n", loaded.stderr

    # The checks are there, and name the line, without the preset in the
    # program.
    stopped = load("debug", 2**31 - 1)

    assert stopped.returncode != 0
    assert f"src/{source}:3:" in stopped.stderr


@pytest.mark.parametrize("lib", ["static", "shared"])
@pytest.mark.parametrize("source", ["next.cpp", "next.c"])
def test_the_checks_reach_the_library_of_a_binary_in_cpp_and_in_c(
    tmp_path: pathlib.Path, lib: str, source: str
) -> None:
    package = _new_package_with_a_library(tmp_path, "libc++", source, lib)

    ran = _run(package)

    assert ran.returncode != 0
    assert ran.stdout == "42\n"
    assert re.search(
        rf"^src/{re.escape(source)}:3:\d+: .*signed integer overflow",
        ran.stderr,
        re.MULTILINE,
    ), ran.stderr


_REGISTERING_CPP = """\
#include <iostream>

namespace {

struct Registration {
  Registration() { std::cout << "registered\\n"; }
};

const Registration registration;

}  // namespace
"""


def test_whole_archive_keeps_a_shared_library_that_nothing_refers_to(
    tmp_path: pathlib.Path,
) -> None:
    lib = '\n[lib]\ntype = "shared"\n'
    warnings = 'warnings = ["no-global-constructors"]\n'
    package = _new_package(
        tmp_path, _program(""), "libstdc++", extra=warnings + lib
    )
    (package / "src" / "plugin.cpp").write_text(
        _REGISTERING_CPP, encoding="utf-8"
    )

    dropped = _run(package)

    assert dropped.stdout == "before\nafter\n", dropped.stderr

    _write_manifest(
        package, "libstdc++", extra=f"{warnings}{lib}whole-archive = true\n"
    )
    kept = _run(package)

    assert kept.stdout == "registered\nbefore\nafter\n", kept.stderr


# Has the kernel give another name to the architecture of the machine.
_UNAME_C = """\
#include <string.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <unistd.h>

int uname(struct utsname* name) {
  long result = syscall(SYS_uname, name);
  strcpy(name->machine, MACHINE);
  return (int)result;
}
"""


@pytest.mark.parametrize(
    ("machine", "flag"),
    [
        ("x86_64", "-fcf-protection=full"),
        ("aarch64", "-mbranch-protection=standard"),
    ],
)
def test_the_branch_protection_is_that_of_the_architecture(
    tmp_path: pathlib.Path, machine: str, flag: str
) -> None:
    source = tmp_path / "uname.c"
    source.write_text(_UNAME_C, encoding="utf-8")
    shim = tmp_path / "uname.so"
    subprocess.run(
        [
            "clang",
            "-shared",
            "-fPIC",
            f'-DMACHINE="{machine}"',
            source,
            "-o",
            shim,
        ],
        check=True,
    )
    package = _new_package(tmp_path, _VECTOR)

    # The compiler may refuse the flag of another architecture: what counts
    # is the one that it gets.
    helpers.sacrist(
        "build", cwd=package, env={**os.environ, "LD_PRELOAD": str(shim)}
    )

    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    flags = shlex.split(commands[0]["command"])
    assert [f for f in flags if f.startswith(("-fcf-", "-mbranch-"))] == [flag]
    assert "-fzero-call-used-regs=used-gpr" in flags


def test_the_branch_protection_is_marked_in_the_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _VECTOR)

    built = helpers.sacrist("build", "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning" not in built.stderr
    # The linker only keeps the mark if every object has it, those of the
    # system included. Without it, a jump to anywhere is not stopped.
    notes = subprocess.run(
        ["llvm-readelf", "--notes", package / "build" / "release" / "hello"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    mark = {
        "x86_64": "x86 feature: IBT, SHSTK",
        "aarch64": "aarch64 feature: BTI, PAC",
    }[platform.machine()]
    assert mark in notes


def _without_ccache(tmp_path: pathlib.Path) -> dict[str, str]:
    """Returns an environment whose `PATH` has every program but ccache."""
    programs = tmp_path / "programs"
    programs.mkdir()
    for directory in os.environ["PATH"].split(os.pathsep):
        if os.path.isdir(directory):
            for program in pathlib.Path(directory).iterdir():
                link = programs / program.name
                if program.name != "ccache" and not link.is_symlink():
                    link.symlink_to(program)
    return {**os.environ, "PATH": str(programs)}


def test_a_message_names_the_source_from_the_root_with_and_without_ccache(
    tmp_path: pathlib.Path,
) -> None:
    assert shutil.which("ccache")
    expected = f"\nsrc/main.cpp:{_LINE}:"
    package = _new_package(tmp_path, _SIGNED_OVERFLOW)

    assert expected in _run(package).stderr

    shutil.rmtree(package / "build")

    assert expected in _run(package, env=_without_ccache(tmp_path)).stderr


def test_a_change_of_the_ignore_list_rebuilds_and_ccache_sees_it(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _SIGNED_OVERFLOW)
    assert _run(package).returncode != 0

    # sacrist names the file after what it holds, so here it is changed
    # behind its back, with the same name: only a build that depends on the
    # file, and a ccache that reads it, can tell.
    (ignore_list,) = (package / "build").rglob("sanitizers-ignore-*.txt")
    with ignore_list.open("a", encoding="utf-8") as file:
        file.write("src:*/src/main.cpp\n")
    subprocess.run(["ninja", "-C", _build_dir(package, "debug")], check=True)
    ignored = subprocess.run(
        [package / "build" / "debug" / "hello"],
        check=False,
        capture_output=True,
    )

    assert ignored.returncode == 0

    # sacrist writes its own list again, which counts from the next build.
    assert _run(package).returncode != 0


def test_dropping_the_preset_leaves_nothing_of_the_hardening_behind(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _SIGNED_OVERFLOW)
    assert _run(package).returncode != 0

    _write_manifest(package, "libstdc++", preset=False)

    assert _run(package).returncode == 0
    assert not list((package / "build").rglob("sanitizers-ignore-*"))


@pytest.mark.parametrize(
    ("table", "message"),
    [
        (
            '[profile.release]\nhardening = "full"\n',
            (
                '[profile.release]: hardening is "full", but must be one of '
                '"none", "fast", "extensive" or "debug"'
            ),
        ),
        (
            "[profile.debug]\nhardening = true\n",
            (
                "[profile.debug]: hardening is true, but must be one of "
                '"none", "fast", "extensive" or "debug"'
            ),
        ),
        (
            "[profile.debug]\nopt-level = 2\n",
            "[profile.debug]: unknown key opt-level: the keys are hardening",
        ),
        (
            '[profile.asan]\nhardening = "debug"\n',
            (
                "unknown table [profile.asan]: the tables are "
                "[profile.debug] and [profile.release]"
            ),
        ),
        # The name that the `debug` profile had in 0.1.0.
        (
            '[profile.dev]\nhardening = "debug"\n',
            (
                "unknown table [profile.dev]: the tables are "
                "[profile.debug] and [profile.release]"
            ),
        ),
        (
            '[profile.releases]\nhardening = "debug"\n',
            "unknown table [profile.releases]: did you mean [profile.release]?",
        ),
        (
            '[profile]\nhardening = "debug"\n',
            (
                "[profile]: unknown key hardening: the tables are "
                "[profile.debug] and [profile.release]"
            ),
        ),
        (
            "[profile]\ndebug = 1\n",
            "[profile]: debug is 1, but must be a table, as in [profile.debug]",
        ),
        (
            "[[profile]]\n",
            (
                "profile is an array of tables, but must hold tables, as in "
                "[profile.debug]"
            ),
        ),
    ],
)
def test_a_mistake_in_a_profile_says_what_is_accepted(
    tmp_path: pathlib.Path, table: str, message: str
) -> None:
    package = _new_package(tmp_path, _VECTOR, extra=f"\n{table}")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert built.stderr == f"error: {package}/sacrist.toml: {message}\n"
    assert not (package / "build").exists()
