"""What files take on the disk, and their deletion.

No link is followed, and a file with several names, which are hard links, takes
its space once.
"""

import collections
from collections.abc import Iterator
import contextlib
import dataclasses
import os
import pathlib
import shutil
import stat
import sys
import tempfile


@dataclasses.dataclass
class Removal:
    """What deletions removed, one after the other.

    Attributes:
        files: The number of files and links, without the directories.
        size: The space that the disk got back, in bytes.
    """

    files: int = 0
    size: int = 0

    def add(self, files: int, size: int) -> None:
        """Adds what one more deletion removed."""
        self.files += files
        self.size += size


def added_size(path: pathlib.Path, counted: set[tuple[int, int]]) -> int:
    """Returns the space that a path and all below it take.

    Args:
        path: The path.
        counted: The files that were counted before, which are left out. Those
            that are counted now are added to it.

    Returns:
        The space, in bytes.
    """
    size = 0
    for status in _statuses(path):
        file = (status.st_dev, status.st_ino)
        if file not in counted:
            counted.add(file)
            size += allocated(status)
    return size


def last_change(path: pathlib.Path) -> float:
    """Returns when a path or anything below it was last written.

    Returns:
        The newest modification time, in seconds, or 0 if nothing is there.
    """
    return max((status.st_mtime for status in _statuses(path)), default=0.0)


def allocated(status: os.stat_result) -> int:
    """Returns the space that a file takes, which is not its length."""
    return status.st_blocks * 512


def remove(path: pathlib.Path, removal: Removal) -> None:
    """Deletes a path and all below it, what is read-only included.

    A directory first gets a name that starts with a dot, beside its own: if
    the deletion is interrupted, nothing that lacks files has the name.

    Args:
        path: The path. If it is a link, only the link is deleted.
        removal: What was removed is added to it, even after a failure. The
            space of a file that has a name elsewhere, which the disk does not
            get back, is left out.

    Raises:
        OSError: Something cannot be deleted. The rest may be gone.
    """
    if path.is_symlink() or not path.is_dir():
        files, size = _contents(path)
        path.unlink()
        removal.add(files, size)
        return
    hidden = pathlib.Path(tempfile.mkdtemp(prefix=".removed.", dir=path.parent))
    try:
        path.replace(hidden)
    except OSError:
        hidden.rmdir()
        raise
    _make_writable(hidden)
    files, size = _contents(hidden)
    try:
        shutil.rmtree(hidden)
    finally:
        files_left, size_left = _contents(hidden)
        removal.add(files - files_left, size - size_left)


def size_text(size: int) -> str:
    """Returns a number of bytes as the user reads it, such as `4.5MiB`."""
    if size < 1024:
        return f"{size}B"
    number = float(size)
    for unit in ("KiB", "MiB", "GiB"):
        number /= 1024
        if number < 1024:
            return f"{number:.1f}{unit}"
    return f"{number / 1024:.1f}TiB"


def say_removed(what: str, removal: Removal) -> None:
    """Tells the user what a command removed, and the space that it took."""
    total = f", {size_text(removal.size)} total" if removal.size else ""
    print(f"removed {what}{total}", file=sys.stderr)


def _statuses(path: pathlib.Path) -> Iterator[os.stat_result]:
    """Yields the status of a path and of all below it.

    What another process deletes in the meantime is left out, and so is what
    cannot be read.
    """
    try:
        status = path.lstat()
    except FileNotFoundError:
        return
    yield status
    if not stat.S_ISDIR(status.st_mode):
        return
    for directory, directories, files in os.walk(path):
        for name in (*directories, *files):
            with contextlib.suppress(OSError):
                yield os.lstat(os.path.join(directory, name))


def _contents(path: pathlib.Path) -> tuple[int, int]:
    """Returns what the deletion of a path and of all below it would remove.

    Returns:
        The number of files and links, and the space that the disk would get
        back, in bytes.
    """
    names: collections.Counter[tuple[int, int]] = collections.Counter()
    files = size = 0
    for status in _statuses(path):
        if stat.S_ISDIR(status.st_mode):
            size += allocated(status)
            continue
        files += 1
        file = (status.st_dev, status.st_ino)
        names[file] += 1
        # The disk gets the space back with the last name.
        if names[file] == status.st_nlink:
            size += allocated(status)
    return files, size


def _make_writable(root: pathlib.Path) -> None:
    """Lets the files of a directory and of those below it be deleted.

    That takes a directory that can be written. The files may be read-only.
    """
    _add_permissions(root)
    for directory, directories, _ in os.walk(root):
        for name in directories:
            path = pathlib.Path(directory, name)
            # A link may lead to a directory elsewhere.
            if not path.is_symlink():
                _add_permissions(path)


def _add_permissions(directory: pathlib.Path) -> None:
    """Gives the user every permission on a directory that they own."""
    mode = stat.S_IMODE(directory.stat().st_mode)
    if mode & stat.S_IRWXU != stat.S_IRWXU:
        # That of somebody else may have nothing to delete.
        with contextlib.suppress(PermissionError):
            directory.chmod(mode | stat.S_IRWXU)
