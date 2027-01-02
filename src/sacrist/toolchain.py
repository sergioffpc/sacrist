"""Checks the tools that a build needs, before CMake can fail on them."""

from collections.abc import Mapping
import dataclasses
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Any

from sacrist import cmake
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
        only: Whether sacrist refuses every later major version than the one
            in `minimum`.
        where: Where sacrist looks for the tool.
        variable: The variable of the environment that chooses the tool, for
            a compiler.
        optional: Whether sacrist builds without the tool.
    """

    name: str
    program: str
    version: re.Pattern[str]
    minimum: _Version
    where: str
    only: bool = False
    variable: str | None = None
    optional: bool = False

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
        verb = "uses" if self.optional else "needs"
        later = "" if self.only else " or later"
        return f"sacrist {verb} {self.name} {_dotted(self.minimum)}{later}"


_CLANG_VERSION = re.compile(r"clang version (\d+(?:\.\d+)*)")
_CXX = _Tool(
    name="Clang",
    program="clang++",
    version=_CLANG_VERSION,
    minimum=(22,),
    only=True,
    where="as `clang++` in PATH or as the compiler that CXX names",
    variable="CXX",
)
_CC = _Tool(
    name="Clang",
    program="clang",
    version=_CLANG_VERSION,
    minimum=(22,),
    only=True,
    where="as `clang` beside the C++ compiler or in PATH, or as the "
    "compiler that CC names",
    variable="CC",
)
_LLD = _Tool(
    name="lld",
    program="ld.lld",
    version=re.compile(r"LLD (\d+(?:\.\d+)*)"),
    minimum=(22,),
    only=True,
    where="as `ld.lld` beside Clang or in PATH",
)
_CMAKE = _Tool(
    name="CMake",
    program="cmake",
    version=re.compile(r"cmake version (\d+(?:\.\d+)*)"),
    minimum=cmake.MINIMUM,
    where="as `cmake` in PATH",
)
_NINJA = _Tool(
    name="Ninja",
    program="ninja",
    version=re.compile(r"^(\d+(?:\.\d+)*)"),
    minimum=(1, 11),
    where="as `ninja` in PATH",
)
_CCACHE = _Tool(
    name="ccache",
    program="ccache",
    version=re.compile(r"ccache version (\d+(?:\.\d+)*)"),
    minimum=(4, 11),
    where="as `ccache` in PATH",
    optional=True,
)
_GIT = _Tool(
    name="git",
    program="git",
    version=re.compile(r"git version (\d+(?:\.\d+)*)"),
    minimum=(2, 29),
    where="as `git` in PATH",
)

# Where a record keeps the outcome of the check of ccache: its version, or
# None for a ccache that is not there or cannot be used.
_CCACHE_VERSION = "ccache version"

# The libraries of libc++, which a record keeps under these names. A record
# without them is of a check that did not look for libc++.
_LIBCXX_LIBRARIES = ("libc++.so", "libc++abi.so")

# Builds only where the headers and the library of libc++ both are.
_LIBCXX_PROGRAM = "#include <version>\nint main() { return 0; }\n"


@dataclasses.dataclass(frozen=True)
class Toolchain:
    """The tools that passed the check.

    Attributes:
        cxx: The absolute path of the C++ compiler.
        cc: The absolute path of the C compiler, or None if the build has
            no C to compile and `CC` does not choose one.
        lld: The absolute path of the linker.
        cmake: The absolute path of CMake.
        ninja: The absolute path of Ninja.
        environment: The environment to run CMake in.
        ccache: The absolute path of ccache, or None if it is not installed
            or cannot be used.
    """

    cxx: pathlib.Path
    cc: pathlib.Path | None
    lld: pathlib.Path | None
    cmake: pathlib.Path | None
    ninja: pathlib.Path | None
    environment: dict[str, str]
    ccache: pathlib.Path | None


def check(
    record: pathlib.Path,
    build_dir: pathlib.Path,
    needs_c: bool,
    needs_libcxx: bool,
    needs_git: bool,
) -> Toolchain:
    """Checks that the tools sacrist builds with are there and supported.

    A check that passed is remembered, and the tools are only asked for
    their versions again when one of them, or a variable that chooses them,
    has changed.

    ccache is optional. One that is found is checked and remembered with the
    other tools, and one that cannot be used is left out, with a warning on
    stderr when the check finds it so.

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
        needs_libcxx: Whether the package has the strict preset and C++ to
            compile with libc++. Without it, libc++ is not looked for.
        needs_git: Whether there may be a dependency to clone. Without it,
            git is not looked for, and a record that has it still counts.

    Returns:
        The tools to build with.

    Raises:
        errors.SacristError: A tool is missing, of a version that is not
            supported, does not answer or, for a compiler, is not Clang. The
            message lists every such tool.
            So it is when `needs_libcxx` is set and Clang cannot build with
            libc++.
    """
    paths = {tool: _locate(tool) for tool in (_CXX, _CMAKE, _NINJA)}
    cxx = paths[_CXX]
    # A wrong CC is a mistake even when nothing is compiled as C.
    if needs_c or _CC.chosen:
        paths[_CC] = _locate_cc(cxx)
    if needs_git:
        paths[_GIT] = _locate(_GIT)
    ccache = _locate(_CCACHE)

    recorded = _read(record)
    ccache_version = (recorded or {}).pop(_CCACHE_VERSION, None)
    if recorded and not needs_git:
        # The last command may have needed it, and the next one may too.
        recorded.pop(_GIT.key, None)
    # The compiler is what looks up the linker, and that takes running it.
    # As long as nothing else has changed, the linker is where it was.
    remembered = paths | {
        _LLD: _recorded_path(recorded, _LLD.key),
        _CCACHE: ccache,
    }
    expected = _identities(remembered)
    if needs_libcxx:
        for name in _LIBCXX_LIBRARIES:
            expected[name] = identity(_recorded_path(recorded, name))
    if cxx is None or recorded != expected:
        problems = {tool: _problem(tool, path) for tool, path in paths.items()}
        if cxx is not None and problems[_CXX] is None:
            # Clang looks beside itself and then in PATH, and that is how
            # `-fuse-ld=lld` finds the linker.
            paths[_LLD] = _answered_path(
                cxx, f"-print-prog-name={_LLD.program}"
            )
        else:
            paths[_LLD] = _locate(_LLD)
        problems[_LLD] = _problem(_LLD, paths[_LLD])
        found = [problem for problem in problems.values() if problem]
        # Without a compiler and a linker, there is nothing to say of libc++.
        if needs_libcxx and cxx and not (problems[_CXX] or problems[_LLD]):
            found += filter(None, [_libcxx_problem(cxx)])
        if cxx is None or found:
            lines = "".join(f"\n  {problem}" for problem in found)
            raise errors.SacristError(f"the toolchain cannot build:{lines}")
        ccache_version = _usable_ccache_version(ccache)
        passed = _identities(paths | {_CCACHE: ccache})
        if needs_libcxx:
            for name in _LIBCXX_LIBRARIES:
                passed[name] = identity(
                    _answered_path(cxx, f"-print-file-name={name}")
                )
        compilers = [key for key in (_CXX.key, _CC.key) if key in passed]
        if recorded is None or any(
            recorded.get(key) != passed[key] for key in compilers
        ):
            shutil.rmtree(build_dir, ignore_errors=True)
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(
            json.dumps(passed | {_CCACHE_VERSION: ccache_version}, indent=2),
            encoding="utf-8",
        )

    environment = dict(os.environ)
    for variable in _IGNORED_VARIABLES:
        if environment.pop(variable, ""):
            print(
                f"warning: {variable} is set in the environment and is "
                "ignored: sacrist sets the flags of the build itself",
                file=sys.stderr,
            )
    return Toolchain(
        cxx=cxx,
        cc=paths.get(_CC),
        lld=paths.get(_LLD, remembered[_LLD]),
        cmake=paths[_CMAKE],
        ninja=paths[_NINJA],
        environment=environment,
        ccache=ccache if ccache_version else None,
    )


def check_git() -> None:
    """Checks that git can be used, for a command that needs no other tool.

    Raises:
        errors.SacristError: It is missing, too old or does not answer.
    """
    problem = _problem(_GIT, _locate(_GIT))
    if problem:
        raise errors.SacristError(problem)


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


def _answered_path(cxx: pathlib.Path, question: str) -> pathlib.Path | None:
    """Asks a Clang where it finds a program or a library.

    Args:
        cxx: The path of the C++ compiler.
        question: The option that asks, such as `-print-prog-name=ld.lld`.

    Returns:
        The path that Clang answers with, or None if it finds none.
    """
    answer = (_output([str(cxx), question]) or "").strip()
    # Clang answers with the bare name when it finds nothing.
    return pathlib.Path(answer) if os.path.isabs(answer) else None


def _libcxx_problem(cxx: pathlib.Path) -> str | None:
    """Checks that a Clang can build with libc++.

    Args:
        cxx: The path of the C++ compiler, which passed the check, as its
            linker did.

    Returns:
        What is wrong with libc++, for the user, or None if it can be used.
    """
    command = [str(cxx), "-stdlib=libc++", "-fuse-ld=lld", "-x", "c++", "-"]
    built = _run([*command, "-o", os.devnull], _LIBCXX_PROGRAM)
    if built is not None and built.returncode == 0:
        return None
    if built is None:
        reason = f"`{cxx}` did not build with it in {_TIMEOUT} seconds"
    else:
        reason = f"`{cxx}` cannot build with it"
        # The first mistake is the cause of the others.
        if match := re.search(r"\berror: (.+)", built.stderr):
            reason += f" ({match[1]})"
    return (
        f"libc++ is missing or incomplete: {reason}. The strict preset uses "
        'libc++ unless [package] has `stdlib = "libstdc++"`. On Ubuntu 26.04, '
        "the packages are `libc++-22-dev` and `libc++abi-22-dev`"
    )


def _usable_ccache_version(path: pathlib.Path | None) -> str | None:
    """Checks ccache, and warns on stderr about one that cannot be used.

    Args:
        path: The path of ccache, or None if it was not found.

    Returns:
        The version of ccache, or None if there is no ccache to build with.
    """
    if path is None:
        return None
    problem, version = _examine(_CCACHE, path)
    if problem:
        print(f"warning: building without ccache: {problem}", file=sys.stderr)
        return None
    return version


def _problem(tool: _Tool, path: pathlib.Path | None) -> str | None:
    """Checks a tool.

    Args:
        tool: The tool.
        path: The path of its executable, or None if it was not found.

    Returns:
        What is wrong with the tool, for the user, or None if it can be
        used.
    """
    return _examine(tool, path)[0]


def _examine(
    tool: _Tool, path: pathlib.Path | None
) -> tuple[str | None, str | None]:
    """Checks a tool and reads its version.

    Args:
        tool: The tool.
        path: The path of its executable, or None if it was not found.

    Returns:
        What is wrong with the tool, for the user, or None if it can be
        used, and the version of the tool, or None if it did not state one.
    """
    chosen = tool.chosen
    if chosen:
        source = f"{tool.variable} is set to `{chosen}`, which"
    else:
        source = f"`{path}`"
    if path is None:
        if not chosen:
            return (
                f"{tool.name} was not found: {tool.needed}, {tool.where}",
                None,
            )
        if len(chosen.split()) > 1:
            return (
                (
                    f"{tool.variable} is set to `{chosen}`: it must be a "
                    f"single program, without arguments. {tool.needed}"
                ),
                None,
            )
        return f"{source} was not found: {tool.needed}", None
    output = _output([str(path), "--version"])
    if output is None:
        return (
            (
                f"`{path} --version` did not answer in {_TIMEOUT} seconds: "
                f"{tool.needed}"
            ),
            None,
        )
    match = tool.version.search(output)
    if match is None:
        if tool.variable:
            return f"{source} is not Clang: {tool.needed}", None
        return (
            (
                f"`{path} --version` does not give the version of {tool.name}: "
                f"{tool.needed}"
            ),
            None,
        )
    version = tuple(int(part) for part in match.group(1).split("."))
    if version < tool.minimum:
        return (
            (
                f"{tool.name} {_dotted(version)} is too old: {tool.needed} "
                f"(found `{path}`)"
            ),
            _dotted(version),
        )
    if tool.only and version[0] > tool.minimum[0]:
        return (
            (
                f"{tool.name} {_dotted(version)} is too new: {tool.needed} "
                f"(found `{path}`)"
            ),
            _dotted(version),
        )
    return None, _dotted(version)


def _output(command: list[str]) -> str | None:
    """Runs a command that asks a tool about itself.

    Args:
        command: The command.

    Returns:
        What the command prints, which is nothing if it cannot be run, or
        None if it does not finish in time.
    """
    finished = _run(command)
    return None if finished is None else finished.stdout


def _run(
    command: list[str],
    text: str = "",
    environment: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | None:
    """Runs a command of a check.

    The command runs without the settings of ccache: ccache reads them
    whatever it is asked, and refuses to answer when one is wrong. A check
    is about the program, and ccache reports a wrong setting at each build.

    Args:
        command: The command.
        text: What the command reads from its standard input.
        environment: The environment to run it in. Defaults to that of sacrist.

    Returns:
        The finished command, which printed nothing and failed if it cannot
        be run, or None if it does not finish in time.
    """
    try:
        return subprocess.run(
            command,
            check=False,
            env=_without_ccache_settings(
                os.environ if environment is None else environment
            ),
            input=text,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return subprocess.CompletedProcess(command, 127, "", "")


def _without_ccache_settings(environment: Mapping[str, str]) -> dict[str, str]:
    """Returns an environment without the settings of ccache.

    Args:
        environment: The environment.

    Returns:
        A copy with no `CCACHE_*` variable and an empty configuration file.
    """
    kept = {
        variable: value
        for variable, value in environment.items()
        if not variable.startswith("CCACHE_")
    }
    return kept | {"CCACHE_CONFIGPATH": os.devnull}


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
        identities[tool.key] = {
            **identity(path),
            "minimum": _dotted(tool.minimum),
        }
    return identities


def identity(path: pathlib.Path | None) -> dict[str, Any]:
    """Returns what a record keeps of a file, or of None for no file."""
    try:
        if path is None:
            raise FileNotFoundError
        status = path.stat()
        file = [str(path.resolve()), status.st_size, status.st_mtime_ns]
    except OSError:
        file = None
    return {"path": None if path is None else str(path), "file": file}


def description(
    compiler: pathlib.Path, environment: Mapping[str, str]
) -> list[str]:
    """Returns what a Clang says it is, and what its configuration files say.

    Its file does not tell everything: the compiler may be a script, and a
    configuration file may give it any flag.

    Args:
        compiler: The path of a compiler that passed the check.
        environment: The environment to ask it in.

    Returns:
        What it says, with its version and its target, and the content of each
        configuration file. The files that these include are not followed.

    Raises:
        errors.SacristError: The compiler does not answer.
    """
    version = _answer(compiler, ["--version"], environment)
    files = re.findall(r"^Configuration file: (.+)$", version, re.MULTILINE)
    return [
        version,
        *(
            pathlib.Path(file).read_text(encoding="utf-8", errors="replace")
            for file in files
        ),
    ]


def library_macros(
    cxx: pathlib.Path, stdlib: str, environment: Mapping[str, str]
) -> str:
    """Returns the macros of a standard library and of the compiler.

    The version of the library is one of them, and the library can change
    without the compiler.

    Args:
        cxx: The path of the C++ compiler, which passed the check.
        stdlib: The standard library, "libstdc++" or "libc++".
        environment: The environment to ask the compiler in.

    Returns:
        The macros. Empty if the library is missing: a package in C may not
        need it, and for others the compiler says what is wrong.

    Raises:
        errors.SacristError: The compiler does not answer.
    """
    return _answer(
        cxx,
        [f"-stdlib={stdlib}", "-E", "-dM", "-x", "c++", "-"],
        environment,
        "#include <version>\n",
    )


def _answer(
    compiler: pathlib.Path,
    arguments: list[str],
    environment: Mapping[str, str],
    text: str = "",
) -> str:
    """Returns what a compiler prints, given arguments and its input."""
    finished = _run([str(compiler), *arguments], text, environment)
    if finished is None:
        raise errors.SacristError(
            f"`{compiler}` did not answer in {_TIMEOUT} seconds"
        )
    return finished.stdout


def _read(record: pathlib.Path) -> dict[str, Any] | None:
    """Returns the record of the last check that passed, or None without one."""
    try:
        recorded = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return recorded if isinstance(recorded, dict) else None


def _recorded_path(
    recorded: dict[str, Any] | None, key: str
) -> pathlib.Path | None:
    """Returns the path under a key of a record, or None if it has none."""
    entry = (recorded or {}).get(key)
    path = entry.get("path") if isinstance(entry, dict) else None
    return pathlib.Path(path) if isinstance(path, str) else None


def _dotted(version: _Version) -> str:
    """Returns a version as text, such as "4.2.3"."""
    return ".".join(str(part) for part in version)
