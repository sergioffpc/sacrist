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
        strict_warnings: The names of the warnings that the strict preset
            turns on, in the order the compiler needs. Empty for a package
            without it.
        warnings: The names of the other warnings, without the `-W` of the
            flag: `all` and `extra`, unless the package has the strict
            preset or a list with no preset, and then those of the manifest.
            Each one is there once, where it comes last.
        deny: Whether a warning is an error.
    """

    preset: str | None = None
    strict_warnings: tuple[str, ...] = ()
    warnings: tuple[str, ...] = editions.DEFAULT_WARNINGS
    deny: bool = False

    @property
    def strict(self) -> bool:
        """Whether the package has the strict preset."""
        return self.preset == editions.STRICT

    @property
    def strict_flags(self) -> tuple[str, ...]:
        """The flags of the strict preset, which the compiler gets first."""
        return tuple(f"-W{name}" for name in self.strict_warnings)

    @property
    def flags(self) -> tuple[str, ...]:
        """The other flags of the compiler, in the order it needs."""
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
    default. With a preset, `warnings` adds to its list, or takes from it
    with a name that starts with `no-`. A warning is an error if `deny` is
    true, which is the default with the strict preset alone.

    Args:
        table: The table, with the keys in `KEYS`. Its mistakes are
            reported to it.
        edition: The edition of the package, which decides what the
            strict preset turns on.

    Returns:
        The lints. What the table does not set, or sets to something that
        is not valid, keeps its default.
    """
    preset: str | None = table.get("preset")
    strict = preset == editions.STRICT
    listed = table.get("warnings")
    for name in listed or ():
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
                "name single warnings: this would replace the list of "
                f"{manifest.show(preset)} by all that the installed compiler "
                "has, or switch it all off",
            )
    # Without a preset, the list of the manifest replaces that of sacrist.
    replaces = preset is None and listed is not None
    base = () if strict or replaces else editions.DEFAULT_WARNINGS
    names = (*base, *(listed or ()))
    return Lints(
        preset=preset,
        strict_warnings=editions.strict_warnings(edition) if strict else (),
        # CMake drops a flag that is repeated, and keeps the first one. For the
        # compiler, the last one counts, and those before it change nothing.
        warnings=tuple(reversed(dict.fromkeys(reversed(names)))),
        deny=table.get("deny", strict),
    )
