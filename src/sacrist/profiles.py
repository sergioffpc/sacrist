"""The profiles that a package is built in, and their `[profile.*]` tables."""

import enum

from sacrist import manifest as manifest_lib


class Profile(enum.Enum):
    """A built-in profile. The value names its directory below `build/`."""

    DEBUG = "debug"
    RELEASE = "release"


# The hardening modes of the standard library that `hardening` accepts, from
# the fewest checks to the most. They are those of libc++.
_HARDENING_MODES = ("none", "fast", "extensive", "debug")

# The keys of each `[profile.<name>]` table.
_KEYS = {"hardening": manifest_lib.choice_key(*_HARDENING_MODES)}


def hardening_from_manifest(
    manifest: manifest_lib.Manifest,
) -> dict[Profile, str]:
    """Reads what the `[profile.*]` tables of a manifest say of hardening.

    Args:
        manifest: The manifest. The mistakes of the tables are reported to
            it.

    Returns:
        The hardening mode of the standard library in each profile that
        sets one.
    """
    tables = manifest.named_tables(
        "profile", {profile.value: _KEYS for profile in Profile}
    )
    return {
        profile: mode
        for profile in Profile
        if (mode := tables[profile.value].get("hardening")) is not None
    }
