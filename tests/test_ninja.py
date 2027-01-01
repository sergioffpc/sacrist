"""End-to-end tests of what Ninja could refuse, or no longer read."""

import pathlib
import re
import subprocess

import helpers
import pytest

# The names that the Ninja generator of CMake gives to rules of its own, in
# any version that sacrist supports.
_NAMES = ("all", "clean", "edit_cache", "help", "rebuild_cache")

# Others that CMake and Ninja know, but that never failed.
_OTHER_NAMES = (
    *("CMakeFiles", "Makefile", "bench", "build", "codegen", "debug"),
    *("default", "install", "package", "phony", "test", "tests"),
)

_UP_TO_DATE = "ninja: no work to do.\n"


def _main(text: str) -> str:
    """Returns the source of a program that prints a line of text."""
    return (
        "#include <iostream>\n"
        "\n"
        "int main() {\n"
        f'  std::cout << "{text}\\n";\n'
        "  return 0;\n"
        "}\n"
    )


def _new_package(tmp_path: pathlib.Path, name: str = "hello") -> pathlib.Path:
    """Writes a package with one source, a binary that says its name.

    Returns:
        Its root.
    """
    package = tmp_path / name
    manifest = f'[package]\nname = "{name}"\nversion = "0.1.0"\n'
    helpers.write(package, "sacrist.toml", f'{manifest}edition = "2027"\n')
    helpers.write(package, "src/main.cpp", _main(f"binary {name}"))
    return package


def _sacrist(
    package: pathlib.Path, *args: str
) -> subprocess.CompletedProcess[str]:
    """Runs sacrist in a package, which must succeed.

    Returns:
        The finished process.
    """
    finished = helpers.sacrist(*args, cwd=package)
    assert finished.returncode == 0, finished.stderr
    return finished


def _linked(stderr: str) -> set[str]:
    """Returns the paths of the executables that a build linked."""
    return set(re.findall(r" Linking CXX executable (.*)", stderr))


@pytest.mark.parametrize("name", _NAMES)
def test_a_package_may_have_a_name_that_ninja_uses(
    tmp_path: pathlib.Path, name: str
) -> None:
    created = helpers.sacrist("new", name, cwd=tmp_path)
    assert created.returncode == 0, created.stderr

    assert _sacrist(tmp_path / name, "run").stdout == "Hello, world!\n"


def test_every_command_works_in_a_package_with_a_name_that_ninja_uses(
    tmp_path: pathlib.Path,
) -> None:
    name = "all"
    package = _new_package(tmp_path, name)
    helpers.write(package, "src/some_test.cpp", _main("unit test"))
    helpers.write(package, f"tests/{name}.cpp", _main("integration test"))
    helpers.write(package, f"bench/{name}.cpp", _main("benchmark"))
    debug = package / "build" / "debug"

    built = _sacrist(package, "build")
    assert _linked(built.stderr) == {str(debug / name)}
    assert _sacrist(package, "build").stderr == _UP_TO_DATE
    assert _sacrist(package, "run").stdout == f"binary {name}\n"
    assert _sacrist(package, "run", "--bin", name).stdout == f"binary {name}\n"

    tested = _sacrist(package, "test")
    assert tested.stdout == "unit test\nintegration test\n"
    assert _linked(tested.stderr) == {
        str(debug / f"{name}.test"),
        str(debug / f"{name}.test.{name}"),
    }
    assert _sacrist(package, "bench").stdout == "benchmark\n"

    _sacrist(package, "build", "--release")
    assert (package / "build" / "release" / name).is_file()
    _sacrist(package, "clean")
    assert not (package / "build").exists()


def test_binaries_in_src_bin_may_have_the_names_that_ninja_uses(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    names = (*_NAMES, *_OTHER_NAMES)
    for name in names:
        helpers.write(package, f"src/bin/{name}.cpp", _main(f"binary {name}"))

    built = _sacrist(package, "build")

    debug = package / "build" / "debug"
    assert _linked(built.stderr) == {
        str(debug / name) for name in ("hello", *names)
    }
    assert _sacrist(package, "build").stderr == _UP_TO_DATE
    for name in names:
        ran = _sacrist(package, "run", "--bin", name)
        assert ran.stdout == f"binary {name}\n"


def test_declared_binaries_may_have_the_names_that_ninja_uses(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    for name in _NAMES:
        helpers.write(package, f"tools/{name}.cpp", _main(f"binary {name}"))
        with (package / "sacrist.toml").open("a", encoding="utf-8") as manifest:
            manifest.write(
                f'\n[[bin]]\nname = "{name}"\npath = "tools/{name}.cpp"\n'
            )

    for name in _NAMES:
        ran = _sacrist(package, "run", "--bin", name)
        assert ran.stdout == f"binary {name}\n"


def test_a_build_with_timings_takes_a_name_that_ninja_uses(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "src/bin/all.cpp", _main("binary all"))

    timed = _sacrist(package, "build", "--timings")

    assert "timing report saved to " in timed.stderr
    report = package / "build" / "timings" / "sacrist-timing.html"
    # The report shows the link by the name of the binary alone.
    assert 'all" data-time="Link, ' in report.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("damage", "dependency"),
    [
        ("refused", False),
        ("refused", True),
        ("empty", False),
        ("cut in a rule", False),
        ("cut before clean", False),
        ("cut before the default", False),
    ],
)
def test_a_build_recovers_from_a_build_file_that_ninja_cannot_use(
    tmp_path: pathlib.Path, damage: str, dependency: bool
) -> None:
    if dependency:
        helpers.greet(tmp_path)
        package = helpers.new_package(
            tmp_path, 'greet = { git = "../greet", tag = "v1" }'
        )
    else:
        package = _new_package(tmp_path)
    helpers.write(package, "src/bin/other.cpp", _main("other"))
    _sacrist(package, "build")
    build_file = package / "build/debug/.cmake/build/build.ninja"
    content = build_file.read_text(encoding="utf-8")
    build_file.write_text(
        {
            # What a sacrist that did not know better left for such a name.
            "refused": f"{content}\nbuild all: phony\n",
            "empty": "",
            "cut in a rule": content[: content.index("phony") + 2],
            # Ninja takes these for whole. With no default, it builds all that
            # nothing else needs, and `clean` is one of those.
            "cut before clean": content[: content.index("build clean:")],
            "cut before the default": content[: content.index("default all")],
        }[damage],
        encoding="utf-8",
    )

    helpers.write_main(package, _main("changed"))

    ran = _sacrist(package, "run", "--bin", "hello")

    assert ran.stdout == "changed\n"
    assert "error" not in ran.stderr
    # What was built before is still good.
    assert helpers.compiled(ran.stderr) == ["main.cpp"]
    assert _linked(ran.stderr) == {str(package / "build/debug/hello")}
    assert (package / "build/debug/other").is_file()
    assert "Cleaning all built files" not in ran.stderr
    # The last rule is there again.
    assert "\nbuild help: " in build_file.read_text(encoding="utf-8")
    again = _sacrist(package, "build", "--verbose")
    assert "+ cmake -S " not in again.stderr


def test_a_mistake_in_the_code_is_reported_and_configures_nothing(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path, "all")
    _sacrist(package, "build")
    helpers.write_main(package, "int main() { return missing; }\n")

    built = helpers.sacrist("build", "--verbose", cwd=package)

    assert built.returncode == 1
    assert "use of undeclared identifier 'missing'" in built.stderr
    assert built.stderr.endswith("error: the build failed\n")
    assert "+ cmake -S " not in built.stderr
