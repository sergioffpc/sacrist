"""End-to-end tests of `sacrist clean`."""

import os
import pathlib
import re
import signal

import helpers
import pytest

_REMOVED = re.compile(r"removed (\d+) files, \d+\.\d[KM]iB total\n")


def _new_package(tmp_path: pathlib.Path) -> pathlib.Path:
    """Creates a package with a build directory that has a file in it.

    Returns:
        Its root.
    """
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    helpers.write(package, "build/debug/object", "x" * 10_000)
    return package


def _files(root: pathlib.Path) -> set[pathlib.Path]:
    """Returns everything below a directory."""
    return set(root.rglob("*"))


def test_clean_deletes_the_build_directory_and_nothing_else(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = helpers.new_package(
        tmp_path, 'greet = { git = "../greet", tag = "v1" }'
    )
    before = _files(tmp_path)
    for options in ([], ["--release"]):
        built = helpers.sacrist("build", *options, cwd=package)
        assert built.returncode == 0, built.stderr
    cached = _files(helpers.home())
    ccache = _files(pathlib.Path(os.environ["CCACHE_DIR"]).parent)
    count = sum(
        path.is_symlink() or not path.is_dir()
        for path in _files(package / "build")
    )

    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 0, cleaned.stderr
    assert cleaned.stdout == ""
    removed = _REMOVED.fullmatch(cleaned.stderr)
    assert removed is not None, cleaned.stderr
    assert int(removed[1]) == count
    # The link for clangd is the one that the next build needs.
    link = package / "compile_commands.json"
    assert link.is_symlink()
    assert _files(tmp_path) - before == {link, package / "sacrist.lock"}
    assert _files(helpers.home()) == cached
    assert _files(pathlib.Path(os.environ["CCACHE_DIR"]).parent) == ccache

    assert helpers.run(package) == "one\n"
    assert link.is_file()


def test_clean_without_a_build_directory_removes_nothing(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr

    cleaned = helpers.sacrist("clean", cwd=tmp_path / "hello")

    assert cleaned.returncode == 0
    assert cleaned.stderr == "removed 0 files\n"


@pytest.mark.parametrize("directory", ["src", "build/debug"])
def test_clean_works_from_any_directory_of_the_package(
    tmp_path: pathlib.Path, directory: str
) -> None:
    package = _new_package(tmp_path)
    helpers.write(package, "src/build/kept.h", "")

    cleaned = helpers.sacrist("clean", cwd=package / directory)

    assert cleaned.returncode == 0, cleaned.stderr
    assert not (package / "build").exists()
    assert (package / "src" / "build" / "kept.h").is_file()


def test_clean_outside_a_package_deletes_nothing(
    tmp_path: pathlib.Path,
) -> None:
    helpers.write(tmp_path, "build/kept", "")

    cleaned = helpers.sacrist("clean", cwd=tmp_path)

    assert cleaned.returncode == 1
    assert cleaned.stderr == (
        f"error: could not find sacrist.toml in {tmp_path} or any parent "
        "directory\n"
    )
    assert (tmp_path / "build" / "kept").is_file()


def test_clean_reports_a_mistake_in_the_manifest_as_a_build_does(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    helpers.write(
        package, "sacrist.toml", '[package]\nname = "hello"\ncx = 1\n'
    )

    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 1
    assert cleaned.stderr == helpers.sacrist("build", cwd=package).stderr
    assert (package / "build" / "debug" / "object").is_file()


def test_clean_follows_no_link(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    outside = tmp_path / "outside"
    helpers.write(outside, "kept", "")
    outside.chmod(0o555)
    for link in ("link", "debug/link"):
        (package / "build" / link).symlink_to(outside)

    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 0, cleaned.stderr
    assert not (package / "build").exists()
    assert (outside / "kept").is_file()
    assert outside.stat().st_mode & 0o777 == 0o555


def test_clean_deletes_a_link_in_place_of_the_build_directory(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    build = package / "build"
    build.rename(tmp_path / "outside")
    build.symlink_to(tmp_path / "outside")

    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 0, cleaned.stderr
    assert cleaned.stderr.startswith(
        f"warning: {build} was a link, and what is in {tmp_path}/outside was "
        "left alone\n"
        "removed 1 file"
    )
    assert not build.is_symlink()
    assert (tmp_path / "outside" / "debug" / "object").is_file()


def test_clean_leaves_a_file_named_build_alone(tmp_path: pathlib.Path) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    script = helpers.script(tmp_path / "hello" / "build", "exit 0")

    cleaned = helpers.sacrist("clean", cwd=tmp_path / "hello")

    assert cleaned.returncode == 1
    assert cleaned.stderr == f"error: {script} is not a directory\n"
    assert script.is_file()


def test_clean_deletes_what_is_read_only(tmp_path: pathlib.Path) -> None:
    package = _new_package(tmp_path)
    debug = package / "build" / "debug"
    (debug / "object").chmod(0o444)
    debug.chmod(0o555)

    cleaned = helpers.sacrist("clean", cwd=package)

    assert cleaned.returncode == 0, cleaned.stderr
    assert not (package / "build").exists()


def test_a_build_works_after_a_clean_that_was_interrupted(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    (package / "build" / "debug" / "object").unlink()
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    configured = package / "build" / "debug" / ".cmake" / "build"
    helpers.write(configured, "CMakeFiles/stuck", "")

    killed = helpers.sacrist(
        "clean",
        cwd=package,
        env=helpers.deletion_that(tmp_path, "raise(SIGKILL);"),
    )

    assert killed.returncode == -signal.SIGKILL
    assert list((package / "build").rglob("stuck"))
    # It would pass for one that CMake configured.
    assert not (package / "build" / "debug").exists()
    ran = helpers.sacrist("run", cwd=package)
    assert ran.stdout == "Hello, world!\n", ran.stderr
    assert helpers.sacrist("clean", cwd=package).returncode == 0
    assert not (package / "build").exists()


def test_clean_notices_a_link_that_takes_the_place_of_the_directory(
    tmp_path: pathlib.Path,
) -> None:
    package = _new_package(tmp_path)
    outside = tmp_path / "outside"
    helpers.write(package, "build/stuck", "")
    helpers.write(package, "build/then/one", "")
    helpers.write(outside, "then/kept", "")
    build = package / "build"

    cleaned = helpers.sacrist(
        "clean",
        cwd=package,
        env=helpers.deletion_that(
            tmp_path,
            f'rename("{build}", "{tmp_path}/moved");'
            f'return symlink("{outside}", "{build}");',
        ),
    )

    assert cleaned.returncode == 1
    assert cleaned.stderr == (
        f"error: a link took the place of {build}: what is left was not "
        "deleted\n"
    )
    assert (outside / "then" / "kept").is_file()
