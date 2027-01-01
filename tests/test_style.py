"""Tests of the check of the style rules that ruff does not have."""

import pathlib
import subprocess
import sys

import pytest

_ROOT = pathlib.Path(__file__).parent.parent


def _check(*files: pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Returns the finished check of some files."""
    return subprocess.run(
        [sys.executable, _ROOT / "tools" / "check_style.py", *files],
        check=False,
        capture_output=True,
        text=True,
        cwd=_ROOT,
    )


@pytest.mark.parametrize(
    ("code", "line", "message"),
    [
        (
            "import os\nfrom pathlib import Path\n",
            2,
            "import the module of pathlib.Path, not the name",
        ),
        (
            "from sacrist.errors import SacristError\n",
            1,
            "import the module of sacrist.errors.SacristError, not the name",
        ),
        (
            "pairs = [(a, b) for a in 'ab' for b in 'cd']\n",
            1,
            "a comprehension has a single `for`",
        ),
        (
            "total = 1 + \\\n    2\n",
            1,
            "join lines with parentheses, not with `\\`",
        ),
        (
            (
                "class Tool:\n    @staticmethod\n    def name() -> str:\n"
                "        return 'x'\n"
            ),
            3,
            "write a function in place of a staticmethod",
        ),
        (
            (
                'def half(n: int) -> int:\n    """Halves.\n\n    Args:\n'
                '        n: A number.\n    """\n    if n % 2:\n'
                "        raise ValueError(n)\n    return n // 2\n"
            ),
            1,
            "half raises, and has no `Raises:`",
        ),
    ],
)
def test_a_violation_is_reported(
    tmp_path: pathlib.Path, code: str, line: int, message: str
) -> None:
    file = tmp_path / "code.py"
    file.write_text(code, encoding="utf-8")

    checked = _check(file)

    assert checked.stdout == f"{file}:{line}: {message}\n"
    assert checked.returncode == 1


def test_what_the_guide_allows_is_not_reported(tmp_path: pathlib.Path) -> None:
    file = tmp_path / "script"
    file.write_text(
        "#!/usr/bin/env python3\n"
        "from __future__ import annotations\n"
        "from collections.abc import Iterator\n"
        "from typing import Any\n"
        "from os import path\n"
        "from sacrist import errors\n"
        'TEXT = """\\\none line \\\n"""\n'
        "rows = [[x for x in y] for y in ('ab', 'cd')]\n"
        "def check(n: int) -> None:\n"
        '    """Raises an error if the number is odd."""\n'
        "    if n % 2:\n"
        "        raise ValueError(n)\n",
        encoding="utf-8",
    )
    text = tmp_path / "notes.txt"
    text.write_text("from pathlib import Path\n", encoding="utf-8")

    checked = _check(file, text)

    assert checked.stdout == ""
    assert checked.returncode == 0
