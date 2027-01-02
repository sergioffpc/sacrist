"""The recipes, with which a package builds a library with no CMake package.

The recipe of a library is `cmake/<name>.cmake`, in the package, and what it
needs besides is in `cmake/<name>/`. sacrist generates a CMake project around
it, which exports the targets that the recipe defines.
"""

from collections.abc import Iterator, Sequence
import dataclasses
import hashlib
import os
import pathlib
import stat

from sacrist import cmake
from sacrist import errors

# The directory of the recipes, in a package and in the generated project.
_DIRECTORY = "cmake"

# The target that builds what the generated project exports.
TARGET = "sacrist_recipe"

# The directory of the CMake package, in the build directory. A library may
# write a package of its own there, which must not be taken for this one.
PACKAGE = "sacrist-package"

# The generated project, with the name of the library in place of `@name@` and
# the same in lowercase in place of `@lower@`. It has no path in it, so that it
# is the same for every package with the recipe.
#
# Its name is not that of the library: project(<name>) would set
# <name>_SOURCE_DIR to the generated project. The config file that the recipe
# writes in <name>_PACKAGE_DIR is taken under the names that find_package looks
# for, and under <name>-config.cmake too, which it only finds for a name in
# lowercase.
#
# `@find@` and `@find_dependencies@` look for the deps of the library, for the
# recipe and for whoever uses the library. They are nothing for a library
# without any: its key has this text.
_CMAKELISTS = f"""\
{cmake.PREAMBLE}project(@name@_recipe LANGUAGES C CXX)

# Sets a variable to the libraries defined so far, here and in the directories
# that were added, without the modules, which cannot be linked.
function(sacrist_list_targets variable)
  set(libraries "")
  set(directories "${{CMAKE_SOURCE_DIR}}")
  while(directories)
    list(POP_FRONT directories directory)
    get_property(added DIRECTORY "${{directory}}" PROPERTY SUBDIRECTORIES)
    list(APPEND directories ${{added}})
    get_property(targets DIRECTORY "${{directory}}"
      PROPERTY BUILDSYSTEM_TARGETS)
    foreach(target IN LISTS targets)
      get_target_property(type ${{target}} TYPE)
      if(type MATCHES "^(STATIC|SHARED|OBJECT|INTERFACE)_LIBRARY$")
        list(APPEND libraries ${{target}})
      endif()
    endforeach()
  endwhile()
  set(${{variable}} "${{libraries}}" PARENT_SCOPE)
endfunction()

get_filename_component(@name@_SOURCE_DIR ../source ABSOLUTE)
set(@name@_PACKAGE_DIR "${{CMAKE_BINARY_DIR}}/{PACKAGE}")
file(MAKE_DIRECTORY "${{@name@_PACKAGE_DIR}}")
@find@include("${{CMAKE_SOURCE_DIR}}/{_DIRECTORY}/@name@.cmake")

function(sacrist_export)
  set(directory "${{CMAKE_BINARY_DIR}}/{PACKAGE}")
  set(package "${{directory}}/@name@")
  sacrist_list_targets(targets)
  set(names "")
  foreach(target IN LISTS targets)
    get_property(name TARGET ${{target}} PROPERTY EXPORT_NAME)
    if("${{name}}" STREQUAL "")
      set(name ${{target}})
    endif()
    list(FIND names "${{name}}" index)
    if(NOT index EQUAL -1)
      list(GET targets ${{index}} other)
      message(FATAL_ERROR "The targets ${{other}} and ${{target}} would both "
        "be exported as @name@::${{name}}: set the EXPORT_NAME of one of them")
    endif()
    list(APPEND names "${{name}}")
  endforeach()
  add_custom_target({TARGET})
  if(targets)
    add_dependencies({TARGET} ${{targets}})
    export(TARGETS ${{targets}} NAMESPACE @name@::
      FILE "${{package}}-targets.cmake")
  endif()
  set(lower "${{directory}}/@lower@-config.cmake")
  if(EXISTS "${{package}}Config.cmake" OR EXISTS "${{lower}}")
    return()
  endif()
  if(EXISTS "${{package}}-config.cmake")
    set(included "@name@-config.cmake")
  elseif(targets)
    set(included "@name@-targets.cmake")
  else()
    return()
  endif()
  file(WRITE "${{lower}}"
@find_dependencies@\
    "include(\\"\\${{CMAKE_CURRENT_LIST_DIR}}/${{included}}\\")\\n")
endfunction()
sacrist_export()
"""


@dataclasses.dataclass(frozen=True)
class _File:
    """A file of the generated project.

    Attributes:
        content: What is in it.
        executable: Whether its owner can run it.
    """

    content: bytes
    executable: bool = False


class Recipe:
    """The recipe of a library, as it was when it was read.

    Attributes:
        path: The path of the recipe from the root of the package.
    """

    def __init__(
        self, root: pathlib.Path, name: str, needed: Sequence[str]
    ) -> None:
        """Reads a recipe and what it needs.

        Args:
            root: The root of the package.
            name: The name of the library.
            needed: The names of the CMake packages that the library depends
                on.

        Raises:
            errors.SacristError: A file cannot be read, or something is not
                a file.
        """
        self.path = path_of(name)
        cmakelists = _CMAKELISTS.replace("@name@", name)
        cmakelists = cmakelists.replace("@lower@", name.lower())
        find = "".join(f"find_package({each} REQUIRED)\n" for each in needed)
        cmakelists = cmakelists.replace("@find@", find)
        find = "".join(f'    "find_dependency({each})\\n"\n' for each in needed)
        if needed:
            find = f'    "include(CMakeFindDependencyMacro)\\n"\n{find}'
        cmakelists = cmakelists.replace("@find_dependencies@", find)
        self._files = {"CMakeLists.txt": _File(cmakelists.encode())}
        try:
            for file in (root / self.path, *_files(root / _DIRECTORY / name)):
                mode = file.stat().st_mode
                # Whoever reads a pipe waits for someone to write to it.
                if not stat.S_ISREG(mode):
                    raise errors.SacristError(f"{file} is not a regular file")
                self._files[file.relative_to(root).as_posix()] = _File(
                    file.read_bytes(), bool(mode & stat.S_IXUSR)
                )
        except OSError as error:
            raise errors.SacristError(
                f"could not read {error.filename}: {error.strerror}"
            ) from error

    def key(self) -> dict[str, list[str | bool]]:
        """Returns what the build of the library depends on.

        Returns:
            The hash of each file of the generated project and whether it can
            be run, by its path in the project.
        """
        return {
            path: [hashlib.sha256(file.content).hexdigest(), file.executable]
            for path, file in self._files.items()
        }

    def write(self, project: pathlib.Path) -> None:
        """Writes the generated project, with a copy of the recipe in it.

        The project takes the sources of the library from the directory
        `source` beside it.

        Args:
            project: The directory of the project, which is not there yet.
        """
        for path, file in self._files.items():
            copy = project / path
            copy.parent.mkdir(parents=True, exist_ok=True)
            copy.write_bytes(file.content)
            if file.executable:
                copy.chmod(0o755)


def path_of(name: str) -> str:
    """Returns the path of the recipe of a library, from the package root."""
    return f"{_DIRECTORY}/{name}.cmake"


def find(root: pathlib.Path, name: str, needed: Sequence[str]) -> Recipe | None:
    """Returns the recipe that a package has for a library.

    Args:
        root: The root of the package.
        name: The name of the library.
        needed: The names of the CMake packages that the library depends on.

    Returns:
        The recipe, or None if there is none.

    Raises:
        errors.SacristError: A file of the recipe cannot be read, or
            something is not a file.
    """
    # A link to a file that is gone is a mistake, and not the lack of a recipe.
    if not os.path.lexists(root / path_of(name)):
        return None
    return Recipe(root, name, needed)


def _files(directory: pathlib.Path) -> Iterator[pathlib.Path]:
    """Yields the files in a directory and below, if it is there.

    Links are followed. What is hidden, and what an editor or Python leaves
    there, is not of the recipe: it comes and goes, and may be a link to
    nothing.

    Yields:
        The files, and anything else that is not a directory.

    Raises:
        OSError: A directory cannot be read.
    """
    if not directory.is_dir():
        return
    for entry in sorted(directory.iterdir()):
        name = entry.name
        if name.startswith(".") or name.endswith("~") or name == "__pycache__":
            continue
        if entry.is_dir():
            yield from _files(entry)
        else:
            yield entry
