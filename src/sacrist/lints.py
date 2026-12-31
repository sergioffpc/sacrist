"""The `[lints]` table of a manifest: the compiler warnings of a package."""

import dataclasses
import re
from typing import Any

from sacrist import errors

# What follows `-W` in a flag of the compiler, such as `no-unused-parameter`,
# `c++98-compat` or `format=2`. A name cannot hold another flag.
_WARNING_NAME = re.compile(r"[A-Za-z0-9#][A-Za-z0-9#+=._-]*")

# The names that would make a warning an error, or stop it from being one.
# Only `deny` decides that.
_ERROR_SWITCH = re.compile(r"(no-)?error(=.*)?")


@dataclasses.dataclass(frozen=True)
class Lints:
    """The compiler warnings of a package.

    The fields are the keys of the `[lints]` table, and their defaults are
    those of a manifest that does not set them.

    Attributes:
        warnings: The names of the warnings, without the `-W` of the flag.
        deny: Whether a warning is an error.
    """

    warnings: tuple[str, ...] = ("all", "extra")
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
    defaults = Lints()
    if table is None:
        return defaults
    if not isinstance(table, dict):
        raise errors.SacristError("[lints] must be a table")
    keys = [field.name for field in dataclasses.fields(Lints)]
    for key in table:
        if key not in keys:
            raise errors.SacristError(
                f"[lints] has no key {key!r}: it takes "
                + " and ".join(f"'{k}'" for k in keys)
            )

    warnings = table.get("warnings", list(defaults.warnings))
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
    deny = table.get("deny", defaults.deny)
    if not isinstance(deny, bool):
        raise errors.SacristError("deny in [lints] must be true or false")
    return Lints(warnings=tuple(warnings), deny=deny)
