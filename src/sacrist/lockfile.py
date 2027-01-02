"""The lockfile of a package: the exact commit of each dependency.

`sacrist.lock` is TOML, beside the manifest, and is meant to be committed:

    version = 1

    [[package]]
    name = "fmt"
    source = { git = "https://github.com/fmtlib/fmt", tag = "12.1.0" }
    commit = "<the whole hash>"

There is one `[[package]]` for each dependency, sorted by name. `source` is
what the manifest asked for, as it is there: an entry whose source is no
longer that of the manifest does not count. It has `git` alone for the default
branch of the repository.
"""

from collections.abc import Mapping, Sequence
import dataclasses
import json
import os
import pathlib
import re
from typing import Any

from sacrist import errors
from sacrist import manifest as manifest_lib
from sacrist import package as package_lib

NAME = "sacrist.lock"

# The version of the format, which changes with any other key or meaning.
_VERSION = 1

# A whole hash, with SHA-1 or SHA-256. It becomes the name of a directory and
# an argument of git.
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

_FILE = "the file"
_FILE_KEYS = {
    "version": manifest_lib.Key(
        "an integer", lambda value: type(value) is int, required=True
    ),
    "package": manifest_lib.Key(
        "an array of tables",
        lambda value: (
            isinstance(value, list)
            and all(isinstance(item, dict) for item in value)
        ),
    ),
}
_PACKAGE_KEYS = {
    "name": manifest_lib.Key(
        "the name of a dependency",
        lambda value: isinstance(value, str) and package_lib.is_name(value),
        required=True,
    ),
    "source": manifest_lib.Key(
        "a table", lambda value: isinstance(value, dict), required=True
    ),
    "commit": manifest_lib.Key(
        "the whole hash of a commit, in lowercase",
        lambda value: (
            isinstance(value, str) and _COMMIT.fullmatch(value) is not None
        ),
        required=True,
    ),
}
_SOURCE_KEYS = {
    "git": manifest_lib.string_key(required=True),
    **{
        kind.value: manifest_lib.string_key()
        for kind in package_lib.ReferenceKind
    },
}


@dataclasses.dataclass(frozen=True)
class _Source:
    """What a manifest asks for.

    Attributes:
        git: The URL or the path of the repository, as the manifest has it.
        kind: What `reference` is, or None for the default branch.
        reference: The tag, the hash or the branch, as the manifest has it.
            Empty for the default branch.
    """

    git: str
    kind: package_lib.ReferenceKind | None
    reference: str

    def __str__(self) -> str:
        """Returns the source as a message shows it."""
        reference = package_lib.show_reference(self.kind, self.reference)
        return f"{reference} of {manifest_lib.show(self.git)}"


@dataclasses.dataclass(frozen=True)
class _Entry:
    """What the lockfile holds of a dependency.

    Attributes:
        source: What the manifest asked for.
        commit: The whole hash of the commit that it was then.
    """

    source: _Source
    commit: str


class Lockfile:
    """The lockfile of a package, which may not be there yet."""

    def __init__(self, root: pathlib.Path) -> None:
        """Reads the lockfile.

        Args:
            root: The root of the package.

        Raises:
            errors.SacristError: The file has a version that is not known,
                or is not a lockfile.
            OSError: The file cannot be read.
        """
        self._path = root / NAME
        self._entries = _read(self._path)

    def commit(self, dependency: package_lib.Dependency) -> str | None:
        """Returns the commit that a dependency is locked to.

        Args:
            dependency: The dependency, as the manifest has it now.

        Returns:
            The whole hash, or None if the lockfile does not have the
            dependency or has it for something else in the manifest.
        """
        entry = self._entries.get(dependency.name)
        if entry is None or entry.source != _source(dependency):
            return None
        return entry.commit

    def check(self, dependencies: Sequence[package_lib.Dependency]) -> None:
        """Checks that the lockfile is the one that a build would leave.

        Args:
            dependencies: The dependencies of the package.

        Raises:
            errors.SacristError: The lockfile needs to change. The message
                says how.
        """
        sources = {each.name: _source(each) for each in dependencies}
        changes = []
        for name in sorted({*sources, *self._entries}):
            source, entry = sources.get(name), self._entries.get(name)
            if source is None:
                changes.append(f"remove {name}")
            elif entry is None:
                changes.append(f"add {name}, at {source}")
            elif entry.source != source:
                changes.append(
                    f"change {name}, from {entry.source} to {source}"
                )
        if changes:
            raise errors.SacristError(
                f"{self._path} needs to change, which --locked does not "
                "allow. Without it, this command would:"
                + "".join(f"\n  {change}" for change in changes)
            )

    def update(
        self,
        dependencies: Sequence[package_lib.Dependency],
        commits: Mapping[str, str],
    ) -> None:
        """Writes the lockfile, unless it already says the same.

        Args:
            dependencies: The dependencies of the package.
            commits: The commit of each one, by its name.

        Raises:
            errors.SacristError: The file cannot be written. It is as it
                was.
        """
        entries = {
            each.name: _Entry(_source(each), commits[each.name])
            for each in dependencies
        }
        if entries != self._entries:
            _replace(self._path, _toml(entries))
            self._entries = entries


def _source(dependency: package_lib.Dependency) -> _Source:
    """Returns what the manifest asks for, of what it says of a dependency."""
    return _Source(dependency.git, dependency.kind, dependency.reference)


def _read(path: pathlib.Path) -> dict[str, _Entry]:
    """Reads a lockfile.

    Args:
        path: The file.

    Returns:
        The entries, by the name of the dependency. Empty if there is no
        file.

    Raises:
        errors.SacristError: The file has a version that is not known, or
            is not a lockfile.
        OSError: The file cannot be read.
    """
    try:
        # As in the manifest, a carriage return alone is a mistake.
        values = manifest_lib.parsed(
            path.read_bytes().decode("utf-8"), "lockfile"
        )
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError as error:
        raise _damaged(f"{path}: the file is not UTF-8 text") from error
    except manifest_lib.TomlError as error:
        raise _damaged(f"{path}{error}") from error
    # First of all: another version may have anything else in it.
    version = values.get("version")
    if type(version) is int and version != _VERSION:
        raise errors.SacristError(
            f"{path}: the file has version {manifest_lib.show(version)} of "
            f"the format, and this sacrist only knows version {_VERSION}. Use "
            "a newer sacrist, or delete the file to lock every dependency "
            "again"
        )
    problems: list[str] = []
    entries = _entries(values, problems)
    if problems:
        # The first one is enough to know that the file is not as it was.
        raise _damaged(f"{path}: {problems[0].removeprefix(f'{_FILE}: ')}")
    return entries


def _entries(values: dict[str, Any], problems: list[str]) -> dict[str, _Entry]:
    """Returns the entries of a lockfile.

    Args:
        values: What the file holds.
        problems: Where to add what is wrong with it.

    Returns:
        The entries that have no mistake, by the name of the dependency.
    """
    entries: dict[str, _Entry] = {}
    file = manifest_lib.Table(problems, _FILE, _FILE_KEYS, values)
    for number, value in enumerate(file.get("package", []), start=1):
        where = f"[[package]] #{number}"
        table = manifest_lib.Table(problems, where, _PACKAGE_KEYS, value)
        name, commit = table.get("name"), table.get("commit")
        source = manifest_lib.Table(
            problems,
            f"the source of {where}",
            _SOURCE_KEYS,
            table.get("source"),
        )
        git = source.get("git")
        given = [
            (kind, reference)
            for kind in package_lib.ReferenceKind
            if (reference := source.get(kind.value)) is not None
        ]
        kind, reference = given[0] if given else (None, "")
        if len(given) > 1:
            problems.append(
                f"{source.where}: only one of tag, rev and branch may be set"
            )
        elif name in entries:
            table.report(
                "name", f"is {manifest_lib.show(name)}, which another one has"
            )
        elif None not in (name, commit, git):
            entry = _Entry(_Source(git, kind, reference), commit)
            if not package_lib.is_commit_of(kind, reference, commit):
                table.report(
                    "commit",
                    f"is {manifest_lib.show(commit)}, which is not the rev of "
                    "its source",
                )
            entries[name] = entry
    return entries


def _damaged(problem: str) -> errors.SacristError:
    """Returns the error of a file that is not a lockfile.

    Args:
        problem: The path of the file, and what is wrong with it.

    Returns:
        The error, which says what to do.
    """
    return errors.SacristError(
        f"{problem}. Restore the file, or delete it to lock every "
        "dependency again"
    )


def _toml(entries: Mapping[str, _Entry]) -> str:
    """Returns the content of a lockfile.

    Args:
        entries: The entries, by the name of the dependency.

    Returns:
        The content. It is the same for the same entries in any order.
    """
    lines = [f"version = {_VERSION}"]
    for name, entry in sorted(entries.items()):
        source = entry.source
        keys = [f"git = {_quoted(source.git)}"]
        if source.kind is not None:
            keys.append(f"{source.kind.value} = {_quoted(source.reference)}")
        lines += [
            "",
            "[[package]]",
            f"name = {_quoted(name)}",
            f"source = {{ {', '.join(keys)} }}",
            f"commit = {_quoted(entry.commit)}",
        ]
    return "".join(f"{line}\n" for line in lines)


def _quoted(text: str) -> str:
    """Returns a text as a string of TOML.

    That is how JSON writes it, but for one control character that only TOML
    escapes.
    """
    return json.dumps(text, ensure_ascii=False).replace("\x7f", "\\u007f")


def _replace(path: pathlib.Path, content: str) -> None:
    """Writes a file, which has its old content until it has the new one.

    Args:
        path: The file. If it is a link, the file that it points to is
            written, and the link stays.
        content: The new content.

    Raises:
        errors.SacristError: The file cannot be written. It is as it was.
    """
    target = pathlib.Path(os.path.realpath(path))
    temporary = target.with_name(f".{target.name}.{os.getpid()}")
    try:
        try:
            temporary.write_text(content, encoding="utf-8", newline="\n")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    except OSError as error:
        # The error of the system names the temporary file.
        raise errors.SacristError(
            f"could not write {path}: {error.strerror}"
        ) from error
