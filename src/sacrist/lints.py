"""The `[lints]` table of a manifest: the compiler warnings of a package."""

import dataclasses
import re
from typing import Any

from sacrist import errors

# The warnings of a package whose manifest does not list any.
DEFAULT_WARNINGS = ("all", "extra")

# What follows `-W` in a flag of the compiler, such as `no-unused-parameter`,
# `c++98-compat` or `error=shadow`. A name cannot hold another flag.
_WARNING_NAME = re.compile(r"[A-Za-z0-9#][A-Za-z0-9#+=._-]*")

# The names that would make a warning an error, or stop it from being one.
# Only `deny` decides that.
_ERROR_SWITCH = re.compile(r"(no-)?error(=.*)?")

_KEYS = ("warnings", "deny")


@dataclasses.dataclass(frozen=True)
class Lints:
    """The compiler warnings of a package.

    Attributes:
        warnings: The names of the warnings, without the `-W` of the flag.
        deny: Whether a warning is an error.
    """

    warnings: tuple[str, ...] = DEFAULT_WARNINGS
    deny: bool = False

    @property
    def flags(self) -> tuple[str, ...]:
        """The flags of the compiler, in the order of the manifest."""
        flags = tuple(f"-W{name}" for name in self.warnings)
        return (*flags, "-Werror") if self.deny else flags


def from_manifest(table: Any) -> Lints:
    """Reads the `[lints]` table of a manifest.

    Args:
        table: The value of `lints` in the manifest, or None if the manifest
            does not have it.

    Returns:
        The lints. What the table does not set keeps its default.

    Raises:
        errors.SacristError: The table is not valid.
    """
    if table is None:
        return Lints()
    if not isinstance(table, dict):
        raise errors.SacristError("[lints] must be a table")
    for key in table:
        if key not in _KEYS:
            raise errors.SacristError(
                f"[lints] has no key {key!r}: it takes "
                + " and ".join(f"'{k}'" for k in _KEYS)
            )

    warnings = table.get("warnings", list(DEFAULT_WARNINGS))
    if not isinstance(warnings, list) or not all(
        isinstance(name, str) for name in warnings
    ):
        raise errors.SacristError(
            'warnings in [lints] must be a list of names, such as ["all"]'
        )
    for name in warnings:
        if not _WARNING_NAME.fullmatch(name):
            raise errors.SacristError(
                f"{name!r} in [lints] is not the name of a warning: "
                "use the name without -W, such as 'no-unused-parameter'"
            )
        if _ERROR_SWITCH.fullmatch(name):
            raise errors.SacristError(
                f"{name!r} cannot be in the warnings of [lints]: "
                "deny decides whether the warnings are errors"
            )
    deny = table.get("deny", False)
    if not isinstance(deny, bool):
        raise errors.SacristError("deny in [lints] must be true or false")
    return Lints(warnings=tuple(warnings), deny=deny)
