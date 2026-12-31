"""Checks the tools that a build needs, before CMake can fail on them."""

import dataclasses
import os
import pathlib
import re
import shutil
import subprocess
import sys

from sacrist import errors

_Version = tuple[int, ...]

# The oldest version of each tool that sacrist accepts. `docs/design.md`
# says where each one comes from.
_MIN_CLANG: _Version = (19,)
_MIN_LLD: _Version = (19,)
_MIN_CMAKE: _Version = (3, 25)
_MIN_NINJA: _Version = (1, 11)

# Where each tool states its version in the output of `--version`.
_CLANG_VERSION = re.compile(r"clang version (\d+(?:\.\d+)*)")
_LLD_VERSION = re.compile(r"LLD (\d+(?:\.\d+)*)")
_CMAKE_VERSION = re.compile(r"cmake version (\d+(?:\.\d+)*)")
_NINJA_VERSION = re.compile(r"^(\d+(?:\.\d+)*)")

# sacrist sets every flag itself, so that a build does not depend on the
# shell it was started from.
_IGNORED_VARIABLES = ("CXXFLAGS", "LDFLAGS")


@dataclasses.dataclass(frozen=True)
class Toolchain:
    """The tools that passed the check.

    Attributes:
        cxx: The path of the C++ compiler.
        environment: The environment to run CMake in.
    """

    cxx: pathlib.Path
    environment: dict[str, str]


def check() -> Toolchain:
    """Checks that the tools sacrist builds with are there and recent enough.

    Warns on stderr about each variable of the environment that sacrist
    ignores.

    Returns:
        The tools to build with.

    Raises:
        errors.SacristError: A tool is missing, too old or, for a compiler,
            not Clang. The message lists every such tool.
    """
    problems: list[str] = []
    cxx = _check_compiler("CXX", "clang++", problems)
    if "CC" in os.environ:
        # Nothing is compiled as C yet, but a wrong CC is still a mistake.
        _check_compiler("CC", "clang", problems)
    _check_lld(cxx, problems)
    _check_tool("CMake", "cmake", _CMAKE_VERSION, _MIN_CMAKE, problems)
    _check_tool("Ninja", "ninja", _NINJA_VERSION, _MIN_NINJA, problems)
    if problems or cxx is None:
        lines = "".join(f"\n  {problem}" for problem in problems)
        raise errors.SacristError(f"the toolchain cannot build:{lines}")

    environment = dict(os.environ)
    for variable in _IGNORED_VARIABLES:
        if environment.pop(variable, ""):
            print(
                f"warning: {variable} is set in the environment and is "
                "ignored: sacrist sets the flags of the build itself",
                file=sys.stderr,
            )
    return Toolchain(cxx=cxx, environment=environment)


def _check_compiler(
    variable: str, default: str, problems: list[str]
) -> pathlib.Path | None:
    """Checks the compiler that a variable chooses, or the default one.

    Args:
        variable: The variable of the environment that chooses the compiler:
            `CC` or `CXX`.
        default: The name to look up in `PATH` when the variable is not set.
        problems: Where to add what is wrong with the compiler.

    Returns:
        The path of the compiler, or None if it cannot be used.
    """
    needed = f"sacrist needs {_at_least('Clang', _MIN_CLANG)}"
    chosen = os.environ.get(variable)
    path = shutil.which(chosen or default)
    if path is None:
        if chosen:
            problems.append(
                f"{variable} is set to `{chosen}`, which was not found: "
                f"{needed}"
            )
        else:
            problems.append(
                f"Clang was not found: {needed}, as `{default}` in PATH or "
                f"as the compiler that {variable} names"
            )
        return None
    version = _version(path, _CLANG_VERSION)
    if version is None:
        source = f"{variable} is set to `{chosen}`" if chosen else f"`{path}`"
        verb = ", which" if chosen else ""
        problems.append(f"{source}{verb} is not Clang: {needed}")
        return None
    if version < _MIN_CLANG:
        problems.append(
            f"Clang {_dotted(version)} is too old: {needed} (found `{path}`)"
        )
        return None
    return pathlib.Path(path)


def _check_lld(cxx: pathlib.Path | None, problems: list[str]) -> None:
    """Checks the linker.

    Args:
        cxx: The C++ compiler, which is what looks up the linker: beside
            itself first, then in `PATH`. None if there is no usable one.
        problems: Where to add what is wrong with the linker.
    """
    path: str | None
    if cxx is None:
        path = shutil.which("ld.lld")
    else:
        # Clang answers with the bare name when it finds no such program.
        path = _output([str(cxx), "-print-prog-name=ld.lld"]).strip()
        if not pathlib.Path(path).is_absolute():
            path = None
    where = ", as `ld.lld` beside Clang or in PATH"
    _check_version("lld", path, _LLD_VERSION, _MIN_LLD, problems, where)


def _check_tool(
    name: str,
    program: str,
    pattern: re.Pattern[str],
    minimum: _Version,
    problems: list[str],
) -> None:
    """Checks a tool that is looked up in `PATH`.

    Args:
        name: The name of the tool, as the user knows it.
        program: The name of its executable.
        pattern: Where its version is in the output of `--version`.
        minimum: The oldest version that sacrist accepts.
        problems: Where to add what is wrong with the tool.
    """
    _check_version(
        name,
        shutil.which(program),
        pattern,
        minimum,
        problems,
        f", as `{program}` in PATH",
    )


def _check_version(
    name: str,
    path: str | None,
    pattern: re.Pattern[str],
    minimum: _Version,
    problems: list[str],
    where: str,
) -> None:
    """Checks that a tool was found and is recent enough.

    Args:
        name: The name of the tool, as the user knows it.
        path: The path of its executable, or None if it was not found.
        pattern: Where its version is in the output of `--version`.
        minimum: The oldest version that sacrist accepts.
        problems: Where to add what is wrong with the tool.
        where: Where sacrist looked for the tool, to end the message that
            says it was not found.
    """
    needed = f"sacrist needs {_at_least(name, minimum)}"
    if path is None:
        problems.append(f"{name} was not found: {needed}{where}")
        return
    version = _version(path, pattern)
    if version is None:
        problems.append(
            f"`{path} --version` does not give the version of {name}: {needed}"
        )
    elif version < minimum:
        problems.append(
            f"{name} {_dotted(version)} is too old: {needed} (found `{path}`)"
        )


def _version(path: str, pattern: re.Pattern[str]) -> _Version | None:
    """Returns the version that a tool states, or None if it states none."""
    match = pattern.search(_output([path, "--version"]))
    if match is None:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _output(command: list[str]) -> str:
    """Returns what a command prints, or nothing if it cannot be run."""
    try:
        finished = subprocess.run(
            command,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
        )
    except OSError:
        return ""
    return finished.stdout


def _at_least(name: str, minimum: _Version) -> str:
    """Returns the requirement on a tool, such as "CMake 3.25 or later"."""
    return f"{name} {_dotted(minimum)} or later"


def _dotted(version: _Version) -> str:
    """Returns a version as text, such as "3.25"."""
    return ".".join(str(part) for part in version)
