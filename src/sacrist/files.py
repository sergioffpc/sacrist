"""Writes the files that the user keeps, each one whole or not at all."""

import contextlib
import os
import pathlib
import shutil

from sacrist import errors


def replace(path: pathlib.Path, content: bytes) -> None:
    """Writes a file, which has its old content until it has the new one.

    Args:
        path: The file, which may not be there yet. If it is a link, the file
            that it points to is written, and the link stays. A file that is
            there keeps its permissions.
        content: The new content.

    Raises:
        errors.SacristError: The file cannot be written. It is as it was.
    """
    target = pathlib.Path(os.path.realpath(path))
    temporary = target.with_name(f".{target.name}.{os.getpid()}")
    try:
        try:
            temporary.write_bytes(content)
            with contextlib.suppress(FileNotFoundError):
                shutil.copymode(target, temporary)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as error:
        # The error of the system names the temporary file.
        raise errors.SacristError(
            f"could not write {path}: {error.strerror}"
        ) from error
