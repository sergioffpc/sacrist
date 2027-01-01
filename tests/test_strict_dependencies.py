"""End-to-end tests of the strict preset in the dependencies of a package."""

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

import sacrist

_TAG = 'greet = { git = "../greet", tag = "v1" }'

# A library that goes wrong on purpose. What it is given is what decides, so
# that no compiler sees it coming. `@SOURCE@` is the body of a function that is
# compiled with the library, and `@HEADER@` that of one that is compiled with
# the package.
_RISKY_H = """\
#pragma once

#include <string>

namespace greet {

std::string Greeting();

int InSource(int value);

inline int InHeader(int value) {
  @HEADER@
}

}  // namespace greet
"""

_RISKY_CPP = """\
#include "greet/greet.h"

std::string greet::Greeting() { return "one"; }

int greet::InSource(int value) {
  @SOURCE@
}
"""

# The line of each body.
_LINES = {"InHeader": 12, "InSource": 6}

# Calls a function with a number that the compiler does not know.
_RISKY_MAIN = """\
#include <iostream>

#include "greet/greet.h"

int main() {
  const volatile int hidden = @VALUE@;
  std::cout << "before" << std::endl;
  const int result = greet::@FUNCTION@(hidden);
  std::cout << result << std::endl;
  return 0;
}
"""

_MAX = 2**31 - 1


def _risky_greet(tmp_path: pathlib.Path, body: str) -> pathlib.Path:
    """Creates the repository of a library with a body in both its functions.

    Returns:
        Its root.
    """
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "include/greet/greet.h": _RISKY_H.replace("@HEADER@", body),
            "greet.cpp": _RISKY_CPP.replace("@SOURCE@", body),
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    return greet


def _call(package: pathlib.Path, function: str, value: int) -> None:
    """Has the program of a package call a function of the library."""
    helpers.write_main(
        package,
        _RISKY_MAIN.replace("@FUNCTION@", function).replace(
            "@VALUE@", str(value)
        ),
    )


def _set_stdlib(package: pathlib.Path, stdlib: str) -> None:
    """Sets the standard library of a package."""
    _replace(
        package / "sacrist.toml", "cxx = 23", f'cxx = 23\nstdlib = "{stdlib}"'
    )


def _drop_preset(package: pathlib.Path) -> None:
    """Takes the strict preset out of the manifest of a package."""
    _replace(package / "sacrist.toml", 'preset = "strict"\n', "")


def _replace(file: pathlib.Path, old: str, new: str) -> None:
    """Replaces a text that a file has."""
    text = file.read_text(encoding="utf-8")
    assert old in text
    file.write_text(text.replace(old, new), encoding="utf-8")


def _run(
    package: pathlib.Path, *options: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs the binary of a package, which must build.

    Returns:
        The finished program.
    """
    ran = helpers.sacrist("run", *options, cwd=package, env=env)
    assert "error: " not in ran.stderr.replace("runtime error: ", ""), (
        ran.stderr
    )
    return ran


@pytest.mark.parametrize("function", ["InSource", "InHeader"])
@pytest.mark.parametrize(
    ("body", "value", "message"),
    [
        ("return value + 1;", _MAX, "signed integer overflow"),
        (
            "const int* none = value ? nullptr : &value; return *none;",
            1,
            "load of null pointer",
        ),
        (
            "const int some[3] = {1, 2, 3}; return some[value];",
            3,
            "index 3 out of bounds",
        ),
    ],
    ids=["signed-overflow", "null", "bounds"],
)
def test_undefined_behaviour_in_a_dependency_stops_a_debug_program(
    tmp_path: pathlib.Path, function: str, body: str, value: int, message: str
) -> None:
    _risky_greet(tmp_path, body)
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    _call(package, function, value)

    ran = _run(package)

    assert ran.returncode != 0
    assert ran.stdout == "before\n"
    file = {"InSource": "greet.cpp", "InHeader": "greet/greet.h"}[function]
    found = re.search(
        rf"^(.*{file}):{_LINES[function]}:\d+: runtime error: .*{message}",
        ran.stderr,
        re.MULTILINE,
    )
    assert found, ran.stderr
    if function == "InSource":
        # The whole path: the library is not in the package.
        assert pathlib.Path(found[1]).is_file()


# What C++ defines, and a strict package does not do without saying so: a
# product and a shift that lose bits, conversions that lose a value or a sign,
# a null pointer where the type says that there is none, and a division by zero
# of floating-point numbers, which gives an infinity.
_DEFINED = (
    "unsigned hash = static_cast<unsigned>(value) * 16777619U; "
    "hash ^= hash << 13; "
    "signed char narrow = hash; "
    "unsigned wide = narrow; "
    "int* null = value ? nullptr : &value; "
    "int* _Nonnull pointer = null; "
    "double none = value - value; "
    "return wide + (pointer == nullptr) + (1.0 / none > 2.0);"
)


@pytest.mark.parametrize("stdlib", ["libc++", "libstdc++"])
def test_defined_behaviour_in_a_dependency_does_not_stop_a_debug_program(
    tmp_path: pathlib.Path, stdlib: str
) -> None:
    _risky_greet(tmp_path, _DEFINED)
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    _set_stdlib(package, stdlib)
    printed = set()

    for function in ("InSource", "InHeader"):
        _call(package, function, _MAX)
        for option in ((), ("--release",)):
            ran = _run(package, *option)

            assert ran.returncode == 0, ran.stderr
            assert "runtime error" not in ran.stderr
            printed.add(ran.stdout)

    assert len(printed) == 1


def test_the_headers_of_a_dependency_are_known_wherever_the_home_is(
    tmp_path: pathlib.Path,
) -> None:
    _risky_greet(tmp_path, _DEFINED)
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    _call(package, "InHeader", _MAX)

    # ccache gives the compiler another path than CMake does for a home in the
    # package.
    link = tmp_path / "link"
    link.symlink_to(helpers.home())
    inside = package / "home of sacrist"
    without_ccache = helpers.without_ccache(tmp_path)
    for env in (
        {**without_ccache, "SACRIST_HOME": str(inside)},
        {**os.environ, "SACRIST_HOME": str(link)},
        {**os.environ, "SACRIST_HOME": str(inside)},
    ):
        ran = _run(package, env=env)

        assert ran.returncode == 0, ran.stderr


def test_the_same_behaviour_in_the_package_stops_a_debug_program(
    tmp_path: pathlib.Path,
) -> None:
    _risky_greet(tmp_path, _DEFINED)
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    helpers.write_main(
        package,
        '#include "greet/greet.h"\n\n'
        "int main() {\n"
        "  const volatile unsigned hidden = 4294967295U;\n"
        "  return static_cast<int>(hidden + 1U);\n"
        "}\n",
    )

    ran = _run(package)

    assert ran.returncode != 0
    assert re.search(
        r"^src/main\.cpp:5:\d+: .*unsigned integer overflow",
        ran.stderr,
        re.MULTILINE,
    ), ran.stderr


# A library in C++ and in C, static and shared, with a program of its own that
# writes one of its sources, a plugin, and a source for the assembler.
_MANY_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.5)
project(greet LANGUAGES C CXX ASM)
add_executable(generator generator.cpp)
add_custom_command(OUTPUT generated.c
  COMMAND generator > generated.c)
add_library(greet greet.cpp generated.c empty.S)
add_library(shared SHARED shared.cpp)
add_library(plugin MODULE plugin.c)
# As libraries do that want to hear of a symbol that no one has.
target_link_libraries(shared PRIVATE -Wl,-z,defs)
target_link_libraries(plugin PRIVATE -Wl,-z,defs)
set_source_files_properties(empty.S PROPERTIES COMPILE_OPTIONS -Werror)
# A library may choose its own level, and take a warning for an error.
if(CMAKE_BUILD_TYPE STREQUAL "Release")
  set_source_files_properties(plugin.c
    PROPERTIES COMPILE_OPTIONS "-Werror;-D_FORTIFY_SOURCE=2")
endif()
foreach(target greet shared)
  target_include_directories(${target} PUBLIC
    $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
    $<INSTALL_INTERFACE:include>)
endforeach()
install(TARGETS greet shared plugin generator EXPORT greet-targets
  LIBRARY DESTINATION lib)
install(DIRECTORY include/ DESTINATION include)
install(EXPORT greet-targets
  FILE greet-config.cmake
  NAMESPACE greet::
  DESTINATION lib/cmake/greet)
"""

_MANY = {
    "CMakeLists.txt": _MANY_CMAKELISTS,
    "generator.cpp": "#include <iostream>\n\n"
    "int main(int argc, char**) {\n"
    '  std::cout << "int Generated(int value) { return value + "\n'
    '            << argc << "; }\\n";\n'
    "}\n",
    "empty.S": "#if defined(__linux__)\n"
    '.section .note.GNU-stack,"",%progbits\n'
    "#endif\n",
    "plugin.c": "int Plugin(int value) { return value + 1; }\n",
    "shared.cpp": '#include "greet/greet.h"\n\n'
    "int greet::Shared(int value) { return value + 1; }\n",
    "greet.cpp": '#include "greet/greet.h"\n\n'
    'extern "C" int Generated(int value);\n\n'
    "int greet::Static(int value) { return Generated(value); }\n",
    "include/greet/greet.h": "#pragma once\n\n"
    "namespace greet {\n\n"
    "int Static(int value);\n"
    "int Shared(int value);\n\n"
    "}  // namespace greet\n",
}


def _many_greet(tmp_path: pathlib.Path) -> None:
    """Creates the repository of the library above."""
    helpers.commit(tmp_path / "greet", _MANY)
    helpers.git(tmp_path / "greet", "tag", "v1")


def _commands(build_dir: pathlib.Path) -> dict[str, list[str]]:
    """Returns the commands of a build directory that run Clang.

    Returns:
        The arguments of each command, by the name of the source that it
        compiles or of the file that it links.
    """
    listed = subprocess.run(
        ["ninja", "-C", build_dir, "-t", "commands"],
        check=True,
        capture_output=True,
        text=True,
    )
    commands = {}
    for line in listed.stdout.splitlines():
        words = shlex.split(line)
        if any(pathlib.Path(word).name.startswith("clang") for word in words):
            output = words[words.index("-o") + 1]
            name = words[-1] if "-c" in words else output
            commands[pathlib.Path(name).name] = words
    return commands


def _dependency_commands() -> dict[str, list[str]]:
    """Returns the commands of the one dependency that was built."""
    (entry,) = (helpers.home() / "build").iterdir()
    return _commands(entry / "build")


def _flags(command: list[str]) -> list[str]:
    """Returns the arguments of a command that are flags, without paths."""
    paths = (
        *("-I", "-isystem", "-o", "-M", "-c"),
        *("-Wl,-rpath", "-Wl,-soname", "-Xlinker", "--dependency-file"),
    )
    return _in_order(
        [
            word
            for word in command
            if word.startswith("-") and not word.startswith(paths)
        ]
    )


def _in_order(flags: list[str]) -> list[str]:
    """Puts the flags that CMake adds by itself before those of sacrist.

    Each version of CMake has its own place for them, and the older ones call
    C++23 by the name that it had before.

    Returns:
        The flags.
    """
    own = ("-std=", "-shared", "-fPIC", "-fPIE")
    return [
        *sorted(
            flag.replace("c++2b", "c++23")
            for flag in flags
            if flag.startswith(own)
        ),
        *(flag for flag in flags if not flag.startswith(own)),
    ]


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_package_that_is_not_strict_gives_a_dependency_what_it_always_gave(
    tmp_path: pathlib.Path, profile: str
) -> None:
    _many_greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG)
    _set_stdlib(package, "libc++")
    helpers.write_main(
        package,
        '#include "greet/greet.h"\n\n'
        "int main() { return greet::Static(-1); }\n",
    )
    options = ("--release",) if profile == "release" else ()

    ran = _run(package, *options)

    assert ran.returncode == 0, ran.stderr
    commands = _dependency_commands()
    flags = {"debug": ["-O0", "-g"], "release": ["-O3", "-DNDEBUG"]}[profile]
    fortified = ["-Werror", "-D_FORTIFY_SOURCE=2"]
    own = fortified if profile == "release" else []
    linker = "-fuse-ld=lld"
    defs = "-Wl,-z,defs"
    expected = {
        "generator.cpp": ["-stdlib=libc++", *flags, "-std=c++23", "-fPIE"],
        "greet.cpp": ["-stdlib=libc++", *flags, "-std=c++23", "-fPIC"],
        "generated.c": [*flags, "-fPIC"],
        # Those of CMake.
        "empty.S": [*flags[flags[0] == "-O0" :], "-fPIC", "-Werror"],
        "shared.cpp": [
            *("-Dshared_EXPORTS", "-stdlib=libc++", *flags),
            *("-std=c++23", "-fPIC"),
        ],
        "plugin.c": ["-Dplugin_EXPORTS", *flags, "-fPIC", *own],
        "generator": ["-stdlib=libc++", *flags, linker],
        "libshared.so": [
            *("-fPIC", "-stdlib=libc++", *flags, "-shared", linker, defs),
        ],
        "libplugin.so": ["-fPIC", *flags, "-shared", linker, defs],
    }
    assert {name: _flags(command) for name, command in commands.items()} == {
        name: _in_order(flags) for name, flags in expected.items()
    }


# What hardens the objects of a dependency and what is linked, as in
# "Hardening" in the design.
_HARDENED = [
    "-ffp-contract=on",
    "-fno-math-errno",
    "-fno-trapping-math",
    "-fstrict-flex-arrays=3",
    "-fstack-protector-strong",
    "-fstack-clash-protection",
    *{
        "x86_64": ("-fcf-protection=full", "-fzero-call-used-regs=used-gpr"),
        "aarch64": (
            "-mbranch-protection=standard",
            "-fzero-call-used-regs=used-gpr",
        ),
    }[platform.machine()],
]
_CHECKED = "-fsanitize=undefined,local-bounds"
_HARDENED_IN = {
    "debug": [
        "-ftrivial-auto-var-init=pattern",
        _CHECKED,
        "-fno-sanitize-recover=all",
        "-fsanitize-ignorelist=sanitizers-ignore.txt",
    ],
    "release": [
        "-ftrivial-auto-var-init=zero",
        "-fno-delete-null-pointer-checks",
        "-fno-strict-overflow",
        "-fno-strict-aliasing",
        "-U_FORTIFY_SOURCE",
        "-D_FORTIFY_SOURCE=3",
        "-Wno-macro-redefined",
    ],
}
_LINKED = [
    "-Wl,-z,relro",
    "-Wl,-z,now",
    "-Wl,-z,noexecstack",
    "-Wl,--as-needed",
    "-Wl,--no-copy-dt-needed-entries",
]


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_dependency_of_a_strict_package_is_hardened_as_the_package_is(
    tmp_path: pathlib.Path, profile: str
) -> None:
    _many_greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    helpers.write_main(
        package,
        '#include "greet/greet.h"\n\n'
        "int main() { return greet::Static(-1); }\n",
    )
    options = ("--release",) if profile == "release" else ()

    ran = _run(package, *options)

    assert ran.returncode == 0, ran.stderr
    flags = {"debug": ["-O0", "-g"], "release": ["-O3", "-DNDEBUG"]}[profile]
    mode = {"debug": "DEBUG", "release": "EXTENSIVE"}[profile]
    cxx = [
        "-stdlib=libc++",
        f"-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_{mode}",
    ]
    hardened = [*_HARDENED, *_HARDENED_IN[profile]]
    fortified = ["-Werror", "-D_FORTIFY_SOURCE=2"]
    own = fortified if profile == "release" else []
    linker = "-fuse-ld=lld"
    defs = "-Wl,-z,defs"
    checked = [_CHECKED] if profile == "debug" else []
    # The copies of the runtime that the library keeps to itself.
    hidden = "-Wl,--exclude-libs=libclang_rt.ubsan"
    commands = _dependency_commands()
    expected = {
        "generator.cpp": [*cxx, *flags, "-std=c++23", "-fPIE", *hardened],
        "greet.cpp": [*cxx, *flags, "-std=c++23", "-fPIC", *hardened],
        "generated.c": [*flags, "-fPIC", *hardened],
        "empty.S": [*flags[flags[0] == "-O0" :], "-fPIC", "-Werror"],
        "shared.cpp": [
            *("-Dshared_EXPORTS", *cxx, *flags, "-std=c++23", "-fPIC"),
            *hardened,
        ],
        "plugin.c": ["-Dplugin_EXPORTS", *flags, "-fPIC", *hardened, *own],
        "generator": [
            *(*cxx, *flags, linker, *_LINKED, "-pie", "-Wl,-z,nodlopen"),
            *checked,
        ],
        "libshared.so": [
            *("-fPIC", *cxx, *flags, "-shared", linker, *_LINKED, *checked),
            defs,
        ],
        "libplugin.so": [
            *("-fPIC", *flags, "-shared", linker, *_LINKED, *checked),
            defs,
        ],
    }
    assert {
        name: [
            re.sub("(?<=ignorelist=).*/", "", flag)
            for flag in _flags(command)
            if not flag.startswith(hidden)
        ]
        for name, command in commands.items()
    } == {name: _in_order(flags) for name, flags in expected.items()}
    for name in ("libshared.so", "libplugin.so"):
        assert any(flag.startswith(hidden) for flag in commands[name]) == bool(
            checked
        )

    # The package has the same hardening, and the rest is its own.
    main = _commands(package / "build" / profile / ".cmake" / "build")[
        "main.cpp"
    ]
    assert [
        flag
        for flag in hardened
        if flag not in main and not flag.startswith(("-fsanitize", "-W"))
    ] == []


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_shared_library_has_what_its_dependencies_need(
    tmp_path: pathlib.Path, profile: str
) -> None:
    _many_greet(tmp_path)
    package = helpers.new_package(
        tmp_path,
        f'{_TAG[:-2]}, targets = ["greet::greet", "greet::shared"] }}',
        preset="strict",
    )
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write('\n[lib]\ntype = "shared"\n')
    helpers.write(
        package,
        "include/hello/call.h",
        '#pragma once\n\nextern "C" int Call(int value);\n',
    )
    helpers.write(
        package,
        "src/call.cpp",
        '#include "hello/call.h"\n\n#include "greet/greet.h"\n\n'
        'extern "C" int Call(int value) {\n'
        "  return greet::Static(greet::Shared(value));\n}\n",
    )
    helpers.write_main(
        package,
        '#include <iostream>\n\n#include "hello/call.h"\n\n'
        'int main() { std::cout << Call(1) << "\\n"; }\n',
    )

    ran = _run(package, *(("--release",) if profile == "release" else ()))

    assert ran.stdout == "3\n", ran.stderr

    def load(value: int) -> subprocess.CompletedProcess[str]:
        # Python was not built with the sanitizers, so it has nothing to give
        # to the library of the package nor to that of the dependency.
        library = package / "build" / profile / "libhello.so"
        code = f"import ctypes; print(ctypes.CDLL({str(library)!r})"
        return subprocess.run(
            [sys.executable, "-c", f"{code}.Call({value}))"],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )

    loaded = load(1)
    assert loaded.stdout == "3\n", loaded.stderr
    if profile == "debug":
        for value, file in ((_MAX, "shared.cpp"), (_MAX - 1, "generated.c")):
            stopped = load(value)
            assert stopped.returncode != 0
            assert f"/{file}:" in stopped.stderr, stopped.stderr
            assert "signed integer overflow" in stopped.stderr


def test_a_dependency_keeps_its_exceptions_and_its_type_information(
    tmp_path: pathlib.Path,
) -> None:
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "include/greet/greet.h": "#pragma once\n\n"
            "#include <string>\n\n"
            "namespace greet {\n\n"
            "class Name {\n"
            " public:\n"
            "  virtual ~Name();\n"
            "  virtual std::string Text() const;\n"
            "};\n\n"
            "std::string Greeting(const Name& name);\n\n"
            "}  // namespace greet\n",
            "greet.cpp": '#include "greet/greet.h"\n\n'
            "#include <typeinfo>\n\n"
            "namespace greet {\n\n"
            "Name::~Name() = default;\n\n"
            'std::string Name::Text() const { return "two"; }\n\n'
            "std::string Greeting(const Name& name) {\n"
            "  const Name own;\n"
            "  const Name* pointer = &own;\n"
            "  try {\n"
            "    if (typeid(*pointer) == typeid(Name)) throw 1;\n"
            "  } catch (int) {\n"
            "    return name.Text();\n"
            "  }\n"
            '  return "none";\n'
            "}\n\n"
            "}  // namespace greet\n",
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    _replace(package / "sacrist.toml", "cxx = 23", "cxx = 23\nrtti = false")
    # An object of the package, which has no type information, in the hands of
    # the library.
    helpers.write_main(
        package,
        '#include <iostream>\n#include <string>\n\n#include "greet/greet.h"\n\n'
        "namespace {\n\n"
        "class Mine final : public greet::Name {\n"
        " public:\n"
        '  std::string Text() const override { return "mine"; }\n'
        "};\n\n"
        "}  // namespace\n\n"
        "int main() {\n"
        '  std::cout << greet::Greeting(Mine()) << "\\n";\n'
        "  return 0;\n"
        "}\n",
    )

    for option in ((), ("--release",)):
        ran = _run(package, *option)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "mine\n"


# Classes that the package and the library both compile, with their virtual
# tables, and functions of the library that need the type of an object.
_TYPES_H = """\
#pragma once

#include <any>

namespace greet {

class Shape {
 public:
  virtual ~Shape() = default;
  virtual int Sides() const { return 0; }
};

class Square : public Shape {
 public:
  int Sides() const override { return 4; }
};

bool IsSquare(const Shape& shape);

// Uses no object of the caller.
bool OwnIsSquare();

// Returns -1 if there is no int in it.
int Number(const std::any& value);

}  // namespace greet
"""

_TYPES_CPP = """\
#include "greet/greet.h"

bool greet::IsSquare(const Shape& shape) {
  return dynamic_cast<const Square*>(&shape) != nullptr;
}

bool greet::OwnIsSquare() {
  const Square own;
  return IsSquare(own);
}

int greet::Number(const std::any& value) {
  const int* number = std::any_cast<int>(&value);
  return number != nullptr ? *number : -1;
}
"""

_TYPES_MAIN = """\
#include <any>
#include <iostream>

#include "greet/greet.h"

int main() {
  const greet::Square square;
  std::cout << square.Sides() << std::endl;
  std::cout << greet::OwnIsSquare() << std::endl;
  std::cout << greet::IsSquare(square) << greet::IsSquare(greet::Shape())
            << std::endl;
  std::cout << greet::Number(std::any(3)) << std::endl;
  return 0;
}
"""


@pytest.mark.parametrize("profile", ["debug", "release"])
@pytest.mark.parametrize("stdlib", ["libc++", "libstdc++"])
def test_a_dependency_finds_the_type_of_an_object_that_the_package_uses_too(
    tmp_path: pathlib.Path, stdlib: str, profile: str
) -> None:
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet, {"include/greet/greet.h": _TYPES_H, "greet.cpp": _TYPES_CPP}
    )
    helpers.git(greet, "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    _set_stdlib(package, stdlib)
    helpers.write_main(package, _TYPES_MAIN)

    ran = _run(package, *(("--release",) if profile == "release" else ()))

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "4\n1\n10\n3\n"


def _greet_with_its_own_include(tmp_path: pathlib.Path, command: str) -> None:
    """Creates a library that has CMake include a file in its `project`.

    Args:
        tmp_path: The directory to create the repository in.
        command: The command that names the file, `own.cmake`.
    """
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": helpers.GREET_CMAKELISTS.replace(
                "project(", f"{command}\nproject(", 1
            ).replace("greet.cpp", "${own_source}"),
            "own.cmake": "set(own_source greet.cpp)\n",
        },
    )
    helpers.git(greet, "tag", "--force", "v1")


@pytest.mark.parametrize("profile", ["debug", "release"])
@pytest.mark.parametrize(
    "value",
    ["own.cmake", 'own.cmake CACHE STRING "" FORCE'],
    ids=["variable", "cache"],
)
def test_a_library_that_the_hardening_does_not_reach_is_an_error(
    tmp_path: pathlib.Path, profile: str, value: str
) -> None:
    _greet_with_its_own_include(
        tmp_path, f"set(CMAKE_PROJECT_TOP_LEVEL_INCLUDES {value})"
    )
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    options = ("--release",) if profile == "release" else ()

    # The second build does not take what the first one left for a build.
    for _ in range(2):
        built = helpers.sacrist("build", *options, cwd=package)

        assert built.returncode == 1, built.stderr
        (error,) = re.findall("^error: .*", built.stderr, re.MULTILINE)
        assert error.startswith(
            "error: dependency greet: the hardening of the strict preset did "
            "not reach the library, "
        )
        assert "cmake/greet.cmake" in error
        assert "building greet\n" in built.stderr
        assert not list((helpers.home() / "build").glob("*/complete"))

    _drop_preset(package)

    assert _run(package, *options).stdout == "one\n"


def test_a_library_may_include_a_file_of_its_own_beside_the_hardening(
    tmp_path: pathlib.Path,
) -> None:
    _greet_with_its_own_include(
        tmp_path, "list(APPEND CMAKE_PROJECT_TOP_LEVEL_INCLUDES own.cmake)"
    )
    package = helpers.new_package(tmp_path, _TAG, preset="strict")

    assert _run(package).stdout == "one\n"
    assert _CHECKED in _dependency_commands()["greet.cpp"]


# Two ways to build a library with a recipe: from its sources, and from the
# `CMakeLists.txt` that it has. The file of its own that CMake included in its
# `project` has to be included here: that is only done for the first `project`.
_RECIPES = {
    "sources": """\
add_library(greet ${greet_SOURCE_DIR}/greet.cpp)
target_include_directories(greet PUBLIC ${greet_SOURCE_DIR}/include)
""",
    "add_subdirectory": """\
include(${greet_SOURCE_DIR}/own.cmake)
add_subdirectory(${greet_SOURCE_DIR} upstream)
""",
}


@pytest.mark.parametrize("profile", ["debug", "release"])
@pytest.mark.parametrize("recipe", _RECIPES)
def test_a_recipe_hardens_a_library_that_the_hardening_does_not_reach(
    tmp_path: pathlib.Path, profile: str, recipe: str
) -> None:
    _greet_with_its_own_include(
        tmp_path, "set(CMAKE_PROJECT_TOP_LEVEL_INCLUDES own.cmake)"
    )
    helpers.commit(
        tmp_path / "greet",
        {
            "include/greet/greet.h": _RISKY_H.replace("@HEADER@", _DEFINED),
            "greet.cpp": _RISKY_CPP.replace("@SOURCE@", "return value + 1;"),
        },
    )
    helpers.git(tmp_path / "greet", "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    options = ("--release",) if profile == "release" else ()
    _call(package, "InHeader", _MAX)
    refused = helpers.sacrist("build", *options, cwd=package)
    assert "the hardening of the strict preset did not" in refused.stderr

    helpers.write(package, "cmake/greet.cmake", _RECIPES[recipe])

    # The header is that of a dependency, in the directory of the sources.
    ran = _run(package, *options)
    assert ran.returncode == 0, ran.stderr
    (entry,) = (helpers.home() / "build").glob("*/complete")
    flags = _flags(_commands(entry.parent / "build")["greet.cpp"])
    expected = [*_HARDENED, *_HARDENED_IN[profile], "-fPIC"]
    flags = [re.sub("(?<=ignorelist=).*/", "", flag) for flag in flags]
    assert [flag for flag in expected if flag not in flags] == []

    _call(package, "InSource", _MAX)
    ran = _run(package, *options)
    if profile == "release":
        assert ran.returncode == 0, ran.stderr
        return
    assert ran.returncode != 0
    found = re.search(
        r"^(.*/source/greet\.cpp):6:\d+: runtime error: signed integer",
        ran.stderr,
        re.MULTILINE,
    )
    assert found, ran.stderr
    assert pathlib.Path(found[1]).is_file()


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_a_library_without_cmake_is_hardened_with_a_recipe(
    tmp_path: pathlib.Path, profile: str
) -> None:
    helpers.commit(
        tmp_path / "greet",
        {
            "include/greet/greet.h": _RISKY_H.replace("@HEADER@", _DEFINED),
            "greet.cpp": _RISKY_CPP.replace("@SOURCE@", "return value + 1;"),
        },
    )
    helpers.git(tmp_path / "greet", "tag", "v1")
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    helpers.write(package, "cmake/greet.cmake", _RECIPES["sources"])
    # Only position-independent code can go in a shared library.
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write('\n[lib]\ntype = "shared"\n')
    helpers.write(
        package, "include/hello/call.h", "#pragma once\n\nint Call();\n"
    )
    helpers.write(
        package,
        "src/call.cpp",
        '#include "hello/call.h"\n\n#include "greet/greet.h"\n\n'
        "int Call() { return greet::InSource(1) + greet::InHeader(0); }\n",
    )
    _call(package, "InSource", _MAX)
    options = ("--release",) if profile == "release" else ()

    ran = _run(package, *options)

    flags = _flags(_dependency_commands()["greet.cpp"])
    flags = [re.sub("(?<=ignorelist=).*/", "", flag) for flag in flags]
    hardened = [*_HARDENED, *_HARDENED_IN[profile]]
    assert flags[-len(hardened) :] == hardened
    assert "-fPIC" in flags
    if profile == "release":
        assert ran.returncode == 0, ran.stderr
    else:
        assert ran.returncode != 0
        assert re.search(
            r"/source/greet\.cpp:6:\d+: runtime error: signed integer",
            ran.stderr,
        ), ran.stderr

    # Without the preset, the same recipe gives another build.
    _drop_preset(package)
    ran = _run(package, *options)
    assert ran.returncode == 0, ran.stderr
    assert len(_builds()) == 2


def _builds() -> set[str]:
    """Returns the names of the builds in the home."""
    return {path.name for path in (helpers.home() / "build").iterdir()}


@pytest.mark.parametrize("profile", ["debug", "release"])
def test_strict_projects_share_a_build_that_the_others_do_not_get(
    tmp_path: pathlib.Path, profile: str
) -> None:
    _risky_greet(tmp_path, "return value + 1;")
    options = ("--release",) if profile == "release" else ()
    # The same flags for all of them, but for those of the preset.
    settings = (
        "cxx = 23",
        'cxx = 23\nstdlib = "libc++"',
        "[lints]",
        f'[profile.{profile}]\nhardening = "debug"\n\n[lints]',
    )
    packages = {}
    for name in ("first", "second", "deeper/third", "plain", "default"):
        directory = (tmp_path / name).parent
        directory.mkdir(exist_ok=True)
        package = helpers.new_package(
            directory,
            f'greet = {{ git = "{tmp_path / "greet"}", tag = "v1" }}',
            pathlib.Path(name).name,
            preset="strict",
        )
        _replace(package / "sacrist.toml", *settings[:2])
        _replace(package / "sacrist.toml", *settings[2:])
        packages[name] = package
    _drop_preset(packages["plain"])
    _replace(packages["default"] / "sacrist.toml", '"strict"', '"default"')

    built = helpers.sacrist("build", *options, cwd=packages["first"])
    assert "building greet\n" in built.stderr
    for name in ("second", "deeper/third"):
        built = helpers.sacrist("build", *options, cwd=packages[name])
        assert "reusing the build of greet\n" in built.stderr
    assert len(_builds()) == 1

    built = helpers.sacrist("build", *options, cwd=packages["default"])
    assert "building greet\n" in built.stderr
    # That of a package without a preset is the same.
    built = helpers.sacrist("build", *options, cwd=packages["plain"])
    assert "reusing the build of greet\n" in built.stderr
    assert len(_builds()) == 2


def test_another_ignore_list_gives_a_dependency_another_build(
    tmp_path: pathlib.Path,
) -> None:
    _risky_greet(tmp_path, "return value + 1;")
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    _call(package, "InSource", _MAX)
    assert "signed integer overflow" in _run(package).stderr

    # Another version of sacrist, whose list has one entry more.
    other = tmp_path / "other"
    shutil.copytree(
        pathlib.Path(sacrist.__file__).parent,
        other / "sacrist",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    _replace(
        other / "sacrist" / "hardening.py",
        "src:*/include/c++/*\n",
        "src:*/include/c++/*\nsrc:*/greet.cpp\n",
    )
    before = _builds()

    ran = _run(package, env={**os.environ, "PYTHONPATH": str(other)})

    assert ran.returncode == 0, ran.stderr
    assert len(_builds() - before) == 1

    # What the first one built is still what it gets.
    assert "signed integer overflow" in _run(package).stderr
    assert len(_builds()) == 2


# A header with nearly everything that the preset refuses.
_BAD_H = """\
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#define greet_twice(x) x + x;
#define __reserved 1
using namespace std;
static int counter = atoi("1");
static string text = "text";
enum Color { RED, GREEN, BLUE };
typedef unsigned char byte_t;
struct Base { virtual int Size() { return 0; } int size; };
struct Derived : Base { int Size() { return 1; }; char c; long l; };
union Both { int i; float f; };
int Undeclared(int a, int b, int *p, char *s, Color color, double d) {
  int unused;
  int a_copy = d;
  unsigned u = a;
  long wide = p[b];
  short narrow = wide;
  float f = d;
  for (int i = 0; i < u; i++) s[i] = (char)wide;
  if (f == 1.0) { int a = 2; u += a; }
  switch (color) { case RED: u++; case GREEN: break; default: break; }
  switch (color) { case RED: u++; break; }
  { const char *q = (char *)"cast"; u += strlen(q); }
  u += (long)p & 1;
  int array[a];
  memset(array, 0, sizeof(array));
  if (p == 0) printf(s);
  u += 010 + 0b1;
  do { u++; } while (0);;
  return u ? a_copy : narrow, a + b << 1;
}
template <typename T> int Narrow(T value) { int same = value; return same; }
inline Base *Make(int kind) { if (kind) return new Derived; else return NULL; }
namespace greet { std::string Greeting(); }
"""


def test_a_header_that_breaks_the_preset_everywhere_gives_no_warnings(
    tmp_path: pathlib.Path,
) -> None:
    greet = helpers.greet(tmp_path)
    helpers.commit(greet, {"include/greet/greet.h": _BAD_H})
    helpers.git(greet, "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG, preset="strict")
    main = (
        '#include "greet/greet.h"\n\n'
        "int main() { return Narrow(0L) + (Make(0) == nullptr ? 0 : 1); }\n"
    )
    helpers.write_main(package, main)

    for option in ((), ("--release",)):
        built = helpers.sacrist("build", *option, cwd=package)

        assert built.returncode == 0, built.stderr
        assert "warning" not in built.stderr
        assert "greet.h" not in built.stderr

    # As a header of the package, it breaks dozens of the warnings.
    helpers.write(package, "src/own.h", _BAD_H)
    _replace(
        package / "sacrist.toml",
        'preset = "strict"',
        'preset = "strict"\ndeny = false',
    )
    helpers.write_main(package, main.replace("greet/greet.h", "own.h"))
    built = helpers.sacrist("build", cwd=package)
    broken = set(re.findall(r"own\.h:.*\[(-W[^]]*)\]", built.stderr))
    assert len(broken) >= 24, sorted(broken)
