"""The `[lints]` table of a manifest: the compiler warnings of a package."""

import dataclasses
import re
from typing import Any

from sacrist import editions, errors

# What follows `-W` in a flag of the compiler, such as `no-unused-parameter`,
# `c++98-compat` or `format=2`. A name cannot hold another flag.
_WARNING_NAME = re.compile(r"[A-Za-z0-9#][A-Za-z0-9#+=._-]*")

# The names that would make a warning an error, or stop it from being one.
# Only `deny` decides that.
_ERROR_SWITCH = re.compile(r"(no-)?error(=.*)?")


# The keys of the `[lints]` table.
_KEYS = ("preset", "warnings", "deny")

# The warnings of a package that sets neither a preset nor a list.
_DEFAULT_WARNINGS = ("all", "extra")


@dataclasses.dataclass(frozen=True)
class Lints:
    """The compiler warnings of a package.

    Attributes:
        preset: The warnings of the preset of the package, in the order the
            compiler needs. Empty without a preset.
        warnings: The names of the warnings of the manifest, without the
            `-W` of the flag. They come after those of the preset.
        deny: Whether a warning is an error.
    """

    preset: tuple[str, ...] = ()
    warnings: tuple[str, ...] = _DEFAULT_WARNINGS
    deny: bool = False

    @property
    def preset_flags(self) -> tuple[str, ...]:
        """The flags of the preset, which the compiler gets first."""
        return tuple(f"-W{name}" for name in self.preset)

    @property
    def flags(self) -> tuple[str, ...]:
        """The other flags of the compiler, in the order of the manifest."""
        flags = tuple(f"-W{name}" for name in self.warnings)
        return (*flags, "-Werror") if self.deny else flags


def from_manifest(table: Any, edition: str) -> Lints:
    """Reads the `[lints]` table of a manifest.

    Without a preset, `warnings` is the whole list, `all` and `extra` by
    default, and a warning is not an error. With a preset, `warnings` adds
    to its list, or takes from it with a name that starts with `no-`, and a
    warning is an error unless `deny` is false.

    Args:
        table: The value of `lints` in the manifest, or None if the manifest
            does not have it.
        edition: The edition of the package, which decides what a preset
            turns on.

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
                + ", ".join(f"'{k}'" for k in _KEYS[:-1])
                + f" and '{_KEYS[-1]}'"
            )

    preset: tuple[str, ...] = ()
    if "preset" in table:
        name = editions.check_preset(table["preset"])
        preset = editions.warnings(name, edition)
    default = () if preset else _DEFAULT_WARNINGS
    warnings = table.get("warnings", list(default))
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
    deny = table.get("deny", bool(preset))
    if not isinstance(deny, bool):
        raise errors.SacristError("deny in [lints] must be true or false")
    return Lints(preset=preset, warnings=tuple(warnings), deny=deny)
