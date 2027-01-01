"""The `[lints]` table of a manifest: the compiler warnings of a package."""

import dataclasses
import re

from sacrist import editions
from sacrist import manifest

# What follows `-W` in a flag of the compiler, such as `no-unused-parameter`,
# `c++98-compat` or `format=2`. A name cannot hold another flag.
_WARNING_NAME = re.compile(r"[A-Za-z0-9#][A-Za-z0-9#+=._-]*")

# The names that would make a warning an error, or stop it from being one.
# Only `deny` decides that.
_ERROR_SWITCH = re.compile(r"(no-)?error(=.*)?")

# The names that switch every warning of the compiler on or off at once,
# and with that the whole list of a preset.
_EVERYTHING = re.compile(r"(no-)?everything")

# The warnings of a package that sets neither a preset nor a list.
_DEFAULT_WARNINGS = ("all", "extra")

# The warning about a global variable that runs code when the program starts.
_GLOBAL_CONSTRUCTORS = "global-constructors"

# The keys of the `[lints]` table.
KEYS = {
    "preset": manifest.choice_key(*editions.PRESETS),
    "warnings": manifest.string_array_key(),
    "deny": manifest.boolean_key(),
}


@dataclasses.dataclass(frozen=True)
class Lints:
    """The compiler warnings of a package.

    Attributes:
        preset: The preset of the package, one of `editions.PRESETS`, or
            None without one.
        preset_warnings: The names of the warnings that the preset of the
            package turns on, in the order the compiler needs. Empty
            without a preset.
        warnings: The names of the warnings of the manifest, without the
            `-W` of the flag. They come after those of the preset.
        deny: Whether a warning is an error.
    """

    preset: str | None = None
    preset_warnings: tuple[str, ...] = ()
    warnings: tuple[str, ...] = _DEFAULT_WARNINGS
    deny: bool = False

    @property
    def strict(self) -> bool:
        """Whether the package has the strict preset."""
        return self.preset == editions.STRICT

    @property
    def preset_flags(self) -> tuple[str, ...]:
        """The flags of the preset, which the compiler gets first."""
        return tuple(f"-W{name}" for name in self.preset_warnings)

    @property
    def flags(self) -> tuple[str, ...]:
        """The other flags of the compiler, in the order of the manifest."""
        flags = tuple(f"-W{name}" for name in self.warnings)
        return (*flags, "-Werror") if self.deny else flags

    @property
    def registering_flags(self) -> tuple[str, ...]:
        """What code that registers itself gets after all the other flags.

        The macro of a test or a benchmark registers it in a global variable,
        which the preset would refuse. What the manifest names still wins.
        """
        if not self.strict or _GLOBAL_CONSTRUCTORS in self.warnings:
            return ()
        return (f"-Wno-{_GLOBAL_CONSTRUCTORS}",)


def from_manifest(table: manifest.Table, edition: str) -> Lints:
    """Reads the `[lints]` table of a manifest.

    Without a preset, `warnings` is the whole list, `all` and `extra` by
    default, and a warning is not an error. With a preset, `warnings` adds
    to its list, or takes from it with a name that starts with `no-`, and a
    warning is an error unless `deny` is false.

    Args:
        table: The table, with the keys in `KEYS`. Its mistakes are
            reported to it.
        edition: The edition of the package, which decides what a preset
            turns on.

    Returns:
        The lints. What the table does not set, or sets to something that
        is not valid, keeps its default.
    """
    preset: str | None = table.get("preset")
    preset_warnings = editions.warnings(preset, edition) if preset else ()
    default = () if preset else _DEFAULT_WARNINGS
    warnings = table.get("warnings", list(default))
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
        elif preset and _EVERYTHING.fullmatch(name):
            table.report(
                "warnings",
                f"has {manifest.show(name)}, but beside a preset it must "
                "name single warnings: the list of "
                f"{manifest.show(preset)} is fixed, and this would "
                "replace it by whatever the installed compiler has, or "
                "switch it all off",
            )
    return Lints(
        preset=preset,
        preset_warnings=preset_warnings,
        warnings=tuple(warnings),
        deny=table.get("deny", preset is not None),
    )
