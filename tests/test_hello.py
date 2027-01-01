"""End-to-end tests of `new`, `build` and `run` on a hello-world package."""

import pathlib

import helpers
import pytest


def test_new_then_run_prints_the_program_output(tmp_path: pathlib.Path) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr

    ran = helpers.sacrist("run", cwd=tmp_path / "hello")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def _files(root: pathlib.Path) -> dict[str, str]:
    """Returns the text of each file below a directory, by its path."""
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*")
        if path.is_file()
    }


def test_new_creates_these_files_and_no_other(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "--vcs", "none", "hello", cwd=tmp_path)

    created = _files(tmp_path)
    assert set(created) == {
        "hello/.gitignore",
        "hello/bench/hello_bench.cpp",
        "hello/include/hello/hello.h",
        "hello/sacrist.lock",
        "hello/sacrist.toml",
        "hello/src/hello.cpp",
        "hello/src/hello_test.cpp",
        "hello/src/main.cpp",
    }
    assert 'name = "hello"' in created["hello/sacrist.toml"]


@pytest.mark.parametrize(
    ("args", "has_binary"),
    [
        (["--bin", "hello"], True),
        (["hello", "--bin", "--bin"], True),
        (["--lib", "hello"], False),
        (["hello", "--lib", "--lib"], False),
    ],
)
@pytest.mark.parametrize("preset", ["default", "strict"])
def test_a_new_library_is_a_new_package_without_its_binary(
    tmp_path: pathlib.Path, preset: str, args: list[str], has_binary: bool
) -> None:
    options = ("--vcs", "none", "--preset", preset)
    usual, chosen = tmp_path / "usual", tmp_path / "chosen"
    usual.mkdir()
    chosen.mkdir()
    helpers.sacrist("new", *options, "hello", cwd=usual)

    created = helpers.sacrist("new", *options, *args, cwd=chosen)

    assert created.returncode == 0, created.stderr
    assert created.stderr == ""
    expected = _files(usual)
    if not has_binary:
        del expected["hello/src/main.cpp"]
    assert _files(chosen) == expected


def test_new_refuses_to_overwrite_an_existing_directory(
    tmp_path: pathlib.Path,
) -> None:
    existing = tmp_path / "hello"
    existing.mkdir()
    (existing / "notes.txt").write_text("keep me")

    result = helpers.sacrist("new", "hello", cwd=tmp_path)

    assert result.returncode == 1
    assert "hello" in result.stderr and "already exists" in result.stderr
    assert "Traceback" not in result.stderr
    assert [p.name for p in existing.iterdir()] == ["notes.txt"]


def test_new_refuses_a_name_that_cannot_name_a_package(
    tmp_path: pathlib.Path,
) -> None:
    result = helpers.sacrist("new", "1 bad name", cwd=tmp_path)

    assert result.returncode == 1
    assert "not a valid package name" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_build_and_run_work_from_a_directory_below_the_root(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    below = tmp_path / "hello" / "src" / "deep"
    below.mkdir()

    built = helpers.sacrist("build", cwd=below)
    ran = helpers.sacrist("run", cwd=below)

    assert built.returncode == 0, built.stderr
    assert (tmp_path / "hello" / "build").is_dir()
    assert not (below / "build").exists()
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_outside_a_package_the_error_says_no_manifest_was_found(
    tmp_path: pathlib.Path,
) -> None:
    result = helpers.sacrist("build", cwd=tmp_path)

    assert result.returncode == 1
    assert "sacrist.toml" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("preset", ["default", "strict"])
def test_arguments_after_two_dashes_reach_the_program(
    tmp_path: pathlib.Path, preset: str
) -> None:
    helpers.sacrist("new", "--preset", preset, "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    helpers.write_main(
        package,
        "#include <cstddef>\n"
        "#include <iostream>\n"
        "#include <span>\n"
        "\n"
        "int main(int argc, char** argv) {\n"
        # The strict preset refuses to index a pointer, and to make a span
        # of one outside a region marked as unsafe.
        "#pragma clang unsafe_buffer_usage begin\n"
        "  const std::span<char*> arguments(\n"
        "      argv, static_cast<std::size_t>(argc));\n"
        "#pragma clang unsafe_buffer_usage end\n"
        "  for (const char* argument : arguments.subspan(1)) {\n"
        '    std::cout << argument << "\\n";\n'
        "  }\n"
        "  return 0;\n"
        "}\n",
    )

    ran = helpers.sacrist(
        "run", "--", "one", "--help", "--", "two words", cwd=package
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "one\n--help\n--\ntwo words\n"


def test_run_returns_the_exit_code_of_the_program(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    helpers.write_main(package, "int main() { return 42; }\n")

    ran = helpers.sacrist("run", cwd=package)

    assert ran.returncode == 42, ran.stderr


def test_a_second_build_with_no_changes_recompiles_nothing(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)
    helpers.sacrist("build", cwd=package)
    found = (p for p in (package / "build").rglob("*") if p.is_file())
    outputs = [p for p in found if p.suffix == ".o" or p.name == "hello"]
    assert len(outputs) == 2, outputs
    before = {p: p.stat().st_mtime_ns for p in outputs}

    second = helpers.sacrist("build", cwd=package)

    assert second.returncode == 0, second.stderr
    assert {p: p.stat().st_mtime_ns for p in outputs} == before
    assert "main.cpp" not in second.stderr


def test_a_change_to_the_source_is_rebuilt(tmp_path: pathlib.Path) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    helpers.sacrist("run", cwd=package)
    helpers.write_main(
        package, '#include <cstdio>\nint main() { std::puts("changed"); }\n'
    )

    ran = helpers.sacrist("run", cwd=package)

    assert ran.stdout == "changed\n", ran.stderr


def test_a_compiler_error_is_shown_and_fails_the_command(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    helpers.write_main(package, "int main() { return undeclared_name; }\n")

    built = helpers.sacrist("build", cwd=package)
    ran = helpers.sacrist("run", cwd=package)

    for result in (built, ran):
        assert result.returncode != 0
        assert "main.cpp:1" in result.stderr
        assert "undeclared_name" in result.stderr
        assert "Traceback" not in result.stderr
    assert ran.stdout == ""


def test_a_package_builds_in_a_directory_with_unusual_characters(
    tmp_path: pathlib.Path,
) -> None:
    parent = tmp_path / 'my "odd" $dir'
    parent.mkdir()
    helpers.sacrist("new", "hello", cwd=parent)

    ran = helpers.sacrist("run", cwd=parent / "hello")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_a_package_still_builds_after_its_directory_is_moved(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    helpers.sacrist("build", cwd=tmp_path / "hello")
    moved = (tmp_path / "hello").rename(tmp_path / "moved")

    ran = helpers.sacrist("run", cwd=moved)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_no_package_name_collides_with_the_files_of_the_build(
    tmp_path: pathlib.Path,
) -> None:
    for name in ("project", "CMakeFiles", "cmake"):
        helpers.sacrist("new", name, cwd=tmp_path)

        ran = helpers.sacrist("run", cwd=tmp_path / name)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "Hello, world!\n"


def test_a_manifest_with_an_invalid_package_name_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    (package / "sacrist.toml").write_text('[package]\nname = "he llo;x"\n')

    built = helpers.sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert '[package]: name is "he llo;x", but must' in built.stderr
    assert not (package / "build").exists()


def test_new_refuses_a_path_that_is_a_dangling_link(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "hello").symlink_to(tmp_path / "missing")

    result = helpers.sacrist("new", "hello", cwd=tmp_path)

    assert result.returncode == 1
    assert "already exists" in result.stderr
    assert "Traceback" not in result.stderr
