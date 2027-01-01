"""Shared by the end-to-end tests, which run the sacrist command line."""

import os
import pathlib
import shutil
import subprocess
import sys


def sacrist(
    *args: str, cwd: pathlib.Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Runs the sacrist command line.

    Args:
        *args: The arguments of sacrist.
        cwd: The directory to run it in.
        env: The environment. Defaults to that of the tests.

    Returns:
        The finished process, with its exit code, stdout and stderr.
    """
    return subprocess.run(
        [sys.executable, "-m", "sacrist", *args],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def write_main(package: pathlib.Path, source: str) -> None:
    """Replaces the `src/main.cpp` of a package."""
    (package / "src" / "main.cpp").write_text(source, encoding="utf-8")


def write(root: pathlib.Path, path: str, content: str) -> None:
    """Writes a file, given its path from a root."""
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(content, encoding="utf-8")


def real(tool: str) -> str:
    """Returns the path of a tool of the machine that runs the tests."""
    path = shutil.which(tool)
    assert path is not None, f"the tests need {tool}"
    return path


def script(path: pathlib.Path, body: str) -> pathlib.Path:
    """Writes an executable shell script.

    Returns:
        Its path.
    """
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def git(repository: pathlib.Path, *args: str) -> str:
    """Runs git in a repository and returns what it prints.

    Args:
        repository: The directory to run it in.
        *args: The arguments of git, which must not fail. A commit has the
            author of the tests.

    Returns:
        What it prints, without the spaces around it.
    """
    author = {
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
    }
    finished = subprocess.run(
        ["git", *args],
        cwd=repository,
        env=os.environ | author,
        check=False,
        capture_output=True,
        text=True,
    )
    assert finished.returncode == 0, finished.stderr
    return finished.stdout.strip()


def commit(repository: pathlib.Path, files: dict[str, str]) -> str:
    """Commits files to a repository, which is created if it is not there.

    Args:
        repository: The root of the repository.
        files: The content of each file, by its path from the root.

    Returns:
        The hash of the commit.
    """
    if not repository.exists():
        repository.mkdir()
        git(repository, "init", "--initial-branch=main")
    for path, content in files.items():
        write(repository, path, content)
    git(repository, "add", "--all")
    git(repository, "commit", "--message=Change")
    return git(repository, "rev-parse", "HEAD")


def set_dependencies(package: pathlib.Path, dependencies: str) -> None:
    """Replaces the `[dependencies]` of a package, which come last."""
    manifest = package / "sacrist.toml"
    text = manifest.read_text(encoding="utf-8").split("\n[dependencies]\n")[0]
    manifest.write_text(
        f"{text}\n[dependencies]\n{dependencies}\n", encoding="utf-8"
    )


def home() -> pathlib.Path:
    """Returns the directory that sacrist keeps the dependencies in."""
    return pathlib.Path(os.environ["SACRIST_HOME"])


def run(package: pathlib.Path) -> str:
    """Runs a package, which must build.

    Returns:
        What it prints.
    """
    ran = sacrist("run", cwd=package)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


def errors(package: pathlib.Path) -> list[str]:
    """Builds a package, which must fail.

    Returns:
        What the errors say, with the paths from the package root.
    """
    built = sacrist("build", cwd=package)
    assert built.returncode == 1, built.stderr
    assert "Traceback" not in built.stderr
    return [
        line.removeprefix("error: ").replace(f"{package}/", "")
        for line in built.stderr.splitlines()
        if line.startswith("error: ")
    ]
