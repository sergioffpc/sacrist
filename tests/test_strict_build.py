"""End-to-end tests of how a strict package is built.

That is with libc++ and without exceptions, unless its manifest says otherwise.
The warnings of the preset are in `test_strict.py`.
"""

import pathlib
import re
import subprocess

import helpers
import pytest

_STRICT = '\n[lints]\npreset = "strict"\n'

# Prints the standard library that it is compiled with.
_PRINTS_THE_LIBRARY = """\
#include <iostream>

int main() {
#ifdef _LIBCPP_VERSION
  std::cout << "libc++\\n";
#else
  std::cout << "libstdc++\\n";
#endif
  return 0;
}
"""


def _manifest(package: str = "", lints: str = _STRICT) -> str:
    """Returns a manifest.

    Args:
        package: The lines to add to the `[package]` table.
        lints: The `[lints]` table. Defaults to that of a strict package.
    """
    return f'[package]\nname = "hello"\n{package}{lints}'


def _write_manifest(package: pathlib.Path, manifest: str) -> None:
    """Replaces the manifest of a package."""
    (package / "sacrist.toml").write_text(manifest, encoding="utf-8")


def _new_package(
    tmp_path: pathlib.Path, manifest: str, main: str
) -> pathlib.Path:
    """Creates a package with a manifest and a binary of its own.

    Args:
        tmp_path: The directory to create the package in.
        manifest: The whole manifest.
        main: The source of the binary.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    _write_manifest(package, manifest)
    helpers.write_main(package, main)
    return package


def _needed_libraries(binary: pathlib.Path) -> str:
    """Returns what `readelf` says of the libraries that a binary loads."""
    return subprocess.run(
        ["readelf", "--dynamic", binary],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_strict_package_is_built_and_linked_with_libcxx(
    tmp_path: pathlib.Path, profile: str
) -> None:
    package = _new_package(tmp_path, _manifest(), _PRINTS_THE_LIBRARY)
    options = ["--release"] if profile == "release" else []

    ran = helpers.sacrist("run", *options, cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "libc++\n"
    needed = _needed_libraries(package / "build" / profile / "hello")
    assert "[libc++.so" in needed
    assert "[libstdc++.so" not in needed


@pytest.mark.parametrize("stdlib", ["libstdc++", "libc++"])
def test_an_explicit_stdlib_wins_over_the_preset(
    tmp_path: pathlib.Path, stdlib: str
) -> None:
    package = _new_package(
        tmp_path, _manifest(f'stdlib = "{stdlib}"\n'), _PRINTS_THE_LIBRARY
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == f"{stdlib}\n"
    needed = _needed_libraries(package / "build" / "debug" / "hello")
    for library in ("libstdc++", "libc++"):
        assert (f"[{library}.so" in needed) == (library == stdlib)


def test_adding_or_dropping_the_preset_changes_the_library_on_the_next_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, _manifest(lints=""), _PRINTS_THE_LIBRARY)
    for lints, library in (
        ("", "libstdc++"),
        (_STRICT, "libc++"),
        ("\n[lints]\ndeny = true\n", "libstdc++"),
    ):
        _write_manifest(package, _manifest(lints=lints))

        ran = helpers.sacrist("run", cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == f"{library}\n", lints


_THROWS = """\
int main(int argc, char**) {
  if (argc > 1) {
    throw argc;
  }
  return 0;
}
"""

_CATCHES = """\
#include <iostream>
#include <stdexcept>
#include <string>

int main() {
  try {
    return std::stoi("not a number");
  } catch (const std::invalid_argument&) {
    std::cout << "caught\\n";
  }
  return 0;
}
"""

# A class with a virtual function, and a use of the type of an object that
# is only known when the program runs.
_SHAPES = """\
#include <iostream>
#include <memory>
#include <typeinfo>

namespace {

class Shape {
 public:
  Shape() = default;
  Shape(const Shape&) = delete;
  Shape& operator=(const Shape&) = delete;
  virtual ~Shape() = default;
};

class Square : public Shape {};

}  // namespace

int main() {
  const std::unique_ptr<Shape> shape = std::make_unique<Square>();
  const Shape& reference = *shape;
  if (@) {
    std::cout << "square\\n";
  }
  return 0;
}
"""
_CASTS = _SHAPES.replace("@", "dynamic_cast<const Square*>(&reference)")
_ASKS_THE_TYPE = _SHAPES.replace("@", "typeid(reference) == typeid(Square)")

# What each program is refused for, the key of `[package]` that decides it, and
# what it prints when it is accepted.
_REFUSED = {
    "throw": (
        _THROWS,
        "cannot use 'throw' with exceptions disabled",
        "exceptions",
        "",
    ),
    "try": (
        _CATCHES,
        "cannot use 'try' with exceptions disabled",
        "exceptions",
        "caught\n",
    ),
    "dynamic_cast": (
        _CASTS,
        "use of dynamic_cast requires -frtti",
        "rtti",
        "square\n",
    ),
    "typeid": (
        _ASKS_THE_TYPE,
        "use of typeid requires -frtti",
        "rtti",
        "square\n",
    ),
}


@pytest.mark.parametrize("stdlib", ["libc++", "libstdc++"])
@pytest.mark.parametrize("construct", ["throw", "try"])
def test_exceptions_are_errors_until_the_manifest_turns_them_on(
    tmp_path: pathlib.Path, construct: str, stdlib: str
) -> None:
    source, message, _, output = _REFUSED[construct]
    chosen = f'stdlib = "{stdlib}"\n'
    package = _new_package(tmp_path, _manifest(chosen), source)

    for more in ("", "exceptions = false\n"):
        _write_manifest(package, _manifest(chosen + more))
        refused = helpers.sacrist("build", cwd=package)

        assert refused.returncode != 0, more
        assert f"error: {message}" in refused.stderr, more
        assert "Traceback" not in refused.stderr

    _write_manifest(package, _manifest(f"{chosen}exceptions = true\n"))
    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == output
    assert "warning:" not in ran.stderr


@pytest.mark.parametrize("stdlib", ["libc++", "libstdc++"])
@pytest.mark.parametrize("construct", ["dynamic_cast", "typeid"])
def test_rtti_works_until_the_manifest_turns_it_off(
    tmp_path: pathlib.Path, construct: str, stdlib: str
) -> None:
    source, message, _, output = _REFUSED[construct]
    chosen = f'stdlib = "{stdlib}"\n'
    package = _new_package(tmp_path, _manifest(chosen), source)

    for options in ((), ("--release",)):
        ran = helpers.sacrist("run", *options, cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == output
        assert "warning:" not in ran.stderr

    # Exceptions do not turn on RTTI.
    for more in ("", "exceptions = true\n"):
        _write_manifest(package, _manifest(f"{chosen}rtti = false\n{more}"))
        refused = helpers.sacrist("build", cwd=package)

        assert refused.returncode != 0, more
        assert f"error: {message}" in refused.stderr, more
        assert "Traceback" not in refused.stderr


@pytest.mark.parametrize("construct", _REFUSED)
def test_a_package_without_the_preset_keeps_exceptions_and_rtti(
    tmp_path: pathlib.Path, construct: str
) -> None:
    source, message, key, output = _REFUSED[construct]
    package = _new_package(tmp_path, _manifest(lints=""), source)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == output

    _write_manifest(package, _manifest(f"{key} = false\n", lints=""))
    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert f"error: {message}" in refused.stderr


@pytest.mark.parametrize("key", ["exceptions", "rtti"])
@pytest.mark.parametrize("value", ['"true"', "1", "[]"])
def test_exceptions_and_rtti_must_be_booleans(
    tmp_path: pathlib.Path, key: str, value: str
) -> None:
    package = _new_package(tmp_path, _manifest(f"{key} = {value}\n"), _THROWS)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    manifest = package / "sacrist.toml"
    assert built.stderr == (
        f"error: {manifest}: [package]: {key} is {value}, but must be true "
        "or false\n"
    )
    assert not (package / "build").exists()


def test_the_flags_of_cxx_do_not_reach_the_c_sources(
    tmp_path: pathlib.Path,
) -> None:
    # The compiler warns about a flag of C++ that it does not use for C, and
    # the preset makes the warning an error.
    package = _new_package(
        tmp_path,
        _manifest(),
        'extern "C" int Zero(void);\n\nint main() { return Zero(); }\n',
    )
    (package / "src" / "zero.c").write_text(
        "int Zero(void);\n\nint Zero(void) { return 0; }\n", encoding="utf-8"
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert "warning:" not in ran.stderr


_COUNTER = """\
#include <iostream>
#include <mutex>

namespace {

class Counter {
 public:
  void Add() {
@
  }

  int value() {
    const std::lock_guard<std::mutex> lock(mutex_);
    return value_;
  }

 private:
  std::mutex mutex_;
  int value_ __attribute__((guarded_by(mutex_))) = 0;
};

}  // namespace

int main() {
  Counter counter;
  counter.Add();
  std::cout << counter.value() << "\\n";
  return 0;
}
"""


@pytest.mark.parametrize(
    ("body", "message"),
    [
        # The data is used without the lock.
        ("    ++value_;", "requires holding mutex 'mutex_'"),
        # The mutex is locked without a guard, and nothing unlocks it.
        (
            "    mutex_.lock();\n    ++value_;",
            "mutex 'mutex_' is still held at the end of function",
        ),
    ],
)
def test_a_std_mutex_used_without_its_guard_is_refused(
    tmp_path: pathlib.Path, body: str, message: str
) -> None:
    package = _new_package(tmp_path, _manifest(), _COUNTER.replace("@", body))

    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert message in refused.stderr
    assert "[-Werror,-Wthread-safety-analysis]" in refused.stderr

    for guard in ("std::lock_guard<std::mutex>", "std::scoped_lock"):
        body = f"    const {guard} lock(mutex_);\n    ++value_;"
        helpers.write_main(package, _COUNTER.replace("@", body))
        ran = helpers.sacrist("run", cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "1\n"
        assert "warning:" not in ran.stderr


def test_the_annotations_of_libcxx_are_asked_for_by_a_strict_package_alone(
    tmp_path: pathlib.Path,
) -> None:
    # The macro that switches them on is looked for by its name: the tests
    # above do not tell whether the compiler gets it.
    package = _new_package(
        tmp_path,
        _manifest(),
        "#include <iostream>\n\nint main() {\n"
        "#ifdef _LIBCPP_ENABLE_THREAD_SAFETY_ANNOTATIONS\n"
        '  std::cout << "on\\n";\n'
        "#else\n"
        '  std::cout << "off\\n";\n'
        "#endif\n"
        "  return 0;\n}\n",
    )
    for manifest, expected in (
        (_manifest(), "on\n"),
        (_manifest('stdlib = "libc++"\n', lints=""), "off\n"),
    ):
        _write_manifest(package, manifest)

        ran = helpers.sacrist("run", cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == expected


def test_the_shared_library_of_a_strict_package_is_built_the_same_way(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(
        tmp_path,
        _manifest() + '\n[lib]\ntype = "shared"\n',
        '#include <iostream>\n\n#include "hello/name.h"\n\n'
        'int main() {\n  std::cout << Name() << "\\n";\n  return 0;\n}\n',
    )
    include = package / "include" / "hello"
    include.mkdir(parents=True)
    (include / "name.h").write_text(
        "#pragma once\n\n#include <string>\n\nstd::string Name();\n",
        encoding="utf-8",
    )
    source = package / "src" / "name.cpp"
    source.write_text(
        '#include "hello/name.h"\n\n#include <string>\n\n'
        'std::string Name() { return "shared"; }\n',
        encoding="utf-8",
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "shared\n"
    assert "warning:" not in ran.stderr
    needed = _needed_libraries(package / "build" / "debug" / "libhello.so")
    assert "[libc++.so" in needed
    assert "[libstdc++.so" not in needed

    source.write_text(
        '#include "hello/name.h"\n\n#include <string>\n\n'
        "std::string Name() { throw 1; }\n",
        encoding="utf-8",
    )
    refused = helpers.sacrist("build", cwd=package)

    assert refused.returncode != 0
    assert "cannot use 'throw' with exceptions disabled" in refused.stderr


def _program_of_the_readme() -> str:
    """Returns the program in the section of the README about errors."""
    readme = pathlib.Path(__file__).parent.parent / "README.md"
    text = readme.read_text(encoding="utf-8")
    section = text.split("\n### Errors as values\n")[1].split("\n### ")[0]
    (program,) = re.findall(r"```cpp\n(.*?)```", section, re.DOTALL)
    return str(program)


def test_the_program_of_the_readme_reports_an_error_with_expected(
    tmp_path: pathlib.Path,
) -> None:
    program = _program_of_the_readme()
    assert "std::expected<" in program
    assert "std::unexpected(" in program
    package = _new_package(tmp_path, _manifest(), program)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "8080: port 8080\n80a: not a number\n"
    assert "warning:" not in ran.stderr


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_the_strict_package_that_new_writes_runs_with_libcxx_and_no_throw(
    tmp_path: pathlib.Path, profile: str
) -> None:
    created = helpers.sacrist(
        "new", "--preset", "strict", "hello", cwd=tmp_path
    )
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    options = ["--release"] if profile == "release" else []

    ran = helpers.sacrist("run", *options, cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"
    assert "warning:" not in ran.stderr
    needed = _needed_libraries(package / "build" / profile / "hello")
    assert "[libc++.so" in needed
    helpers.write_main(
        package,
        "int main(int argc, char** argv) { return argc > 1 && *argv[1]; }\n",
    )
    unsafe = helpers.sacrist("build", *options, cwd=package)
    assert unsafe.returncode != 0
    assert "[-Werror,-Wunsafe-buffer-usage]" in unsafe.stderr
    helpers.write_main(package, _THROWS)
    refused = helpers.sacrist("build", *options, cwd=package)
    assert refused.returncode != 0
    assert "with exceptions disabled" in refused.stderr
