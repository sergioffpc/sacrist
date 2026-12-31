"""Shared by the end-to-end tests, which run the sacrist command line."""

import pathlib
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
