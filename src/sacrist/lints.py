"""The `[lints]` table of a manifest: the compiler warnings of a package."""

import dataclasses
import re

from sacrist import manifest

# What follows `-W` in a flag of the compiler, such as `no-unused-parameter`,
# `c++98-compat` or `format=2`. A name cannot hold another flag.
_WARNING_NAME = re.compile(r"[A-Za-z0-9#][A-Za-z0-9#+=._-]*")

# The names that would make a warning an error, or stop it from being one.
# Only `deny` decides that.
_ERROR_SWITCH = re.compile(r"(no-)?error(=.*)?")

# The keys of the `[lints]` table.
KEYS = {
    "warnings": manifest.string_array_key(),
    "deny": manifest.boolean_key(),
}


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


def from_manifest(table: manifest.Table) -> Lints:
    """Reads the `[lints]` table of a manifest.

    Args:
        table: The table, with the keys in `KEYS`. Its mistakes are
            reported to it.

    Returns:
        The lints. What the table does not set, or sets to something that
        is not valid, keeps its default.
    """
    defaults = Lints()
    warnings = table.get("warnings", list(defaults.warnings))
    for name in warnings:
        if not _WARNING_NAME.fullmatch(name):
            table.report(
                "warnings",
                f"has {manifest.show(name)}, but must have the names of "
                'warnings without -W, such as "no-unused-parameter"',
            )
        elif _ERROR_SWITCH.fullmatch(name):
            table.report(
                "warnings",
                f"has {manifest.show(name)}, but must leave to deny "
                "whether the warnings are errors",
            )
    return Lints(
        warnings=tuple(warnings), deny=table.get("deny", defaults.deny)
    )
