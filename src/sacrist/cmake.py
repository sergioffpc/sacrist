"""Helpers to write CMake code."""


def quoted(text: str) -> str:
    """Returns the text as a quoted argument of a CMake command."""
    for special in ("\\", '"', "$"):
        text = text.replace(special, "\\" + special)
    return f'"{text}"'


def enable_c() -> list[str]:
    """Returns the CMake lines that let a project build C sources.

    C is built with the flags of C++. The lines can be given more than once.
    """
    return [
        'set(CMAKE_C_COMPILER "clang")',
        'set(CMAKE_C_FLAGS "${CMAKE_CXX_FLAGS}")',
        "enable_language(C)",
    ]
