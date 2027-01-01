"""`sacrist new`: create a package."""

import enum
import os
import pathlib
import shutil
import subprocess
import sys

from sacrist import editions
from sacrist import errors
from sacrist import git as git_lib
from sacrist import package as package_lib

_MANIFEST = """\
[package]
name = "{name}"
version = "0.1.0"
edition = "{edition}"
cxx = {cxx}

[lints]
preset = "{preset}"
"""

_MAIN_CPP = """\
#include <iostream>

int main() {
  std::cout << "Hello, world!\\n";
  return 0;
}
"""

_GITIGNORE = """\
/build/
/compile_commands.json
"""

# What git says when neither the directory nor one above it has a repository.
_NO_REPOSITORY = "not a git repository (or any "


class Vcs(enum.Enum):
    """The repository of a new package. The value is that of `--vcs`."""

    GIT = "git"
    NONE = "none"


def new_package(path: pathlib.Path, vcs: Vcs, preset: str) -> None:
    """Creates a package with a binary in a new directory.

    The package has the newest edition, and its source passes each preset
    without a warning. It gets a git repository too, unless it is already
    inside one. If git cannot create it, the package is created all the same,
    with a warning on stderr.

    Args:
        path: The directory to create. Its last component names the package.
        vcs: The repository to create.
        preset: The preset of its `[lints]`, one of `editions.PRESETS`.

    Raises:
        errors.SacristError: The path already exists, or its last component
            is not a valid package name.
    """
    # A link that points nowhere exists too.
    if os.path.lexists(path):
        raise errors.SacristError(f"{path} already exists")
    package_lib.check_name(path.name)
    (path / "src").mkdir(parents=True)
    (path / "sacrist.toml").write_text(
        _MANIFEST.format(
            name=path.name,
            edition=editions.NEWEST,
            cxx=package_lib.DEFAULT_CXX,
            preset=preset,
        ),
        encoding="utf-8",
    )
    (path / "src" / "main.cpp").write_text(_MAIN_CPP, encoding="utf-8")
    (path / ".gitignore").write_text(_GITIGNORE, encoding="utf-8")
    if vcs is Vcs.NONE:
        return
    problem = _create_repository(path)
    if problem is not None:
        print(f"warning: created no git repository: {problem}", file=sys.stderr)


def _create_repository(path: pathlib.Path) -> str | None:
    """Creates a git repository in a new package, unless it is in one.

    Args:
        path: The root of the package, which sacrist has just created.

    Returns:
        Why git could not create the repository, or None if there is one.
    """
    try:
        found = _git(path, "rev-parse", "--git-dir")
        if not found.returncode:
            return None
        # git also fails in a repository that it refuses to read, such as
        # that of another user. The package is inside it all the same.
        if _NO_REPOSITORY not in found.stderr:
            return _failure(found)
        created = _git(path, "init")
    except FileNotFoundError:
        return "git is not in PATH"
    except OSError as error:
        return str(error)
    if created.returncode:
        # git may fail halfway, and leave what is not a repository yet.
        shutil.rmtree(path / ".git", ignore_errors=True)
        return _failure(created)
    return None


def _git(path: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Runs git in a directory, whatever repository the environment names.

    Args:
        path: The directory.
        *args: The arguments of git.

    Returns:
        The finished process, with its messages in English.

    Raises:
        OSError: git cannot be run.
    """
    return subprocess.run(
        ["git", *args],
        cwd=path,
        check=False,
        env={**git_lib.without_repository(os.environ), "LC_ALL": "C"},
        capture_output=True,
        text=True,
        errors="replace",
    )


def _failure(process: subprocess.CompletedProcess[str]) -> str:
    """Returns why git failed, without the hints that it prints before."""
    message = process.stderr.rpartition("fatal: ")[2].strip()
    return message or f"git failed with status {process.returncode}"
