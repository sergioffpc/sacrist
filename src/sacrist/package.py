"""A sacrist package: its root directory and its manifest."""

import dataclasses
import pathlib
import re
import tomllib

from sacrist import editions, errors
from sacrist import lints as lints_lib

MANIFEST_NAME = "sacrist.toml"

# The standard of a package whose manifest does not set one.
DEFAULT_CXX = 20

# The standards that `cxx` accepts: those that CMake 3.25 knows.
CXX_STANDARDS = (98, 11, 14, 17, 20, 23, 26)

# The standard library of a package whose manifest does not set one.
DEFAULT_STDLIB = "libstdc++"

# The standard libraries that `stdlib` accepts.
STDLIBS = (DEFAULT_STDLIB, "libc++")

# The name ends up in file names and in CMake target names. No file that
# sacrist or CMake generates has a name of this form with no extension.
_PACKAGE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


@dataclasses.dataclass(frozen=True)
class Package:
    """A package, as its manifest describes it.

    Attributes:
        root: The directory that holds the manifest.
        name: The name of the package and of its binary.
        edition: The edition, which decides what the presets mean.
        cxx: The C++ standard, such as 20.
        stdlib: The C++ standard library, "libstdc++" or "libc++".
        lints: The compiler warnings of the package's own code.
        lib_type: The type of the library, "static" or "shared".
        whole_archive: Whether the binary keeps every object of the static
            library, and not only those that something refers to.
    """

    root: pathlib.Path
    name: str
    edition: str
    cxx: int
    stdlib: str
    lints: lints_lib.Lints
    lib_type: str = "static"
    whole_archive: bool = False

    @property
    def main(self) -> pathlib.Path:
        """The source of the package's binary."""
        return self.root / "src" / "main.cpp"


def check_name(name: str) -> None:
    """Checks that a name can name a package.

    Args:
        name: The name to check.

    Raises:
        errors.SacristError: The name is not valid.
    """
    if not _PACKAGE_NAME.fullmatch(name):
        raise errors.SacristError(
            f"{name!r} is not a valid package name: "
            "use letters, digits, '-' and '_', starting with a letter"
        )


def load_package(start: pathlib.Path) -> Package:
    """Loads the package that a directory belongs to.

    Args:
        start: The directory to search from. The root of the package is the
            nearest directory, from this one upwards, with a manifest.

    Returns:
        The package.

    Raises:
        errors.SacristError: No manifest was found, or it is not valid.
    """
    start = start.resolve()
    root = next(
        (d for d in (start, *start.parents) if (d / MANIFEST_NAME).is_file()),
        None,
    )
    if root is None:
        raise errors.SacristError(
            f"could not find {MANIFEST_NAME} in {start} or any parent directory"
        )

    path = root / MANIFEST_NAME
    try:
        manifest = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise errors.SacristError(f"{path}: {error}") from error
    package = manifest.get("package")
    if not isinstance(package, dict):
        raise errors.SacristError(f"{path}: the [package] table is missing")
    name = package.get("name")
    if not isinstance(name, str):
        raise errors.SacristError(f"{path}: [package] needs a name")
    try:
        check_name(name)
    except errors.SacristError as error:
        raise errors.SacristError(f"{path}: {error}") from error
    cxx = package.get("cxx", DEFAULT_CXX)
    # A bool is an int, and 20.0 equals 20: neither is a standard.
    if type(cxx) is not int or cxx not in CXX_STANDARDS:
        raise errors.SacristError(
            f"{path}: cxx is {cxx!r}, but must be one of "
            f"{', '.join(map(str, CXX_STANDARDS))}"
        )
    stdlib = package.get("stdlib", DEFAULT_STDLIB)
    if stdlib not in STDLIBS:
        raise errors.SacristError(
            f"{path}: stdlib is {stdlib!r}, but must be "
            f"{' or '.join(map(repr, STDLIBS))}"
        )
    try:
        edition = editions.check(package.get("edition", editions.DEFAULT))
        lints = lints_lib.from_manifest(manifest.get("lints"), edition)
    except errors.SacristError as error:
        raise errors.SacristError(f"{path}: {error}") from error
    lib = manifest.get("lib", {})
    if not isinstance(lib, dict):
        raise errors.SacristError(f"{path}: lib must be a table, as in [lib]")
    lib_type = lib.get("type", "static")
    if lib_type not in ("static", "shared"):
        raise errors.SacristError(
            f'{path}: the type in [lib] must be "static" or "shared"'
        )
    whole_archive = lib.get("whole-archive", False)
    if not isinstance(whole_archive, bool):
        raise errors.SacristError(
            f"{path}: whole-archive in [lib] must be true or false"
        )
    return Package(
        root=root,
        name=name,
        edition=edition,
        cxx=cxx,
        stdlib=stdlib,
        lints=lints,
        lib_type=lib_type,
        whole_archive=whole_archive,
    )
