"""Runs the programs that build a package, and its tests and benchmarks."""

from collections.abc import Mapping, Sequence
import os
import pathlib
import shlex
import signal
import subprocess
import sys
import types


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


def run(
    command: Sequence[str | pathlib.Path], directory: pathlib.Path
) -> str | None:
    """Runs a test or a benchmark, with the input and the output of sacrist.

    An interruption from the keyboard reaches the program too. sacrist waits for
    it to end, as long as that takes, and ends by the same signal.

    Args:
        command: The command.
        directory: The directory to run it in.

    Returns:
        How the program ended if it failed, as the end of a sentence, or None.
    """
    interrupted = False

    def remember(signum: int, frame: types.FrameType | None) -> None:
        del signum, frame
        nonlocal interrupted
        interrupted = True

    # The program starts without this handler. When sacrist was started with the
    # signal ignored, as a script does in the background, both still ignore it.
    is_ignored = signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    if not is_ignored:
        signal.signal(signal.SIGINT, remember)
    status = subprocess.run(command, check=False, cwd=directory).returncode
    if not is_ignored:
        # From here on, an interruption ends sacrist at once.
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    if interrupted:
        # As if the program had taken the place of sacrist.
        os.kill(os.getpid(), signal.SIGINT)
    if status >= 0:
        return f"failed with status {status}" if status else None
    try:
        return f"was stopped by {signal.Signals(-status).name}"
    except ValueError:
        # Those for real-time programs have no name of their own.
        return f"was stopped by the signal {-status}"


def show(command: Sequence[str | pathlib.Path]) -> None:
    """Shows a command on stderr, as a shell would take it."""
    print(f"+ {shlex.join(map(str, command))}", file=sys.stderr, flush=True)
