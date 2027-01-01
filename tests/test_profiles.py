"""End-to-end tests of the profiles, the standard and the standard library."""

import pathlib
import shutil
import subprocess

import helpers
import pytest

# Prints what the flags of the profile, the standard and the standard library
# leave visible to a program.
_REPORT_CPP = """\
#include <iostream>

int main() {
#ifdef NDEBUG
  std::cout << "NDEBUG\\n";
#else
  std::cout << "assertions\\n";
#endif
#ifdef __OPTIMIZE__
  std::cout << "optimized\\n";
#else
  std::cout << "unoptimized\\n";
#endif
  std::cout << __cplusplus << "\\n";
#ifdef __STRICT_ANSI__
  std::cout << "strict\\n";
#else
  std::cout << "GNU extensions\\n";
#endif
#if defined(_LIBCPP_VERSION)
  std::cout << "libc++\\n";
#elif defined(__GLIBCXX__)
  std::cout << "libstdc++\\n";
#endif
  return 0;
}
"""


def _new_package(
    tmp_path: pathlib.Path, package_fields: str = ""
) -> pathlib.Path:
    """Creates a package whose binary reports how it was built.

    Args:
        tmp_path: The directory to create the package in.
        package_fields: Lines for the `[package]` table of the manifest, after
            the name.

    Returns:
        The root of the package.
    """
    tmp_path.mkdir(exist_ok=True)
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    _write_manifest(package, package_fields)
    helpers.write_main(package, _REPORT_CPP)
    return package


def _write_manifest(package: pathlib.Path, package_fields: str) -> None:
    """Replaces the manifest of a package."""
    (package / "sacrist.toml").write_text(
        f'[package]\nname = "hello"\n{package_fields}', encoding="utf-8"
    )


def _outputs(directory: pathlib.Path) -> dict[pathlib.Path, int]:
    """Returns the objects and the binary below a directory, with times."""
    return {
        p: p.stat().st_mtime_ns
        for p in directory.rglob("*")
        if p.is_file() and (p.suffix == ".o" or p.name == "hello")
    }


def test_run_release_optimizes_and_defines_ndebug(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    ran = helpers.sacrist("run", "--release", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[:2] == ["NDEBUG", "optimized"]


def test_run_without_release_stays_in_the_debug_profile(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[:2] == ["assertions", "unoptimized"]


@pytest.mark.parametrize("command", ["build", "run"])
def test_without_release_everything_is_written_to_build_debug(
    tmp_path: pathlib.Path, command: str
) -> None:
    package = _new_package(tmp_path)

    done = helpers.sacrist(command, cwd=package)

    assert done.returncode == 0, done.stderr
    assert (package / "build" / "debug" / "hello").is_file()
    assert [p.name for p in (package / "build").iterdir()] == ["debug"]


def test_build_release_puts_an_optimized_binary_in_build_release(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    built = helpers.sacrist("build", "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    binary = package / "build" / "release" / "hello"
    report = subprocess.run(
        [binary], check=False, capture_output=True, text=True
    )
    assert report.stdout.splitlines()[:2] == ["NDEBUG", "optimized"]
    assert not (package / "build" / "debug").exists()


def test_switching_profiles_recompiles_nothing(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    helpers.sacrist("build", cwd=package)
    helpers.sacrist("build", "--release", cwd=package)
    debug = _outputs(package / "build" / "debug")
    release = _outputs(package / "build" / "release")
    assert len(debug) == 2, debug
    assert len(release) == 2, release

    debug_again = helpers.sacrist("build", cwd=package)
    release_again = helpers.sacrist("build", "--release", cwd=package)

    for again in (debug_again, release_again):
        assert again.returncode == 0, again.stderr
        assert "main.cpp" not in again.stderr
    assert _outputs(package / "build" / "debug") == debug
    assert _outputs(package / "build" / "release") == release


def test_cxx_sets_the_standard_with_gnu_extensions_off(
    tmp_path: pathlib.Path,
) -> None:
    for cxx, cplusplus in ((17, "201703"), (23, "202302")):
        package = _new_package(tmp_path / str(cxx), f"cxx = {cxx}\n")

        ran = helpers.sacrist("run", cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout.splitlines()[2:4] == [cplusplus, "strict"]


def test_the_standard_is_cxx23_by_default(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    assert "cxx" not in (package / "sacrist.toml").read_text(encoding="utf-8")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[2:4] == ["202302", "strict"]


def test_the_standard_library_is_libstdcxx_by_default(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[4] == "libstdc++"
    binary = (package / "build" / "debug" / "hello").read_bytes()
    assert b"libstdc++.so" in binary
    assert b"libc++.so" not in binary


def test_stdlib_libcxx_builds_and_links_with_libcxx(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, 'stdlib = "libc++"\n')

    for profile_args in ((), ("--release",)):
        ran = helpers.sacrist("run", *profile_args, cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout.splitlines()[4] == "libc++"
    for profile in ("debug", "release"):
        binary = (package / "build" / profile / "hello").read_bytes()
        assert b"libc++.so" in binary
        assert b"libstdc++.so" not in binary


def test_stdlib_libstdcxx_can_be_named(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path, 'stdlib = "libstdc++"\n')

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[4] == "libstdc++"


def test_a_change_of_cxx_takes_effect_on_the_next_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "cxx = 17\n")
    first = helpers.sacrist("run", cwd=package)
    assert first.stdout.splitlines()[2] == "201703", first.stderr

    _write_manifest(package, "cxx = 20\n")
    second = helpers.sacrist("run", cwd=package)

    assert second.returncode == 0, second.stderr
    assert second.stdout.splitlines()[2] == "202002"


def test_a_change_of_stdlib_takes_effect_on_the_next_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    first = helpers.sacrist("run", cwd=package)
    assert first.stdout.splitlines()[4] == "libstdc++", first.stderr

    _write_manifest(package, 'stdlib = "libc++"\n')
    second = helpers.sacrist("run", cwd=package)
    _write_manifest(package, "")
    third = helpers.sacrist("run", cwd=package)

    assert second.returncode == 0, second.stderr
    assert second.stdout.splitlines()[4] == "libc++"
    assert third.returncode == 0, third.stderr
    assert third.stdout.splitlines()[4] == "libstdc++"


def test_an_unknown_standard_is_refused(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path, "cxx = 21\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert "cxx" in built.stderr and "21" in built.stderr
    assert "Traceback" not in built.stderr
    assert not (package / "build").exists()


def test_an_unknown_standard_library_is_refused(tmp_path: pathlib.Path) -> None:
    for value in ('"msvc"', "3"):
        package = _new_package(
            tmp_path / value.strip('"'), f"stdlib = {value}\n"
        )

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode == 1
        assert "sacrist.toml" in built.stderr
        assert "stdlib" in built.stderr
        assert "libc++" in built.stderr and "libstdc++" in built.stderr
        assert "Traceback" not in built.stderr
        assert not (package / "build").exists()


def test_each_build_links_compile_commands_to_the_last_profile_built(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    link = package / "compile_commands.json"

    for profile_args, profile in (
        ((), "debug"),
        (("--release",), "release"),
        ((), "debug"),
    ):
        built = helpers.sacrist("build", *profile_args, cwd=package)

        assert built.returncode == 0, built.stderr
        assert link.is_symlink()
        target = link.resolve(strict=True)
        assert target.is_relative_to(package / "build" / profile)
        assert str(package / "src" / "main.cpp") in target.read_text()


def test_compile_commands_is_linked_even_when_the_code_does_not_compile(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write_main(package, "int main() { return undeclared_name; }\n")

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode != 0
    link = package / "compile_commands.json"
    assert link.is_symlink()
    assert link.resolve(strict=True).is_relative_to(package / "build" / "debug")


def test_a_build_after_a_move_links_the_commands_of_the_new_root(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.sacrist("build", cwd=package)
    moved = package.rename(tmp_path / "moved")

    built = helpers.sacrist("build", cwd=moved)

    assert built.returncode == 0, built.stderr
    link = moved / "compile_commands.json"
    assert link.is_symlink()
    target = link.resolve(strict=True)
    assert target.is_relative_to(moved / "build" / "debug")
    commands = target.read_text()
    assert str(moved / "src" / "main.cpp") in commands
    assert str(package) not in commands


def test_a_compile_commands_link_of_the_user_is_left_alone(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text("[]\n")
    dangling = tmp_path / "missing.json"
    own = package / "compile_commands.json"

    for target in (elsewhere, dangling):
        own.unlink(missing_ok=True)
        own.symlink_to(target)

        ran = helpers.sacrist("run", cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert "compile_commands.json" in ran.stderr
        assert "warning" in ran.stderr
        assert own.is_symlink()
        assert own.readlink() == target
    assert elsewhere.read_text() == "[]\n"


def test_a_link_that_dangles_into_the_build_directory_is_replaced(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.sacrist("build", "--release", cwd=package)
    shutil.rmtree(package / "build")
    link = package / "compile_commands.json"
    assert link.is_symlink() and not link.exists()

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 0, built.stderr
    assert "warning" not in built.stderr
    assert link.resolve(strict=True).is_relative_to(package / "build" / "debug")


def test_a_standard_that_is_not_an_integer_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    for number, value in enumerate(("20.0", "true", '"20"')):
        package = _new_package(tmp_path / str(number), f"cxx = {value}\n")

        built = helpers.sacrist("build", cwd=package)

        assert built.returncode == 1
        assert "sacrist.toml" in built.stderr
        assert "cxx" in built.stderr
        assert "CMake" not in built.stderr
        assert "Traceback" not in built.stderr
        assert not (package / "build").exists()


def test_a_compile_commands_file_of_the_user_is_left_alone(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    own = package / "compile_commands.json"
    own.write_text("[]\n")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert "compile_commands.json" in ran.stderr
    assert not own.is_symlink()
    assert own.read_text() == "[]\n"


def test_new_ignores_the_compile_commands_link(tmp_path: pathlib.Path) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)

    ignored = (tmp_path / "hello" / ".gitignore").read_text().splitlines()

    assert "/compile_commands.json" in ignored


def test_clangd_uses_the_flags_of_the_build_and_finds_the_headers(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, 'cxx = 23\nstdlib = "libc++"\n')
    (package / "src" / "greeting.h").write_text(
        "#pragma once\n"
        "\n"
        "#include <string_view>\n"
        "\n"
        'inline constexpr std::string_view kGreeting = "Hello";\n'
    )
    # Only compiles with the standard and the standard library of the
    # manifest, which clangd can only know from compile_commands.json.
    helpers.write_main(
        package,
        "#include <iostream>\n"
        "#include <utility>\n"
        "\n"
        '#include "greeting.h"\n'
        "\n"
        "#ifndef _LIBCPP_VERSION\n"
        '#error "not libc++"\n'
        "#endif\n"
        "\n"
        "int main() {\n"
        "  if (kGreeting.empty()) {\n"
        "    std::unreachable();\n"
        "  }\n"
        '  std::cout << kGreeting << "\\n";\n'
        "  return 0;\n"
        "}\n",
    )
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr

    def check() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["clangd", "--check=src/main.cpp"],
            cwd=package,
            check=False,
            capture_output=True,
            text=True,
        )

    with_link = check()
    (package / "compile_commands.json").unlink()
    without_link = check()

    assert with_link.returncode == 0, with_link.stderr
    assert "All checks completed, 0 errors" in with_link.stderr
    # Without the link the same check fails: it is the link that clangd uses.
    assert without_link.returncode != 0, without_link.stderr


def _write(package: pathlib.Path, path: str, content: str) -> None:
    """Writes a file of a package, given its path from the root."""
    file = package / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


# A C source of the library that reports the flags of the profile it got.
_FLAGS_C = """\
int HasNdebug(void) {
#ifdef NDEBUG
  return 1;
#else
  return 0;
#endif
}

int IsOptimized(void) {
#ifdef __OPTIMIZE__
  return 1;
#else
  return 0;
#endif
}
"""

_FLAGS_MAIN = """\
#include <iostream>

extern "C" {
int HasNdebug(void);
int IsOptimized(void);
}

int main() {
  std::cout << (HasNdebug() ? "NDEBUG" : "assertions") << "\\n";
  std::cout << (IsOptimized() ? "optimized" : "unoptimized") << "\\n";
#if defined(_LIBCPP_VERSION)
  std::cout << "libc++\\n";
#elif defined(__GLIBCXX__)
  std::cout << "libstdc++\\n";
#endif
  return 0;
}
"""


def _c_package(
    tmp_path: pathlib.Path, package_fields: str = ""
) -> pathlib.Path:
    """Creates a package whose binary reports the flags of its C source.

    Returns:
        Its root.
    """
    package = _new_package(tmp_path, package_fields)
    _write(package, "src/flags.c", _FLAGS_C)
    helpers.write_main(package, _FLAGS_MAIN)
    return package


def test_a_c_source_gets_the_flags_of_the_profile(
    tmp_path: pathlib.Path,
) -> None:
    package = _c_package(tmp_path)

    debug = helpers.sacrist("run", cwd=package)
    release = helpers.sacrist("run", "--release", cwd=package)

    assert debug.returncode == 0, debug.stderr
    assert debug.stdout.splitlines() == [
        "assertions",
        "unoptimized",
        "libstdc++",
    ]
    assert release.returncode == 0, release.stderr
    assert release.stdout.splitlines() == ["NDEBUG", "optimized", "libstdc++"]
    for ran in (debug, release):
        assert "warning" not in ran.stderr
        assert "stdlib" not in ran.stderr
    assert (package / "build" / "debug" / "libhello.a").is_file()
    assert (package / "build" / "release" / "libhello.a").is_file()


def test_a_c_source_builds_with_libcxx_and_no_warning(
    tmp_path: pathlib.Path,
) -> None:
    package = _c_package(tmp_path, 'stdlib = "libc++"\n')

    debug = helpers.sacrist("run", cwd=package)
    release = helpers.sacrist("run", "--release", cwd=package)

    assert debug.returncode == 0, debug.stderr
    assert debug.stdout.splitlines() == ["assertions", "unoptimized", "libc++"]
    assert release.returncode == 0, release.stderr
    assert release.stdout.splitlines() == ["NDEBUG", "optimized", "libc++"]
    for ran in (debug, release):
        assert "warning" not in ran.stderr
        assert "stdlib" not in ran.stderr


def test_a_shared_library_is_linked_with_the_standard_library_of_the_manifest(
    tmp_path: pathlib.Path,
) -> None:
    for stdlib, other in (("libc++", "libstdc++"), ("libstdc++", "libc++")):
        package = _new_package(tmp_path / stdlib)
        (package / "sacrist.toml").write_text(
            f'[package]\nname = "hello"\nstdlib = "{stdlib}"\n\n'
            '[lib]\ntype = "shared"\n',
            encoding="utf-8",
        )
        _write(
            package,
            "include/hello/greeting.h",
            "#pragma once\n\n#include <string>\n\nstd::string Greeting();\n",
        )
        _write(
            package,
            "src/greeting.cc",
            '#include "hello/greeting.h"\n'
            "\n"
            "#include <string>\n"
            "\n"
            'std::string Greeting() { return std::string("Hello"); }\n',
        )
        helpers.write_main(
            package,
            "#include <iostream>\n"
            "\n"
            '#include "hello/greeting.h"\n'
            "\n"
            'int main() { std::cout << Greeting() << "\\n"; }\n',
        )

        for profile_args, profile in (
            ((), "debug"),
            (("--release",), "release"),
        ):
            ran = helpers.sacrist("run", *profile_args, cwd=package)

            assert ran.returncode == 0, ran.stderr
            assert ran.stdout == "Hello\n"
            library = package / "build" / profile / "libhello.so"
            needed = library.read_bytes()
            assert f"{stdlib}.so".encode() in needed
            assert f"{other}.so".encode() not in needed


def test_run_release_of_a_library_alone_says_there_is_no_binary(
    tmp_path: pathlib.Path,
) -> None:
    package = _c_package(tmp_path)
    (package / "src" / "main.cpp").unlink()

    debug = helpers.sacrist("run", cwd=package)
    release = helpers.sacrist("run", "--release", cwd=package)

    assert debug.returncode == 1
    assert "no binary" in debug.stderr
    assert release.returncode == 1
    assert release.stderr.splitlines()[-1] == debug.stderr.splitlines()[-1]
    assert "Traceback" not in release.stderr
    assert (package / "build" / "release" / "libhello.a").is_file()


def test_a_release_build_removes_the_binary_that_is_no_longer_produced(
    tmp_path: pathlib.Path,
) -> None:
    package = _c_package(tmp_path)
    helpers.sacrist("build", cwd=package)
    helpers.sacrist("build", "--release", cwd=package)
    (package / "src" / "main.cpp").unlink()

    built = helpers.sacrist("build", "--release", cwd=package)

    assert built.returncode == 0, built.stderr
    assert not (package / "build" / "release" / "hello").exists()
    assert (package / "build" / "release" / "libhello.a").is_file()
    # The other profile is not touched until it is built again.
    assert (package / "build" / "debug" / "hello").is_file()


def test_file_macro_is_relative_to_the_root_in_release(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write_main(
        package,
        "#include <iostream>\n"
        "\n"
        'int main() { std::cout << __FILE__ << "\\n"; }\n',
    )

    ran = helpers.sacrist("run", "--release", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "src/main.cpp\n"


def test_clangd_finds_the_public_headers_of_the_library(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    _write(
        package,
        "include/hello/greeting.h",
        "#pragma once\n\nconst char* Greeting();\n",
    )
    _write(
        package,
        "src/greeting.cc",
        '#include "hello/greeting.h"\n'
        "\n"
        'const char* Greeting() { return "Hello"; }\n',
    )
    helpers.write_main(
        package,
        "#include <iostream>\n"
        "\n"
        '#include "hello/greeting.h"\n'
        "\n"
        'int main() { std::cout << Greeting() << "\\n"; }\n',
    )
    built = helpers.sacrist("build", "--release", cwd=package)
    assert built.returncode == 0, built.stderr

    def check(source: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["clangd", f"--check={source}"],
            cwd=package,
            check=False,
            capture_output=True,
            text=True,
        )

    sources = ("src/main.cpp", "src/greeting.cc")
    with_link = [check(source) for source in sources]
    (package / "compile_commands.json").unlink()
    without_link = [check(source) for source in sources]

    for checked in with_link:
        assert checked.returncode == 0, checked.stderr
        assert "All checks completed, 0 errors" in checked.stderr
    # Without the link clangd does not know of include/, and the same checks
    # fail on the header.
    for checked in without_link:
        assert checked.returncode != 0, checked.stderr
        assert "hello/greeting.h" in checked.stderr
