"""Runs the programs that build a package: git, CMake and, through it, Ninja."""

from collections.abc import Mapping, Sequence
import pathlib
import shlex
import subprocess
import sys


def output_of(
    command: Sequence[str | pathlib.Path],
    environment: Mapping[str, str],
    verbose: bool,
    directory: pathlib.Path | None = None,
    lock: int | None = None,
    is_read: bool = False,
) -> tuple[bool, str]:
    """Runs a command, and keeps what it prints.

    Args:
        command: The command.
        environment: The environment to run the command in.
        verbose: Whether to show the command, and what it prints as it runs,
            on stderr.
        directory: The directory to run it in, or None for the current one.
        lock: The file descriptor of a lock that the command gets, or None.
        is_read: Whether the caller needs what the user sees too. The command
            then does not write to the terminal itself, and may leave out its
            colors and its progress.

    Returns:
        Whether the command succeeded, and what it printed. That is empty if
        the user saw it, unless `is_read`.
    """
    if verbose:
        show(command)
    printed = []
    with subprocess.Popen(
        command,
        cwd=directory,
        env=environment,
        pass_fds=() if lock is None else (lock,),
        stdout=sys.stderr if verbose and not is_read else subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
    ) as running:
        try:
            while running.stdout and (some := running.stdout.read(1 << 16)):
                printed.append(some)
                if verbose:
                    sys.stderr.buffer.write(some)
                    sys.stderr.flush()
            running.wait()
        except BaseException:
            # It does not go on when sacrist is interrupted.
            running.kill()
            raise
    return running.returncode == 0, b"".join(printed).decode(errors="replace")


def show(command: Sequence[str | pathlib.Path]) -> None:
    """Shows a command on stderr, as a shell would take it."""
    print(f"+ {shlex.join(map(str, command))}", file=sys.stderr, flush=True)
