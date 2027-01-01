"""The `options` of a dependency: the CMake options of its build."""

from collections.abc import Iterator, Mapping, Sequence
import dataclasses
import pathlib
import re
from typing import Any
import unicodedata

from sacrist import manifest

# The names that CMake lets a variable have with no need to escape them.
_NAME = re.compile(r"[A-Za-z0-9/_.+-]+")

_SAME_TOOLS = (
    "the package and its dependencies are all built with the same tools"
)
_SAME_FLAGS = (
    "the package and its dependencies all get the flags of the profile"
)
_SAME_STANDARD = (
    "the package and its dependencies all get the standard in cxx of [package]"
)
_IN_THE_CACHE = "a dependency is built and installed in the cache"
_NO_REGISTRY = "no dependency may find what another one registered"

# The options that are known to break what sacrist guarantees, and why. Whatever
# `dependencies` gives to every library is here, but for BUILD_TESTING: the
# tests of a library change nothing for the others. So is what does the same
# under another name. CMake has many more variables, and a library has its own:
# this is no list of all that can do harm.
_RESERVED = tuple(
    (re.compile(pattern), reason)
    for pattern, reason in (
        (r"CMAKE_(C|CXX)_COMPILER(_.+)?", _SAME_TOOLS),
        (r"CMAKE_(TOOLCHAIN_FILE|MAKE_PROGRAM|LINKER_TYPE)", _SAME_TOOLS),
        (r"CMAKE_(AR|RANLIB|SYSROOT(_.+)?)", _SAME_TOOLS),
        (r"CMAKE_(C|CXX)_FLAGS(_.+)?", _SAME_FLAGS),
        (r"CMAKE_(EXE|SHARED|MODULE)_LINKER_FLAGS(_.+)?", _SAME_FLAGS),
        (r"CMAKE_INTERPROCEDURAL_OPTIMIZATION(_.+)?", _SAME_FLAGS),
        (r"CMAKE_BUILD_TYPE", "the profile decides it"),
        (r"CMAKE_CXX_(STANDARD(_REQUIRED)?|EXTENSIONS)", _SAME_STANDARD),
        (
            r"CMAKE_POSITION_INDEPENDENT_CODE",
            "the library of the package may be a shared one",
        ),
        (r"BUILD_SHARED_LIBS", "dependencies are built as static libraries"),
        (r"CMAKE_(INSTALL|STAGING)_PREFIX", _IN_THE_CACHE),
        (
            r"CMAKE_PROJECT_TOP_LEVEL_INCLUDES",
            "the hardening of the strict preset goes through it",
        ),
        (r"CMAKE_EXPORT_(NO_)?PACKAGE_REGISTRY", _NO_REGISTRY),
        (r"CMAKE_FIND_USE_(SYSTEM_)?PACKAGE_REGISTRY", _NO_REGISTRY),
    )
)

# The options that say where CMake writes, from the directory of the build or
# from the one that the library is installed in.
_DIRECTORY = re.compile(r"CMAKE_(INSTALL_.*DIR|.+_OUTPUT_DIRECTORY(_.+)?)")

# What they can be: nothing in it is an expression of CMake, or a slash under
# another name.
_RELATIVE_PATH = re.compile(r"(?!/)(?!(.*/)?\.\.(/|$))[A-Za-z0-9 _.+/-]*")

# What CMake prints once it has configured a project, whatever the log level.
_CONFIGURED = "-- Configuring done"

# What it prints after that of the variables of its command line that nothing
# used. CMake has no translations, and the text is the same from 3.25 to 4.2.
_UNUSED = re.compile(
    r"^  Manually-specified variables were not used by the project:\n\n"
    r"((?:    .+\n)+)",
    re.MULTILINE,
)


@dataclasses.dataclass(frozen=True)
class Option:
    """A CMake option that the manifest sets.

    Attributes:
        name: Its name.
        value: Its value, as the library sees it.
        shown: Both, as an error shows what the manifest has.
    """

    name: str
    value: str
    shown: str

    @property
    def argument(self) -> str:
        """The argument that sets it in the command line of CMake.

        CMake drops the spaces after a value, and a pair of single quotes
        around it, which is there to keep them.
        """
        value = self.value
        if value.endswith(" ") or (value[:1] == value[-1:] == "'"):
            value = f"'{value}'"
        return f"-D{self.name}={value}"


def key() -> manifest.Key:
    """Returns the key of a dependency that holds its options."""
    return manifest.Key(
        "a table of CMake options and their values",
        lambda value: isinstance(value, dict),
    )


def from_manifest(table: manifest.Table, name: str) -> tuple[Option, ...]:
    """Reads the options of a dependency.

    Args:
        table: The table of the dependency. The mistakes are reported to it.
        name: The name of the key with the options, which `key` describes.

    Returns:
        The options that have no mistake, sorted by name: their order means
        nothing to CMake.
    """
    values: Mapping[str, Any] = table.get(name, {})
    for problem in _problems(values):
        table.report(name, f"has {problem}")
    return tuple(
        Option(each, _text(value), f"{each} = {manifest.show(value)}")
        for each, value in sorted(values.items())
        if _NAME.fullmatch(each) and _is_value(value)
    )


def unused(
    options: Sequence[Option], output: str, directory: pathlib.Path
) -> list[str]:
    """Finds the options that a library did not use when it was configured.

    Args:
        options: The options that the library got.
        output: What CMake printed while it configured the library.
        directory: The directory that has all the files of the library.

    Returns:
        The names of the options, in order. Empty if CMake does not say what
        was not used. CMake does not count all uses, and two kinds of options
        are left out: its own variables, and those that a file of the library
        asks about with `DEFINED` or `$CACHE`.
    """
    # A library may run CMake for another project while it is configured.
    found = _UNUSED.search(output.rpartition(_CONFIGURED)[2])
    listed = set(map(str.strip, found[1].splitlines())) if found else set()
    names = [
        option.name
        for option in options
        if option.name in listed and not option.name.startswith("CMAKE_")
    ]
    if not names:
        return []
    asked = re.compile(
        r"(?:\bDEFINED\s+\"?(?:CACHE\{)?|\$CACHE\{)"
        rf"({'|'.join(map(re.escape, names))})(?![\w/.+-])"
    )
    for pattern in ("CMakeLists.txt", "*.cmake"):
        for file in directory.rglob(pattern):
            if file.is_file():
                text = file.read_text(encoding="utf-8", errors="replace")
                listed.difference_update(asked.findall(text))
    return [name for name in names if name in listed]


def _problems(values: Mapping[str, Any]) -> Iterator[str]:
    """Yields what is wrong with some options, as it follows "has"."""
    for name, value in values.items():
        shown = manifest.show_name(name)
        if not _NAME.fullmatch(name):
            yield (
                f"{shown}, but the name of an option must have only letters, "
                "digits and the characters _ - . + /"
            )
            continue
        for pattern, reason in _RESERVED:
            if pattern.fullmatch(name):
                yield f"{shown}, which an option cannot set: {reason}"
        if not _is_value(value):
            yield (
                f"{shown}, which is {manifest.show(value)}, but must be true "
                "or false, a number of at most 64 bits or a string with no "
                "line break or other control character"
            )
        elif _DIRECTORY.fullmatch(name) and not _RELATIVE_PATH.fullmatch(
            _text(value)
        ):
            yield (
                f"{shown}, which is {manifest.show(value)}, but must be a "
                'relative path with no "..", of letters, digits, spaces and '
                f"the characters _ - . + /: {_IN_THE_CACHE}"
            )


def _is_value(value: object) -> bool:
    """Returns whether an option can have a value.

    CMake keeps the options in a file with one in each line.
    """
    if isinstance(value, str):
        return all(unicodedata.category(each) != "Cc" for each in value)
    if isinstance(value, int):
        return value.bit_length() <= 64
    return isinstance(value, float)


def _text(value: bool | float | str) -> str:
    """Returns a value that an option can have, as CMake gets it."""
    if isinstance(value, bool):
        return "ON" if value else "OFF"
    if isinstance(value, float):
        return str(value).replace("_", "")
    return str(value)
