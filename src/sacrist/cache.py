"""The cache that projects share in the home of sacrist.

An entry is a directory, and the key of a build decides which one it gets. Its
locks are those of flock(2), which the system releases when whoever holds them
is gone:

    lock           held by whoever uses the entry. When it was last used is the
                   modification time of this file.
    change.lock    held by the one that changes the entry, and by the programs
                   that it runs to do so.
    complete       there once the entry is filled.
"""

from collections.abc import Iterator, Mapping
import contextlib
import fcntl
import json
import os
import pathlib
import shutil
import sys
from typing import Any

from sacrist import errors
from sacrist import toolchain as toolchain_lib

# The files of an entry, as above.
_LOCK = "lock"
_CHANGE_LOCK = "change.lock"
_COMPLETE = "complete"

# The variables that reach the build of a library and are part of the key. What
# is not here nor below does not reach it: nothing else can change a build.
_KEY_VARIABLES = (
    # Where Clang finds headers and libraries, the date that it gives to
    # __DATE__, and whether it reads its configuration files.
    "CPATH",
    "C_INCLUDE_PATH",
    "CPLUS_INCLUDE_PATH",
    "LIBRARY_PATH",
    "SOURCE_DATE_EPOCH",
    "CLANG_NO_DEFAULT_CONFIG",
    # Where CMake finds what a library asks for, and the policies that it
    # gives to one that is too old for it.
    "CMAKE_PREFIX_PATH",
    "CMAKE_INCLUDE_PATH",
    "CMAKE_LIBRARY_PATH",
    "CMAKE_PROGRAM_PATH",
    "CMAKE_POLICY_VERSION_MINIMUM",
    # Where pkg-config finds packages.
    "PKG_CONFIG_PATH",
    "PKG_CONFIG_LIBDIR",
    # Where the programs that run find their libraries and their settings.
    "LD_LIBRARY_PATH",
    "HOME",
    "XDG_CONFIG_HOME",
)

# The variables that reach the build of a library and do not change it: where
# temporary files go, how many commands run at once, and how the network is
# reached by a library that downloads something.
_OTHER_VARIABLES = (
    "TMPDIR",
    "CMAKE_BUILD_PARALLEL_LEVEL",
    "GIT_SSH_COMMAND",
    "SSH_AUTH_SOCK",
    "SSL_CERT_DIR",
    "SSL_CERT_FILE",
    *("http_proxy", "https_proxy", "all_proxy", "no_proxy"),
    *("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"),
)

# The end of the `PATH` of a build: the programs of the system.
_SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


class Entry:
    """A directory of the cache that this process uses.

    It is in use until the process ends: what the package is built from must
    not be deleted halfway. `sacrist run` is over when the program starts.

    Attributes:
        directory: The directory.
    """

    def __init__(self, directory: pathlib.Path) -> None:
        """Takes the entry into use, and creates it if it is not there.

        Args:
            directory: The directory of the entry.

        Raises:
            errors.SacristError: The file system has no locks.
        """
        self.directory = directory
        _use(directory)

    @contextlib.contextmanager
    def change(self, waiting: str) -> Iterator[int]:
        """Keeps every other process from changing the entry.

        Args:
            waiting: What to tell the user, on stderr, when another process
                is changing it and this one has to wait.

        Yields:
            The file descriptor of the lock. A program that gets it keeps the
            lock for as long as it runs, if sacrist is killed.

        Raises:
            errors.SacristError: The file system has no locks.
        """
        path = self.directory / _CHANGE_LOCK
        lock = _open(path)
        try:
            try:
                _flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB, path)
            except BlockingIOError:
                print(waiting, file=sys.stderr, flush=True)
                _flock(lock, fcntl.LOCK_EX, path)
            try:
                yield lock
            except errors.SacristError:
                # The program that failed is over.
                fcntl.flock(lock, fcntl.LOCK_UN)
                raise
            # A program may have left another one running, such as a daemon,
            # which has the lock too. This releases it all the same. After an
            # interruption, what was running may still write: it keeps it.
            fcntl.flock(lock, fcntl.LOCK_UN)
        finally:
            os.close(lock)

    def clear(self) -> None:
        """Deletes what is in the entry, but for its locks.

        The marker goes first: without it, what is left is worth nothing.
        """
        (self.directory / _COMPLETE).unlink(missing_ok=True)
        for path in self.directory.iterdir():
            if path.name not in (_LOCK, _CHANGE_LOCK):
                shutil.rmtree(path)

    def is_complete(self) -> bool:
        """Returns whether the entry was filled to the end."""
        return (self.directory / _COMPLETE).is_file()

    def complete(self) -> None:
        """Marks the entry as filled, which is the last thing to do to it."""
        (self.directory / _COMPLETE).touch()


def _use(directory: pathlib.Path) -> None:
    """Locks an entry against its removal, and records that it was used.

    The lock is released when the process ends, which closes its file.

    Args:
        directory: The directory of the entry.

    Raises:
        errors.SacristError: The file system has no locks.
    """
    path = directory / _LOCK
    while True:
        directory.mkdir(parents=True, exist_ok=True)
        try:
            lock = _open(path)
        except FileNotFoundError:
            # The entry was deleted in between.
            continue
        _flock(lock, fcntl.LOCK_SH, path)
        # Whoever deleted the entry had the lock, and deleted its file too. A
        # lock on that file is worth nothing: others have that of a new one.
        with contextlib.suppress(FileNotFoundError):
            if os.path.samestat(os.fstat(lock), os.stat(path)):
                os.utime(lock)
                return
        os.close(lock)


def _open(lock: pathlib.Path) -> int:
    """Opens the file of a lock, which is created if it is not there.

    Returns:
        Its descriptor.
    """
    return os.open(lock, os.O_RDWR | os.O_CREAT, 0o666)


def _flock(lock: int, operation: int, path: pathlib.Path) -> None:
    """Locks a file.

    Args:
        lock: The descriptor of the file.
        operation: What flock(2) is asked for.
        path: The path of the file, for the user.

    Raises:
        BlockingIOError: Another process has the lock, and the operation is
            not one that waits.
        errors.SacristError: The file system has no locks.
    """
    try:
        fcntl.flock(lock, operation)
    except BlockingIOError:
        raise
    except OSError as error:
        raise errors.SacristError(
            f"could not lock {path}: {error.strerror}. Set SACRIST_HOME to a "
            "directory of a file system that has locks, such as a local one"
        ) from error


def build_environment(
    environment: Mapping[str, str], toolchain: toolchain_lib.Toolchain
) -> dict[str, str]:
    """Returns the environment to build a library in.

    Args:
        environment: The environment of sacrist, which is not changed.
        toolchain: The tools to build with.

    Returns:
        The variables above that `environment` has, and those that are the
        same for everyone. `PATH` has the tools, the directories of
        `CMAKE_PROGRAM_PATH` and the system: that of the user has programs
        and, beside them, packages that CMake would find, of one shell or one
        project. ccache is off: a library may look for it, or the compiler may
        be one of its links.
    """
    tools = (
        toolchain.cmake,
        toolchain.ninja,
        toolchain.cxx,
        toolchain.cc,
        toolchain.lld,
    )
    path = [
        *(str(tool.parent) for tool in tools if tool is not None),
        *environment.get("CMAKE_PROGRAM_PATH", "").split(os.pathsep),
        *_SYSTEM_PATH.split(os.pathsep),
    ]
    return {
        **{
            variable: environment[variable]
            for variable in (*_KEY_VARIABLES, *_OTHER_VARIABLES)
            if variable in environment
        },
        # An empty directory would be the current one.
        "PATH": os.pathsep.join(filter(None, dict.fromkeys(path))),
        "LC_ALL": "C.UTF-8",
        "CCACHE_DISABLE": "1",
        "CCACHE_CONFIGPATH": os.devnull,
    }


# What a build of a library depends on is in the two functions below and nowhere
# else: two builds with the same key share an entry.


def shared_key(
    arguments: list[str],
    toolchain: toolchain_lib.Toolchain,
    stdlib: str,
    environment: Mapping[str, str],
) -> dict[str, Any]:
    """Returns the part of a key that all the libraries of a build share.

    Args:
        arguments: What CMake gets to configure any library: the profile, the
            C++ standard and the flags, with the choice of standard library.
        toolchain: The tools to build with.
        stdlib: The standard library, "libstdc++" or "libc++".
        environment: What `build_environment` returns.

    Returns:
        Each thing that the builds depend on, by its name.

    Raises:
        errors.SacristError: A compiler does not answer.
    """
    return {
        "arguments": arguments,
        "compilers": [
            [
                toolchain_lib.identity(compiler),
                toolchain_lib.description(compiler, environment),
            ]
            for compiler in (toolchain.cc, toolchain.cxx)
            if compiler is not None
        ],
        "linker": toolchain_lib.identity(toolchain.lld),
        "standard library": toolchain_lib.library_macros(
            toolchain.cxx, stdlib, environment
        ),
        "environment": {
            variable: environment.get(variable)
            for variable in ("PATH", *_KEY_VARIABLES)
        },
    }


def key(
    sources: pathlib.Path,
    recipe: dict[str, Any] | None,
    shared: dict[str, Any],
) -> str:
    """Returns the key of the build of a library.

    Args:
        sources: The directory of the sources, which belongs to one commit of
            one repository.
        recipe: What the build depends on in the recipe of the library, or
            None if it has no recipe.
        shared: What `shared_key` returns.

    Returns:
        The key, as text.
    """
    return json.dumps(
        {"sources": str(sources), "recipe": recipe, **shared}, sort_keys=True
    )
