"""`sacrist add` and `sacrist remove`: edit the dependencies of a manifest.

Both change the manifest and the lockfile, or neither of them, as far as the
file system lets them. What the manifest becomes is read as a build reads it
before anything is written, so neither command can leave one that a build
refuses.
"""

from collections.abc import Callable, Iterator, Mapping
import contextlib
import difflib
import fcntl
import os
import pathlib
import signal
import sys
from typing import Any

from sacrist import dependencies
from sacrist import errors
from sacrist import files
from sacrist import lockfile as lockfile_lib
from sacrist import manifest as manifest_lib
from sacrist import package as package_lib
from sacrist import toml_edit

_TABLE = "dependencies"
_DEV_TABLE = "dev-dependencies"

# The signals that somebody ends sacrist with.
_SIGNALS = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)


def add(
    start: pathlib.Path,
    name: str,
    git: str,
    reference: tuple[package_lib.ReferenceKind, str] | None,
    is_dev: bool,
    locked: bool,
    verbose: bool,
) -> None:
    """Adds a dependency to the manifest, and its commit to the lockfile.

    The commit is found as a build finds it, which clones the repository. So
    is that of any other dependency that the lockfile lacks.

    Args:
        start: The directory that the user is in, which the package is
            searched from. A relative path of a repository starts there too.
        name: The name of the dependency.
        git: The URL or the path of its repository.
        reference: What says which commit to build, or None for the default
            branch.
        is_dev: Whether it is for the tests and the benchmarks alone.
        locked: Whether to fail if the lockfile needs to change.
        verbose: Whether to show the commands of git and their output.

    Raises:
        errors.SacristError: The name or the source is not valid, there is a
            dependency of that name, its commit cannot be found, the manifest
            has a mistake or cannot be edited, the lockfile cannot be used or,
            with `locked`, needs to change, or the files cannot be written.
    """
    package_lib.check_name(name, "dependency")
    root = package_lib.find_root(start)
    with _alone(root):
        _, manifest = package_lib.read_package(root)
        manifest.check()
        edited = _Files(root)
        values = _values(edited.text)
        for table in (_TABLE, _DEV_TABLE):
            if name in values.get(table, {}):
                entry = _shown(values[table][name])
                raise errors.SacristError(
                    f"{edited.manifest}: [{table}] already has {name} = {entry}"
                )
        table = _DEV_TABLE if is_dev else _TABLE
        source = {"git": _from_root(git, start, root)}
        if reference is not None:
            kind, value = reference
            source[kind.value] = value
        values[table] = {**values.get(table, {}), name: source}
        text = _edited(
            edited.manifest,
            "add",
            name,
            lambda: toml_edit.add(edited.text, table, name, source),
            values,
        )
        package, manifest = package_lib.read_package(root, text)
        manifest.check()
        lockfile = lockfile_lib.Lockfile(root)
        if locked:
            lockfile.check(package.all_dependencies)
        commits = dependencies.resolve(package, lockfile, verbose)
        edited.write(
            text, lambda: lockfile.update(package.all_dependencies, commits)
        )
    shown = package_lib.show_reference(*(reference or (None, "")))
    print(f"added {name} to [{table}], at {shown}", file=sys.stderr)


def remove(start: pathlib.Path, name: str, is_dev: bool, locked: bool) -> None:
    """Removes a dependency from the manifest and from the lockfile.

    That takes no repository. A dependency that the lockfile lacks is left for
    a build to lock.

    Args:
        start: The directory that the package is searched from.
        name: The name of the dependency.
        is_dev: Whether it is one for the tests and the benchmarks alone.
        locked: Whether to fail if the lockfile needs to change.

    Raises:
        errors.SacristError: There is no such dependency, what stays in the
            manifest has a mistake, the manifest cannot be edited, the
            lockfile cannot be used or, with `locked`, needs to change, or the
            files cannot be written.
    """
    table, other = (_DEV_TABLE, _TABLE) if is_dev else (_TABLE, _DEV_TABLE)
    root = package_lib.find_root(start)
    with _alone(root):
        _, manifest = package_lib.read_package(root)
        edited = _Files(root)
        values = _values(edited.text)
        names = values.get(table)
        if not isinstance(names, dict) or name not in names:
            # A mistake may be why it is not there.
            manifest.check()
            raise errors.SacristError(
                f"{edited.manifest}: [{table}] has no "
                f"{manifest_lib.show_name(name)}"
                + _hint(name, names or {}, other, values.get(other, {}))
            )
        values[table] = {key: names[key] for key in names if key != name}
        users = _users(values, name)
        if users:
            raise errors.SacristError(
                f"{edited.manifest}: {name} is in the deps of "
                f"{' and '.join(users)}: take it out of there first"
            )
        text = _edited(
            edited.manifest,
            "remove",
            name,
            lambda: toml_edit.remove(edited.text, table, name),
            values,
        )
        package, manifest = package_lib.read_package(root, text)
        manifest.check()
        lockfile = lockfile_lib.Lockfile(root)
        commits = {
            each.name: commit
            for each in package.all_dependencies
            if (commit := lockfile.commit(each)) is not None
        }
        kept = [
            each for each in package.all_dependencies if each.name in commits
        ]
        if locked:
            lockfile.check(kept)
        edited.write(text, lambda: lockfile.update(kept, commits))
    print(f"removed {name} from [{table}]", file=sys.stderr)


@contextlib.contextmanager
def _alone(root: pathlib.Path) -> Iterator[None]:
    """Keeps every other `add` and `remove` from editing a package.

    One that has to wait says so, as for the locks of the cache. A build does
    not take this lock.

    Args:
        root: The root of the package, which is what is locked: no file is left
            behind.
    """
    directory = os.open(root, os.O_RDONLY)
    try:
        # A network file system may have no lock for a directory. What was read
        # is compared before it is written all the same.
        with contextlib.suppress(OSError):
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(
                    "waiting for another sacrist to edit "
                    f"{package_lib.MANIFEST_NAME}",
                    file=sys.stderr,
                    flush=True,
                )
                fcntl.flock(directory, fcntl.LOCK_EX)
        yield
    finally:
        os.close(directory)


class _Files:
    """The manifest and the lockfile of a package, as they were read."""

    def __init__(self, root: pathlib.Path) -> None:
        """Reads the two files.

        Args:
            root: The root of the package.
        """
        self.manifest = root / package_lib.MANIFEST_NAME
        self._manifest_content = self.manifest.read_bytes()
        self._contents = {
            self.manifest: self._manifest_content,
            root / lockfile_lib.NAME: _content(root / lockfile_lib.NAME),
        }

    @property
    def text(self) -> str:
        """The text of the manifest."""
        return self._manifest_content.decode()

    def write(self, text: str, update_lockfile: Callable[[], None]) -> None:
        """Writes the manifest and then the lockfile.

        If sacrist is killed between the two, the next build brings the
        lockfile up to date.

        Args:
            text: The new text of the manifest.
            update_lockfile: Writes the lockfile.

        Raises:
            errors.SacristError: Something else changed one of them since they
                were read, or one cannot be written. The manifest is as it was,
                unless the message says that it could not be put back.
        """
        for path, content in self._contents.items():
            if _content(path) != content:
                raise errors.SacristError(
                    f"{path} was changed by something else in the meantime, "
                    "and was left as it is: run the command again"
                )
        with _uninterrupted():
            files.replace(self.manifest, text.encode())
            try:
                update_lockfile()
            except errors.SacristError as error:
                try:
                    files.replace(self.manifest, self._manifest_content)
                except errors.SacristError as another:
                    raise errors.SacristError(
                        f"{error}, and {self.manifest} stays changed: {another}"
                    ) from error
                raise


@contextlib.contextmanager
def _uninterrupted() -> Iterator[None]:
    """Has a signal that would end sacrist wait for the end of the block."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


def _content(path: pathlib.Path) -> bytes | None:
    """Returns the content of a file, or None if it is not there."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _values(text: str) -> dict[str, Any]:
    """Returns what the text of a manifest holds.

    Raises:
        manifest_lib.TomlError: It is not TOML.
    """
    # Any end of a line counts, as when the file is read.
    return manifest_lib.parsed(
        text.replace("\r\n", "\n").replace("\r", "\n"), "manifest"
    )


def _users(values: Mapping[str, Any], name: str) -> list[str]:
    """Returns the dependencies that have another one in their `deps`.

    Args:
        values: What the manifest holds, which may have mistakes.
        name: The name of the other one.
    """
    users = []
    for table in (_TABLE, _DEV_TABLE):
        entries = values.get(table)
        if not isinstance(entries, dict):
            continue
        for key, entry in entries.items():
            deps = entry.get("deps") if isinstance(entry, dict) else None
            if isinstance(deps, list) and name in deps:
                users.append(key)
    return users


def _from_root(git: str, start: pathlib.Path, root: pathlib.Path) -> str:
    """Returns the repository that the user names, as the manifest has it.

    Args:
        git: Its URL or its path, from the directory that the user is in.
        start: That directory, with no link in it.
        root: The root of the package, which a path in the manifest starts
            from.
    """
    if (
        not git
        or start == root
        or os.path.isabs(git)
        or not dependencies.is_path(git)
    ):
        return git
    path = os.path.relpath(start / git, root)
    # One such as `host:name` is the address of a server.
    return path if dependencies.is_path(path) else f"./{path}"


def _edited(
    path: pathlib.Path,
    action: str,
    name: str,
    edit: Callable[[], str],
    expected: dict[str, Any],
) -> str:
    """Edits the text of a manifest, and checks that nothing else changed.

    Args:
        path: The manifest.
        action: What the edit does, "add" or "remove".
        name: The name of the dependency that it does it to.
        edit: Returns the new text.
        expected: What the new text has to hold, in the same order.

    Returns:
        The new text.

    Raises:
        errors.SacristError: The text is written in a way that cannot be
            edited.
    """
    try:
        text = edit()
        if _comparable(_values(text)) == _comparable(expected):
            return text
    except (toml_edit.EditError, manifest_lib.TomlError, RecursionError):
        # tomlkit reads deeper tables than it can write.
        pass
    raise errors.SacristError(
        f"{path}: sacrist cannot edit this file without changing something "
        f"else in it: {action} {name} by hand"
    )


def _comparable(values: Mapping[str, Any]) -> str:
    """Returns what a manifest holds, as a text that has the order too.

    The place of the tables of the dependencies does not count, and one with no
    dependency is the same as none. A number that is not one, `nan`, is the same
    as another.
    """
    tables = (_TABLE, _DEV_TABLE)
    rest = {name: value for name, value in values.items() if name not in tables}
    return repr([rest, *(values.get(table, {}) for table in tables)])


def _hint(
    name: str, names: Mapping[str, Any], other: str, others: Mapping[str, Any]
) -> str:
    """Says what may have been meant by a dependency that is not there.

    Args:
        name: Its name.
        names: The dependencies of the table that it was searched in.
        other: The name of the other table.
        others: The dependencies of that one.

    Returns:
        The end of the error, or nothing.
    """
    if name in others:
        how = "with --dev" if other == _DEV_TABLE else "without --dev"
        return f": it is in [{other}], which is edited {how}"
    close = difflib.get_close_matches(name, names, n=1)
    return f": did you mean {close[0]}?" if close else ""


def _shown(value: object) -> str:
    """Returns a dependency in one line, as the manifest could have it."""
    if not isinstance(value, dict):
        return manifest_lib.show(value)
    entries = [
        f"{manifest_lib.show_name(key)} = {_shown(item)}"
        for key, item in value.items()
    ]
    return f"{{ {', '.join(entries)} }}" if entries else "{}"
