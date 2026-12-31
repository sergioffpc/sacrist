"""Checks the tools that a build needs, before CMake can fail on them."""

import dataclasses
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Any

from sacrist import errors

_Version = tuple[int, ...]

# How long a tool may take to state its version, in seconds.
_TIMEOUT = 10

# sacrist sets every flag itself, so that a build does not depend on the
# shell it was started from.
_IGNORED_VARIABLES = ("CXXFLAGS", "LDFLAGS")

# The variables that decide which tools are found.
_READ_VARIABLES = ("CC", "CXX", "PATH")


@dataclasses.dataclass(frozen=True)
class _Tool:
    """A tool that sacrist builds with.

    Attributes:
        name: The name of the tool, as the user knows it.
        program: The name of its executable.
        version: Where its version is in the output of `--version`.
        minimum: The oldest version that sacrist accepts. `docs/design.md`
            says where each one comes from.
        where: Where sacrist looks for the tool.
        variable: The variable of the environment that chooses the tool, for
            a compiler.
    """

    name: str
    program: str
    version: re.Pattern[str]
    minimum: _Version
    where: str
    variable: str | None = None

    @property
    def key(self) -> str:
        """The name of the tool in the record of a check."""
        return self.variable or self.name

    @property
    def chosen(self) -> str | None:
        """What the environment chooses as this tool, if anything."""
        return os.environ.get(self.variable) if self.variable else None

    @property
    def needed(self) -> str:
        """The requirement on the tool, as a sentence for the user."""
        return f"sacrist needs {self.name} {_dotted(self.minimum)} or later"


_CLANG_VERSION = re.compile(r"clang version (\d+(?:\.\d+)*)")
_CXX = _Tool(
    name="Clang",
    program="clang++",
    version=_CLANG_VERSION,
    minimum=(19,),
    where="as `clang++` in PATH or as the compiler that CXX names",
    variable="CXX",
)
_CC = _Tool(
    name="Clang",
    program="clang",
    version=_CLANG_VERSION,
    minimum=(19,),
    where="as `clang` beside the C++ compiler or in PATH, or as the "
    "compiler that CC names",
    variable="CC",
)
_LLD = _Tool(
    name="lld",
    program="ld.lld",
    version=re.compile(r"LLD (\d+(?:\.\d+)*)"),
    minimum=(19,),
    where="as `ld.lld` beside Clang or in PATH",
)
_CMAKE = _Tool(
    name="CMake",
    program="cmake",
    version=re.compile(r"cmake version (\d+(?:\.\d+)*)"),
    minimum=(3, 25),
    where="as `cmake` in PATH",
)
_NINJA = _Tool(
    name="Ninja",
    program="ninja",
    version=re.compile(r"^(\d+(?:\.\d+)*)"),
    minimum=(1, 11),
    where="as `ninja` in PATH",
)


@dataclasses.dataclass(frozen=True)
class Toolchain:
    """The tools that passed the check.

    Attributes:
        cxx: The absolute path of the C++ compiler.
        cc: The absolute path of the C compiler, or None if the build has
            no C to compile and `CC` does not choose one.
        environment: The environment to run CMake in.
    """

    cxx: pathlib.Path
    cc: pathlib.Path | None
    environment: dict[str, str]


def check(
    record: pathlib.Path, build_dir: pathlib.Path, needs_c: bool
) -> Toolchain:
    """Checks that the tools sacrist builds with are there and recent enough.

    A check that passed is remembered, and the tools are only asked for
    their versions again when one of them, or a variable that chooses them,
    has changed.

    Warns on stderr about each variable of the environment that sacrist
    ignores.

    Args:
        record: The file that remembers the check that passed. It is not
            written when the check fails.
        build_dir: The CMake build directory that the record is about. CMake
            detects a compiler once per build directory, so the directory
            is removed when a compiler is not the recorded one.
        needs_c: Whether the build has C to compile. Without it, the C
            compiler is only checked when `CC` chooses one.

    Returns:
        The tools to build with.

    Raises:
        errors.SacristError: A tool is missing, too old, does not answer or,
            for a compiler, is not Clang. The message lists every such tool.
    """
    paths = {tool: _locate(tool) for tool in (_CXX, _CMAKE, _NINJA)}
    cxx = paths[_CXX]
    # A wrong CC is a mistake even when nothing is compiled as C.
    if needs_c or _CC.chosen:
        paths[_CC] = _locate_cc(cxx)

    recorded = _read(record)
    # The compiler is what looks up the linker, and that takes running it.
    # As long as nothing else has changed, the linker is where it was.
    remembered = paths | {_LLD: _recorded_path(recorded, _LLD)}
    if cxx is None or recorded != _identities(remembered):
        problems = {tool: _problem(tool, path) for tool, path in paths.items()}
        if cxx is not None and problems[_CXX] is None:
            paths[_LLD] = _linker_of(cxx)
        else:
            paths[_LLD] = _locate(_LLD)
        problems[_LLD] = _problem(_LLD, paths[_LLD])
        found = [problem for problem in problems.values() if problem]
        if cxx is None or found:
            lines = "".join(f"\n  {problem}" for problem in found)
            raise errors.SacristError(f"the toolchain cannot build:{lines}")
        passed = _identities(paths)
        compilers = [key for key in (_CXX.key, _CC.key) if key in passed]
        if recorded is None or any(
            recorded.get(key) != passed[key] for key in compilers
        ):
            shutil.rmtree(build_dir, ignore_errors=True)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(passed, indent=2), encoding="utf-8")

    environment = dict(os.environ)
    for variable in _IGNORED_VARIABLES:
        if environment.pop(variable, ""):
            print(
                f"warning: {variable} is set in the environment and is "
                "ignored: sacrist sets the flags of the build itself",
                file=sys.stderr,
            )
    return Toolchain(cxx=cxx, cc=paths.get(_CC), environment=environment)


def _locate(tool: _Tool) -> pathlib.Path | None:
    """Returns the absolute path of a tool, or None if it is not found.

    A path that the environment gives is relative to the current directory.
    """
    path = shutil.which(tool.chosen or tool.program)
    return None if path is None else pathlib.Path(os.path.abspath(path))


def _locate_cc(cxx: pathlib.Path | None) -> pathlib.Path | None:
    """Returns the absolute path of the C compiler, or None without one.

    It is the compiler that `CC` names. Otherwise it is the `clang` beside
    the C++ compiler, so that both are of the same version, and then the one
    in `PATH`.

    Args:
        cxx: The path of the C++ compiler, or None if it was not found.
    """
    if not _CC.chosen and cxx is not None:
        for directory in (cxx.parent, cxx.resolve().parent):
            beside = directory / _CC.program
            if beside.is_file() and os.access(beside, os.X_OK):
                return beside
    return _locate(_CC)


def _linker_of(cxx: pathlib.Path) -> pathlib.Path | None:
    """Returns the lld that a Clang links with, or None if it finds none.

    Clang looks beside itself and then in `PATH`, and this asks it, because
    that is how `-fuse-ld=lld` finds the linker.
    """
    answer = (
        _output([str(cxx), f"-print-prog-name={_LLD.program}"]) or ""
    ).strip()
    # Clang answers with the bare name when it finds no such program.
    return pathlib.Path(answer) if os.path.isabs(answer) else None


def _problem(tool: _Tool, path: pathlib.Path | None) -> str | None:
    """Checks a tool.

    Args:
        tool: The tool.
        path: The path of its executable, or None if it was not found.

    Returns:
        What is wrong with the tool, for the user, or None if it can be
        used.
    """
    chosen = tool.chosen
    if chosen:
        source = f"{tool.variable} is set to `{chosen}`, which"
    else:
        source = f"`{path}`"
    if path is None:
        if not chosen:
            return f"{tool.name} was not found: {tool.needed}, {tool.where}"
        if len(chosen.split()) > 1:
            return (
                f"{tool.variable} is set to `{chosen}`: it must be a single "
                f"program, without arguments. {tool.needed}"
            )
        return f"{source} was not found: {tool.needed}"
    output = _output([str(path), "--version"])
    if output is None:
        return (
            f"`{path} --version` did not answer in {_TIMEOUT} seconds: "
            f"{tool.needed}"
        )
    match = tool.version.search(output)
    if match is None:
        if tool.variable:
            return f"{source} is not Clang: {tool.needed}"
        return (
            f"`{path} --version` does not give the version of {tool.name}: "
            f"{tool.needed}"
        )
    version = tuple(int(part) for part in match.group(1).split("."))
    if version < tool.minimum:
        return (
            f"{tool.name} {_dotted(version)} is too old: {tool.needed} "
            f"(found `{path}`)"
        )
    return None


def _output(command: list[str]) -> str | None:
    """Runs a command that asks a tool about itself.

    Args:
        command: The command.

    Returns:
        What the command prints, which is nothing if it cannot be run, or
        None if it does not finish in time.
    """
    try:
        finished = subprocess.run(
            command,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            timeout=_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return ""
    return finished.stdout


def _identities(paths: dict[_Tool, pathlib.Path | None]) -> dict[str, Any]:
    """Returns what a check of these tools depends on, as a record keeps it.

    Args:
        paths: The path of each tool, or None for one that was not found.

    Returns:
        The variables that choose the tools and, for each tool, its path,
        the file that the path leads to, with its size and its modification
        time, and the minimum version that it was checked against.
    """
    identities: dict[str, Any] = {
        "environment": {v: os.environ.get(v) for v in _READ_VARIABLES}
    }
    for tool, path in paths.items():
        try:
            if path is None:
                raise FileNotFoundError
            status = path.stat()
            file = [str(path.resolve()), status.st_size, status.st_mtime_ns]
        except OSError:
            file = None
        identities[tool.key] = {
            "path": None if path is None else str(path),
            "file": file,
            "minimum": _dotted(tool.minimum),
        }
    return identities


def _read(record: pathlib.Path) -> dict[str, Any] | None:
    """Returns the record of the last check that passed, or None without one."""
    try:
        recorded = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return recorded if isinstance(recorded, dict) else None


def _recorded_path(
    recorded: dict[str, Any] | None, tool: _Tool
) -> pathlib.Path | None:
    """Returns the path of a tool in a record, or None if it has none."""
    entry = (recorded or {}).get(tool.key)
    path = entry.get("path") if isinstance(entry, dict) else None
    return pathlib.Path(path) if isinstance(path, str) else None


def _dotted(version: _Version) -> str:
    """Returns a version as text, such as "3.25"."""
    return ".".join(str(part) for part in version)
