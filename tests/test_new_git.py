"""End-to-end tests of the git repository that `sacrist new` creates."""

import os
import pathlib
import subprocess

import helpers
import pytest

# What `sacrist new` writes, with a repository or without it.
_FILES = {
    ".gitignore",
    "bench/hello.cpp",
    "include/hello/greeting.h",
    "sacrist.lock",
    "sacrist.toml",
    "src/greeting.cpp",
    "src/greeting_test.cpp",
    "src/main.cpp",
}


def _git(*args: str, cwd: pathlib.Path) -> str:
    """Runs git. The test fails if git does.

    Returns:
        What it prints.
    """
    return subprocess.run(
        [helpers.real("git"), *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_new_creates_a_repository_with_no_commit_and_nothing_staged(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)

    package = tmp_path / "hello"
    assert created.returncode == 0, created.stderr
    assert (package / ".git").is_dir()
    assert _git("rev-parse", "--show-toplevel", cwd=package) == str(
        package.resolve()
    )
    assert _git("rev-list", "--all", "--count", cwd=package) == "0"
    assert _git("ls-files", cwd=package) == ""
    assert (package / ".gitignore").is_file()
    # Neither "Initialized empty Git repository" nor the hints of git.
    assert created.stdout == ""
    assert created.stderr == ""


def _files(package: pathlib.Path) -> dict[str, str]:
    """Returns the text of each file of a package, by its path."""
    return {
        path.relative_to(package).as_posix(): path.read_text(encoding="utf-8")
        for path in package.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(package).parts
    }


def test_inside_a_repository_new_creates_no_other(
    tmp_path: pathlib.Path,
) -> None:
    helpers.sacrist("new", "hello", cwd=tmp_path)
    outer = tmp_path / "outer"
    outer.mkdir()
    _git("init", cwd=outer)

    # The directories between the repository and the package are new too.
    created = helpers.sacrist("new", "libs/deep/hello", cwd=outer)

    package = outer / "libs" / "deep" / "hello"
    assert created.returncode == 0, created.stderr
    assert created.stderr == ""
    assert not (package / ".git").exists()
    assert _git("rev-parse", "--show-toplevel", cwd=package) == str(
        outer.resolve()
    )
    assert _git("ls-files", cwd=outer) == ""
    assert set(_files(package)) == _FILES
    assert _files(package) == _files(tmp_path / "hello")


@pytest.mark.parametrize(
    "variable",
    ["GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"],
)
def test_the_repository_is_not_the_one_that_a_git_hook_points_to(
    tmp_path: pathlib.Path, variable: str
) -> None:
    # A hook of another repository sets these, and git obeys them before it
    # looks at the directory that it runs in.
    other = tmp_path / "other"
    other.mkdir()
    _git("init", cwd=other)
    before = sorted(other.rglob("*"))
    value = other if variable == "GIT_WORK_TREE" else other / ".git"
    env = {**os.environ, variable: str(value)}
    if variable == "GIT_WORK_TREE":
        env["GIT_DIR"] = str(other / ".git")

    created = helpers.sacrist("new", "hello", cwd=tmp_path, env=env)

    package = tmp_path / "hello"
    assert created.returncode == 0, created.stderr
    assert created.stderr == ""
    assert _git("rev-parse", "--show-toplevel", cwd=package) == str(
        package.resolve()
    )
    assert (package / ".git" / "objects").is_dir()
    assert sorted(other.rglob("*")) == before


def test_without_git_new_warns_and_creates_the_package(
    tmp_path: pathlib.Path,
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    env = {**os.environ, "PATH": str(empty)}

    created = helpers.sacrist("new", "hello", cwd=tmp_path, env=env)

    assert created.returncode == 0, created.stderr
    assert created.stderr == (
        "warning: created no git repository: git is not in PATH\n"
    )
    assert set(_files(tmp_path / "hello")) == _FILES
    assert not (tmp_path / "hello" / ".git").exists()


def test_when_git_init_fails_new_warns_and_creates_the_package(
    tmp_path: pathlib.Path,
) -> None:
    configuration = tmp_path / "gitconfig"
    configuration.write_text('[init]\n\tdefaultBranch = "not a branch"\n')
    env = {**os.environ, "GIT_CONFIG_GLOBAL": str(configuration)}

    created = helpers.sacrist("new", "hello", cwd=tmp_path, env=env)

    assert created.returncode == 0, created.stderr
    assert created.stderr.startswith("warning: created no git repository: ")
    assert "not a branch" in created.stderr
    assert "Traceback" not in created.stderr
    assert (tmp_path / "hello" / ".gitignore").is_file()
    assert (tmp_path / "hello" / "src" / "main.cpp").is_file()
    # git leaves half a repository behind when it fails.
    assert not (tmp_path / "hello" / ".git").exists()


def test_inside_a_repository_that_git_refuses_new_warns_and_creates_no_other(
    tmp_path: pathlib.Path,
) -> None:
    outer = tmp_path / "outer"
    outer.mkdir()
    # A worktree whose repository was deleted.
    (outer / ".git").write_text("gitdir: /missing/repository\n")

    created = helpers.sacrist("new", "hello", cwd=outer)

    assert created.returncode == 0, created.stderr
    assert created.stderr.startswith("warning: created no git repository: ")
    assert "/missing/repository" in created.stderr
    assert (outer / "hello" / ".gitignore").is_file()
    assert not (outer / "hello" / ".git").exists()


def test_vcs_none_creates_the_package_without_a_repository(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "--vcs", "none", "hello", cwd=tmp_path)

    assert created.returncode == 0, created.stderr
    assert created.stderr == ""
    assert not (tmp_path / "hello" / ".git").exists()
    assert set(_files(tmp_path / "hello")) == _FILES


def test_vcs_git_creates_a_repository_as_the_default_does(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "--vcs", "git", "hello", cwd=tmp_path)

    assert created.returncode == 0, created.stderr
    assert (tmp_path / "hello" / ".git").is_dir()


def test_an_unknown_vcs_is_an_error_that_lists_the_known_ones(
    tmp_path: pathlib.Path,
) -> None:
    created = helpers.sacrist("new", "--vcs", "svn", "hello", cwd=tmp_path)

    assert created.returncode != 0
    error = created.stderr.splitlines()[0]
    assert "svn" in error
    assert "git" in error
    assert "none" in error
    assert list(tmp_path.iterdir()) == []


def test_the_first_branch_and_the_template_are_those_of_the_user(
    tmp_path: pathlib.Path,
) -> None:
    template = tmp_path / "template"
    template.mkdir()
    (template / "description").write_text("from the template\n")
    configuration = tmp_path / "gitconfig"
    configuration.write_text(
        f'[init]\n\tdefaultBranch = trunk\n\ttemplateDir = "{template}"\n'
    )
    env = {**os.environ, "GIT_CONFIG_GLOBAL": str(configuration)}

    created = helpers.sacrist("new", "hello", cwd=tmp_path, env=env)

    package = tmp_path / "hello"
    assert created.returncode == 0, created.stderr
    assert _git("symbolic-ref", "HEAD", cwd=package) == "refs/heads/trunk"
    description = package / ".git" / "description"
    assert description.read_text() == "from the template\n"
