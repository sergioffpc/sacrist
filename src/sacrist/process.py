"""Runs the programs that build a package: git, CMake and, through it, Ninja."""

from collections.abc import Mapping, Sequence
import pathlib
import shlex
import subprocess
import sys


def output_of_failure(
    command: Sequence[str | pathlib.Path],
    environment: Mapping[str, str],
    verbose: bool,
    directory: pathlib.Path | None = None,
    lock: int | None = None,
) -> str | None:
    """Runs a command, and keeps what it prints for when it fails.

    Args:
        command: The command.
        environment: The environment to run the command in.
        verbose: Whether to show the command, and what it prints as it runs,
            on stderr.
        directory: The directory to run it in, or None for the current one.
        lock: The file descriptor of a lock that the command gets, or None.

    Returns:
        What the command printed and the user did not see, if it failed.
        None if it did not fail.
    """
    if verbose:
        show(command)
    finished = subprocess.run(
        command,
        check=False,
        cwd=directory,
        env=environment,
        pass_fds=() if lock is None else (lock,),
        stdout=sys.stderr if verbose else subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    return (finished.stdout or "") if finished.returncode else None


def show(command: Sequence[str | pathlib.Path]) -> None:
    """Shows a command on stderr, as a shell would take it."""
    print(f"+ {shlex.join(map(str, command))}", file=sys.stderr, flush=True)
