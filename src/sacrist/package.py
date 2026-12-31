"""A sacrist package: its root directory and its manifest."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from sacrist.errors import SacristError

MANIFEST_NAME = "sacrist.toml"


@dataclass(frozen=True)
class Package:
    root: Path
    name: str
    cxx: int

    @property
    def main(self) -> Path:
        """The source of the package's binary."""
        return self.root / "src" / "main.cpp"


def load_package(start: Path) -> Package:
    """Load the package that the directory belongs to.

    Its root is the nearest directory, from `start` upwards, with a manifest.
    """
    start = start.resolve()
    root = next((d for d in (start, *start.parents) if (d / MANIFEST_NAME).is_file()), None)
    if root is None:
        raise SacristError(f"could not find {MANIFEST_NAME} in {start} or any parent directory")

    path = root / MANIFEST_NAME
    try:
        manifest = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise SacristError(f"{path}: {error}") from error
    package = manifest.get("package")
    if not isinstance(package, dict):
        raise SacristError(f"{path}: the [package] table is missing")
    name = package.get("name")
    if not isinstance(name, str):
        raise SacristError(f"{path}: [package] needs a name")
    cxx = package.get("cxx", 20)
    if not isinstance(cxx, int):
        raise SacristError(f"{path}: cxx must be a number, such as 20")
    return Package(root=root, name=name, cxx=cxx)
