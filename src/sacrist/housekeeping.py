"""`sacrist cache`: show what the cache takes, and delete what is not used."""

import collections
import os
import pathlib
import re
import sys

from sacrist import cache
from sacrist import disk
from sacrist import errors

# What each directory of the cache has an entry for.
_KINDS = {"git": "clone", "build": "build"}

# What tells an entry from before the locks, in each directory of the cache: a
# bare repository or one that was not whole yet, and what sacrist asks CMake for
# before anything else.
_OLD_MARKS = {
    "git": ("repository/HEAD", ".repository.*"),
    "build": ("build/.cmake/api/v1/query/codemodel-v2",),
}

# The name of an entry.
_ENTRY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*-[0-9a-f]{16}")


def show(home: pathlib.Path) -> None:
    """Shows the space that the clones and the builds take.

    The history of a library is the same files in its clone and in its
    builds, which count with the clone.

    Args:
        home: The directory of the cache, which may not be there.

    Raises:
        errors.SacristError: Something else is in the place of a directory of
            the cache.
    """
    counted: set[tuple[int, int]] = set()
    rows = []
    total = 0
    for directory, kind in _KINDS.items():
        entries = _entries(home, directory)
        size = sum(disk.added_size(entry, counted) for entry in entries)
        rows.append((_count(len(entries), kind), size))
        total += size
    rows.append(("total", total))
    width = max(len(name) for name, _ in rows)
    print(f"{home}:")
    for name, size in rows:
        print(f"  {name:{width}}  {disk.size_text(size)}")


def prune(home: pathlib.Path, age: int) -> None:
    """Deletes the clones and the builds that were not used for some time.

    What interrupted work left in the ones that stay goes too, at the same age.
    An entry that is in use is left alone, and so is one that cannot be deleted:
    the others are deleted all the same.

    Args:
        home: The directory of the cache, which may not be there.
        age: The time, in seconds.

    Raises:
        errors.SacristError: Something could not be deleted, something else is
            in the place of a directory of the cache, or its file system has
            no locks.
    """
    removal = disk.Removal()
    numbers = collections.Counter(dict.fromkeys(_KINDS.values(), 0))
    leftovers = failures = 0
    # Both are read first: a mistake is found before anything is deleted.
    found = {
        kind: _entries(home, directory) for directory, kind in _KINDS.items()
    }
    for kind, entries in found.items():
        for entry in entries:
            try:
                if cache.delete_unused(entry, age, removal):
                    numbers[kind] += 1
                elif cache.delete_leftovers(entry, age, removal):
                    leftovers += 1
            except BlockingIOError:
                _say(f"keeping the {kind} {entry.name}, which is in use")
            except FileNotFoundError:
                # Another process deleted it first.
                continue
            except OSError as error:
                _say(f"warning: could not delete {entry}: {error}")
                failures += 1
    what = " and ".join(
        _count(number, kind) for kind, number in numbers.items()
    )
    if leftovers:
        what += f", and the leftovers in {leftovers} more"
    disk.say_removed(what, removal)
    if failures:
        raise errors.SacristError("some of the cache could not be deleted")


def _entries(home: pathlib.Path, name: str) -> list[pathlib.Path]:
    """Finds the entries of a directory of the cache.

    Whatever else is there was not put there by sacrist, which may have been
    given a home that is not its own.

    Args:
        home: The directory of the cache, which may not be there.
        name: The name of the directory in it.

    Returns:
        The directories of the entries, in order.

    Raises:
        errors.SacristError: The home or the directory is something else.
    """
    directory = home / name
    for path in (home, directory):
        if not path.is_dir():
            # A link to nothing is there too.
            if os.path.lexists(path):
                raise errors.SacristError(f"{path} is not a directory")
            return []
    return sorted(
        path
        for path in directory.iterdir()
        if _ENTRY.fullmatch(path.name)
        and path.is_dir()
        and not path.is_symlink()
        and (
            cache.has_lock(path)
            or any(any(path.glob(mark)) for mark in _OLD_MARKS[name])
        )
    )


def _count(number: int, kind: str) -> str:
    """Returns a number of things of a kind, such as `2 builds`."""
    return f"{number} {kind}" if number == 1 else f"{number} {kind}s"


def _say(message: str) -> None:
    """Tells the user what happens to an entry, on stderr."""
    print(message, file=sys.stderr)
