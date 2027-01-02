"""Reads a manifest and collects what is wrong with it.

Whatever reads a table of the manifest does it through a `Table`, with the
keys that the table takes. A mistake does not stop the reading: it is
recorded, and `Manifest.check` reports them all at once.
"""

from collections.abc import Callable, Mapping
import dataclasses
import difflib
import pathlib
import re
import sys
import tomllib
from typing import Any
import unicodedata

from sacrist import errors

# The tables that the design plans for later versions.
_PLANNED_TABLES = (
    "override",
    "workspace",
)

# Where tomllib says, at the end of its message, that a mistake is.
_POSITION = re.compile(r"(.*) \(at line (\d+), column (\d+)\)")
_AT_THE_END = " (at end of document)"

# A key that TOML takes without quotes, which is shown without them.
_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")

# How much of a name or of a value an error shows.
_MAX_CHARACTERS = 120
_MAX_ITEMS = 8

# How a string of the manifest is shown: as TOML would have it. Whatever
# is in the other categories, such as the escape that starts a sequence
# for the terminal or a character that changes the direction of the text,
# is shown by its code.
_ESCAPES = {'"': '\\"', "\\": "\\\\", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_UNSAFE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


class ManifestError(errors.SacristError):
    """A manifest with mistakes.

    Attributes:
        problems: One message for each mistake, starting with the path of
            the manifest.
    """

    def __init__(self, problems: list[str]) -> None:
        """Creates the error.

        Args:
            problems: One message for each mistake.
        """
        super().__init__("\n".join(problems))
        self.problems = problems


class Float(float):
    """A number with a fraction or an exponent, which is shown as written.

    One such as 1.10 may be a version, which is not 1.1.
    """

    def __init__(self, text: str) -> None:
        """Creates the number.

        Args:
            text: The number, as the manifest has it.
        """
        self._text = text

    def __str__(self) -> str:
        """Returns the text that the manifest has."""
        return self._text


@dataclasses.dataclass(frozen=True)
class Key:
    """A key that a table of the manifest takes.

    Attributes:
        accepted: What the value must be, as it follows "must be" in an
            error.
        is_valid: Returns whether a value is one that the key accepts.
        required: Whether the table must have the key.
    """

    accepted: str
    is_valid: Callable[[object], bool]
    required: bool = False


def string_key(required: bool = False) -> Key:
    """Describes a key whose value is a string.

    Args:
        required: Whether the table must have the key.

    Returns:
        The key.
    """
    return Key("a string", lambda value: isinstance(value, str), required)


def boolean_key() -> Key:
    """Returns a key whose value is true or false."""
    return Key("true or false", lambda value: isinstance(value, bool))


def string_array_key() -> Key:
    """Returns a key whose value is an array of strings."""
    return Key(
        "an array of strings",
        lambda value: (
            isinstance(value, list)
            and all(isinstance(item, str) for item in value)
        ),
    )


def choice_key(*values: object) -> Key:
    """Describes a key whose value is one of a few.

    Args:
        *values: The values that the key accepts.

    Returns:
        The key.
    """
    shown = [show(value) for value in values]
    accepted = " or ".join(shown)
    if len(shown) > 2:
        accepted = f"one of {', '.join(shown[:-1])} or {shown[-1]}"
    # A bool is an int, and 20.0 equals 20: neither is 20.
    return Key(
        accepted,
        lambda value: any(
            type(value) is type(other) and value == other for other in values
        ),
    )


def any_key() -> Key:
    """Returns a key whose value sacrist does not read."""
    return Key("anything", lambda value: True)


def show(value: object) -> str:
    """Returns a value of the manifest as an error shows it.

    Everything that an error says of what the manifest holds goes through
    here: nothing that the manifest holds can start another line or reach
    the terminal as anything but text, and nothing is shown at length.

    Args:
        value: The value, as tomllib gives it.

    Returns:
        The value, close to how TOML writes it, in one line. A string has
        its control characters and those that change the direction of the
        text escaped. What is long is cut, with a mark that says how long
        it is.
    """
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        start = "".join(map(_escaped, value[:_MAX_CHARACTERS]))
        return f'"{start}"' + _cut_mark(len(value), _MAX_CHARACTERS)
    if isinstance(value, dict):
        return "a table"
    if isinstance(value, list):
        if value and all(isinstance(item, dict) for item in value):
            return "an array of tables"
        # An array in an array is not shown, however deep the arrays go.
        items = [
            "[...]" if isinstance(item, list) and item else show(item)
            for item in value[:_MAX_ITEMS]
        ]
        if len(value) > _MAX_ITEMS:
            items.append(f"... ({len(value)} items)")
        return f"[{', '.join(items)}]"
    try:
        text = str(value)
    except ValueError:
        # An integer written in hexadecimal can have more digits than
        # Python turns into decimal ones.
        text = f"{value:#x}"
    return text[:_MAX_CHARACTERS] + _cut_mark(len(text), _MAX_CHARACTERS)


def show_name(name: str) -> str:
    """Returns the name of a key or of a table as an error shows it.

    Args:
        name: The name.

    Returns:
        The name, as it is when TOML takes it without quotes and it is not
        long, and as `show` returns a string otherwise.
    """
    if _BARE_KEY.fullmatch(name) and len(name) <= _MAX_CHARACTERS:
        return name
    return show(name)


class Table:
    """A table of the manifest, and the keys that it takes."""

    def __init__(
        self,
        problems: list[str],
        where: str,
        keys: Mapping[str, Key],
        values: Mapping[str, Any] | None,
    ) -> None:
        """Reports what the table has that it does not take.

        That is a key that is not one of its keys, a value that its key
        does not accept, and a required key that is missing.

        Args:
            problems: The mistakes found so far, which this adds to.
            where: The table as an error names it, such as `[package]`.
            keys: The keys that the table takes.
            values: The table, or None for one that the manifest does not
                have, where nothing is reported as missing.
        """
        self._problems = problems
        self._where = where
        self._keys = keys
        self._given = frozenset(values or ())
        self._reported: set[str] = set()
        self._values: dict[str, Any] = {}
        for key, value in (values or {}).items():
            if key in keys:
                if keys[key].is_valid(value):
                    self._values[key] = value
                    continue
                problem = f"is {show(value)}, but must be {keys[key].accepted}"
            else:
                hint = _hint(key, list(keys), "the keys are {}")
                shown = show(value)
                if shown in ("a table", "an array of tables"):
                    problem = f"is {shown}, which {where} does not take: {hint}"
                else:
                    problems.append(
                        f"{where}: unknown key {show_name(key)}: {hint}"
                    )
                    continue
            self.report(key, problem)
        for key, spec in keys.items():
            if spec.required and values is not None and key not in values:
                self.report(key, f"is missing: it must be {spec.accepted}")

    @property
    def where(self) -> str:
        """The table as an error names it, such as `[package]`."""
        return self._where

    def get(self, key: str, default: Any = None) -> Any:
        """Returns the value of a key.

        Args:
            key: The key, one of those that the table takes.
            default: What to return for a key that the table does not have,
                or has with a value that the key does not accept.

        Returns:
            The value.

        Raises:
            KeyError: The table does not take the key.
        """
        if key not in self._keys:
            raise KeyError(key)
        return self._values.get(key, default)

    def has(self, key: str) -> bool:
        """Returns whether the table has a key, with a valid value or not."""
        return key in self._given

    def report(self, key: str, message: str) -> None:
        """Reports a mistake in a key of the table, once.

        Args:
            key: The key.
            message: What is wrong, as it follows the key in a sentence.
                What it says of the manifest is as `show` returns it.
        """
        problem = f"{self._where}: {show_name(key)} {message}"
        if problem not in self._reported:
            self._reported.add(problem)
            self._problems.append(problem)


class Manifest:
    """The manifest of a package, as its tables are read."""

    def __init__(self, path: pathlib.Path, text: str | None = None) -> None:
        """Parses the manifest.

        Args:
            path: The file.
            text: What to read in place of its content, if anything.

        Raises:
            ManifestError: The file is not valid TOML.
            OSError: The file cannot be read.
        """
        self._path = path
        self._problems: list[str] = []
        # How an error names each table that was read: only the others
        # are unknown.
        self._tables: dict[str, str] = {}
        try:
            if text is None:
                # Python would make a line break of a carriage return alone,
                # which TOML does not allow.
                text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise ManifestError(
                [f"{path}: the file is not UTF-8 text"]
            ) from error
        try:
            self._values = parsed(text, "manifest")
        except TomlError as error:
            raise ManifestError([f"{path}{error}"]) from error

    def table(
        self, name: str, keys: Mapping[str, Key], required: bool = False
    ) -> Table:
        """Returns a table of the manifest.

        Args:
            name: The name of the table, such as `package`.
            keys: The keys that the table takes.
            required: Whether the manifest must have the table.

        Returns:
            The table. It is empty when the manifest does not have it, or
            has something else under its name, which is reported.
        """
        where = self._tables[name] = f"[{name}]"
        values = self._values.get(name)
        if values is None and required:
            self._problems.append(f"the {where} table is missing")
        elif values is not None and not isinstance(values, dict):
            self._problems.append(
                f"{name} is {show(values)}, but must be a table, as in {where}"
            )
            values = None
        return Table(self._problems, where, keys, values)

    def tables(self, name: str, keys: Mapping[str, Key]) -> list[Table]:
        """Returns the tables of an array of tables of the manifest.

        Args:
            name: The name of the array, such as `bin`.
            keys: The keys that each table takes.

        Returns:
            The tables, in the order of the manifest. There is none when
            the manifest has something else under the name, which is
            reported.
        """
        where = self._tables[name] = f"[[{name}]]"
        values = self._values.get(name, [])
        if not isinstance(values, list) or not all(
            isinstance(value, dict) for value in values
        ):
            self._problems.append(
                f"{name} is {show(values)}, but must be an array of "
                f"tables, as in {where}"
            )
            return []
        return [
            Table(self._problems, f"{where} #{number}", keys, value)
            for number, value in enumerate(values, start=1)
        ]

    def named_tables(
        self, name: str, keys: Mapping[str, Mapping[str, Key]]
    ) -> dict[str, Table]:
        """Returns the tables of a table that holds nothing but tables.

        Args:
            name: The name of the table that holds them, such as `profile`.
            keys: The keys that each table takes, by the name of the table.

        Returns:
            Every table, by its name. One is empty when the manifest does
            not have it, or has something else under its name, which is
            reported. So is any name that is not in `keys`.
        """
        self._tables[name] = f"[{name}]"
        shown = {child: f"[{name}.{child}]" for child in keys}
        values = self._values.get(name, {})
        if not isinstance(values, dict):
            self._problems.append(
                f"{name} is {show(values)}, but must hold tables, as in "
                f"{next(iter(shown.values()))}"
            )
            values = {}
        for child, value in values.items():
            if child not in keys:
                where = f"{name}.{show_name(child)}"
                hint = _hint(
                    child, list(keys), "the tables are {}", shown.__getitem__
                )
                self._problems.append(
                    f"unknown table [{where}]: {hint}"
                    if isinstance(value, dict)
                    else f"[{name}]: unknown key {show_name(child)}: {hint}"
                )
            elif not isinstance(value, dict):
                self._problems.append(
                    f"[{name}]: {child} is {show(value)}, but must be a "
                    f"table, as in {shown[child]}"
                )
        return {
            child: Table(
                self._problems,
                shown[child],
                child_keys,
                value if isinstance(value := values.get(child), dict) else None,
            )
            for child, child_keys in keys.items()
        }

    def chosen_tables(
        self,
        name: str,
        keys: Mapping[str, Key],
        broken_rule: Callable[[str], str | None],
    ) -> dict[str, Table]:
        """Returns the tables of a table whose names the manifest chooses.

        Args:
            name: The name of the table that holds them, such as
                `dependencies`.
            keys: The keys that each of them takes.
            broken_rule: Returns what a name must do and does not, as it
                follows "must" in an error, or None for one that a table may
                have.

        Returns:
            Each table, by its name, in the order of the manifest. One with
            a name that breaks the rule, or that is not a table, is
            reported and left out.
        """
        where = self._tables[name] = f"[{name}]"
        values = self._values.get(name, {})
        if not isinstance(values, dict):
            self._problems.append(
                f"{name} is {show(values)}, but must be a table, as in {where}"
            )
            return {}
        tables = {}
        for child, value in values.items():
            shown = show_name(child)
            if rule := broken_rule(child):
                self._problems.append(
                    f"{where}: {shown} is not a valid name: it must {rule}"
                )
            elif not isinstance(value, dict):
                self._problems.append(
                    f"{where}: {shown} is {show(value)}, but must be a "
                    f"table, as in [{name}.{shown}]"
                )
            else:
                tables[child] = Table(
                    self._problems, f"[{name}.{shown}]", keys, value
                )
        return tables

    def report(self, where: str, message: str) -> None:
        """Reports a mistake that is not in a key of a table.

        Args:
            where: The table that it is in, as an error names it.
            message: What is wrong. What it says of the manifest is as `show`
                returns it.
        """
        self._problems.append(f"{where}: {message}")

    def check(self) -> None:
        """Reports every mistake found, once all the tables were read.

        Raises:
            ManifestError: The manifest has a mistake in a table that was
                read, or something that is no table that was read.
        """
        problems = list(self._problems)
        for name, value in self._values.items():
            if name in self._tables:
                continue
            if name in _PLANNED_TABLES:
                problems.append(
                    f"[{name}] is not supported yet: it is planned for a "
                    "later version of sacrist"
                )
                continue
            hint = _hint(
                name,
                list(self._tables),
                "the tables are {}",
                self._tables.__getitem__,
            )
            if show(value) in ("a table", "an array of tables"):
                problems.append(f"unknown table [{show_name(name)}]: {hint}")
            else:
                problems.append(
                    f"unknown key {show_name(name)} outside a table: {hint}"
                )
        if problems:
            raise ManifestError(
                [f"{self._path}: {problem}" for problem in problems]
            )


class TomlError(Exception):
    """Text that is not TOML: where the mistake is, and what it is."""


def parsed(text: str, kind: str) -> dict[str, Any]:
    """Parses the text of a manifest or of a lockfile.

    Args:
        text: The text.
        kind: What the file is, as an error names it.

    Returns:
        What the file holds.

    Raises:
        TomlError: The text is not TOML that can be read. The message
            is what follows the path of the file in an error.
    """
    if text.startswith("\ufeff"):
        raise TomlError(
            f":1:1: the file starts with a byte order mark, which a {kind} "
            "must not have"
        )
    try:
        return tomllib.loads(text, parse_float=Float)
    except tomllib.TOMLDecodeError as error:
        # The message quotes what it found as Python shows it, escaped.
        message = str(error)
        where = ""
        if match := _POSITION.fullmatch(message):
            message = match[1]
            where = f":{match[2]}:{match[3]}"
        elif message.endswith(_AT_THE_END):
            message = message.removesuffix(_AT_THE_END)
            where = ": at the end of the file"
        message = message[:200] + _cut_mark(len(message), 200)
        raise TomlError(f"{where}: invalid TOML: {message}") from error
    except RecursionError as error:
        raise TomlError(
            ": invalid TOML: its arrays or inline tables are nested too deeply"
        ) from error
    except ValueError as error:
        # Python refuses to read an integer with too many decimal digits.
        limit = sys.get_int_max_str_digits()
        where = ""
        if limit and (match := re.search(rf"[0-9][0-9_]{{{limit},}}", text)):
            line = text.count("\n", 0, match.start()) + 1
            column = match.start() - text.rfind("\n", 0, match.start())
            where = f":{line}:{column}"
        raise TomlError(
            f"{where}: invalid TOML: an integer has more than {limit} digits"
        ) from error


def _escaped(character: str) -> str:
    """Returns a character of a string as an error shows it.

    Args:
        character: The character.

    Returns:
        The character, or the escape that TOML has for it when it is a
        quote, a backslash or one that is not safe to print.
    """
    if character in _ESCAPES:
        return _ESCAPES[character]
    if unicodedata.category(character) in _UNSAFE_CATEGORIES:
        code = ord(character)
        return f"\\u{code:04x}" if code < 0x10000 else f"\\U{code:08x}"
    return character


def _cut_mark(length: int, shown: int) -> str:
    """Returns the mark that follows a text that was cut.

    Args:
        length: How many characters the text has.
        shown: How many of them are shown.

    Returns:
        The mark, which says how long the text is, or nothing for a text
        that is shown whole.
    """
    return f"... ({length} characters)" if length > shown else ""


def _hint(
    name: str,
    known: list[str],
    otherwise: str,
    shown: Callable[[str], str] = show_name,
) -> str:
    """Says what a name that is not known may have been meant to be.

    Args:
        name: The name that the manifest has.
        known: The names that it could have.
        otherwise: What to say when no name is close, with `{}` for the
            list of the names.
        shown: Returns a known name as the answer shows it.

    Returns:
        The closest name as a question, or the list of them all.
    """
    close = difflib.get_close_matches(name, known, n=1)
    if close:
        return f"did you mean {shown(close[0])}?"
    names = [shown(each) for each in known]
    listed = " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
    return otherwise.format(listed)
