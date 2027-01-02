"""Runs sacrist in the process of the tests, in a directory of its own.

A process for each of thousands of generated files would take most of the time.
So `cli.main` is called here, and all that it changes in the process is put
back: the directory, the environment, the output, the handler of SIGINT and the
locks that it keeps until the process ends. `sacrist run` cannot be called: the
program takes the place of the process.

Most of the tools are stand-ins, which answer as if they had worked and do
nothing. They let sacrist go through a whole build in milliseconds, with
libraries that do not exist: what it writes on the way is what the tests read.
"""

from collections.abc import Iterator
import contextlib
import dataclasses
import gc
import io
import os
import pathlib
import signal
import sys
import tempfile
import types
from typing import Any
from unittest import mock

import helpers

from sacrist import cli

# How long a command may take, in seconds. One takes milliseconds: the rest is
# for a machine that is busy.
TIME_LIMIT = 20

# The commit of every tag and branch of the stand-in of git.
COMMIT = "c0" * 20

# What the script of each stand-in does. The directory of the sandbox is the
# parent of the one that the tool is in.
_TOOLS = {
    "clang": """\
case "$*" in
  *--version*) echo "clang version 22.1.0" ;;
  *-print-prog-name=*) echo "$root/tools/ld.lld" ;;
esac""",
    "ld.lld": 'echo "LLD 22.1.0"',
    "ninja": "echo 1.13.0",
    "ccache": "echo ccache version 4.12",
    # A clone has the files in `library/`. Any revision is there, and a hash
    # that was cut goes on with zeros.
    "git": r"""
for last; do :; done
case " $* " in
  *" --version "*) echo "git version 2.50.0" ;;
  *" --no-checkout "*) cp -R "$root/library/." "$last" ;;
  *" rev-parse "*)
    hash=$(echo "$last" | tr A-F a-f |
      sed -n 's/^\([0-9a-f]\{7,64\}\)^{commit}$/\1/p')
    if [ -z "$hash" ]; then
      echo "@commit@"
    elif [ ${#hash} -le 40 ]; then
      echo "${hash}0000000000000000000000000000000000000000" | cut -c-40
    else
      echo "${hash}000000000000000000000000000000" | cut -c-64
    fi ;;
esac""".replace("@commit@", COMMIT),
    # A library installs what is in `library/installed/`, and its arguments
    # are kept in the directory of its build. The binaries of the package are
    # left out, but for the tests and the benchmarks, which succeed. Its
    # project goes to the real CMake if the test says where that is.
    "cmake": r"""
build=$2
case $1 in
  --version) echo "cmake version 4.2.3" ;;
  --install) cp -R "$root/library/installed/." "$(cat "$build/prefix")" ;;
  --build)
    shift 3
    for target; do
      case $target in
        *.test | *.test.*) program=$target ;;
        *.bench.*) program=${target#*.bench.}.bench ;;
        *) continue ;;
      esac
      cp "$root/tools/true" "$build/../../$program"
    done ;;
  -S)
    build=$4
    prefix=
    for argument; do
      case $argument in
        -DCMAKE_INSTALL_PREFIX=*) prefix=${argument#*=} ;;
        -DCMAKE_PROJECT_TOP_LEVEL_INCLUDES=*)
          IFS=';'
          for file in ${argument#*=}; do : > "${file%/*}/included"; done
          unset IFS ;;
      esac
    done
    mkdir -p "$build"
    if [ -n "$prefix" ]; then
      printf %s "$prefix" > "$build/prefix"
      printf '%s\0' "$@" > "$build/arguments"
      mkdir -p "$build/.cmake/api/v1/reply" "$prefix"
      cd "$build/.cmake/api/v1/reply"
      echo '{"reply": {"codemodel-v2": {"jsonFile": "model.json"}}}' \
        > index-1.json
      echo '{"configurations": [{"targets": [], "directories": []}]}' \
        > model.json
    elif [ -n "$REAL_CMAKE" ]; then
      exec "$REAL_CMAKE" "$@"
    fi ;;
esac""",
    "true": "exit 0",
}


@dataclasses.dataclass(frozen=True)
class Result:
    """What a command did.

    Attributes:
        status: Its exit code.
        stdout: What it printed on stdout.
        stderr: What it printed on stderr.
    """

    status: int
    stdout: str
    stderr: str


@dataclasses.dataclass(frozen=True)
class Sandbox:
    """A directory with a package, a home for sacrist and the tools.

    Attributes:
        root: The directory. Nothing outside of it can be written.
    """

    root: pathlib.Path

    @property
    def package(self) -> pathlib.Path:
        """The root of the package."""
        return self.root / "hello"

    @property
    def manifest(self) -> pathlib.Path:
        """The manifest of the package."""
        return self.package / "sacrist.toml"

    @property
    def lockfile(self) -> pathlib.Path:
        """The lockfile of the package."""
        return self.package / "sacrist.lock"

    @property
    def home(self) -> pathlib.Path:
        """The directory that sacrist keeps the dependencies in."""
        return self.root / "home"

    @property
    def library(self) -> pathlib.Path:
        """The files of every library that is cloned.

        What is in `installed/` is what the library installs.
        """
        return self.root / "library"

    def sacrist(self, *args: str, real_cmake: bool = False) -> Result:
        """Runs a command of sacrist in the package.

        Args:
            *args: The arguments of sacrist. The command cannot be `run`.
            real_cmake: Whether the real CMake and Ninja configure the project
                of the package. Nothing is compiled.

        Returns:
            What the command did.

        Raises:
            AssertionError: It took too long, or it was about to change
                something outside the sandbox and the home.
        """
        tools = self.root / "tools"
        # Nothing else of the environment counts, such as another compiler.
        environment = {
            name: value
            for name, value in os.environ.items()
            if name.startswith(("CCACHE_", "GIT_"))
        } | {
            "HOME": str(self.root / "user"),
            "PATH": f"{tools}{os.pathsep}/usr/bin{os.pathsep}/bin",
            "SACRIST_HOME": str(self.home),
        }
        if real_cmake:
            environment["REAL_CMAKE"] = helpers.real("cmake")
        with (
            _output() as stdout,
            _output() as stderr,
            mock.patch.dict(os.environ, environment, clear=True),
            contextlib.chdir(self.package),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
            _process_as_it_was(self.root),
            _GUARD.only_writes_in(self.package, self.home),
            _time_limit(),
        ):
            status = cli.main(list(args))
            return Result(status, _text(stdout), _text(stderr))


@contextlib.contextmanager
def sandbox(
    parent: pathlib.Path, real_tools: bool = False
) -> Iterator[Sandbox]:
    """Creates a sandbox, and deletes it at the end.

    The package has a `src/main.cpp` and neither a manifest nor a lockfile.

    Args:
        parent: The directory to create it in.
        real_tools: Whether the compiler, ccache and Ninja are the real ones.

    Yields:
        The sandbox.
    """
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        root = pathlib.Path(os.path.realpath(directory))
        for name in ("user", "home", "tools", "library/installed"):
            (root / name).mkdir(parents=True)
        helpers.write(root, "library/CMakeLists.txt", "")
        helpers.write(root, "hello/src/main.cpp", "int main() { return 0; }\n")
        for name, body in _TOOLS.items():
            _stand_in(root / "tools", name, body)
        # A compiler for C++ is beside the one for C, under another name.
        (root / "tools" / "clang++").symlink_to("clang")
        if real_tools:
            for name in ("clang++", "clang", "ld.lld", "ninja", "ccache"):
                link = root / "tools" / name
                link.unlink()
                link.symlink_to(helpers.real(name))
        yield Sandbox(root)


def snapshot(root: pathlib.Path) -> dict[str, tuple[int, bytes]]:
    """Returns what is in a directory and below.

    Returns:
        When each file and directory was changed, and the content of a file or
        the target of a link, by the path from the directory.
    """
    found = {}
    for path in (root, *root.rglob("*")):
        if path.is_symlink():
            content = os.fsencode(os.readlink(path))
        else:
            content = path.read_bytes() if path.is_file() else b""
        changed = path.lstat().st_mtime_ns
        found[str(path.relative_to(root))] = (changed, content)
    return found


def _stand_in(directory: pathlib.Path, name: str, body: str) -> None:
    """Writes the script of a stand-in."""
    helpers.script(
        directory / name,
        # The `PATH` of sacrist has the other stand-ins first.
        f"PATH=/usr/bin:/bin\nroot=${{0%/tools/*}}\n{body}",
    )


def _output() -> io.TextIOWrapper:
    """Returns a file for the output of a command.

    It has a file descriptor, which the programs that sacrist runs get, and
    keeps the line breaks as they are.
    """
    return io.TextIOWrapper(
        tempfile.TemporaryFile(),
        encoding="utf-8",
        errors="backslashreplace",
        newline="",
    )


def _text(output: io.TextIOWrapper) -> str:
    """Returns what was written to a file of `_output`."""
    output.flush()
    output.seek(0)
    return output.read()


class _TooLong(BaseException):
    """The time of a command is over.

    Nothing that handles an `Exception` in sacrist keeps it from getting here.
    """


@contextlib.contextmanager
def _time_limit() -> Iterator[None]:
    """Stops what runs for too long.

    Raises:
        AssertionError: The time was over.
    """

    def stop(signum: int, frame: types.FrameType | None) -> None:
        del signum, frame
        raise _TooLong

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(TIME_LIMIT)
    try:
        yield
    except _TooLong as error:
        raise AssertionError(
            f"the command took more than {TIME_LIMIT} seconds"
        ) from error
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@contextlib.contextmanager
def _process_as_it_was(root: pathlib.Path) -> Iterator[None]:
    """Puts back what sacrist leaves behind, as its process ends with it.

    That is the handler of SIGINT, and the files that it keeps open: the locks
    of the entries of the cache. No module of it is cached on disk, which would
    be a file outside the sandbox.

    The garbage collector waits for the end. Hypothesis has a callback in it,
    which fails if it is called where a file is nested so deeply that Python is
    near its limit: Python then writes about that in the output of sacrist.

    Args:
        root: The directory of the sandbox.
    """
    handler = signal.getsignal(signal.SIGINT)
    writes_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    collects = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if collects:
            gc.enable()
        sys.dont_write_bytecode = writes_bytecode
        signal.signal(signal.SIGINT, handler)
        for descriptor in os.listdir("/proc/self/fd"):
            with contextlib.suppress(OSError):
                path = os.readlink(f"/proc/self/fd/{descriptor}")
                if pathlib.Path(path).is_relative_to(root):
                    os.close(int(descriptor))


# Where the paths that change are in the arguments of an event of Python, and
# where the descriptors of the directories that they start from are, if it has
# any.
_CHANGES: dict[str, tuple[tuple[int, int | None], ...]] = {
    "os.chmod": ((0, 2),),
    "os.chown": ((0, 3),),
    "os.link": ((1, 3),),
    "os.mkdir": ((0, 2),),
    "os.remove": ((0, 1),),
    "os.rename": ((0, 2), (1, 3)),
    "os.rmdir": ((0, 1),),
    "os.symlink": ((1, 2),),
    "os.truncate": ((0, None),),
    "os.utime": ((0, 3),),
}

# The flags that open a file to change it.
_WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND


class _Guard:
    """Refuses each change of a file outside some directories.

    Python tells it of a change before it is made. What the programs that
    sacrist runs do is not seen: here, they are the stand-ins.
    """

    def __init__(self) -> None:
        """Creates a guard that refuses nothing yet."""
        self._allowed: tuple[pathlib.Path, ...] = ()
        self._refused: list[str] = []
        self._is_installed = False

    @contextlib.contextmanager
    def only_writes_in(self, *allowed: pathlib.Path) -> Iterator[None]:
        """Refuses the changes outside some directories.

        Args:
            *allowed: The directories.

        Raises:
            AssertionError: There was such a change, even if sacrist handled
                the error.
        """
        if not self._is_installed:
            # It cannot be removed, and costs nothing outside of here.
            sys.addaudithook(self._see)
            self._is_installed = True
        self._refused.clear()
        self._allowed = allowed
        try:
            yield
        finally:
            self._allowed = ()
        assert not self._refused, self._refused

    def _see(self, event: str, arguments: tuple[Any, ...]) -> None:
        """Gets each event of the process.

        Raises:
            AssertionError: It is a change that is refused.
        """
        if not self._allowed:
            return
        places = _CHANGES.get(event, ())
        if event == "open" and arguments[2] & _WRITING:
            places = ((0, None),)
        for path, directory in places:
            start = -1 if directory is None else arguments[directory]
            self._check(event, arguments[path], start)

    def _check(self, event: str, path: Any, start: int) -> None:
        """Refuses a change of a path outside the directories.

        Args:
            event: What is about to happen.
            path: The path, or the descriptor of an open file.
            start: The descriptor of the directory that the path starts from,
                or -1 for the current one.

        Raises:
            AssertionError: The change is refused.
        """
        if isinstance(path, int):
            return
        name = os.fsdecode(path)
        if start != -1:
            name = os.path.join(os.readlink(f"/proc/self/fd/{start}"), name)
        # The links on the way count, and the last one does not.
        directory, last = os.path.split(os.path.abspath(name))
        real = pathlib.Path(os.path.realpath(directory), last)
        if name != os.devnull and not any(
            real.is_relative_to(each) for each in self._allowed
        ):
            self._refused.append(f"{event} {real}")
            raise AssertionError(f"sacrist would change {real}: {event}")


_GUARD = _Guard()
