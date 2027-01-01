"""Shared by the end-to-end tests, which run the sacrist command line."""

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
    """Writes an executable shell script and returns its path."""
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path
