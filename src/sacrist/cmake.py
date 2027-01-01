"""Helpers to write CMake code."""

import pathlib

# The oldest version that sacrist accepts. `docs/design.md` says why.
MINIMUM = (4, 2, 3)

# How each project that sacrist generates starts.
PREAMBLE = f"""\
cmake_minimum_required(VERSION {".".join(map(str, MINIMUM))})
# The policies that recipes, and the config files of libraries, have always met
# here. They do not follow the minimum.
cmake_policy(VERSION 3.25)
"""


def quoted(text: str) -> str:
    """Returns the text as a quoted argument of a CMake command."""
    for special in ("\\", '"', "$"):
        text = text.replace(special, "\\" + special)
    return f'"{text}"'


def enable_c(cc: pathlib.Path) -> list[str]:
    """Returns the CMake lines that let a project build C sources.

    The lines can be given more than once.

    Args:
        cc: The C compiler.

    Returns:
        The lines.
    """
    return [
        f"set(CMAKE_C_COMPILER {quoted(cc.as_posix())})",
        "enable_language(C)",
    ]
