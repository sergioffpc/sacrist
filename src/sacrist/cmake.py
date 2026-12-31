"""Helpers to write CMake code."""


def quoted(text: str) -> str:
    """Returns the text as a quoted argument of a CMake command."""
    for special in ("\\", '"', "$"):
        text = text.replace(special, "\\" + special)
    return f'"{text}"'
