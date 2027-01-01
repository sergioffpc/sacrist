"""End-to-end tests of the strict preset: its warnings, as errors."""

import json
import pathlib
import re
import shlex
import shutil
import subprocess
import tomllib

import helpers
import pytest

_PACKAGE = '[package]\nname = "hello"\n'

_STRICT = '[lints]\npreset = "strict"\n'

# One program for each row of the table of issue #59, with the warnings of
# that row that it must be refused for. Every program is valid C++20.
_LOSSY_CONVERSIONS = """\
namespace {

int Narrow(long value) { return value; }

char Narrower(int value) { return value; }

unsigned Unsigned(int value) { return value; }

double Widen(float value) { return value; }

int Truncate(double value) { return value; }

bool Same(double a, double b) { return a == b; }

char* Mutable(const char* text) { return (char*)text; }

int* Aligned(char* bytes) { return (int*)bytes; }

}  // namespace

int main() {
  char bytes[8] = {};
  return Narrow(0) + Narrower(0) + static_cast<int>(Unsigned(0)) +
         static_cast<int>(Widen(0.0F)) + Truncate(0.0) +
         (Same(0.0, 0.0) ? 0 : 1) + *Mutable("") + *Aligned(bytes);
}
"""

_SWITCHES = """\
namespace {

enum class Color { kRed, kGreen, kBlue };

int Some(Color color) {
  switch (color) {
    case Color::kRed:
      return 1;
    default:
      return 0;
  }
}

int All(Color color) {
  switch (color) {
    case Color::kRed:
    case Color::kGreen:
    case Color::kBlue:
      return 1;
    default:
      return 0;
  }
}

int Fall(int value) {
  int result = 0;
  switch (value) {
    case 0:
      result += 1;
    case 1:
      result += 2;
      break;
    default:
      break;
  }
  return result;
}

}  // namespace

int main() { return Some(Color::kRed) + All(Color::kGreen) + Fall(0); }
"""

_UNINITIALIZED_AND_DANGLING = """\
namespace {

int Conditional(int count) {
  int value;
  for (int i = 0; i < count; ++i) {
    value = i;
  }
  return value;
}

int Never() {
  int value;
  return value;
}

int* Dangling() {
  int local = 0;
  return &local;
}

struct Numbers {
  int values[2];
};

int Temporary() {
  const int* first = Numbers{{1, 2}}.values;
  return *first;
}

int Null() { return *static_cast<int*>(nullptr); }

int Read(int* _Nonnull pointer) { return *pointer; }

int Nullable(int* _Nullable pointer) { return Read(pointer); }

}  // namespace

int main() {
  return Conditional(1) + Never() + *Dangling() + Temporary() + Null() +
         Nullable(nullptr);
}
"""

_BOUNDS = """\
#include <cstring>

namespace {

int Index(const int* values, int index) { return values[index]; }

int Variable(int size) {
  int values[size];
  values[0] = 0;
  return values[0];
}

void* Stack(unsigned long size) { return __builtin_alloca(size); }

void Copy(char* to, const char* from, unsigned long size) {
  std::memcpy(to, from, size);
}

}  // namespace

int main() {
  const int values[2] = {0, 0};
  const int* end = values + 3;
  char to[1];
  Copy(to, "", 1);
  return Index(values, 0) + Variable(1) + (Stack(1) == nullptr ? 1 : 0) +
         (end == values ? 1 : 0);
}
"""

_DATA_RACES = """\
namespace {

class __attribute__((capability("mutex"))) Mutex {
 public:
  void Lock() __attribute__((acquire_capability())) {}
  void Unlock() __attribute__((release_capability())) {}
};

class Counter {
 public:
  int Unlocked() { return value_; }

  void Negative() {
    mutex_.Lock();
    ++value_;
    mutex_.Unlock();
  }

 private:
  Mutex mutex_;
  int value_ __attribute__((guarded_by(mutex_))) = 0;
};

}  // namespace

int main() {
  Counter counter;
  counter.Negative();
  return counter.Unlocked();
}
"""

_UNUSED_SHADOWED_AND_DEAD = """\
namespace {

[[nodiscard]] int Value() { return 0; }

int Shadow(int value) {
  {
    int value = 1;
    Value();
    return value;
  }
}

int Dead(int value) {
  int unused = 0;
  return value;
  return 1;
}

}  // namespace

int main() { return Shadow(0) + Dead(0); }
"""

_GLOBAL_STATE = """\
namespace {

class Registry {
 public:
  Registry();
  ~Registry();
  int size() const { return size_; }

 private:
  int size_;
};

Registry::Registry() : size_(0) {}
Registry::~Registry() { size_ = 0; }

const Registry registry;

}  // namespace

int main() { return registry.size(); }
"""

# The names are those that the compiler prints, which for some warnings is
# that of a group inside the one that the table names: `vla-cxx-extension`
# is in `vla`, `unreachable-code-return` in `unreachable-code-aggressive`,
# `thread-safety-analysis` in `thread-safety` and `shadow` in `shadow-all`.
_ROWS = {
    "no implicit lossy conversions": (
        _LOSSY_CONVERSIONS,
        (
            "shorten-64-to-32",
            "implicit-int-conversion",
            "sign-conversion",
            "double-promotion",
            "float-conversion",
            "float-equal",
            "old-style-cast",
            "cast-qual",
            "cast-align",
        ),
    ),
    "exhaustive match": (
        _SWITCHES,
        ("switch-enum", "covered-switch-default", "implicit-fallthrough"),
    ),
    "no uninitialized or dangling values": (
        _UNINITIALIZED_AND_DANGLING,
        (
            "uninitialized",
            "conditional-uninitialized",
            "dangling",
            "return-stack-address",
            "null-dereference",
            "nullable-to-nonnull-conversion",
        ),
    ),
    "bounds-checked access": (
        _BOUNDS,
        (
            "unsafe-buffer-usage",
            "unsafe-buffer-usage-in-libc-call",
            "array-bounds-pointer-arithmetic",
            "vla-cxx-extension",
            "alloca",
        ),
    ),
    "data-race freedom": (
        _DATA_RACES,
        ("thread-safety-analysis",),
    ),
    "must_use, no shadowing, no dead code": (
        _UNUSED_SHADOWED_AND_DEAD,
        (
            "unused-result",
            "unused-variable",
            "shadow",
            "unreachable-code-return",
        ),
    ),
    "no mutable global state": (
        _GLOBAL_STATE,
        ("global-constructors", "exit-time-destructors"),
    ),
}

# The warnings that issue #59 names: its table, then those of umbra.
# `thread-safety-negative` is not here: the table names it, and a later
# decision of the maintainer, in the comments of the issue, leaves it out.
_NAMED_IN_THE_ISSUE = (
    "conversion",
    "sign-conversion",
    "implicit-int-conversion",
    "shorten-64-to-32",
    "double-promotion",
    "float-equal",
    "old-style-cast",
    "cast-qual",
    "cast-align",
    "switch-enum",
    "covered-switch-default",
    "implicit-fallthrough",
    "uninitialized",
    "conditional-uninitialized",
    "dangling",
    "return-stack-address",
    "null-dereference",
    "nullable-to-nonnull-conversion",
    "unsafe-buffer-usage",
    "unsafe-buffer-usage-in-libc-call",
    "array-bounds-pointer-arithmetic",
    "vla",
    "alloca",
    "thread-safety",
    "thread-safety-beta",
    "unused-result",
    "unused",
    "shadow-all",
    "unreachable-code-aggressive",
    "global-constructors",
    "exit-time-destructors",
    "nullability-completeness",
    "nullability",
    "no-nullability-extension",
    "dangling-gsl",
    "dangling-capture",
    "function-effects",
    "missing-prototypes",
    "comma",
    "extra-semi",
    "format=2",
    "sometimes-uninitialized",
    "uninitialized-const-reference",
    "implicit-float-conversion",
    "implicit-int-float-conversion",
    "float-conversion",
)


def _new_package(
    tmp_path: pathlib.Path, manifest: str, main: str | None = None
) -> pathlib.Path:
    """Creates a package with a manifest of its own.

    Args:
        tmp_path: The directory to create the package in.
        manifest: The whole manifest.
        main: The source of the binary. Defaults to what `sacrist new`
            writes.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    (package / "sacrist.toml").write_text(manifest, encoding="utf-8")
    if main is not None:
        helpers.write_main(package, main)
    return package


def _compiler_arguments(
    package: pathlib.Path, source: str = "src/main.cpp"
) -> list[str]:
    """Returns what the compiler gets for a source of a package.

    A response file, which the compiler reads more arguments from, is
    replaced by what it holds.

    Args:
        package: The root of a package that was built.
        source: The path of the source, from the root.

    Returns:
        The arguments, in the order the compiler reads them.
    """
    commands = json.loads(
        (package / "compile_commands.json").read_text(encoding="utf-8")
    )
    (entry,) = [c for c in commands if c["file"].endswith(f"/{source}")]
    arguments = []
    for argument in shlex.split(entry["command"]):
        if argument.startswith("@"):
            response = pathlib.Path(argument[1:]).read_text(encoding="utf-8")
            arguments += shlex.split(response)
        else:
            arguments.append(argument)
    return arguments


def _warnings(package: pathlib.Path, source: str = "src/main.cpp") -> list[str]:
    """Returns the warning flags of a source, without their `-W`.

    Args:
        package: The root of a package that was built.
        source: The path of the source, from the root.

    Returns:
        The names, in the order the compiler reads them.
    """
    return [
        argument.removeprefix("-W")
        for argument in _compiler_arguments(package, source)
        if argument.startswith("-W")
    ]


@pytest.mark.parametrize("row", _ROWS)
def test_the_strict_preset_refuses_what_a_package_without_it_accepts(
    tmp_path: pathlib.Path, row: str
) -> None:
    source, refused_for = _ROWS[row]
    package = _new_package(tmp_path, _PACKAGE + _STRICT, source)

    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    for warning in refused_for:
        assert f"[-Werror,-W{warning}]" in refused.stderr, warning
    assert "Traceback" not in refused.stderr
    assert not (package / "build" / "debug" / "hello").exists()

    (package / "sacrist.toml").write_text(_PACKAGE, encoding="utf-8")
    accepted = helpers.sacrist("build", cwd=package)

    assert accepted.returncode == 0, accepted.stderr
    assert "error:" not in accepted.stderr
    assert (package / "build" / "debug" / "hello").is_file()


def test_the_strict_list_is_written_out_and_holds_what_the_issue_names(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    warnings = _warnings(package)
    for name in _NAMED_IN_THE_ISSUE:
        assert name in warnings, name
    assert "everything" not in warnings
    assert "error" in warnings
    # What the issue, its brief and the maintainer name as left out.
    for name in (
        "c++98-compat",
        "padded",
        "switch-default",
        "weak-vtables",
        "thread-safety-negative",
    ):
        assert name not in warnings, name
    # A name that the compiler does not know would be a warning.
    assert "warning:" not in built.stderr


# Refused by `shorten-64-to-32` alone, and by nothing else in the list.
_ONE_WARNING = """\
namespace {

int Narrow(long value) { return value; }

}  // namespace

int main() { return Narrow(0); }
"""

# Accepted by the list: `padded` is left out of it.
_PADDED = """\
namespace {

struct Record {
  long id;
  char tag;
};

int Sum(const Record& record) {
  return static_cast<int>(record.id) + record.tag;
}

}  // namespace

int main() { return Sum({0, 'a'}); }
"""


def test_deny_can_be_switched_off_with_the_preset(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path, _PACKAGE + _STRICT + "deny = false\n", _ONE_WARNING
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "[-Wshorten-64-to-32]" in built.stderr
    assert "error" not in built.stderr
    assert "error" not in _warnings(package)
    assert (package / "build" / "debug" / "hello").is_file()


def test_a_warning_of_the_preset_can_be_switched_off(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT, _ONE_WARNING)
    refused = helpers.sacrist("build", cwd=package)
    assert refused.returncode != 0
    assert "[-Werror,-Wshorten-64-to-32]" in refused.stderr

    (package / "sacrist.toml").write_text(
        _PACKAGE + _STRICT + 'warnings = ["no-shorten-64-to-32"]\n',
        encoding="utf-8",
    )
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning:" not in built.stderr
    # The rest of the list is still on, and still an error.
    helpers.write_main(package, _LOSSY_CONVERSIONS)
    still_refused = helpers.sacrist("build", cwd=package)
    assert still_refused.returncode != 0
    assert "[-Werror,-Wsign-conversion]" in still_refused.stderr
    assert "-Wshorten-64-to-32]" not in still_refused.stderr


def test_a_warning_can_be_switched_on_on_top_of_the_preset(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT, _PADDED)
    accepted = helpers.sacrist("build", cwd=package)
    assert accepted.returncode == 0, accepted.stderr
    assert "warning:" not in accepted.stderr

    (package / "sacrist.toml").write_text(
        _PACKAGE + _STRICT + 'warnings = ["padded"]\n', encoding="utf-8"
    )
    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert "[-Werror,-Wpadded]" in refused.stderr
    # The preset is still there: the list of the manifest adds to it.
    assert "sign-conversion" in _warnings(package)


@pytest.mark.parametrize(
    ("lints", "expected"),
    [
        ("", ["all", "extra"]),
        ("[lints]\ndeny = true\n", ["all", "extra", "error"]),
        ('[lints]\nwarnings = ["shadow"]\n', ["shadow"]),
    ],
)
def test_a_package_without_the_preset_gets_the_warnings_it_always_got(
    tmp_path: pathlib.Path, lints: str, expected: list[str]
) -> None:
    package = _new_package(tmp_path, _PACKAGE + lints)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _warnings(package) == expected
    project = package / "build" / "debug" / ".cmake" / "project"
    assert [file.name for file in project.iterdir()] == ["CMakeLists.txt"]


def test_dropping_the_preset_leaves_nothing_of_it_behind(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT)
    strict = helpers.sacrist("build", cwd=package)
    assert strict.returncode == 0, strict.stderr

    (package / "sacrist.toml").write_text(_PACKAGE, encoding="utf-8")
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _warnings(package) == ["all", "extra"]
    project = package / "build" / "debug" / ".cmake" / "project"
    assert [file.name for file in project.iterdir()] == ["CMakeLists.txt"]


@pytest.mark.parametrize(
    "preset", ['"pedantic"', '"Strict"', '""', "true", '["strict"]']
)
def test_an_unknown_preset_is_an_error_that_lists_the_presets(
    tmp_path: pathlib.Path, preset: str
) -> None:
    package = _new_package(tmp_path, f"{_PACKAGE}[lints]\npreset = {preset}\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert "sacrist.toml: [lints]: preset is " in built.stderr
    assert 'but must be "strict"' in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


@pytest.mark.parametrize("edition", ['"2024"', '"2028"', '""', "2027"])
@pytest.mark.parametrize("lints", ["", _STRICT])
def test_an_unknown_edition_is_an_error_that_lists_the_editions(
    tmp_path: pathlib.Path, edition: str, lints: str
) -> None:
    package = _new_package(tmp_path, f"{_PACKAGE}edition = {edition}\n{lints}")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert "sacrist.toml: [package]: edition is " in built.stderr
    assert 'but must be "2027"' in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


def test_a_package_without_an_edition_gets_the_first_one(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT)
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    without = _warnings(package)

    (package / "sacrist.toml").write_text(
        f'{_PACKAGE}edition = "2027"\n{_STRICT}', encoding="utf-8"
    )
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _warnings(package) == without


@pytest.mark.parametrize("cxx", [98, 11, 14, 17, 20, 23, 26])
def test_the_preset_accepts_a_clean_program_in_every_standard(
    tmp_path: pathlib.Path, cxx: int
) -> None:
    package = _new_package(tmp_path, f"{_PACKAGE}cxx = {cxx}\n{_STRICT}")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "warning:" not in ran.stderr


# Valid C17, and not valid C++ or C89: an implicit conversion from `void*`
# and a declaration after a statement.
_C_SOURCE = """\
#include <stdlib.h>

#include "numbers.h"

int FirstOf(int count) {
  if (count <= 0) {
    return 0;
  }
  int* numbers = calloc((size_t)count, sizeof(int));
  if (numbers == NULL) {
    return 0;
  }
  int first = numbers[0];
  free(numbers);
  return first;
}
"""

_C_HEADER = """\
#pragma once

#ifdef __cplusplus
extern "C" {
#endif

int FirstOf(int count);

#ifdef __cplusplus
}
#endif
"""

_MAIN_OF_C = """\
#include "numbers.h"

int main() { return FirstOf(1); }
"""


def test_the_preset_accepts_clean_c(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT, _MAIN_OF_C)
    (package / "src" / "numbers.c").write_text(_C_SOURCE, encoding="utf-8")
    (package / "src" / "numbers.h").write_text(_C_HEADER, encoding="utf-8")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert "warning:" not in ran.stderr


def test_new_writes_the_strict_preset_and_the_newest_edition(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr

    manifest = tomllib.loads(
        (tmp_path / "hello" / "sacrist.toml").read_text(encoding="utf-8")
    )

    assert manifest["package"]["edition"] == "2027"
    assert manifest["lints"] == {"preset": "strict"}


@pytest.mark.parametrize("profile", [(), ("--release",)])
def test_the_package_that_new_creates_builds_without_a_warning(
    tmp_path: pathlib.Path, profile: tuple[str, ...]
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"

    ran = helpers.sacrist("run", *profile, cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "warning:" not in ran.stderr
    warnings = _warnings(package)
    assert "unsafe-buffer-usage" in warnings
    assert "error" in warnings


def _groups_of_clang() -> set[str]:
    """Returns every warning group of Clang, without the `-W`.

    They come from `diagtool`, which is installed beside Clang, by the
    package `clang-tools-22` on Ubuntu. Without it the test fails: a test
    that is skipped would say nothing about the list.
    """
    clang = shutil.which("clang++")
    assert clang is not None, "the tests need clang++"
    version = subprocess.run(
        [clang, "--version"], check=True, capture_output=True, text=True
    ).stdout
    assert "clang version 22." in version, (
        "the list of the edition 2027 is checked against Clang 22, and "
        f"clang++ is:\n{version}"
    )
    diagtool = pathlib.Path(clang).resolve().parent / "diagtool"
    assert diagtool.is_file(), (
        f"{diagtool} does not exist: this test needs the diagtool of "
        "Clang 22, which the package clang-tools-22 installs"
    )
    tree = subprocess.run(
        [diagtool, "tree"], check=True, capture_output=True, text=True
    ).stdout
    groups = {
        line.strip().removeprefix("-W")
        for line in tree.splitlines()
        if line.strip().startswith("-W")
    }
    # The group without a name is `-W` alone, an old spelling of `extra`.
    return groups - {""}


def _documented_as_left_out() -> set[str]:
    """Returns the groups that `docs/design.md` says the list leaves out.

    They are the names in the first column of the table under "What is left
    out", in the section "Strict preset".
    """
    design = pathlib.Path(__file__).parent.parent / "docs" / "design.md"
    text = design.read_text(encoding="utf-8")
    section = text.split("\n### What is left out\n")[1].split("\n## ")[0]
    rows = [line for line in section.splitlines() if line.startswith("| `")]
    assert rows, "the table of what is left out is gone"
    return {
        name
        for row in rows
        for name in re.findall(r"`([^`]+)`", row.split(" | ")[0])
    }


# The one test here that is not end-to-end: besides the command line of
# sacrist, it runs `diagtool` and reads `docs/design.md`. "Every warning of
# Clang that is left out is documented" is a statement about the compiler
# and the design together, and no build of a package can show it.
def test_every_warning_of_clang_is_in_the_list_or_documented_as_left_out(
    tmp_path: pathlib.Path,
) -> None:
    groups = _groups_of_clang()
    package = _new_package(tmp_path, _PACKAGE + _STRICT)
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    # `error` is not of the list: it is there because `deny` is on.
    names = set(_warnings(package)) - {"error"}
    switched_off = {n.removeprefix("no-") for n in names if n.startswith("no-")}
    switched_on = {name for name in names if not name.startswith("no-")}

    documented = _documented_as_left_out()

    assert switched_on <= groups, switched_on - groups
    assert groups - switched_on == documented
    assert switched_off <= documented, switched_off - documented


def test_the_preset_works_in_a_directory_with_a_space_in_its_name(
    tmp_path: pathlib.Path,
) -> None:
    parent = tmp_path / "two words"
    parent.mkdir()
    package = _new_package(parent, _PACKAGE + _STRICT, _ONE_WARNING)

    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert "[-Werror,-Wshorten-64-to-32]" in refused.stderr
    assert "no such file" not in refused.stderr


# Takes two mutexes in another order than the one they are annotated with.
_LOCK_ORDER = """\
namespace {

class __attribute__((capability("mutex"))) Mutex {
 public:
  void Lock() __attribute__((acquire_capability())) {}
  void Unlock() __attribute__((release_capability())) {}
};

class Account {
 public:
  void Swap() {
    second_.Lock();
    first_.Lock();
    first_.Unlock();
    second_.Unlock();
  }

 private:
  Mutex first_;
  Mutex second_ __attribute__((acquired_after(first_)));
};

}  // namespace

int main() {
  Account account;
  account.Swap();
  return 0;
}
"""


def test_the_preset_checks_the_order_in_which_mutexes_are_taken(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT, _LOCK_ORDER)

    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert "mutex 'first_' must be acquired before 'second_'" in refused.stderr
    assert "[-Werror,-Wthread-safety-analysis]" in refused.stderr


# One mistake for each of these warnings.
_MISTAKES = {
    "unsafe-buffer-usage-in-unique-ptr-array-access": """\
#include <memory>

int main() {
  const auto values = std::make_unique<int[]>(2);
  return values[1];
}
""",
    "missing-format-attribute": """\
#include <cstdarg>
#include <cstdio>

namespace {

void Log(const char* format, ...) {
  va_list arguments;
  va_start(arguments, format);
#pragma clang unsafe_buffer_usage begin
  static_cast<void>(std::vprintf(format, arguments));
#pragma clang unsafe_buffer_usage end
  va_end(arguments);
}

}  // namespace

int main() {
  Log("hello");
  return 0;
}
""",
    "enum-compare-typo": """\
namespace {

enum class Flag { kFirst = 1 << 0, kSecond = 1 < 1 };

}  // namespace

int main() { return static_cast<int>(Flag::kFirst); }
""",
}


@pytest.mark.parametrize("warning", _MISTAKES)
def test_the_preset_refuses_a_mistake_and_names_its_warning(
    tmp_path: pathlib.Path, warning: str
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT, _MISTAKES[warning])

    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert f"[-Werror,-W{warning}]" in refused.stderr


# What the edition 2027 leaves out by a decision of the maintainer: a class
# with virtual functions that is all in a header, for `weak-vtables`, and a
# function that takes a lock without saying that its caller does not hold
# it, for `thread-safety-negative`.
_SHAPE_H = """\
#pragma once

class Shape {
 public:
  Shape() = default;
  Shape(const Shape&) = delete;
  Shape& operator=(const Shape&) = delete;
  virtual ~Shape() = default;
  virtual int Sides() const { return 0; }
};

class __attribute__((capability("mutex"))) Mutex {
 public:
  void Lock() __attribute__((acquire_capability())) {}
  void Unlock() __attribute__((release_capability())) {}
};

class Counter {
 public:
  void Add() {
    mutex_.Lock();
    ++value_;
    mutex_.Unlock();
  }

 private:
  Mutex mutex_;
  int value_ __attribute__((guarded_by(mutex_))) = 0;
};
"""

_SHAPE_MAIN = """\
#include "shape.h"

int main() {
  const Shape shape;
  Counter counter;
  counter.Add();
  return shape.Sides();
}
"""


def test_the_preset_leaves_out_weak_vtables_and_thread_safety_negative(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT, _SHAPE_MAIN)
    (package / "src" / "shape.h").write_text(_SHAPE_H, encoding="utf-8")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning:" not in built.stderr

    for warning in ("weak-vtables", "thread-safety-negative"):
        (package / "sacrist.toml").write_text(
            f'{_PACKAGE}{_STRICT}warnings = ["{warning}"]\n', encoding="utf-8"
        )
        refused = helpers.sacrist("build", cwd=package)

        assert refused.returncode != 0, warning
        assert f"[-Werror,-W{warning}]" in refused.stderr, warning
        other = {"weak-vtables", "thread-safety-negative"} - {warning}
        assert f"-W{other.pop()}]" not in refused.stderr, warning


@pytest.mark.parametrize("name", ["everything", "no-everything"])
def test_everything_cannot_be_switched_on_or_off_on_top_of_the_preset(
    tmp_path: pathlib.Path, name: str
) -> None:
    package = _new_package(
        tmp_path, f'{_PACKAGE}{_STRICT}warnings = ["{name}"]\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert (
        f'sacrist.toml: [lints]: warnings has "{name}", but beside a preset '
        "it must name single warnings" in built.stderr
    )
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


@pytest.mark.parametrize("name", ["everything", "no-everything"])
def test_without_a_preset_everything_is_a_name_like_any_other(
    tmp_path: pathlib.Path, name: str
) -> None:
    package = _new_package(
        tmp_path, f'{_PACKAGE}[lints]\nwarnings = ["{name}"]\n'
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _warnings(package) == [name]


_SECOND_MAIN = "int main() { return 0; }\n"

_PLAIN_C = "int main(void) { return 0; }\n"

_LIBRARY_C = "int Zero(void);\n\nint Zero(void) { return 0; }\n"


def test_the_preset_reaches_every_binary_and_every_c_source(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _PACKAGE + _STRICT)
    sources = {
        "src/zero.c": _LIBRARY_C,
        "src/bin/second.cpp": _SECOND_MAIN,
        "src/bin/plain.c": _PLAIN_C,
        "src/bin/third/main.cpp": _SECOND_MAIN,
    }
    for path, source in sources.items():
        (package / path).parent.mkdir(parents=True, exist_ok=True)
        (package / path).write_text(source, encoding="utf-8")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning:" not in built.stderr
    for path in ("src/main.cpp", *sources):
        warnings = _warnings(package, path)
        assert "unsafe-buffer-usage" in warnings, path
        assert "sign-conversion" in warnings, path
        assert warnings[-1] == "error", path


def test_the_mistakes_of_edition_and_preset_are_reported_with_the_others(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        '[package]\nname = "hello"\nedition = "2028"\ncxx = 21\n'
        '[lints]\npreset = "pedantic"\ndeny = 1\n',
    )

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    mistakes = [
        '[package]: edition is "2028", but must be "2027"',
        "[package]: cxx is 21, but must be one of 98, 11, 14, 17, 20, 23 or 26",
        '[lints]: preset is "pedantic", but must be "strict"',
        "[lints]: deny is 1, but must be true or false",
    ]
    manifest = package / "sacrist.toml"
    assert built.stderr.splitlines() == [
        f"error: {manifest}: {mistake}" for mistake in mistakes
    ]
    assert not (package / "build").exists()
