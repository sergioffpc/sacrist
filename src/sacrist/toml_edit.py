"""Changes the text of a manifest, and leaves the rest of it as it is.

tomlkit finds where things are in the text. It has no positions to give, so a
mark goes into the document that it reads, and the text that it writes then has
the mark in the right place. What is outside the marks has to be the text that
was there.
"""

from collections.abc import Mapping
import re

import tomlkit
from tomlkit import container
from tomlkit import exceptions
from tomlkit import items

# They are around a table, to remove it or to add another one after it. TOML has
# neither of these characters in any place. Each mark is a line of its own, as
# tomlkit starts one for a header that does not follow the end of another.
_START = "\x00\n"
_END = "\x01\n"

_BLANK_LINE_AT_THE_START = re.compile(r"\A[ \t]*\r?\n")
_BLANK_LINE_AT_THE_END = re.compile(r"(?:\A|(?<=\n))[ \t]*\r?\n\Z")

# What a table holds, in the order of the text: a comment has no key.
_Body = list[tuple[items.Key | None, items.Item]]


class EditError(Exception):
    """The text is written in a way that this module cannot change."""


def add(text: str, table: str, name: str, values: Mapping[str, str]) -> str:
    """Adds a table to one of the tables of a manifest, as the last in it.

    It is written as the one before it: in a line, or under a header of its
    own.

    Args:
        text: The manifest.
        table: The name of the table to add it to, which may not be there.
        name: The name of the new table, which needs no quotes.
        values: What the new table holds.

    Returns:
        The manifest with it.

    Raises:
        EditError: The text cannot be changed.
    """
    text, has_last_newline = _completed(text)
    document = _document(text)
    keys = [
        f"{key} = {tomlkit.string(value).as_string()}"
        for key, value in values.items()
    ]
    line = f"{name} = {{ {', '.join(keys)} }}"
    found = [
        (index, key, item)
        for index, (key, item) in enumerate(document.body)
        if key is not None and key.key == table
    ]
    previous = after = ""
    if not found:
        # Without a mark too: a file that this writes can be edited again.
        before = _marked(document, text)
        lines = [f"[{table}]", line]
        if not _BLANK_LINE_AT_THE_END.search(text):
            lines.insert(0, "")
    else:
        index, key, item = found[-1]
        body = _body(item)
        last = _last(body)
        lines = [line]
        if last is None:
            is_last = index == len(document.body) - 1
            place = _after_the_comments(body, is_last)
            body.insert(place, (None, tomlkit.ws(_END)))
        else:
            last_key, last_item = body[last]
            if isinstance(last_item, items.Table) and not _is_dotted(last_key):
                lines = ["", f"[{table}.{name}]", *keys]
            elif _is_dotted(key):
                lines = [f"{table}.{line}"]
            _mark(body, last)
        before, _, after = _marked(document, text).partition(_END)
        before, _, previous = before.partition(_START)
    indent = previous[: len(previous) - len(previous.lstrip(" \t"))]
    before += previous
    newline = "\r\n" if before.endswith("\r\n") else "\n"
    added = [f"{line and indent}{line}{newline}" for line in lines]
    return _with_end("".join([before, *added, after]), has_last_newline)


def remove(text: str, table: str, name: str) -> str:
    """Removes a table from one of the tables of a manifest.

    The comments in it go with it, and the one beside it. Those above it and
    below it stay.

    Args:
        text: The manifest.
        table: The name of the table to remove it from.
        name: The name of what to remove.

    Returns:
        The manifest without it.

    Raises:
        EditError: The text cannot be changed.
    """
    text, has_last_newline = _completed(text)
    document = _document(text)
    for key, item in document.body:
        if key is None or key.key != table:
            continue
        body = _body(item)
        for index in reversed(range(len(body))):
            child, _ = body[index]
            if child is not None and child.key == name:
                _mark(body, index)
    text = _marked(document, text)
    while _START in text:
        before, _, rest = text.partition(_START)
        after = rest.partition(_END)[2]
        # Of the blank lines around it, one is enough.
        if not before or _BLANK_LINE_AT_THE_END.search(before):
            if after:
                after = _BLANK_LINE_AT_THE_START.sub("", after)
            else:
                before = _BLANK_LINE_AT_THE_END.sub("", before)
        text = before + after
    return _with_end(text, has_last_newline)


def _completed(text: str) -> tuple[str, bool]:
    """Returns a text whose last line has an end, as the one before it.

    Args:
        text: The text.

    Returns:
        The text, and whether the last line had an end.
    """
    if text.endswith("\n"):
        return text, True
    is_crlf = text.rpartition("\n")[0].endswith("\r")
    return text + ("\r\n" if is_crlf else "\n"), False


def _with_end(text: str, has_last_newline: bool) -> str:
    """Returns a text whose last line has an end only if it had one."""
    if has_last_newline:
        return text
    return text.rstrip("\r\n")


def _document(text: str) -> tomlkit.TOMLDocument:
    """Parses a text.

    Returns:
        The document, which may not write the same text: see `_marked`.

    Raises:
        EditError: tomlkit cannot read it.
    """
    try:
        return tomlkit.parse(text)
    except exceptions.TOMLKitError as error:
        raise EditError from error


def _marked(document: tomlkit.TOMLDocument, text: str) -> str:
    """Returns the text of a document that has marks in it.

    Args:
        document: The document.
        text: Its text without them.

    Raises:
        EditError: tomlkit would write something else of the text.
    """
    marked = document.as_string()
    if marked.replace(_START, "").replace(_END, "") != text:
        raise EditError
    return marked


def _body(item: items.Item) -> _Body:
    """Returns what a table holds, which can be changed.

    Raises:
        EditError: It is something else, such as a table that is in a line.
            tomlkit would have to write that one.
    """
    if isinstance(item, items.AoT) and item.body:
        item = item.body[-1]
    if not isinstance(item, items.Table):
        raise EditError
    content: container.Container = item.value
    return content.body


def _is_dotted(key: items.Key | None) -> bool:
    """Returns whether a key is the start of one such as `fmt.git`."""
    return key is not None and key.is_dotted()


def _last(body: _Body) -> int | None:
    """Returns the place of the last key in a table, or None."""
    return max(
        (index for index, (key, _) in enumerate(body) if key is not None),
        default=None,
    )


def _mark(body: _Body, index: int) -> None:
    """Puts marks around something in a table.

    Args:
        body: What the table holds.
        index: The place in it of what the marks go around.
    """
    _mark_end(body, index)
    body.insert(index, (None, tomlkit.ws(_START)))


def _mark_end(body: _Body, index: int) -> None:
    """Puts a mark after something in a table, and after nothing else.

    What is between a table with a header and the next header is in the table
    for tomlkit. Here it is not: a comment there may be about what follows.

    Args:
        body: What the table holds.
        index: The place in it of what the mark goes after.
    """
    key, item = body[index]
    if isinstance(item, items.Table | items.AoT) and not _is_dotted(key):
        inner = _body(item)
        last = _last(inner)
        if last is not None:
            _mark_end(inner, last)
            return
        body, index = inner, -1
    body.insert(index + 1, (None, tomlkit.ws(_END)))


def _after_the_comments(body: _Body, is_last: bool) -> int:
    """Returns where the first key goes in a table that has none.

    That is under its header and the comments right below that, unless there
    is no blank line after these: they are then about the next table.

    Args:
        body: What the table holds.
        is_last: Whether it is the last table of the text.
    """
    for index, (_, item) in enumerate(body):
        if not isinstance(item, items.Comment):
            return index
    return len(body) if is_last else 0
