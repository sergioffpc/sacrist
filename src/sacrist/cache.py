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
import errno
import fcntl
import json
import os
import pathlib
import sys
import time
from typing import Any

from sacrist import disk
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

        The marker goes first: without it, what is left is worth nothing. What
        cannot be deleted loses its name, and is then in the way of nothing.

        Raises:
            OSError: Something can neither be deleted nor lose its name.
        """
        (self.directory / _COMPLETE).unlink(missing_ok=True)
        for path in sorted(self.directory.iterdir()):
            if path.name not in (_LOCK, _CHANGE_LOCK):
                try:
                    disk.remove(path, disk.Removal())
                except OSError:
                    if os.path.lexists(path):
                        raise

    def is_complete(self) -> bool:
        """Returns whether the entry was filled to the end."""
        return (self.directory / _COMPLETE).is_file()

    def complete(self) -> None:
        """Marks the entry as filled, which is the last thing to do to it."""
        (self.directory / _COMPLETE).touch()


def has_lock(directory: pathlib.Path) -> bool:
    """Returns whether a directory has the lock that every entry has.

    Those of a version of sacrist without locks are the exception.
    """
    path = directory / _LOCK
    return path.is_file() and not path.is_symlink()


def delete_unused(
    directory: pathlib.Path, age: int, removal: disk.Removal
) -> bool:
    """Deletes an entry that was not used for some time.

    An entry of a version of sacrist without locks says nothing of its use. It
    counts as used when something in it was last written.

    Whatever interrupts this, a build takes nothing of what is left for
    complete: the marker goes first, a directory loses its name before its
    files, and the file of the lock, which keeps others out, goes last.

    Args:
        directory: The directory of the entry.
        age: The time, in seconds.
        removal: What was removed is added to it, even after a failure.

    Returns:
        Whether the entry was deleted. If not, it was used since.

    Raises:
        BlockingIOError: The entry is in use, or is still written by what a
            sacrist that was killed left running.
        errors.SacristError: The file system has no locks.
        FileNotFoundError: Another process deleted the entry.
        OSError: Something cannot be deleted.
    """
    path = directory / _LOCK
    is_locked = has_lock(directory)
    used = path.stat().st_mtime if is_locked else disk.last_change(directory)
    if not _is_old(used, age):
        return False
    with _try_lock(path, fcntl.LOCK_EX) as lock:
        if not is_locked:
            # The file is new. An interruption must not make the entry so.
            os.utime(lock, (used, used))
        # It may have been used, or deleted and made again, in between.
        if not (
            _is_file_of(lock, path) and _is_old(os.fstat(lock).st_mtime, age)
        ):
            return False
        with _try_lock(directory / _CHANGE_LOCK, fcntl.LOCK_EX):
            _delete(directory, removal)
            return True


def delete_leftovers(
    directory: pathlib.Path, age: int, removal: disk.Removal
) -> bool:
    """Deletes what interrupted work left in an entry that stays.

    That is what has a name that starts with a dot: a clone or the sources of
    a commit that were not finished, or that were being deleted.

    Args:
        directory: The directory of the entry.
        age: How long ago it was last written, at least, in seconds.
        removal: What was removed is added to it, even after a failure.

    Returns:
        Whether there was something to delete.

    Raises:
        BlockingIOError: Another process is changing the entry.
        errors.SacristError: The file system has no locks.
        FileNotFoundError: Another process deleted the entry.
        OSError: Something cannot be deleted.
    """
    leftovers = [
        leftover
        for leftover in directory.iterdir()
        if leftover.name.startswith(".")
        and _is_old(disk.last_change(leftover), age)
    ]
    # A new lock would say that the entry was used now.
    if not leftovers or not has_lock(directory):
        return False
    with (
        _try_lock(directory / _LOCK, fcntl.LOCK_SH),
        _try_lock(directory / _CHANGE_LOCK, fcntl.LOCK_EX),
    ):
        for leftover in leftovers:
            disk.remove(leftover, removal)
        return True


def _delete(directory: pathlib.Path, removal: disk.Removal) -> None:
    """Deletes an entry, whose two locks this process has.

    Args:
        directory: The directory of the entry.
        removal: What was removed is added to it, even after a failure.

    Raises:
        OSError: Something cannot be deleted.
    """
    (directory / _COMPLETE).unlink(missing_ok=True)
    for path in sorted(directory.iterdir()):
        if path.name not in (_LOCK, _CHANGE_LOCK):
            disk.remove(path, removal)
    for name in (_CHANGE_LOCK, _LOCK):
        (directory / name).unlink()
    try:
        size = disk.allocated(directory.stat())
        directory.rmdir()
    except FileNotFoundError:
        # Another process made the entry again, and deleted it.
        return
    except OSError as error:
        # Another process is making the entry again.
        if error.errno not in (errno.ENOTEMPTY, errno.EEXIST):
            raise
    else:
        removal.add(0, size)


def _is_old(moment: float, age: int) -> bool:
    """Returns whether a moment was some time ago, in seconds.

    One that is still to come, by another clock, counts as now.
    """
    return max(0.0, time.time() - moment) >= age


@contextlib.contextmanager
def _try_lock(path: pathlib.Path, operation: int) -> Iterator[int]:
    """Locks a file, without waiting for it.

    Args:
        path: The path of the file, which is created if it is not there.
        operation: The kind of lock, for flock(2).

    Yields:
        The file descriptor of the lock.

    Raises:
        BlockingIOError: Another process has the lock.
        errors.SacristError: The file system has no locks.
    """
    lock = _open(path)
    try:
        _flock(lock, operation | fcntl.LOCK_NB, path)
        yield lock
    finally:
        os.close(lock)


def _is_file_of(lock: int, path: pathlib.Path) -> bool:
    """Returns whether the file of a lock is still the one at its path.

    Raises:
        FileNotFoundError: There is none at the path.
    """
    return os.path.samestat(os.fstat(lock), os.stat(path))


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
            if _is_file_of(lock, path):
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
    files: Mapping[str, str],
    toolchain: toolchain_lib.Toolchain,
    stdlib: str,
    environment: Mapping[str, str],
) -> dict[str, Any]:
    """Returns the part of a key that all the libraries of a build share.

    Args:
        arguments: What CMake gets to configure any library: the profile, the
            C++ standard and the flags, with the choice of standard library.
        files: The content of each file that hardens any library, by its name.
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
        "hardening": dict(files),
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
    options: Mapping[str, str],
    provider: str | None,
    shared: dict[str, Any],
) -> str:
    """Returns the key of the build of a library.

    Args:
        sources: The directory of the sources, which belongs to one commit of
            one repository.
        recipe: What the build depends on in the recipe of the library, or
            None if it has no recipe.
        options: The value of each CMake option that the manifest sets for the
            library, by its name.
        provider: The code of the dependency provider, for a library with
            `deps`, or None for one without. It has the directory of each of
            these in the cache, and so their keys.
        shared: What `shared_key` returns.

    Returns:
        The key, as text.
    """
    parts = {"sources": str(sources), "recipe": recipe, **shared}
    if options:
        # A library without any keeps the key that it had before there were
        # options, and its build.
        parts["options"] = dict(options)
    if provider is not None:
        # The same goes for one without `deps`.
        parts["provider"] = provider
    return json.dumps(parts, sort_keys=True)
