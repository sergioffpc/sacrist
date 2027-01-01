"""What every use of git needs, whatever it is run for."""

from collections.abc import Mapping

# The variables that tie git to a repository, as `git rev-parse
# --local-env-vars` lists them, less those that hold configuration. A hook of
# git has them set to the repository that it runs for.
_REPOSITORY_VARIABLES = frozenset(
    (
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_DIR",
        "GIT_GRAFT_FILE",
        "GIT_IMPLICIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_NO_REPLACE_OBJECTS",
        "GIT_OBJECT_DIRECTORY",
        "GIT_PREFIX",
        "GIT_REPLACE_REF_BASE",
        "GIT_SHALLOW_FILE",
        "GIT_WORK_TREE",
    )
)


def without_repository(environment: Mapping[str, str]) -> dict[str, str]:
    """Returns an environment that ties git to no repository.

    With it, git works on the repository of the directory that it runs in,
    even when sacrist is run by a hook of another one. The configuration of
    the user still applies.

    Args:
        environment: The environment to start from, which is not changed.
    """
    return {
        variable: value
        for variable, value in environment.items()
        if variable not in _REPOSITORY_VARIABLES
    }
