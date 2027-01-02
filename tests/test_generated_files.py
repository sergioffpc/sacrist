"""Tests that give sacrist files that nobody thought of.

Hypothesis generates a `sacrist.toml` or a `sacrist.lock`, as `strategies.py`
says: a file that sacrist accepts, one with a few changes, or one with something
very long in it. Whatever it holds, sacrist does its work or says what is wrong.

The examples are the same each time, and `--hypothesis-profile=long` has many
more, new ones each time. An input that failed stays as an `example`.

Most of the tools are stand-ins, as `sandbox.py` says, and what sacrist writes
is read by the real CMake in script mode, which configures nothing. So that the
project can be configured is only tested for a few manifests, and that it can be
built is for the other tests.
"""

from collections.abc import Mapping
import contextlib
import itertools
import json
import os
import pathlib
import re
import shlex
import subprocess
import tomllib
from typing import Any
import unicodedata

import helpers
import hypothesis
import pytest
import sandbox
import strategies

# How long a line of an error can be, without the path of the file. Most of it
# is for a list, of which 8 strings are shown, with 120 characters of each one.
# One that is not safe to print takes 10.
_MAX_LINE = 12_000

# The categories of the characters that a message cannot have: they control the
# terminal, change the direction of the text or are not assigned.
_UNSAFE = {"Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp"}

# What the generated project consists of. Another command in it would come from
# the manifest.
_COMMANDS = frozenset(
    {
        *("add_compile_options", "add_custom_target", "add_executable"),
        *("add_library", "add_link_options", "add_subdirectory", "block"),
        *("cmake_minimum_required", "cmake_policy", "enable_language"),
        *("endblock", "execute_process", "file", "find_package", "foreach"),
        *("function", "get_filename_component", "get_property", "if"),
        *("get_target_property", "list", "message", "project"),
        *("sacrist_check_targets", "sacrist_enter", "sacrist_leave"),
        *("set", "set_property"),
        *("set_target_properties", "string", "target_compile_options"),
        *("target_include_directories", "target_link_libraries", "unset"),
    }
)

# Has CMake read the generated project in script mode, which has no command that
# defines a target. None of these does anything: what each one gets is in the
# trace.
_READER = """\
foreach(command IN ITEMS
    add_compile_options add_executable add_library add_link_options
    enable_language execute_process file find_package get_target_property
    message project sacrist_enter sacrist_leave set_property
    set_target_properties target_compile_options
    target_include_directories target_link_libraries)
  cmake_language(EVAL CODE "function(${command})\\nendfunction()")
endforeach()
function(add_subdirectory name)
  include("${PROJECT}/${name}/CMakeLists.txt")
endfunction()
include("${PROJECT}/CMakeLists.txt")
"""

_MAIN = "int main() { return 0; }\n"

# What a library installs to be found under a name, with the targets that are
# linked. They are all there, whichever name it is found by.
_CONFIG = """\
foreach(target IN ITEMS {targets})
  if(NOT TARGET ${{target}})
    add_library(${{target}} INTERFACE IMPORTED)
  endif()
endforeach()
"""

# How the manifest of an explicit example starts.
_START = '[package]\nname = "hello"\n'

Long = strategies.Long


@pytest.fixture(scope="module")
def parent(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    """Returns the directory that holds the sandbox of each example."""
    return tmp_path_factory.mktemp("generated")


def _check_message(result: sandbox.Result, file: pathlib.Path | None) -> None:
    """Checks that a command did its work or says what is wrong.

    Args:
        result: What the command did.
        file: The file that each error has to name, or None for any error.
    """
    assert result.status in (0, 1)
    assert "Traceback" not in result.stderr
    errors = re.findall(r"^error: (.*)$", result.stderr, re.MULTILINE)
    assert bool(errors) == (result.status == 1), result.stderr
    for line in (result.stdout + result.stderr).removesuffix("\n").split("\n"):
        shown = line.replace(str(file), "") if file else line
        assert len(shown) <= _MAX_LINE
        # A space other than the usual one is not printable for Python.
        if not shown.isprintable():
            found = {unicodedata.category(each) for each in shown}
            assert not found & _UNSAFE, line
    if file:
        assert all(error.startswith(str(file)) for error in errors)


def _parsed(text: str) -> dict[str, Any] | None:
    """Returns what a file holds, or None if Python cannot read it."""
    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError):
        return None


def _values(text: str) -> dict[str, Any]:
    """Returns what a file holds, with the numbers as CMake gets them."""
    return tomllib.loads(
        text, parse_float=lambda number: number.replace("_", "")
    )


def _dependencies(values: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Returns every dependency of a manifest, by its name."""
    found: dict[str, dict[str, Any]] = {}
    for key in strategies.DEPENDENCIES:
        found |= values.get(key, {})
    return found


def _add_files(box: sandbox.Sandbox, values: Mapping[str, Any]) -> None:
    """Adds what a manifest names: the sources and the libraries.

    The package also gets a library, and a test and a benchmark of each kind,
    which its dependencies are linked to.
    """
    for path in (
        *strategies.sources(values),
        *("src/some.cpp", "src/some_test.cpp"),
        *("tests/some.cpp", "bench/some.cpp"),
    ):
        # A `..` may follow a directory that is not there.
        source = pathlib.Path(os.path.normpath(box.package / path))
        # No file can have some names, and others are of no source.
        if source.is_relative_to(box.package):
            with contextlib.suppress(OSError, ValueError):
                source.parent.mkdir(parents=True, exist_ok=True)
                if source != box.manifest:
                    source.write_text(_MAIN, encoding="utf-8")
    dependencies = _dependencies(values)
    targets: list[str] = []
    for name, table in dependencies.items():
        targets += _targets(name, table)
    for name, table in dependencies.items():
        for package in _packages(name, table):
            # One with another name is refused, and nobody looks for the file.
            if re.fullmatch(r"[\w.+-]{1,200}", package, re.ASCII):
                helpers.write(
                    box.library,
                    f"installed/lib/{package}Config.cmake",
                    _CONFIG.format(targets=" ".join(targets)),
                )


def _targets(name: str, table: Mapping[str, Any]) -> list[str]:
    """Returns the targets of a dependency that are linked."""
    return list(table.get("targets", [f"{name}::{name}"]))


def _packages(name: str, table: Mapping[str, Any]) -> list[str]:
    """Returns the CMake packages that a dependency is found by."""
    return list(table.get("provides", [name]))


# The properties of a manifest.


@strategies.settings()
@hypothesis.given(text=strategies.damaged_manifests())
# It was read as a line break.
@hypothesis.example(text=f"{_START}# x\r")
def test_any_manifest_is_used_or_refused(
    parent: pathlib.Path, text: str
) -> None:
    _check_manifest(parent, text)


@strategies.settings(0.25)
@hypothesis.given(long=strategies.long_manifests(100_000))
@hypothesis.example(long=Long(f"{_START}cxx = ", "9", 100_000))
@hypothesis.example(long=Long(f"{_START}cxx = 0x", "f", 100_000))
@hypothesis.example(long=Long(f"{_START}cxx = ", "[", 100_000, "]"))
# The system had no directory with that name, for the clone.
@hypothesis.example(
    long=Long(f"{_START}[dependencies.", "a", 300, "", "]\ngit = 'x'")
)
# These took minutes.
@hypothesis.example(
    long=Long(
        f"{_START}[dependencies.x]\ntargets = [", "'a@',", 100_000, "", "]"
    )
)
@hypothesis.example(
    long=Long(f"{_START}[lints]\nwarnings = [", "'@ ',", 100_000, "", "]")
)
def test_a_manifest_can_be_long_or_nested_deeply(
    parent: pathlib.Path, long: Long
) -> None:
    _check_manifest(parent, long.text)


def _check_manifest(parent: pathlib.Path, text: str) -> None:
    """Checks that sacrist uses a manifest or says what is wrong with it.

    Nothing is changed outside the package and the home, which the sandbox sees
    to, and nothing at all because of a manifest that is refused.
    """
    with sandbox.sandbox(parent) as box:
        box.manifest.write_text(text, encoding="utf-8", newline="")
        helpers.write(box.package, "build/debug/old", "")
        before = sandbox.snapshot(box.root)

        loaded = box.sacrist("bench")

        # There is no benchmark to build.
        _check_message(loaded, box.manifest)
        assert loaded.status == 1 or _parsed(text) is not None
        assert sandbox.snapshot(box.root) == before

        cleaned = box.sacrist("clean")

        _check_message(cleaned, box.manifest)
        if cleaned.status:
            assert loaded.status == 1
            assert sandbox.snapshot(box.root) == before
            return
        assert not (box.package / "build").exists()

        # The sources that it names may be missing, or be of any name.
        built = box.sacrist("build")

        _check_message(built, None)
        assert box.manifest.read_bytes() == text.encode()


_COMMAND = hypothesis.strategies.sampled_from(("build", "test", "bench"))


def _with(line: str) -> str:
    """Returns a manifest with a dependency that has a line of its own."""
    return f"{_START}[dependencies.x]\ngit = 'x'\n{line}\n"


def _with_options(options: str) -> str:
    """Returns a manifest with the options of a dependency."""
    return _with(f"options = {{ {options} }}")


@strategies.settings(0.25)
@hypothesis.given(text=strategies.manifests(), command=_COMMAND)
# CMake drops a space at the end, and the quotes around a value.
@hypothesis.example(
    text=_with_options(
        """A = "x ", B = "'x'", C = " ", D = "", E = "a;${b}" """
    ),
    command="build",
)
@hypothesis.example(
    text=_with_options("A = true, B = false, C = 1_0.5, D = 1_000, E = 1.10"),
    command="build",
)
# Each one is built after those that it needs, whatever the order here.
@hypothesis.example(
    text=f"{_START}[dependencies]\n"
    "a = { git = 'x', deps = ['c', 'b'] }\n"
    "b = { git = 'x', deps = ['c'] }\n"
    "c = { git = 'x' }\n",
    command="build",
)
def test_the_project_has_what_the_manifest_says_and_nothing_else(
    parent: pathlib.Path, text: str, command: str
) -> None:
    with sandbox.sandbox(parent) as box:
        built = _build(box, text, command)

        assert built.status == 0, built.stderr
        _check_project(box, text, command)


def _with_path(path: str) -> str:
    """Returns a manifest with the path of a binary, which has no quote."""
    return f"{_START}[[bin]]\nname = 'one'\npath = '{path}'\n"


def _with_names(package: str, other: str) -> str:
    """Returns a manifest with a name for the binary and the dependency."""
    return (
        f"[package]\nname = '{package}'\n"
        f"[[bin]]\nname = '{other}'\n"
        f"[dependencies.{other}]\ngit = 'x'\n"
    )


@strategies.settings(0.6)
@hypothesis.given(
    # Twice, as it is the one whose manifests are accepted.
    text=strategies.hostile_manifests()
    | strategies.hostile_manifests()
    | strategies.suspicious_manifests(),
    command=_COMMAND,
)
@hypothesis.example(text=_with_path('a") message("b.cpp'), command="build")
@hypothesis.example(text=_with_path("a;b.cpp"), command="build")
@hypothesis.example(text=_with_path("a\\b.cpp"), command="build")
@hypothesis.example(text=_with_path("${a}#(b.cpp"), command="build")
@hypothesis.example(
    text=f"{_START}[lints]\nwarnings = ['all;-Werror']\n", command="build"
)
@hypothesis.example(text=_with("targets = ['a;b']"), command="build")
@hypothesis.example(text=_with("targets = ['a b']"), command="build")
# CMake would give it to the linker, as a flag.
@hypothesis.example(text=_with("targets = ['-lx']"), command="build")
@hypothesis.example(text=_with("provides = ['a/b']"), command="build")
# One more option than the manifest has, if the line break got through.
@hypothesis.example(text=_with_options(r'A = "x\nB:STRING=y"'), command="build")
def test_no_name_or_value_becomes_code(
    parent: pathlib.Path, text: str, command: str
) -> None:
    with sandbox.sandbox(parent) as box:
        built = _build(box, text, command)

        # For `--hypothesis-show-statistics`.
        hypothesis.event("refused" if built.status else "accepted")
        if built.status:
            # It can only be refused for what it has in it.
            _check_message(built, box.manifest)
        else:
            _check_project(box, text, command)


def _build(box: sandbox.Sandbox, text: str, command: str) -> sandbox.Result:
    """Runs a command that builds a package with all that its manifest names.

    Args:
        box: The sandbox.
        text: The manifest, which is valid TOML.
        command: The command.

    Returns:
        What the command did.
    """
    box.manifest.write_text(text, encoding="utf-8", newline="")
    _add_files(box, _values(text))
    return box.sacrist(command)


def _check_project(box: sandbox.Sandbox, text: str, command: str) -> None:
    """Checks the project that a command wrote.

    Args:
        box: The sandbox.
        text: The manifest.
        command: The command.
    """
    values = _values(text)
    profile = "release" if command == "bench" else "debug"
    project = box.package / "build" / profile / ".cmake" / "project"
    calls = _calls(box, project)
    assert {call["cmd"] for call in calls} <= _COMMANDS
    expected = _said_by_manifest(box, values, command)
    said = _said_by_cmake(calls)
    assert said == expected
    # What was expected comes from the manifest, where a name may be wrong.
    for target in itertools.chain(*said["checked"].values()):
        assert re.fullmatch(r"[\w.+:][\w.+:-]*", target, re.ASCII)
    for package in said["packages"]:
        assert re.fullmatch(r"\w[\w.+-]*", package, re.ASCII)
    for name, table in _dependencies(values).items():
        if name in expected["checked"] and "options" in table:
            _check_options(box, name, table["options"])
    _check_deps(project, values, list(said["checked"]))


def _check_deps(
    project: pathlib.Path, values: Mapping[str, Any], order: list[str]
) -> None:
    """Checks what the project says of the `deps` of the dependencies.

    Args:
        project: The directory of the project.
        values: What the manifest holds.
        order: The dependencies, in the order in which the project finds them.
    """
    provider = project / "provider" / "provider.cmake"
    said = {}
    if provider.exists():
        said = dict(
            re.findall(
                r"^set_property\(GLOBAL PROPERTY sacrist_deps_of_(\w\S*)"
                r"(.*)\)$",
                provider.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
        )
    tables = _dependencies(values)
    assert said == {
        name: "".join(
            f' "{each}"' for each in sorted(tables[name].get("deps", []))
        )
        for name in order
    }
    # Each one is found after those that it needs.
    for index, name in enumerate(order):
        assert {*tables[name].get("deps", [])} <= {*order[:index]}


def _calls(box: sandbox.Sandbox, project: pathlib.Path) -> list[dict[str, Any]]:
    """Has CMake read the generated project.

    Args:
        box: The sandbox.
        project: The directory of the project.

    Returns:
        The commands in the project, as CMake runs them, with their arguments.
    """
    reader = box.root / "reader.cmake"
    reader.write_text(_READER, encoding="utf-8")
    return [
        call
        for call in _traced(box, reader, f"-DPROJECT={project}")
        if pathlib.Path(call["file"]).is_relative_to(project)
    ]


def _traced(
    box: sandbox.Sandbox, script: pathlib.Path, *arguments: str
) -> list[dict[str, Any]]:
    """Runs a CMake script, which must not fail.

    Args:
        box: The sandbox.
        script: The script.
        *arguments: The variables that it gets, as arguments of CMake.

    Returns:
        The commands that CMake ran.
    """
    trace = box.root / "trace.json"
    read = subprocess.run(
        [
            *(helpers.real("cmake"), "--trace-expand"),
            *("--trace-format=json-v1", f"--trace-redirect={trace}"),
            *arguments,
            *("-P", str(script)),
        ],
        cwd=box.root,
        check=False,
        capture_output=True,
        text=True,
        timeout=sandbox.TIME_LIMIT,
    )
    assert read.returncode == 0, read.stderr
    lines = trace.read_text(encoding="utf-8").split("\n")
    # The first one has the version of the format.
    return [json.loads(line) for line in lines[1:] if line]


def _said_by_cmake(calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Returns what a generated project says, as `_said_by_manifest` does."""
    variables = {}
    said: dict[str, Any] = {"packages": [], "checked": {}}
    warnings: list[str] = []
    targets: dict[str, Any] = {}
    links: dict[str, list[str]] = {}
    for call in calls:
        # CMake makes several arguments of one with a `;`.
        arguments = ";".join(call["args"]).split(";")
        match call["cmd"]:
            case "set":
                variables[arguments[0]] = arguments[1:]
            case "add_compile_options":
                warnings += [
                    each for each in arguments if each.startswith("-W")
                ]
            case "add_library" | "add_executable":
                targets[arguments[0]] = arguments[1:]
            case "target_link_libraries":
                # The first one is for what comes before the dependencies.
                links.setdefault(arguments[0], []).extend(
                    re.sub(r"^\$<TARGET_NAME:(.*-NOTFOUND)>$", r"\1", each)
                    for each in arguments[2:]
                )
            case "find_package":
                said["packages"].append(arguments[0])
            case "sacrist_check_targets":
                said["checked"][arguments[0]] = arguments[1:]
    flags = shlex.split(variables["CMAKE_CXX_FLAGS"][0])
    return said | {
        "packages": sorted(said["packages"]),
        "cxx": variables["CMAKE_CXX_STANDARD"],
        "flags": {
            flag
            for flag in flags
            if re.match("-stdlib|-fno-|.*(ASSERTIONS|HARDENING|_DEBUG$)", flag)
        },
        "warnings": warnings,
        "targets": targets,
        "links": links,
    }


def _said_by_manifest(
    box: sandbox.Sandbox, values: Mapping[str, Any], command: str
) -> dict[str, Any]:
    """Returns what the project has to say, going by the design.

    Args:
        box: The sandbox.
        values: What the manifest holds.
        command: The command that wrote the project.

    Returns:
        The standard, the flags, the warnings, each target with its sources,
        what each one is linked to, and the dependencies.
    """
    package = values["package"]
    name = package["name"]
    used = values.get("dependencies", {})
    library_type = values.get("lib", {}).get("type", "static").upper()
    targets = {f"{name}.lib": [library_type, *_paths(box, "src/some.cpp")]}
    links = {f"{name}.lib": _linked(used)}
    library = _library(values)
    mains = {"src/main.cpp": name}
    for table, path in zip(
        values.get("bin", []), strategies.sources(values), strict=True
    ):
        mains[os.path.normpath(path)] = table["name"]
    for path, binary in mains.items():
        targets[f"{name}.bin.{binary}"] = _paths(box, path)
        links[f"{name}.bin.{binary}"] = [*library, *_linked(used)]
    found = dict(used)
    for purpose, programs in {
        "test": {
            f"{name}.test": "src/some_test.cpp",
            f"{name}.test.some": "tests/some.cpp",
        },
        "bench": {f"{name}.bench.some": "bench/some.cpp"},
    }.items():
        dev = {
            each: table
            for each, table in values.get("dev-dependencies", {}).items()
            if purpose in table.get("for", ["test", "bench"])
        }
        # Those of another command are left out until what they need is built.
        if dev and purpose != command:
            continue
        found |= dev
        for target, path in programs.items():
            targets[target] = _paths(box, path)
            links[target] = [*library, *_linked(used), *_linked(dev)]
    packages = []
    for each, table in found.items():
        packages += _packages(each, table)
    return {
        "cxx": [str(package.get("cxx", 23))],
        "flags": _flags(values, "release" if command == "bench" else "debug"),
        "warnings": _warnings(values.get("lints", {})),
        "targets": targets,
        "links": {target: linked for target, linked in links.items() if linked},
        "packages": sorted(packages),
        "checked": {
            each: _targets(each, table) for each, table in found.items()
        },
    }


def _paths(box: sandbox.Sandbox, *paths: str) -> list[str]:
    """Returns the whole paths of some sources of the package."""
    return [f"{box.package}/{path}" for path in paths]


def _linked(dependencies: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Returns the targets that some dependencies are linked by."""
    linked = []
    for name, table in dependencies.items():
        linked += _targets(name, table)
    return linked


def _library(values: Mapping[str, Any]) -> list[str]:
    """Returns what links a binary to the library of the package."""
    target = f"{values['package']['name']}.lib"
    lib = values.get("lib", {})
    if not lib.get("whole-archive"):
        return [target]
    if lib.get("type") == "shared" and _is_strict(values):
        return ["-Wl,--push-state,--no-as-needed", target, "-Wl,--pop-state"]
    return [f"$<LINK_LIBRARY:WHOLE_ARCHIVE,{target}>"]


def _is_strict(values: Mapping[str, Any]) -> bool:
    """Returns whether a manifest has the strict preset."""
    return bool(values.get("lints", {}).get("preset") == "strict")


def _flags(values: Mapping[str, Any], profile: str) -> set[str]:
    """Returns the flags for C++ that a manifest decides, in a profile."""
    package = values["package"]
    strict = _is_strict(values)
    stdlib = package.get("stdlib", "libc++" if strict else "libstdc++")
    flags = {f"-stdlib={stdlib}"}
    if not package.get("exceptions", not strict):
        flags.add("-fno-exceptions")
    if not package.get("rtti", True):
        flags.add("-fno-rtti")
    default = {"debug": "debug", "release": "extensive"}[profile]
    mode = (
        values.get("profile", {})
        .get(profile, {})
        .get("hardening", default if strict else None)
    )
    if mode and stdlib == "libc++":
        mode = mode.upper()
        flags.add(f"-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_{mode}")
    elif mode:
        off = "NO_" if mode == "none" else ""
        flags.add(f"-D_GLIBCXX_{off}ASSERTIONS")
        if mode == "debug":
            flags.add("-D_GLIBCXX_DEBUG")
    return flags


def _warnings(lints: Mapping[str, Any]) -> list[str]:
    """Returns the flags of the warnings that a manifest names."""
    strict = lints.get("preset") == "strict"
    replaced = "preset" not in lints and "warnings" in lints
    flags = [] if strict or replaced else ["-Wall", "-Wextra"]
    flags += [f"-W{name}" for name in lints.get("warnings", [])]
    # The last of two equal ones counts.
    flags = [
        flag
        for number, flag in enumerate(flags)
        if flag not in flags[number + 1 :]
    ]
    return [*flags, "-Werror"] if lints.get("deny", strict) else flags


def _check_options(
    box: sandbox.Sandbox, name: str, options: Mapping[str, Any]
) -> None:
    """Checks that the options of a dependency reach its build as they are.

    Args:
        box: The sandbox, after a build of the dependency.
        name: The name of the dependency.
        options: What the manifest has for it.
    """
    script = box.root / "options.cmake"
    script.write_text(
        "function(show)\nendfunction()\n"
        + "".join(f'show("${{{option}}}")\n' for option in options),
        encoding="utf-8",
    )
    digest = "[0-9a-f]" * 16
    (file,) = box.home.glob(f"build/{name}-{digest}/build/arguments")
    arguments = file.read_bytes().decode("utf-8").split("\0")
    # CMake keeps them in a file with one in each line, which it reads later.
    assert not [each for each in arguments if "\n" in each or "\r" in each]
    calls = _traced(
        box, script, *(each for each in arguments if each[:2] == "-D")
    )
    assert [call["args"] for call in calls if call["cmd"] == "show"] == [
        [_option(value)] for value in options.values()
    ]


def _option(value: Any) -> str:
    """Returns the value of an option as CMake has to get it."""
    if isinstance(value, bool):
        return "ON" if value else "OFF"
    return str(value)


# That nothing is missing from the strategies. What sacrist accepts is what it
# lists itself when a file has a name that it does not know.


def _known(box: sandbox.Sandbox, file: pathlib.Path, text: str) -> set[str]:
    """Returns the names that sacrist lists for one that is unknown.

    Args:
        box: The sandbox.
        file: The file to write.
        text: What it holds, with the unknown name `zzz`.
    """
    file.write_text(text, encoding="utf-8")
    result = box.sacrist("build")
    listed = re.search(
        r"zzz\b.*: the (?:keys|tables) are ([^.\n]*(?:\.\w+[^.\n]*)*)",
        result.stderr,
    )
    assert listed, result.stderr
    return set(re.split(r", | and ", listed[1]))


def test_the_strategy_for_manifests_has_every_key(
    parent: pathlib.Path,
) -> None:
    start = '[package]\nname = "hello"\n'
    headers = {
        "[package]": start,
        "[dependencies]": f"{start}[dependencies.x]\n",
        "[dev-dependencies]": f"{start}[dev-dependencies.x]\n",
    }
    with sandbox.sandbox(parent) as box:
        tables = _known(box, box.manifest, f"{start}[zzz]\n")
        tables.remove("[profile]")
        tables |= _known(box, box.manifest, f"{start}[profile.zzz]\n")
        _check_names(tables, strategies.MANIFEST, "MANIFEST")
        for table, keys in strategies.MANIFEST.items():
            header = headers.get(table, f"{start}{table}\n")
            known = _known(box, box.manifest, f"{header}zzz = 1\n")
            _check_names(known, keys, f'MANIFEST["{table}"]')


def test_the_strategy_for_lockfiles_has_every_key(
    parent: pathlib.Path,
) -> None:
    package = "version = 1\n[[package]]\n"
    texts = {
        "the file": "zzz = 1\n",
        "[[package]]": f"{package}zzz = 1\n",
        "the source of [[package]]": (
            f'{package}name = "x"\ncommit = "{sandbox.COMMIT}"\n'
            "source = { zzz = 1 }\n"
        ),
    }
    with sandbox.sandbox(parent) as box:
        box.manifest.write_text('[package]\nname = "x"\n', encoding="utf-8")
        for table, text in texts.items():
            known = _known(box, box.lockfile, text)
            keys = strategies.LOCKFILE[table]
            _check_names(known, keys, f'LOCKFILE["{table}"]')


def _check_names(
    known: set[str], generated: Mapping[str, Any], where: str
) -> None:
    """Checks that the strategies have the names that sacrist knows.

    Args:
        known: The names that sacrist lists.
        generated: The names that the strategies have.
        where: The place of these in `strategies.py`.
    """
    missing = sorted(known - set(generated))
    assert not missing, (
        f"sacrist accepts {', '.join(missing)}, which no generated file has: "
        f"add a strategy for the values to {where} in tests/strategies.py"
    )
    gone = sorted(set(generated) - known)
    assert not gone, (
        f"sacrist does not accept {', '.join(gone)}: remove it from {where} "
        "in tests/strategies.py"
    )


# The properties of a lockfile.


@strategies.settings()
@hypothesis.given(text=strategies.damaged_lockfiles())
# It was read as a line break.
@hypothesis.example(text="version = 1\r")
# It equals 1 for Python.
@hypothesis.example(text="version = true")
def test_any_lockfile_is_used_or_refused(
    parent: pathlib.Path, text: str
) -> None:
    _check_lockfile(parent, text)


@strategies.settings(0.25)
@hypothesis.given(long=strategies.long_lockfiles(100_000))
# This took minutes.
@hypothesis.example(
    long=Long("version = 1\npackage = [", "{},", 100_000, "", "]")
)
def test_a_lockfile_can_be_long_or_nested_deeply(
    parent: pathlib.Path, long: Long
) -> None:
    _check_lockfile(parent, long.text)


def _check_lockfile(parent: pathlib.Path, text: str) -> None:
    """Checks that sacrist uses a lockfile or says what is wrong with it.

    The package has no dependencies, so that a lockfile with any entry has to
    change, and the error names each one.
    """
    with sandbox.sandbox(parent) as box:
        box.manifest.write_text('[package]\nname = "x"\n', encoding="utf-8")
        box.lockfile.write_text(text, encoding="utf-8", newline="")
        before = sandbox.snapshot(box.package)

        locked = box.sacrist("build", "--locked")

        _check_message(locked, box.lockfile)
        assert box.lockfile.read_bytes() == text.encode()
        if locked.status == 0 or "needs to change" in locked.stderr:
            values = _parsed(text)
            assert values is not None
            version = values.pop("version")
            assert type(version) is int
            assert version == 1
            packages = values.pop("package", [])
            assert not values
            _check_changes(locked, [each["name"] for each in packages])
            return
        # The error of a damaged one comes before anything is done.
        assert sandbox.snapshot(box.package) == before

        built = box.sacrist("build")

        assert built == locked
        assert sandbox.snapshot(box.package) == before


def _check_changes(locked: sandbox.Result, names: list[str]) -> None:
    """Checks that `--locked` refuses to remove some entries, if there are any.

    Args:
        locked: What the command did.
        names: The names of the entries.
    """
    assert locked.status == bool(names), locked.stderr
    assert locked.stderr.splitlines()[1:] == [
        f"  remove {name}" for name in sorted(names)
    ]


@strategies.settings(0.5)
@hypothesis.given(text=strategies.lockfiles())
def test_a_valid_lockfile_is_read(parent: pathlib.Path, text: str) -> None:
    names = [each["name"] for each in _values(text).get("package", [])]
    with sandbox.sandbox(parent) as box:
        box.manifest.write_text('[package]\nname = "x"\n', encoding="utf-8")
        box.lockfile.write_text(text, encoding="utf-8", newline="")

        locked = box.sacrist("build", "--locked")

        _check_message(locked, box.lockfile)
        _check_changes(locked, names)
        assert box.lockfile.read_bytes() == text.encode()


@strategies.settings(0.15)
@hypothesis.given(text=strategies.dependencies())
# JSON may have two escapes for one character, which TOML does not take.
@hypothesis.example(text=f"{_START}[dependencies.x]\ngit = '\U0001f600'\n")
def test_what_sacrist_locks_is_what_it_reads(
    parent: pathlib.Path, text: str
) -> None:
    values = _values(text)
    dependencies = _dependencies(values)
    with sandbox.sandbox(parent) as box:
        box.manifest.write_text(text, encoding="utf-8", newline="")
        _add_files(box, values)

        built = box.sacrist("build")

        assert built.status == 0, built.stderr
        written = box.lockfile.read_bytes()
        locked = tomllib.loads(written.decode())
        assert list(locked) == ["version", "package"]
        assert locked["version"] == 1
        assert [each["name"] for each in locked["package"]] == sorted(
            dependencies
        )
        for each in locked["package"]:
            table = dependencies[each["name"]]
            assert each["source"] == {
                key: table[key]
                for key in ("git", "tag", "rev", "branch")
                if key in table
            }
            rev = table.get("rev", sandbox.COMMIT).lower()
            assert each["commit"].startswith(rev)

        again = box.sacrist("build", "--locked")

        assert again.status == 0, again.stderr
        assert box.lockfile.read_bytes() == written


# What only the whole of CMake shows.


@strategies.settings(0.03)
@hypothesis.given(
    text=strategies.manifests() | strategies.suspicious_manifests()
)
# CMake would only take these for an expression when it writes the files of
# Ninja, which then has an idea of its own of the `$`.
@hypothesis.example(text=_with_path("$<1:a>.cpp"))
@hypothesis.example(text=_with_path("$a.cpp"))
# Ninja looks for a file with both names in its name.
@hypothesis.example(text=_with_names("a" * 64, "b" * 64))
# CMake takes a directory with that name for one that it did not find.
@hypothesis.example(text=_with_names("x-NOTFOUND", "y-NOTFOUND"))
# CMake would only give the compiler the first of two equal flags.
@hypothesis.example(
    text=f"{_START}[lints]\nwarnings = ['shadow', 'no-shadow', 'shadow']\n"
)
def test_cmake_and_ninja_take_the_project(
    parent: pathlib.Path, text: str
) -> None:
    values = _values(text)
    with sandbox.sandbox(parent, real_tools=True) as box:
        box.manifest.write_text(text, encoding="utf-8", newline="")
        _add_files(box, values)

        built = box.sacrist("test", real_cmake=True)

        if built.status:
            # That a valid one is not refused is tested above.
            _check_message(built, box.manifest)
            return
        directory = box.package / "build" / "debug" / ".cmake" / "build"
        commands = {
            each["file"]: shlex.split(each["command"])
            for each in json.loads(
                (directory / "compile_commands.json").read_text("utf-8")
            )
        }
        said = _said_by_manifest(box, values, "test")
        sources = set()
        for target in said["targets"].values():
            sources |= {each for each in target if each.startswith("/")}
        # Those of the benchmarks are there too if nothing of theirs is missing.
        assert set(commands) == sources
        for source, command in commands.items():
            start = 0
            for warning in said["warnings"]:
                start = command.index(warning, start) + 1
            if not source.endswith(".c"):
                assert said["flags"] <= set(command)
        subprocess.run(
            [helpers.real("ninja"), "-C", directory, "-n", "all"],
            check=True,
            capture_output=True,
            timeout=sandbox.TIME_LIMIT,
        )
