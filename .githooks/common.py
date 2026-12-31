"""Shared by the hooks: the rules of Conventional Commits and git flow."""

import pathlib
import re
import subprocess
import sys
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


def fail(message: str) -> NoReturn:
    """Ends the hook with an error message."""
    sys.exit(f"{pathlib.Path(sys.argv[0]).name}: {message}")


def git(*args: str, stdin: str | None = None) -> str:
    """Runs git and returns its output. An error in git makes the hook fail."""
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
    """Runs git and returns its output, or None when it exits with an error."""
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
