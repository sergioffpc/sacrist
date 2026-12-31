"""A sacrist package: its root directory and its manifest."""

import dataclasses
import os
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
class DeclaredBinary:
    """A binary that a `[[bin]]` table of the manifest declares.

    Attributes:
        name: The name of the binary.
        path: The source with its `main`.
    """

    name: str
    path: pathlib.Path


@dataclasses.dataclass(frozen=True)
class Package:
    """A package, as its manifest describes it.

    Attributes:
        root: The directory that holds the manifest.
        name: The name of the package, of its library and of the binary
            that `src/main.cpp` is built as.
        edition: The edition, which decides what the presets mean.
        cxx: The C++ standard, such as 20.
        stdlib: The C++ standard library, "libstdc++" or "libc++".
        lints: The compiler warnings of the package's own code.
        lib_type: The type of the library, "static" or "shared".
        whole_archive: Whether each binary keeps every object of the static
            library, and not only those that something refers to.
        bins: The binaries that the manifest declares.
    """

    root: pathlib.Path
    name: str
    edition: str
    cxx: int
    stdlib: str
    lints: lints_lib.Lints
    lib_type: str = "static"
    whole_archive: bool = False
    bins: tuple[DeclaredBinary, ...] = ()

    @property
    def main(self) -> pathlib.Path:
        """The source of the binary that is named after the package."""
        return self.root / "src" / "main.cpp"


def check_name(name: str, kind: str = "package") -> None:
    """Checks that a name can name a package or a binary.

    Args:
        name: The name to check.
        kind: What the name is for, "package" or "binary".

    Raises:
        errors.SacristError: The name is not valid.
    """
    if not _PACKAGE_NAME.fullmatch(name):
        raise errors.SacristError(
            f"{name!r} is not a valid {kind} name: "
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
        edition = editions.check_edition(
            package.get("edition", editions.DEFAULT)
        )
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
    try:
        bins = _declared_binaries(manifest.get("bin", []), root)
    except errors.SacristError as error:
        raise errors.SacristError(f"{path}: {error}") from error
    return Package(
        root=root,
        name=name,
        edition=edition,
        cxx=cxx,
        stdlib=stdlib,
        lints=lints,
        lib_type=lib_type,
        whole_archive=whole_archive,
        bins=bins,
    )


def _declared_binaries(
    tables: object, root: pathlib.Path
) -> tuple[DeclaredBinary, ...]:
    """Reads the `[[bin]]` tables of a manifest.

    Args:
        tables: The value of `bin` in the manifest.
        root: The root of the package, which the paths are relative to.

    Returns:
        The binaries, in the order of the manifest.

    Raises:
        errors.SacristError: `bin` is not an array of tables, or a table has
            no valid name, no path or a path outside the package.
    """
    if not isinstance(tables, list) or not all(
        isinstance(table, dict) for table in tables
    ):
        raise errors.SacristError(
            "bin must be an array of tables, as in [[bin]]"
        )
    binaries = []
    for table in tables:
        name = table.get("name")
        if not isinstance(name, str):
            raise errors.SacristError("[[bin]] needs a name")
        check_name(name, "binary")
        path = table.get("path")
        if not isinstance(path, str) or not path:
            raise errors.SacristError(f"[[bin]] {name} needs a path")
        # The path is compared with those of the sources found in src/.
        source = pathlib.Path(os.path.normpath(root / path))
        if not source.is_relative_to(root):
            raise errors.SacristError(
                f"{path}: the path of the binary {name}, declared in "
                "[[bin]], is outside the package"
            )
        binaries.append(DeclaredBinary(name, source))
    return tuple(binaries)
