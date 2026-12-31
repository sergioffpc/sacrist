"""`sacrist new`: create a package."""

import re
from pathlib import Path

from sacrist.errors import SacristError

MANIFEST = """\
[package]
name = "{name}"
version = "0.1.0"
cxx = 20
"""

MAIN_CPP = """\
#include <iostream>

int main() {
    std::cout << "Hello, world!\\n";
    return 0;
}
"""

GITIGNORE = """\
/build/
"""

# The name ends up in file names and in CMake target names.
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")


def new_package(path: Path) -> None:
    """Create a package with a binary in a new directory. Its name is the package's."""
    if path.exists():
        raise SacristError(f"{path} already exists")
    if not NAME.fullmatch(path.name):
        raise SacristError(
            f"{path.name!r} is not a valid package name: "
            "use letters, digits, '-' and '_', starting with a letter"
        )
    (path / "src").mkdir(parents=True)
    (path / "sacrist.toml").write_text(MANIFEST.format(name=path.name), encoding="utf-8")
    (path / "src" / "main.cpp").write_text(MAIN_CPP, encoding="utf-8")
    (path / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
