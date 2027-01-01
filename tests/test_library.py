"""End-to-end tests of a package with a library."""

import os
import pathlib
import shutil
import subprocess

import helpers

_GREETING_H = """\
#pragma once

#include <string>

namespace hello {

std::string Greeting();

}  // namespace hello

"""

_GREETING_CC = """\
#include "hello/greeting.h"

namespace hello {

std::string Greeting() { return "Hello from the library!"; }

}  // namespace hello
"""

_GREETING_MAIN = """\
#include <iostream>

#include "hello/greeting.h"

int main() {
  std::cout << hello::Greeting() << "\\n";
  return 0;
}
"""

# A registry of names, and a main that prints whatever is in it.
_REGISTRY_H = """\
#pragma once

#include <string>
#include <vector>

namespace hello {

std::vector<std::string>& Registry();

struct Registration {
  explicit Registration(const std::string& name) { Registry().push_back(name); }
};

}  // namespace hello

"""

_REGISTRY_CC = """\
#include "hello/registry.h"

namespace hello {

std::vector<std::string>& Registry() {
  static auto* const registry = new std::vector<std::string>;
  return *registry;
}

}  // namespace hello
"""

_REGISTRY_MAIN = """\
#include <iostream>

#include "hello/registry.h"

int main() {
  for (const std::string& name : hello::Registry()) {
    std::cout << name << "\\n";
  }
  return 0;
}
"""


def _new_package(
    tmp_path: pathlib.Path, name: str = "hello", warnings: str = ""
) -> pathlib.Path:
    """Creates a package with `sacrist new`.

    Args:
        tmp_path: The directory to create the package in.
        name: The name of the package.
        warnings: The value of `warnings` in `[lints]`, on top of the strict
            preset that `sacrist new` writes. Nothing by default.

    Returns:
        The root of the package.
    """
    created = helpers.sacrist("new", name, cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / name
    if warnings:
        manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
        # The `[lints]` table is the last one that `sacrist new` writes.
        assert manifest.endswith('[lints]\npreset = "strict"\n'), manifest
        with (package / "sacrist.toml").open("a", encoding="utf-8") as file:
            file.write(f"warnings = {warnings}\n")
    return package


def _write(package: pathlib.Path, path: str, content: str) -> None:
    """Writes a file of a package, given its path from the root."""
    file = package / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


# A source that registers itself does so in the constructor of a global,
# which the strict preset refuses: a package with one switches that off.
_REGISTERING = '["no-global-constructors"]'


def _registering_source(name: str) -> str:
    """Returns a source that only adds a name to the registry."""
    return (
        '#include "hello/registry.h"\n'
        "\n"
        "namespace {\n"
        "\n"
        f'const hello::Registration kRegistration("{name}");\n'
        "\n"
        "}  // namespace\n"
    )


def _built(package: pathlib.Path, name: str) -> list[pathlib.Path]:
    """Returns the files with a name anywhere in the build directory."""
    return [p for p in (package / "build").rglob(name) if p.is_file()]


def test_main_uses_the_public_headers_and_the_code_in_src(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    helpers.write_main(package, _GREETING_MAIN)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello from the library!\n"


def test_sources_in_subdirectories_use_the_private_headers_in_src(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(
        package,
        "src/words.h",
        '#pragma once\n\ninline constexpr char kWord[] = "private";\n',
    )
    _write(
        package,
        "src/text/greeting.cpp",
        '#include "hello/greeting.h"\n'
        "\n"
        '#include "words.h"\n'
        "\n"
        "namespace hello {\n"
        "\n"
        "std::string Greeting() { return kWord; }\n"
        "\n"
        "}  // namespace hello\n",
    )
    helpers.write_main(package, _GREETING_MAIN)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "private\n"


def test_the_library_is_static_by_default(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    helpers.write_main(package, _GREETING_MAIN)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert len(_built(package, "libhello.a")) == 1
    assert _built(package, "libhello.so") == []


def test_the_library_is_shared_when_the_manifest_says_so(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write('\n[lib]\ntype = "shared"\n')
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    helpers.write_main(package, _GREETING_MAIN)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello from the library!\n"
    assert len(_built(package, "libhello.so")) == 1
    assert _built(package, "libhello.a") == []
    needed = subprocess.run(
        ["readelf", "--dynamic", package / "build" / "debug" / "hello"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert "libhello.so" in needed


def test_the_code_of_a_static_library_is_position_independent(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    # Code that is not position-independent reaches a global like this one
    # directly, and the linker refuses that in a shared object.
    _write(
        package,
        "src/counter.cpp",
        "extern int counter;\n"
        "int NextCount();\n"
        "\n"
        "int counter = 0;\n"
        "\n"
        "int NextCount() { return ++counter; }\n",
    )
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    (archive,) = _built(package, "libhello.a")

    linked = subprocess.run(
        [
            "clang++",
            "-shared",
            "-fuse-ld=lld",
            "-Wl,--whole-archive",
            archive,
            "-Wl,--no-whole-archive",
            "-o",
            tmp_path / "libcounter.so",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert linked.returncode == 0, linked.stderr


def test_headers_alone_build_and_the_first_source_needs_no_manifest_change(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
    _write(
        package,
        "include/hello/answer.h",
        "#pragma once\n"
        "\n"
        "namespace hello {\n"
        "\n"
        "inline int Answer() { return 42; }\n"
        "int Question();\n"
        "\n"
        "}  // namespace hello\n",
    )
    helpers.write_main(
        package,
        '#include "hello/answer.h"\n\nint main() { return hello::Answer(); }\n',
    )

    header_only = helpers.sacrist("run", cwd=package)

    assert header_only.returncode == 42, header_only.stderr
    assert _built(package, "libhello.a") == []

    _write(
        package,
        "src/question.cpp",
        '#include "hello/answer.h"\n'
        "\n"
        "namespace hello {\n"
        "\n"
        "int Question() { return 7; }\n"
        "\n"
        "}  // namespace hello\n",
    )
    helpers.write_main(
        package,
        '#include "hello/answer.h"\n'
        "\n"
        "int main() { return hello::Question(); }\n",
    )

    with_source = helpers.sacrist("run", cwd=package)

    assert with_source.returncode == 7, with_source.stderr
    assert len(_built(package, "libhello.a")) == 1
    assert (package / "sacrist.toml").read_text(encoding="utf-8") == manifest


def test_whole_archive_keeps_a_source_that_only_registers_itself(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, warnings=_REGISTERING)
    _write(package, "include/hello/registry.h", _REGISTRY_H)
    _write(package, "src/registry.cpp", _REGISTRY_CC)
    _write(package, "src/plugin.cpp", _registering_source("plugin"))
    helpers.write_main(package, _REGISTRY_MAIN)

    dropped = helpers.sacrist("run", cwd=package)

    assert dropped.returncode == 0, dropped.stderr
    assert dropped.stdout == ""

    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write("\n[lib]\nwhole-archive = true\n")

    kept = helpers.sacrist("run", cwd=package)

    assert kept.returncode == 0, kept.stderr
    assert kept.stdout == "plugin\n"


def test_tests_and_the_binaries_in_src_bin_stay_out_of_the_library(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, warnings=_REGISTERING)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write("\n[lib]\nwhole-archive = true\n")
    _write(package, "include/hello/registry.h", _REGISTRY_H)
    _write(package, "src/registry.cpp", _REGISTRY_CC)
    _write(package, "src/plugin.cpp", _registering_source("plugin"))
    # With the whole archive in the binary, each of these would show: the
    # tests in the output, and the second main as a duplicate symbol.
    _write(package, "src/plugin_test.cpp", _registering_source("test"))
    _write(package, "src/deep/other_test.cpp", _registering_source("deep"))
    _write(package, "src/bin/tool.cpp", "int main() { return 3; }\n")
    _write(package, "src/bin/big/main.cpp", "int main() { return 4; }\n")
    _write(package, "src/bin/big/part.cpp", _registering_source("part"))
    helpers.write_main(package, _REGISTRY_MAIN)

    ran = helpers.sacrist("run", "--bin", "hello", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "plugin\n"


def test_cpp_cc_cxx_and_c_sources_are_found(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/one.cpp", "int One();\n\nint One() { return 1; }\n")
    _write(package, "src/two.cc", "int Two();\n\nint Two() { return 2; }\n")
    _write(
        package,
        "src/deep/four.cxx",
        "int Four();\n\nint Four() { return 4; }\n",
    )
    # `new` is an identifier in C only, so this proves a C compiler ran.
    _write(
        package,
        "src/eight.c",
        "int Eight(void);\n"
        "\n"
        "int Eight(void) {\n"
        "  int new = 8;\n"
        "  return new;\n"
        "}\n",
    )
    helpers.write_main(
        package,
        "int One();\n"
        "int Two();\n"
        "int Four();\n"
        'extern "C" int Eight(void);\n'
        "\n"
        "int main() { return One() + Two() + Four() + Eight(); }\n",
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 15, ran.stderr


def test_a_cppm_source_is_refused_because_modules_are_not_supported(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/shapes.cppm", "export module shapes;\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "src/shapes.cppm" in built.stderr
    assert "modules are not supported" in built.stderr
    assert "Traceback" not in built.stderr


def test_a_public_header_outside_the_package_directory_gives_a_warning(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "my-project")
    _write(package, "include/my_project/right.h", "// In its place.\n")
    _write(package, "include/stray.h", "// Not in its place.\n")
    _write(package, "include/my-project/hyphen.h", "// Not in its place.\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    warnings = [line for line in built.stderr.splitlines() if "warning" in line]
    assert len(warnings) == 2, built.stderr
    assert "include/my-project/hyphen.h" in warnings[0]
    assert "include/stray.h" in warnings[1]
    for warning in warnings:
        assert warning.startswith("warning: ")
        assert "include/my_project/" in warning


def test_public_headers_in_the_package_directory_give_no_warning(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    helpers.write_main(package, _GREETING_MAIN)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning" not in built.stderr


def test_a_source_added_after_a_build_is_picked_up(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, warnings=_REGISTERING)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write("\n[lib]\nwhole-archive = true\n")
    _write(package, "include/hello/registry.h", _REGISTRY_H)
    _write(package, "src/registry.cpp", _REGISTRY_CC)
    _write(package, "src/first.cpp", _registering_source("first"))
    helpers.write_main(package, _REGISTRY_MAIN)
    before = helpers.sacrist("run", cwd=package)
    assert before.stdout == "first\n", before.stderr

    _write(package, "src/second.cpp", _registering_source("second"))
    after = helpers.sacrist("run", cwd=package)

    assert after.returncode == 0, after.stderr
    assert sorted(after.stdout.splitlines()) == ["first", "second"]


def test_a_source_removed_after_a_build_is_picked_up(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, warnings=_REGISTERING)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write("\n[lib]\nwhole-archive = true\n")
    _write(package, "include/hello/registry.h", _REGISTRY_H)
    _write(package, "src/registry.cpp", _REGISTRY_CC)
    _write(package, "src/first.cpp", _registering_source("first"))
    _write(package, "src/second.cpp", _registering_source("second"))
    helpers.write_main(package, _REGISTRY_MAIN)
    before = helpers.sacrist("run", cwd=package)
    assert sorted(before.stdout.splitlines()) == ["first", "second"]

    (package / "src" / "second.cpp").unlink()
    after = helpers.sacrist("run", cwd=package)

    assert after.returncode == 0, after.stderr
    assert after.stdout == "first\n"


def test_a_package_can_be_a_library_alone(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)

    built = helpers.sacrist("build", cwd=package)
    ran = helpers.sacrist("run", cwd=package)

    assert built.returncode == 0, built.stderr
    assert len(_built(package, "libhello.a")) == 1
    assert ran.returncode == 1
    assert "no binary" in ran.stderr
    assert "Traceback" not in ran.stderr


def test_a_library_type_that_does_not_exist_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write('\n[lib]\ntype = "dynamic"\n')

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert '"static"' in built.stderr and '"shared"' in built.stderr
    assert "Traceback" not in built.stderr


def test_main_uses_a_private_header_that_includes_another_from_src(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(
        package,
        "src/numbers/seven.h",
        "#pragma once\n\ninline constexpr int kSeven = 7;\n",
    )
    # A header only finds this path if `src/` is searched: it is not next to
    # the header itself.
    _write(
        package,
        "src/sums/fourteen.h",
        "#pragma once\n"
        "\n"
        '#include "numbers/seven.h"\n'
        "\n"
        "inline constexpr int kFourteen = kSeven + kSeven;\n",
    )
    helpers.write_main(
        package,
        '#include "sums/fourteen.h"\n\nint main() { return kFourteen; }\n',
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 14, ran.stderr


def test_a_shared_library_is_linked_with_lld(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write('\n[lib]\ntype = "shared"\n')
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    (shared,) = _built(package, "libhello.so")

    # A linker leaves its name in the comment section of what it links.
    comment = subprocess.run(
        ["readelf", "--string-dump=.comment", shared],
        check=True,
        capture_output=True,
        text=True,
    ).stdout

    assert "LLD" in comment


def test_whole_archive_changes_nothing_in_a_shared_library(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, warnings=_REGISTERING)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write('\n[lib]\ntype = "shared"\nwhole-archive = true\n')
    _write(package, "include/hello/registry.h", _REGISTRY_H)
    _write(package, "src/registry.cpp", _REGISTRY_CC)
    _write(package, "src/plugin.cpp", _registering_source("plugin"))
    helpers.write_main(package, _REGISTRY_MAIN)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "plugin\n"


def _outputs(package: pathlib.Path) -> set[str]:
    """Returns the names of the files in the output directory of a package."""
    return {
        p.name for p in (package / "build" / "debug").iterdir() if p.is_file()
    }


def test_the_library_of_the_other_type_does_not_stay_after_a_change_of_type(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    manifest = (package / "sacrist.toml").read_text(encoding="utf-8")
    _write(package, "include/hello/greeting.h", _GREETING_H)
    _write(package, "src/greeting.cpp", _GREETING_CC)
    helpers.write_main(package, _GREETING_MAIN)
    helpers.sacrist("build", cwd=package)
    assert _outputs(package) == {"hello", "libhello.a"}

    _write(package, "sacrist.toml", manifest + '\n[lib]\ntype = "shared"\n')
    shared = helpers.sacrist("build", cwd=package)

    assert shared.returncode == 0, shared.stderr
    assert _outputs(package) == {"hello", "libhello.so"}

    _write(package, "sacrist.toml", manifest)
    static = helpers.sacrist("build", cwd=package)

    assert static.returncode == 0, static.stderr
    assert _outputs(package) == {"hello", "libhello.a"}


def test_the_library_does_not_stay_after_its_last_source_is_removed(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/one.cpp", "int One();\n\nint One() { return 1; }\n")
    helpers.sacrist("build", cwd=package)
    assert _outputs(package) == {"hello", "libhello.a"}

    (package / "src" / "one.cpp").unlink()
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _outputs(package) == {"hello"}


def test_the_binary_does_not_stay_after_main_is_removed(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(package, "src/one.cpp", "int One();\n\nint One() { return 1; }\n")
    helpers.sacrist("build", cwd=package)
    assert _outputs(package) == {"hello", "libhello.a"}

    (package / "src" / "main.cpp").unlink()
    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert _outputs(package) == {"libhello.a"}


def test_a_source_with_a_name_that_cmake_cannot_carry_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    cases = (
        ("c;d.cpp", "';'"),
        ("n\\o.cpp", "'\\'"),
        ("$<q>.cpp", "'$'"),
        ("a|b.cpp", "'|'"),
    )
    for index, (name, unsupported) in enumerate(cases):
        package = _new_package(tmp_path, f"hello{index}")
        _write(
            package, f"src/{name}", "int One();\n\nint One() { return 1; }\n"
        )

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode == 1
        assert f"src/{name}" in built.stderr
        assert f"cannot have {unsupported}" in built.stderr
        assert "CMake" not in built.stderr
        assert "Traceback" not in built.stderr


def test_sources_with_other_unusual_names_are_built(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    names = ('a "b".cpp', "a#b.cpp", "a<b>.cpp", "é.cpp")
    for index, name in enumerate(names):
        _write(
            package,
            f"src/{name}",
            f"int F{index}();\n\nint F{index}() {{ return {index}; }}\n",
        )
    helpers.write_main(
        package,
        "int F0();\n"
        "int F1();\n"
        "int F2();\n"
        "int F3();\n"
        "\n"
        "int main() { return F0() + F1() + F2() + F3(); }\n",
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 6, ran.stderr


def test_an_include_directory_with_no_files_is_nothing_to_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "src" / "main.cpp").unlink()
    (package / "include" / "hello").mkdir(parents=True)

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "nothing to build" in built.stderr
    assert "Traceback" not in built.stderr


def test_whole_archive_changes_nothing_in_a_header_only_library(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write("\n[lib]\nwhole-archive = true\n")
    _write(package, "include/hello/greeting.h", "// No declarations.\n")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_the_lints_apply_to_the_sources_of_the_library(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    # Without the preset that `sacrist new` writes: the warnings of a
    # package that sets none.
    _write(package, "sacrist.toml", '[package]\nname = "hello"\n')
    # The unused variable is reported by the `all` warnings, and the unused
    # parameter by the `extra` ones. Clang reports neither by default.
    _write(
        package,
        "src/twice.cpp",
        "int Twice(int value, int unused_parameter) {\n"
        "  int unused_variable = 0;\n"
        "  return 2 * value;\n"
        "}\n",
    )
    _write(
        package,
        "src/thrice.c",
        "int Thrice(int value) {\n"
        "  int unused_variable = 0;\n"
        "  return 3 * value;\n"
        "}\n",
    )

    warned = helpers.sacrist("build", cwd=package)

    assert warned.returncode == 0, warned.stderr
    assert "twice.cpp:1" in warned.stderr
    assert "[-Wunused-parameter]" in warned.stderr
    assert "twice.cpp:2" in warned.stderr
    assert "thrice.c:2" in warned.stderr
    assert warned.stderr.count("[-Wunused-variable]") == 2

    with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
        manifest.write("\n[lints]\ndeny = true\n")
    (package / "src" / "thrice.c").unlink()

    denied = helpers.sacrist("build", cwd=package)

    assert denied.returncode != 0
    assert "twice.cpp:2" in denied.stderr
    assert "[-Werror,-Wunused-variable]" in denied.stderr


def _recording_c_compiler(tmp_path: pathlib.Path, log: pathlib.Path) -> str:
    """Returns the path of a Clang that logs its arguments on each run."""
    script = tmp_path / "recording-clang"
    script.write_text(
        f'#!/bin/sh\necho "$@" >> "{log}"\nexec {shutil.which("clang")} "$@"\n',
        encoding="utf-8",
    )
    script.chmod(0o755)
    return str(script)


def _c_package(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates a package whose binary returns a number from a C source.

    Returns:
        Its root.
    """
    package = _new_package(tmp_path)
    _write(
        package,
        "src/eight.c",
        "int Eight(void);\n\nint Eight(void) { return 8; }\n",
    )
    helpers.write_main(
        package,
        'extern "C" int Eight(void);\n\nint main() { return Eight(); }\n',
    )
    return package


def test_cc_chooses_the_compiler_of_a_c_source(tmp_path: pathlib.Path) -> None:
    package = _c_package(tmp_path)
    log = tmp_path / "compiler.log"
    env = os.environ | {"CC": _recording_c_compiler(tmp_path, log)}

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 8, ran.stderr
    compiled = log.read_text(encoding="utf-8")
    assert "eight.c" in compiled
    assert "main.cpp" not in compiled


def test_cc_chooses_the_compiler_of_a_package_that_is_already_built(
    tmp_path: pathlib.Path,
) -> None:
    package = _c_package(tmp_path)
    log = tmp_path / "compiler.log"
    env = {k: v for k, v in os.environ.items() if k != "CC"}
    built = helpers.sacrist("run", cwd=package, env=env)
    assert built.returncode == 8, built.stderr

    chosen = env | {"CC": _recording_c_compiler(tmp_path, log)}
    ran = helpers.sacrist("run", cwd=package, env=chosen)

    assert ran.returncode == 8, ran.stderr
    assert "eight.c" in log.read_text(encoding="utf-8")
    assert _outputs(package) == {"hello", "libhello.a"}


def test_without_cc_a_c_source_is_built_by_the_clang_beside_the_cxx(
    tmp_path: pathlib.Path,
) -> None:
    package = _c_package(tmp_path)
    log = tmp_path / "compiler.log"
    # The only `clang` to find is the one in the directory of the C++
    # compiler: `PATH` has none.
    compilers = tmp_path / "compilers"
    compilers.mkdir()
    (compilers / "clang++").symlink_to(str(shutil.which("clang++")))
    pathlib.Path(_recording_c_compiler(tmp_path, log)).rename(
        compilers / "clang"
    )
    tools = tmp_path / "tools"
    tools.mkdir()
    for tool in ("cmake", "ninja"):
        (tools / tool).symlink_to(str(shutil.which(tool)))
    env = {k: v for k, v in os.environ.items() if k != "CC"} | {
        "CXX": str(compilers / "clang++"),
        "PATH": str(tools),
    }

    ran = helpers.sacrist("run", cwd=package, env=env)

    assert ran.returncode == 8, ran.stderr
    assert "eight.c" in log.read_text(encoding="utf-8")
