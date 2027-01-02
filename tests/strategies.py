"""Hypothesis strategies for the text of `sacrist.toml` and `sacrist.lock`.

`MANIFEST` and `LOCKFILE` have a strategy for the values of every key that
sacrist accepts. A new key has to be added there, and nowhere else: the files
are built from these tables, and `test_generated_files.py` fails for a key that
sacrist knows and they lack.

Every strategy gives the text of a file, so that an input that failed can be
kept as an explicit example, whatever becomes of the strategies.
"""

from collections.abc import Mapping
import dataclasses
import datetime
import json
import posixpath
import re
import string
from typing import Any

import hypothesis
from hypothesis import strategies as st

from sacrist import editions
from sacrist import package as package_lib

_Values = dict[str, Any]
_Draw = st.DrawFn

_LETTERS = string.ascii_letters
_WORD = _LETTERS + string.digits + "_-"

# Names that mean something to CMake, to Ninja or to the file system.
_NAMES_OF_OTHERS = (
    *("all", "clean", "help", "install", "test", "con", "ON", "NOTFOUND"),
    *("x-NOTFOUND", "x-notfound"),
    *("PRIVATE", "PUBLIC", "INTERFACE", "TARGET", "REQUIRED", "CACHE"),
    *("CMakeLists", "sacrist", "hello", "main", "lib", "src"),
)


def _text_of(first: str, rest: str, max_size: int = 20) -> st.SearchStrategy:
    """Returns a strategy for a text with other characters at its start."""
    return st.builds(
        str.__add__,
        st.sampled_from(first),
        st.text(rest, max_size=max_size - 1),
    )


# What a package, a binary or a dependency can be called. The last ones are as
# long as a name can be.
NAMES = (
    _text_of(_LETTERS, _WORD)
    | st.sampled_from(_NAMES_OF_OTHERS)
    | st.sampled_from(_LETTERS).map(lambda letter: letter * 64)
)

# Whatever a string of TOML can hold.
_STRINGS = st.text(st.characters(exclude_categories=["Cs"]), max_size=20)

# What is code for CMake, a shell or Ninja when it is not quoted.
_CODE = st.sampled_from(
    (
        '")\nmessage(FATAL_ERROR "',
        '") message(FATAL_ERROR "x")',
        "${CMAKE_VERSION}",
        "$ENV{HOME}",
        "$<1:x>",
        "a;b",
        "[[x]]",
        "#[[",
        "@CMAKE_VERSION@",
        "\\",
        "\\\\",
        '\\"',
        "`id`",
        "$(id)",
        "' '",
        "''",
        "'",
        "%s{}",
        "../../..",
        "-x",
        " ",
    )
)

# What git can get as an argument.
_ARGUMENTS = (st.text(min_size=1, max_size=20) | _CODE).filter(str.isprintable)

_SCALARS = st.one_of(
    st.booleans(),
    st.integers(),
    st.floats(),
    _STRINGS,
    _CODE,
    st.dates(),
    st.times(),
    st.datetimes(
        timezones=st.none()
        | st.builds(
            datetime.timezone,
            st.integers(-1439, 1439).map(
                lambda minutes: datetime.timedelta(minutes=minutes)
            ),
        )
    ),
)

# Any value of TOML.
VALUES: st.SearchStrategy[Any] = st.recursive(
    _SCALARS,
    lambda children: (
        st.lists(children, max_size=4)
        | st.dictionaries(_STRINGS, children, max_size=4)
    ),
    max_leaves=6,
)

# The characters that the name of a file can have, without those that sacrist
# refuses in the path of a source: CMake or Ninja cannot carry them.
_FILE_CHARACTERS = st.characters(
    exclude_categories=["Cs", "Cc"], exclude_characters="/;\\$|"
) | st.sampled_from("\"'#()[]{}<>@%^&*~`! :=,+-.")

# The path of a source, which the test creates. The suffixes are those of the
# design, and the directories are some where sacrist looks for sources too.
_PATHS = st.builds(
    "{}{}{}{}".format,
    st.sampled_from(("", "./", "apps/", "a b/", "src/", "src/bin/", "x/../")),
    # Not a hidden file, and not one that is found by its name.
    _text_of(_LETTERS, " "),
    st.text(_FILE_CHARACTERS, max_size=20),
    st.sampled_from((".cpp", ".cc", ".cxx", ".c")),
) | st.just("src/main.cpp")

_WARNINGS = (
    _text_of(_LETTERS + string.digits + "#", _WORD + "#+=.")
    | st.sampled_from(("no-unused-parameter", "format=2", "c++98-compat"))
).filter(lambda name: not re.fullmatch(r"(no-)?(error(=.*)?|everything)", name))

_OPTION_NAMES = (
    _text_of(_WORD + "/.+", _WORD + "/.+")
    | st.sampled_from(("BUILD_TESTING", "CMAKE_DEBUG_POSTFIX", "A-B.C+D/E"))
).filter(
    # Some of them are for sacrist alone to set, and others are paths.
    lambda name: (
        name in ("BUILD_TESTING", "CMAKE_DEBUG_POSTFIX")
        or not name.startswith(("CMAKE_", "BUILD_"))
    )
)

# A line is the whole of an option for CMake, so there is no line break.
_OPTION_VALUES = st.one_of(
    st.booleans(),
    st.integers(1 - 2**64, 2**64 - 1),
    st.floats(),
    st.text(
        st.characters(exclude_categories=["Cs", "Cc"]) | st.just(" "),
        max_size=20,
    ),
    _CODE.filter(str.isprintable),
)

_CMAKE_PACKAGES = _text_of(_WORD[:-1], _WORD + ".+")
_TARGETS = _text_of(_WORD[:-1] + ".+:", _WORD + ".+:") | st.builds(
    "{0}::{1}".format, NAMES, NAMES
)

_HASHES = st.text("0123456789abcdefABCDEF", min_size=7, max_size=40) | st.text(
    "0123456789abcdef", min_size=41, max_size=64
)

_HARDENING = {
    "hardening": st.sampled_from(("none", "fast", "extensive", "debug"))
}

_DEPENDENCY = {
    "git": _ARGUMENTS,
    # Only one of these three is left in a dependency.
    "tag": _ARGUMENTS,
    "rev": _HASHES,
    "branch": _ARGUMENTS,
    "provides": st.lists(
        _CMAKE_PACKAGES, min_size=1, max_size=3, unique_by=str.lower
    ),
    "targets": st.lists(_TARGETS, min_size=1, max_size=3, unique=True),
    "options": st.dictionaries(_OPTION_NAMES, _OPTION_VALUES, max_size=4),
    # It gets the names of other dependencies, in `_add_deps`.
    "deps": st.just([]),
}

# The keys of each table of the manifest, under the name that an error gives
# it, and the values that sacrist accepts for each one.
MANIFEST: Mapping[str, Mapping[str, st.SearchStrategy[Any]]] = {
    "[package]": {
        "name": NAMES,
        "version": _STRINGS,
        "edition": st.sampled_from(editions.EDITIONS),
        "cxx": st.sampled_from(package_lib.CXX_STANDARDS),
        "stdlib": st.sampled_from(package_lib.STDLIBS),
        "exceptions": st.booleans(),
        "rtti": st.booleans(),
        "metadata": VALUES,
    },
    "[lib]": {
        "type": st.sampled_from(("static", "shared")),
        "whole-archive": st.booleans(),
    },
    "[[bin]]": {"name": NAMES, "path": _PATHS},
    "[lints]": {
        "preset": st.sampled_from(editions.PRESETS),
        # Some are switched on, off and on again.
        "warnings": st.lists(
            _WARNINGS | st.sampled_from(("shadow", "no-shadow")), max_size=4
        ),
        "deny": st.booleans(),
    },
    "[profile.debug]": _HARDENING,
    "[profile.release]": _HARDENING,
    "[dependencies]": _DEPENDENCY,
    "[dev-dependencies]": {
        **_DEPENDENCY,
        "for": st.sampled_from(
            (["test"], ["bench"], ["test", "bench"], ["bench", "test"])
        ),
    },
}

# The same for the lockfile.
LOCKFILE: Mapping[str, Mapping[str, st.SearchStrategy[Any]]] = {
    "the file": {
        "version": st.just(1),
        # They get the keys of the table below.
        "package": st.nothing(),
    },
    "[[package]]": {
        "name": NAMES,
        # It gets the keys of the table below.
        "source": st.nothing(),
        "commit": st.text("0123456789abcdef", min_size=40, max_size=40)
        | st.text("0123456789abcdef", min_size=64, max_size=64),
    },
    "the source of [[package]]": {
        "git": _STRINGS | _CODE,
        # Only one of these three is left in a source.
        "tag": _STRINGS | _CODE,
        "rev": _STRINGS,
        "branch": _STRINGS | _CODE,
    },
}

# The keys that a table must have.
_REQUIRED = {"[package]": ("name",), "[[bin]]": ("name",)}

# Those that say which commit of a dependency to build.
_REFERENCES = ("tag", "rev", "branch")

# The tables that hold the dependencies.
DEPENDENCIES = ("dependencies", "dev-dependencies")


def _table(
    draw: _Draw,
    keys: Mapping[str, st.SearchStrategy[Any]],
    required: tuple[str, ...],
) -> _Values:
    """Draws a table with some of its keys, and at most one reference.

    Args:
        draw: Draws from a strategy.
        keys: The strategy of each key.
        required: The keys that the table always has.

    Returns:
        The table.
    """
    left_out = set()
    if set(_REFERENCES) <= set(keys):
        left_out = {*_REFERENCES} - {
            draw(st.sampled_from((None, *_REFERENCES)))
        }
    return draw(
        st.fixed_dictionaries(
            {key: keys[key] for key in required},
            optional={
                key: values
                for key, values in keys.items()
                if key not in required and key not in left_out
            },
        )
    )


def _dependencies(
    draw: _Draw, name: str, taken: set[str], least: int
) -> _Values:
    """Draws the table of the dependencies, or that of the dev-dependencies.

    Args:
        draw: Draws from a strategy.
        name: The name of the table.
        taken: The names that no dependency here can have. Those drawn are
            added to it.
        least: How many there are at least, if their names are not taken.

    Returns:
        The table of each dependency, by its name.
    """
    names = draw(st.lists(NAMES, min_size=least, max_size=2, unique=True))
    tables = {
        each: _table(draw, MANIFEST[f"[{name}]"], ("git",))
        for each in names
        if each not in taken
    }
    taken.update(tables)
    return tables


def _add_deps(draw: _Draw, values: _Values) -> None:
    """Draws the names in each `deps`, so that no dependency needs itself.

    A `deps` that can have no name is taken out.

    Args:
        draw: Draws from a strategy.
        values: What the manifest holds. Its tables are changed.
    """
    # Those of a table are in any order, whatever that of the manifest. Each
    # one only needs some that come before it here.
    purposes: dict[str, set[str]] = {}
    for kind in DEPENDENCIES:
        tables = values.get(kind, {})
        for name in draw(st.permutations(list(tables))):
            table = tables[name]
            # Every build has those of `[dependencies]`.
            own = {"build", "test", "bench"}
            if kind == "dev-dependencies":
                own = set(table.get("for", ("test", "bench")))
            names = [each for each, those in purposes.items() if own <= those]
            if "deps" in table and names:
                table["deps"] = draw(
                    st.lists(st.sampled_from(names), min_size=1, unique=True)
                )
            else:
                table.pop("deps", None)
            purposes[name] = own


@st.composite
def _manifest_values(draw: _Draw, whole: bool = False) -> _Values:
    """Draws what a manifest that sacrist accepts holds.

    Args:
        draw: Draws from a strategy.
        whole: Whether it has every table.

    Returns:
        The values.
    """
    values: _Values = {
        "package": _table(draw, MANIFEST["[package]"], _REQUIRED["[package]"])
    }
    for name in ("lib", "lints"):
        if whole or draw(st.booleans()):
            values[name] = _table(draw, MANIFEST[f"[{name}]"], ())
    if draw(st.booleans()):
        values["profile"] = {
            name: _table(draw, MANIFEST[f"[profile.{name}]"], ())
            # A set has no order that is the same each time.
            for name in sorted(
                draw(st.sets(st.sampled_from(("debug", "release"))))
            )
        }
    bins: dict[str, _Values] = {}
    paths = set()
    for _ in range(draw(st.integers(int(whole), 3))):
        table = _table(draw, MANIFEST["[[bin]]"], _REQUIRED["[[bin]]"])
        path = posixpath.normpath(table.get("path", ""))
        # Its source is `src/main.cpp`, unless another one has that path.
        is_main = table["name"] == values["package"]["name"]
        if table["name"] not in bins and path not in paths and not is_main:
            bins[table["name"]] = table
            paths.update({path} - {"."})
    if bins:
        values["bin"] = list(bins.values())
    taken: set[str] = set()
    for name in DEPENDENCIES:
        if whole or draw(st.booleans()):
            values[name] = _dependencies(draw, name, taken, int(whole))
    # Two libraries cannot provide the same CMake package.
    provided = set(map(str.lower, taken))
    for name in DEPENDENCIES:
        for table in values.get(name, {}).values():
            if "provides" in table:
                new = [
                    each
                    for each in table["provides"]
                    if each.lower() not in provided
                ]
                provided.update(map(str.lower, new))
                table["provides"] = new
                if not new:
                    del table["provides"]
    _add_deps(draw, values)
    return values


@st.composite
def _lockfile_values(draw: _Draw) -> _Values:
    """Draws what a lockfile that sacrist accepts holds.

    Returns:
        The values.
    """
    values: _Values = {"version": draw(LOCKFILE["the file"]["version"])}
    names = draw(st.lists(NAMES, max_size=3, unique=True))
    packages: list[_Values] = []
    keys = LOCKFILE["[[package]]"]
    for name in names:
        source = _table(draw, LOCKFILE["the source of [[package]]"], ("git",))
        commit = draw(keys["commit"])
        if "rev" in source:
            # It has to be the start of the commit, whatever its case.
            source["rev"] = draw(
                st.sampled_from((commit, commit[:7], commit[:12].upper(), ""))
            )
        packages.append({"name": name, "source": source, "commit": commit})
    if draw(st.booleans()) or packages:
        values["package"] = packages
    return values


def written(values: _Values) -> str:
    """Returns the text of a file that holds some values, as people write it.

    TOML has more ways to write most of them. They are all the same to sacrist,
    which gets the values from `tomllib`.
    """
    lines: list[str] = []
    _add_lines(values, "", lines)
    return "".join(f"{line}\n" for line in lines)


def _add_lines(table: _Values, name: str, lines: list[str]) -> None:
    """Adds the lines of a table, and of those in it.

    Args:
        table: The table.
        name: Its name, as TOML has it. Empty for the whole file.
        lines: Where to add them.
    """
    later = []
    for key, value in table.items():
        inner = f"{name}.{_key(key)}" if name else _key(key)
        if isinstance(value, dict):
            later.append((f"[{inner}]", inner, value))
        elif (
            isinstance(value, list)
            and value
            and all(isinstance(each, dict) for each in value)
        ):
            later += [(f"[[{inner}]]", inner, each) for each in value]
        else:
            lines.append(f"{_key(key)} = {_value(value)}")
    for header, inner, value in later:
        lines += ["", header]
        _add_lines(value, inner, lines)


def _value(value: Any) -> str:
    """Returns a value as TOML has it, in one line."""
    match value:
        case bool():
            return "true" if value else "false"
        case int() | float():
            return repr(value)
        case str():
            # JSON leaves one control character as it is.
            quoted = json.dumps(value, ensure_ascii=False)
            return quoted.replace("\x7f", "\\u007f")
        case list():
            return f"[{', '.join(map(_value, value))}]"
        case dict():
            pairs = [
                f"{_key(key)} = {_value(each)}" for key, each in value.items()
            ]
            return f"{{ {', '.join(pairs)} }}"
    return str(value.isoformat())


def _key(key: str) -> str:
    """Returns a key as TOML has it, with quotes if it needs them."""
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else _value(key)


def manifests() -> st.SearchStrategy[str]:
    """Returns a strategy for manifests that sacrist accepts.

    The sources that they name have to be there: `sources` lists them.
    """
    return _in_any_order(_manifest_values())


def lockfiles() -> st.SearchStrategy[str]:
    """Returns a strategy for lockfiles that sacrist accepts."""
    return _in_any_order(_lockfile_values())


@st.composite
def _in_any_order(draw: _Draw, values: st.SearchStrategy[_Values]) -> str:
    """Draws the text of a file, with its tables in any order.

    Returns:
        The text.
    """
    drawn = draw(values)
    return written(
        {name: drawn[name] for name in draw(st.permutations(list(drawn)))}
    )


@st.composite
def dependencies(draw: _Draw) -> str:
    """Draws a manifest with nothing but dependencies, and at least one.

    Returns:
        The text.
    """
    values = draw(_manifest_values(whole=True))
    return written(
        {"package": {"name": "hello"}}
        | {name: values[name] for name in DEPENDENCIES}
    )


# The strings that are one of a few: any other is refused at once.
_CHOICES = ("edition", "stdlib", "type", "preset", "hardening", "for")


# What the strings that reach the tools can have, next to what is valid there.
# CMake or git gets each of these characters from one of them.
_ALLOWED = {
    "path": r"[^/;\\$|]",
    "warnings": r"[\w#+=.-]",
    "git": r".",
    "tag": r".",
    "branch": r".",
    "provides": r"[\w.+-]",
    "targets": r"[\w.+:-]",
    "options": r".",
    "a key of options": r"[\w/.+-]",
}


def _places(values: Any, name: str = "") -> list[tuple[str, Any, Any]]:
    """Returns each place in some values that has a string of the manifest.

    Args:
        values: A table or an array.
        name: The key that it is under.

    Returns:
        What the string is, such as `targets`, the table or the array that it
        is in, and its key there. For a key that the manifest chooses, that is
        the table and None.
    """
    found: list[tuple[str, Any, Any]] = []
    if name in (*DEPENDENCIES, "options") and values:
        found.append((f"a key of {name}", values, None))
    is_table = isinstance(values, dict)
    items = values.items() if is_table else enumerate(values)
    for key, value in items:
        # sacrist does not use the first two.
        if key in ("metadata", "version", *_CHOICES):
            continue
        # The names of the options are of the manifest, not of sacrist.
        kind = str(key) if is_table and name != "options" else name
        if isinstance(value, str):
            found.append((kind, values, key))
        elif isinstance(value, dict | list):
            found += _places(value, kind)
    return found


@st.composite
def hostile_manifests(draw: _Draw) -> str:
    """Draws a manifest where a string of each kind may be code.

    Each one only has characters that sacrist allows there, so that most of the
    manifests are accepted, and what is in them gets to CMake.

    Returns:
        The text.
    """
    # Drawn first, they do not depend on how much the rest takes.
    texts = draw(
        st.lists(
            _CODE | _STRINGS, min_size=len(_ALLOWED), max_size=len(_ALLOWED)
        )
    )
    number = draw(st.integers(0, 999))
    values = draw(_manifest_values(whole=True))
    places = _places(values)
    for (kind, allowed), text in zip(_ALLOWED.items(), texts, strict=True):
        these = [place for place in places if place[0] == kind]
        if not these:
            continue
        safe = "".join(
            each
            for each in text
            if each.isprintable() and re.fullmatch(allowed, each, re.ASCII)
        )
        _, table, key = these[number % len(these)]
        if kind == "path":
            stem, suffix = posixpath.splitext(table[key])
            table[key] = f"{stem}{safe}{suffix}"
        elif key is None:
            old = min(table)
            table[f"{old}{safe}"] = table.pop(old)
        else:
            table[key] += safe
    return written(values)


@st.composite
def suspicious_manifests(draw: _Draw) -> str:
    """Draws a manifest where any string may be code for some program.

    All of it is as in `manifests`, but for one name or value. Most of them are
    refused for it.

    Returns:
        The text.
    """
    text = draw(_CODE | _STRINGS)
    form = draw(st.sampled_from(("{1}", "{0}{1}", "{1}{0}")))
    number = draw(st.integers(0, 999))
    values = draw(_manifest_values(whole=True))
    places = _places(values)
    # Each kind of string is as likely as any other.
    kinds = list(dict.fromkeys(kind for kind, _, _ in places))
    chosen = kinds[number % len(kinds)]
    places = [place for place in places if place[0] == chosen]
    _, table, key = places[number // len(kinds) % len(places)]
    if key is None:
        old = min(table)
        table[form.format(old, text)] = table.pop(old)
    else:
        table[key] = form.format(table[key], text)
    return written(values)


def sources(values: Mapping[str, Any]) -> list[str]:
    """Returns the sources that a manifest needs, from the package root.

    Args:
        values: What the manifest holds, which sacrist accepts.
    """
    found = []
    for table in values.get("bin", []):
        name = table["name"]
        found.append(table.get("path", f"src/bin/{name}/main.cpp"))
    return found


@st.composite
def _changed(draw: _Draw, texts: st.SearchStrategy[str]) -> str:
    """Draws a text with a few changes.

    Returns:
        The text.
    """
    text = draw(texts)
    for _ in range(draw(st.integers(1, 4))):
        lines = text.split("\n")
        pairs = [
            number for number, line in enumerate(lines) if "=" in line
        ] or [0]
        what = draw(st.integers(0, 9))
        number = draw(
            st.integers(0, len(lines) - 1)
            if what <= 6
            else st.sampled_from(pairs)
        )
        line = lines[number]
        place = draw(st.integers(0, len(line)))
        character = draw(
            st.characters(exclude_categories=["Cs"])
            | st.sampled_from("\"'\\[]{}=.,# \0\x1b\x7f\ufeff\u202e\r")
        )
        match what:
            case 0:
                del lines[number]
            case 1:
                lines.insert(number, line)
            case 2:
                del lines[number]
                lines.insert(draw(st.integers(0, len(lines))), line)
            case 3:
                lines[number] = line[:place] + line[place + 1 :]
            case 4:
                lines[number] = line[:place] + character + line[place:]
            case 5:
                lines[number] = line[:place] + character + line[place + 1 :]
            # Most of the others are not TOML.
            case _:
                key = line.partition("=")[0]
                value = _value(draw(VALUES))
                lines[number] = f"{key}= {value}"
        text = "\n".join(lines)
    return text


@st.composite
def _unrelated(
    draw: _Draw,
    tables: Mapping[str, Mapping[str, st.SearchStrategy[Any]]],
    start: _Values,
) -> str:
    """Draws a file with the names that sacrist knows, and any value.

    Args:
        draw: Draws from a strategy.
        tables: The keys of each table of the file.
        start: What the file must have, unless something else is drawn.

    Returns:
        The text.
    """
    known: set[str] = set()
    for table, keys in tables.items():
        known.update(re.findall(r"[a-z-]+", table.partition("[")[2]), keys)
    names = st.sampled_from(sorted(known)) | _STRINGS
    inner = st.dictionaries(
        names, VALUES | st.dictionaries(names, VALUES, max_size=3), max_size=4
    )
    values = draw(
        st.dictionaries(
            names, VALUES | inner | st.lists(inner, max_size=3), max_size=4
        )
    )
    return written(start | values)


def damaged_manifests() -> st.SearchStrategy[str]:
    """Returns a strategy for manifests that are mostly wrong."""
    return _changed(manifests()) | _unrelated(
        MANIFEST, {"package": {"name": "hello"}}
    )


def damaged_lockfiles() -> st.SearchStrategy[str]:
    """Returns a strategy for lockfiles that are mostly wrong."""
    return _changed(lockfiles()) | _unrelated(LOCKFILE, {"version": 1})


@dataclasses.dataclass(frozen=True)
class Long:
    """A long text, which the error of a test shows in short.

    Attributes:
        before: What it starts with.
        opening: What comes next, several times. Each one has its number in
            place of a `@`.
        times: How many.
        closing: What follows, as many times.
        after: What it ends with.
    """

    before: str
    opening: str
    times: int
    closing: str = ""
    after: str = ""

    @property
    def text(self) -> str:
        """The whole text."""
        opening = self.opening * self.times
        if "@" in self.opening:
            opening = "".join(
                self.opening.replace("@", str(number))
                for number in range(self.times)
            )
        closing = self.closing * self.times
        return f"{self.before}{opening}{closing}{self.after}"


# Values that are very long or nested very deeply, as the parts of `Long` that
# follow the place of the value.
_LONG_VALUES = (
    ("", "[", "]", ""),
    ("", "[", "", ""),
    ("", "{ a = ", "}", ""),
    ("", "[{ a = ", "}]", ""),
    ("", "9", "", ""),
    ("0x", "f", "", ""),
    ("1.", "0", "", ""),
    ('"', "a", "", '"'),
    ('"', "\\u001b", "", '"'),
    ('"', "a", "", ""),
    ("[", "'a',", "", "]"),
    ("[", "'a@',", "", "]"),
    ("[", "'@ ',", "", "]"),
    ("[", "{},", "", "]"),
    ("[", "[],", "", "]"),
    ("", "a.", "", "a"),
)


@st.composite
def _long(draw: _Draw, places: list[str], most: int) -> Long:
    """Draws a text with something very long in a place.

    Args:
        draw: Draws from a strategy.
        places: What comes before a value, such as a table and a key. In one
            that ends with a quote, a key is what is long.
        most: How many times something is repeated at most.

    Returns:
        The text.
    """
    place = draw(st.sampled_from(places))
    # Python reads about as many levels as the first two.
    times = draw(st.sampled_from((90, 400, most)) | st.integers(0, most))
    if place.endswith("'"):
        unit = draw(st.sampled_from(("a", "\u202e", "'.'")))
        return Long(place, unit, times, after="' = 1\n")
    start, opening, closing, end = draw(st.sampled_from(_LONG_VALUES))
    return Long(f"{place}{start}", opening, times, closing, f"{end}\n")


def long_manifests(most: int) -> st.SearchStrategy[Long]:
    """Returns a strategy for manifests with something very long in them.

    Args:
        most: How many times something is repeated at most.
    """
    start = '[package]\nname = "hello"\n'
    places = [f"{start}'", f"{start}[dependencies]\n'", "a = "]
    for table, keys in MANIFEST.items():
        header = f"{start}{table}"
        if table == "[package]":
            header = "[package]"
        elif table in ("[dependencies]", "[dev-dependencies]"):
            header = f"{start}{table[:-1]}.x]"
        places += [f"{header}\n{key} = " for key in keys]
    return _long(places, most)


def long_lockfiles(most: int) -> st.SearchStrategy[Long]:
    """Returns a strategy for lockfiles with something very long in them.

    Args:
        most: How many times something is repeated at most.
    """
    start = 'version = 1\n[[package]]\nname = "x"\n'
    places = ["version = ", "version = 1\npackage = ", "a = ", f"{start}'"]
    places += [f"{start}{key} = " for key in LOCKFILE["[[package]]"]]
    places += [
        f"{start}source.{key} = "
        for key in LOCKFILE["the source of [[package]]"]
    ]
    return _long(places, most)


def settings(share: float = 1) -> hypothesis.settings:
    """Returns the settings of a test, in the profile that was chosen.

    Args:
        share: The part of the examples of the profile that the test gets. A
            test whose examples take long gets fewer.
    """
    chosen = hypothesis.settings()
    return hypothesis.settings(
        chosen, max_examples=max(1, round(chosen.max_examples * share))
    )
