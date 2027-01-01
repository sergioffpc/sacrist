"""Shared by the hooks: Conventional Commits, git flow and the Python style."""

import pathlib
import re
import subprocess
import sys
import tempfile
from typing import NoReturn

TYPES = (
    "feat", "fix", "docs", "style", "refactor", "perf",
    "test", "build", "ci", "chore", "revert",
)  # fmt: skip
HEADER = re.compile(rf"({'|'.join(TYPES)})(\([^()]+\))?!?: \S.*")
BRANCH = re.compile(r"main|develop|(feature|release|hotfix)/.+")

# The branches that each long-lived branch receives merges from.
MERGES = {
    "main": ("release", "hotfix"),
    "develop": ("feature", "release", "hotfix"),
}

# The check of the rules of style that ruff does not have.
_STYLE = "tools/check_style.py"


def fail(message: str) -> NoReturn:
    """Ends the hook with an error message."""
    sys.exit(f"{pathlib.Path(sys.argv[0]).name}: {message}")


def git(*args: str, stdin: str | None = None) -> str:
    """Runs git. An error in it makes the hook fail.

    Returns:
        What it prints, without the last line break.
    """
    result = subprocess.run(
        ["git", *args],
        check=False,
        input=stdin,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        fail(f"git {args[0]} failed")
    return result.stdout.rstrip("\n")


def git_query(*args: str) -> str | None:
    """Runs git, which may fail.

    Returns:
        What it prints, without the last line break, or None if it fails.
    """
    result = subprocess.run(
        ["git", *args], check=False, capture_output=True, encoding="utf-8"
    )
    return None if result.returncode else result.stdout.rstrip("\n")


def current_branch() -> str | None:
    """Returns the current branch, or None when HEAD is detached."""
    return git_query("symbolic-ref", "--quiet", "--short", "HEAD")


def check_branch(branch: str) -> None:
    """Fails unless the name of the branch is one that git flow allows."""
    if not BRANCH.fullmatch(branch):
        fail(
            f"{branch} is not a git flow branch: "
            "use feature/*, release/* or hotfix/*"
        )


def check_merge(branch: str, commit: str) -> None:
    """Fails unless the commit may be merged into the branch.

    The source is recognized by the branches that point at the commit.

    Args:
        branch: The branch that receives the merge.
        commit: The commit that is merged into it.
    """
    if branch not in MERGES:
        return
    refs = git(
        "for-each-ref",
        "--points-at",
        commit,
        "--format=%(refname)",
        "refs/heads",
        "refs/remotes",
    )
    source = re.compile(
        rf"refs/(heads|remotes/[^/]+)/({'|'.join(MERGES[branch])})/"
    )
    if not any(source.match(ref) for ref in refs.splitlines()):
        allowed = ", ".join(f"{kind}/*" for kind in MERGES[branch])
        fail(f"{branch} only receives merges from: {allowed}")


def check_style() -> None:
    """Fails unless the Python code of the commit passes the lint and format.

    What is checked is the index, which the commit is made of: the files of the
    checkout may have changes that are not in it.
    """
    root = git("rev-parse", "--show-toplevel")
    with tempfile.TemporaryDirectory() as directory:
        git("checkout-index", "--all", f"--prefix={directory}/")
        commands = [
            ["ruff", "check", "--no-cache", "--quiet"],
            ["ruff", "format", "--no-cache", "--quiet", "--diff"],
        ]
        # A branch from before the check does not have it.
        if pathlib.Path(directory, _STYLE).is_file():
            files = git("ls-files", "-z").split("\0")
            commands.append(["python", _STYLE, *filter(None, files)])
        for command in commands:
            try:
                finished = subprocess.run(
                    ["uv", "run", "--quiet", "--project", root, *command],
                    check=False,
                    cwd=directory,
                    stdout=sys.stderr,
                )
            except FileNotFoundError:
                fail("uv is needed to check the style of the code")
            if finished.returncode:
                fail(
                    "the Python code breaks the style: `uv run ruff check "
                    "--fix` and `uv run ruff format` fix what they can"
                )
