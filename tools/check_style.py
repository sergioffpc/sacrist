"""Checks the rules of the Google Python Style Guide that ruff does not have.

Usage: python tools/check_style.py [<file>...]

It prints one line for each violation, and then ends with status 1. Files that
are not Python are left out. Without a file, it checks those that git has or
would add. The modules that the code imports must be installed: that is how a
module is told from another name.
"""

import ast
from collections.abc import Iterator
import importlib.util
import pathlib
import subprocess
import sys
import tokenize

# The modules whose names are imported by themselves, as the guide allows.
_MODULES_OF_NAMES = ("__future__", "collections.abc", "typing")

_COMPREHENSIONS = (ast.DictComp, ast.GeneratorExp, ast.ListComp, ast.SetComp)
_FUNCTIONS = (ast.AsyncFunctionDef, ast.FunctionDef)


def main(arguments: list[str]) -> int:
    """Checks the files of Python.

    Args:
        arguments: The files, or none for all of them.

    Returns:
        The exit code: 1 if any file breaks a rule.
    """
    found = False
    for file in map(pathlib.Path, arguments or _files()):
        if file.is_file() and _is_python(file):
            for line, message in sorted(_violations(file)):
                print(f"{file}:{line}: {message}")
                found = True
    return 1 if found else 0


def _files() -> list[str]:
    """Returns the files that git has, and those that it would add."""
    command = ["git", "ls-files", "-z", "--cached", "--others"]
    listed = subprocess.run(
        [*command, "--exclude-standard"],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return sorted(set(listed.stdout.split("\0")) - {""})


def _is_python(file: pathlib.Path) -> bool:
    """Returns whether a file is Python, by its name or by its first line."""
    if file.suffix:
        return file.suffix == ".py"
    with file.open("rb") as content:
        line = content.readline()
    return line.startswith(b"#!") and b"python" in line


def _violations(file: pathlib.Path) -> Iterator[tuple[int, str]]:
    """Finds what breaks a rule in a file.

    Args:
        file: The file, which must be valid Python.

    Yields:
        The line of each violation, and what the rule is.
    """
    yield from _continued_lines(file)
    for node in ast.walk(ast.parse(file.read_bytes(), file)):
        if isinstance(node, ast.ImportFrom):
            for name in _imported_names(node):
                yield node.lineno, f"import the module of {name}, not the name"
        elif isinstance(node, _COMPREHENSIONS) and len(node.generators) > 1:
            yield node.lineno, "a comprehension has a single `for`"
        elif isinstance(node, _FUNCTIONS):
            if any(_is_staticmethod(each) for each in node.decorator_list):
                yield node.lineno, "write a function in place of a staticmethod"
            if _hides_an_exception(node):
                yield (
                    node.lineno,
                    f"{node.name} raises, and has no `Raises:`",
                )


def _continued_lines(file: pathlib.Path) -> Iterator[tuple[int, str]]:
    """Finds the lines that a backslash joins to the next one.

    Args:
        file: The file.

    Yields:
        The line of each backslash, and what the rule is. A backslash in a
        string is not one of them.
    """
    line_ends = (tokenize.NEWLINE, tokenize.NL, tokenize.ENCODING)
    with file.open("rb") as content:
        last = None
        for token in tokenize.tokenize(content.readline):
            if (
                last is not None
                and last.type not in line_ends
                and token.type != tokenize.ENDMARKER
                and token.start[0] > last.end[0]
            ):
                yield last.end[0], "join lines with parentheses, not with `\\`"
            last = token


def _imported_names(node: ast.ImportFrom) -> list[str]:
    """Returns what a `from` imports that is not a module, by its full name."""
    if node.level or node.module is None or node.module in _MODULES_OF_NAMES:
        return []
    names = [f"{node.module}.{alias.name}" for alias in node.names]
    return [name for name in names if not _is_module(name)]


def _is_module(name: str) -> bool:
    """Returns whether a full name is that of a module or of a package."""
    try:
        return importlib.util.find_spec(name) is not None
    except ModuleNotFoundError:
        # What it is imported from is a module, and not a package.
        return False


def _is_staticmethod(decorator: ast.expr) -> bool:
    """Returns whether a decorator is `staticmethod`."""
    return isinstance(decorator, ast.Name) and decorator.id == "staticmethod"


def _hides_an_exception(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    """Returns whether a docstring with sections leaves out what is raised.

    Only the `raise` statements of the function itself count, and not those in
    a `try`, which may be caught there.

    Args:
        function: The function. A docstring of one line, or with text alone,
            may leave its exceptions out.
    """
    docstring = ast.get_docstring(function) or ""
    sections = ("Args:", "Returns:", "Yields:")
    if "Raises:" in docstring or not any(
        line in sections for line in docstring.splitlines()
    ):
        return False
    statements: list[ast.AST] = list(function.body)
    while statements:
        statement = statements.pop()
        if isinstance(statement, ast.Raise):
            return True
        if not isinstance(statement, (*_FUNCTIONS, ast.ClassDef, ast.Try)):
            statements += ast.iter_child_nodes(statement)
    return False


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
