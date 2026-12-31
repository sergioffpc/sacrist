"""End-to-end tests: they run the sacrist command line on real projects."""

import pathlib
import subprocess
import sys


def sacrist(*args: str, cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "sacrist", *args],
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )


def test_new_then_run_prints_the_program_output(tmp_path: pathlib.Path) -> None:
    created = sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr

    ran = sacrist("run", cwd=tmp_path / "hello")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_new_creates_a_manifest_a_main_and_a_gitignore(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)

    created = {
        p.relative_to(tmp_path).as_posix()
        for p in tmp_path.rglob("*")
        if p.is_file()
    }
    assert created == {
        "hello/sacrist.toml",
        "hello/src/main.cpp",
        "hello/.gitignore",
    }
    assert 'name = "hello"' in (tmp_path / "hello" / "sacrist.toml").read_text()


def test_new_refuses_to_overwrite_an_existing_directory(
    tmp_path: pathlib.Path,
) -> None:
    existing = tmp_path / "hello"
    existing.mkdir()
    (existing / "notes.txt").write_text("keep me")

    result = sacrist("new", "hello", cwd=tmp_path)

    assert result.returncode == 1
    assert "hello" in result.stderr and "already exists" in result.stderr
    assert "Traceback" not in result.stderr
    assert [p.name for p in existing.iterdir()] == ["notes.txt"]


def test_new_refuses_a_name_that_cannot_name_a_package(
    tmp_path: pathlib.Path,
) -> None:
    result = sacrist("new", "1 bad name", cwd=tmp_path)

    assert result.returncode == 1
    assert "not a valid package name" in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_build_and_run_work_from_a_directory_below_the_root(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    below = tmp_path / "hello" / "src" / "deep"
    below.mkdir()

    built = sacrist("build", cwd=below)
    ran = sacrist("run", cwd=below)

    assert built.returncode == 0, built.stderr
    assert (tmp_path / "hello" / "build").is_dir()
    assert not (below / "build").exists()
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_outside_a_package_the_error_says_no_manifest_was_found(
    tmp_path: pathlib.Path,
) -> None:
    result = sacrist("build", cwd=tmp_path)

    assert result.returncode == 1
    assert "sacrist.toml" in result.stderr
    assert "Traceback" not in result.stderr


def write_main(package: pathlib.Path, body: str) -> None:
    (package / "src" / "main.cpp").write_text(body)


def test_arguments_after_two_dashes_reach_the_program(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    write_main(
        package,
        "#include <iostream>\n"
        "int main(int argc, char** argv) {\n"
        "  for (int i = 1; i < argc; ++i) {\n"
        '    std::cout << argv[i] << "\\n";\n'
        "  }\n"
        "  return 0;\n"
        "}\n",
    )

    ran = sacrist("run", "--", "one", "--help", "--", "two words", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "one\n--help\n--\ntwo words\n"


def test_run_returns_the_exit_code_of_the_program(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    write_main(package, "int main() { return 42; }\n")

    ran = sacrist("run", cwd=package)

    assert ran.returncode == 42, ran.stderr


def test_a_second_build_with_no_changes_recompiles_nothing(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    sacrist("build", cwd=package)
    found = (p for p in (package / "build").rglob("*") if p.is_file())
    outputs = [p for p in found if p.suffix == ".o" or p.name == "hello"]
    assert len(outputs) == 2, outputs
    before = {p: p.stat().st_mtime_ns for p in outputs}

    second = sacrist("build", cwd=package)

    assert second.returncode == 0, second.stderr
    assert {p: p.stat().st_mtime_ns for p in outputs} == before
    assert "main.cpp" not in second.stderr


def test_a_change_to_the_source_is_rebuilt(tmp_path: pathlib.Path) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    sacrist("run", cwd=package)
    write_main(
        package, '#include <cstdio>\nint main() { std::puts("changed"); }\n'
    )

    ran = sacrist("run", cwd=package)

    assert ran.stdout == "changed\n", ran.stderr


def test_a_compiler_error_is_shown_and_fails_the_command(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    write_main(package, "int main() { return undeclared_name; }\n")

    built = sacrist("build", cwd=package)
    ran = sacrist("run", cwd=package)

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
    sacrist("new", "hello", cwd=parent)

    ran = sacrist("run", cwd=parent / "hello")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_a_package_still_builds_after_its_directory_is_moved(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    sacrist("build", cwd=tmp_path / "hello")
    moved = (tmp_path / "hello").rename(tmp_path / "moved")

    ran = sacrist("run", cwd=moved)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "Hello, world!\n"


def test_no_package_name_collides_with_the_files_of_the_build(
    tmp_path: pathlib.Path,
) -> None:
    for name in ("project", "CMakeFiles", "cmake"):
        sacrist("new", name, cwd=tmp_path)

        ran = sacrist("run", cwd=tmp_path / name)

        assert ran.returncode == 0, ran.stderr
        assert ran.stdout == "Hello, world!\n"


def test_a_manifest_with_an_invalid_package_name_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    sacrist("new", "hello", cwd=tmp_path)
    package = tmp_path / "hello"
    (package / "sacrist.toml").write_text('[package]\nname = "he llo;x"\n')

    built = sacrist("build", cwd=package)

    assert built.returncode == 1
    assert "sacrist.toml" in built.stderr
    assert "not a valid package name" in built.stderr
    assert not (package / "build").exists()


def test_new_refuses_a_path_that_is_a_dangling_link(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "hello").symlink_to(tmp_path / "missing")

    result = sacrist("new", "hello", cwd=tmp_path)

    assert result.returncode == 1
    assert "already exists" in result.stderr
    assert "Traceback" not in result.stderr
