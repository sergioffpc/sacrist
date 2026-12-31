"""End-to-end tests of the profiles, the standard and the standard library."""

import pathlib
import shutil
import subprocess

import helpers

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
    """Returns the objects and the binary below a directory, with their times."""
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


def test_run_without_release_stays_in_the_dev_profile(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[:2] == ["assertions", "unoptimized"]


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
    assert not (package / "build" / "dev").exists()


def test_switching_profiles_recompiles_nothing(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    helpers.sacrist("build", cwd=package)
    helpers.sacrist("build", "--release", cwd=package)
    dev = _outputs(package / "build" / "dev")
    release = _outputs(package / "build" / "release")
    assert len(dev) == 2, dev
    assert len(release) == 2, release

    dev_again = helpers.sacrist("build", cwd=package)
    release_again = helpers.sacrist("build", "--release", cwd=package)

    for again in (dev_again, release_again):
        assert again.returncode == 0, again.stderr
        assert "main.cpp" not in again.stderr
    assert _outputs(package / "build" / "dev") == dev
    assert _outputs(package / "build" / "release") == release


def test_cxx_sets_the_standard_with_gnu_extensions_off(
    tmp_path: pathlib.Path,
) -> None:
    for cxx, cplusplus in ((17, "201703"), (23, "202302")):
        package = _new_package(tmp_path / str(cxx), f"cxx = {cxx}\n")

        ran = helpers.sacrist("run", cwd=package)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout.splitlines()[2:4] == [cplusplus, "strict"]


def test_the_standard_library_is_libstdcxx_by_default(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.splitlines()[4] == "libstdc++"
    binary = (package / "build" / "dev" / "hello").read_bytes()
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
    for profile in ("dev", "release"):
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
        ((), "dev"),
        (("--release",), "release"),
        ((), "dev"),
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
    assert link.resolve(strict=True).is_relative_to(package / "build" / "dev")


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
    assert target.is_relative_to(moved / "build" / "dev")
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
    assert link.resolve(strict=True).is_relative_to(package / "build" / "dev")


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
        "#ifndef HELLO_SRC_GREETING_H_\n"
        "#define HELLO_SRC_GREETING_H_\n"
        "\n"
        "#include <string_view>\n"
        "\n"
        'inline constexpr std::string_view kGreeting = "Hello";\n'
        "\n"
        "#endif  // HELLO_SRC_GREETING_H_\n"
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
