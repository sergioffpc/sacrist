"""`sacrist new`: create a package."""

import os
import pathlib

from sacrist import errors
from sacrist import package as package_lib

_MANIFEST = """\
[package]
name = "{name}"
version = "0.1.0"
cxx = {cxx}
"""

_MAIN_CPP = """\
#include <iostream>

int main() {
  std::cout << "Hello, world!\\n";
  return 0;
}
"""

_GITIGNORE = """\
/build/
/compile_commands.json
"""


def new_package(path: pathlib.Path) -> None:
    """Creates a package with a binary in a new directory.

    Args:
        path: The directory to create. Its last component names the package.

    Raises:
        errors.SacristError: The path already exists, or its last component
            is not a valid package name.
    """
    # A link that points nowhere exists too.
    if os.path.lexists(path):
        raise errors.SacristError(f"{path} already exists")
    package_lib.check_name(path.name)
    (path / "src").mkdir(parents=True)
    (path / "sacrist.toml").write_text(
        _MANIFEST.format(name=path.name, cxx=package_lib.DEFAULT_CXX),
        encoding="utf-8",
    )
    (path / "src" / "main.cpp").write_text(_MAIN_CPP, encoding="utf-8")
    (path / ".gitignore").write_text(_GITIGNORE, encoding="utf-8")
