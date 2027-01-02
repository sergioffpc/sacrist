"""The dependencies of a package: their clones and their isolated builds.

Everything is kept in the directory that `home` returns:

    git/<name>-<hash>/repository    the clone of a repository
    git/<name>-<hash>/<commit>      the sources of one of its commits
    build/<name>-<hash>/source      a copy of the sources, for one build
    build/<name>-<hash>/recipe      the project around a recipe, if there is one
    build/<name>-<hash>/build       the CMake build directory of a library
    build/<name>-<hash>/install     what the library installs
    build/<name>-<hash>/hardening   what hardens it, for a strict package
    build/<name>-<hash>/provider    what answers the library when it looks for
                                    what it depends on
    build/<name>-<hash>/unused-options
                                    the options that it does not use, if any

Each `<name>-<hash>` is an entry of the cache, with the files of `cache` in it.
"""

from collections.abc import Callable, Sequence
import contextlib
import dataclasses
import hashlib
import itertools
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
from typing import Any

from sacrist import cache as cache_lib
from sacrist import cmake as cmake_lib
from sacrist import errors
from sacrist import git as git_lib
from sacrist import hardening
from sacrist import lockfile as lockfile_lib
from sacrist import manifest as manifest_lib
from sacrist import options as options_lib
from sacrist import package as package_lib
from sacrist import process
from sacrist import profiles
from sacrist import provider as provider_lib
from sacrist import recipes
from sacrist import timings
from sacrist import toolchain as toolchain_lib

# CMake's name for the build type of each profile. A library may choose one
# by itself when there is none, and with it the flags that CMake gives it.
_BUILD_TYPES = {
    profiles.Profile.DEBUG: "Debug",
    profiles.Profile.RELEASE: "Release",
}

# Where CMake describes a build directory to other programs, in it, as
# cmake-file-api(7) says.
_DESCRIPTIONS = pathlib.Path(".cmake", "api", "v1")

# The file of an entry with the name of each option that the library did not
# use when it was configured, one in each line. It is there before the entry is
# complete. A build without such options has none.
_UNUSED_OPTIONS = "unused-options"

# The variables that have find_package search the package registries of CMake,
# that of the user and that of the system.
_REGISTRIES_TO_SEARCH = (
    "CMAKE_FIND_USE_PACKAGE_REGISTRY",
    "CMAKE_FIND_USE_SYSTEM_PACKAGE_REGISTRY",
)

# Where the generated project names a dependency and the targets that it lacks,
# in its build directory.
_MISSING_TARGETS = "missing-targets.txt"

# The CMake code that stops the generated project when a dependency lacks a
# target to link. CMake would only find out later, and it would take a name with
# no `::` for a library of the machine.
_CHECK_TARGETS = f"""
file(REMOVE "${{CMAKE_BINARY_DIR}}/{_MISSING_TARGETS}")
function(sacrist_check_targets dependency)
  set(missing "")
  foreach(name IN LISTS ARGN)
    set(type "")
    if(TARGET ${{name}})
      get_target_property(type ${{name}} TYPE)
      get_target_property(exports ${{name}} ENABLE_EXPORTS)
    endif()
    if(NOT type
        OR type MATCHES "^(MODULE_LIBRARY|UTILITY)$"
        OR (type STREQUAL "EXECUTABLE" AND NOT exports))
      list(APPEND missing ${{name}})
    endif()
  endforeach()
  # A list such as `no` or `x-NOTFOUND` is false by itself.
  if(NOT "${{missing}}" STREQUAL "")
    file(WRITE "${{CMAKE_BINARY_DIR}}/{_MISSING_TARGETS}"
      "${{dependency}};${{missing}}")
    message(FATAL_ERROR "${{dependency}} has no target to link: ${{missing}}")
  endif()
endfunction()"""

# The directory of each CMake package of each dependency, by the name of the
# dependency and then by that of the package.
Packages = dict[str, dict[str, pathlib.Path]]

# What the configuration of the user must not change in a clone. What decides
# which repositories can be reached, and how, stays that of the user.
_GIT_SETTINGS = {
    "clone.defaultRemoteName": "origin",
    "core.autocrlf": "false",
    # No hook runs, be it of the user or from a template.
    "core.hooksPath": os.devnull,
}

# Every branch is fetched at once: git then removes those that are gone, which
# may be in the way of a new one, as `next` is in that of `next/two`.
_BRANCHES = "+refs/heads/*:refs/heads/*"

# Where a clone keeps what the HEAD of the repository was at the last fetch.
# That of the clone itself stays as git made it, and git may make up a branch
# for it when that of the repository does not exist.
_DEFAULT_BRANCH = "refs/sacrist/head"

# Where a clone keeps the commits that were used, each under its own hash.
_COMMITS = "refs/sacrist/commits"

# What git fetches for each kind of reference that a clone does not have, and
# for the default branch, which has none. A branch moves, and a tag must not:
# for a commit, the tags of the repository go beside those of the clone, where
# one that moved is in no one's way.
_REFSPECS: dict[package_lib.ReferenceKind | None, tuple[str, ...]] = {
    package_lib.ReferenceKind.TAG: ("refs/tags/{}:refs/tags/{}",),
    package_lib.ReferenceKind.REV: (
        _BRANCHES,
        "+refs/tags/*:refs/sacrist/tags/*",
    ),
    package_lib.ReferenceKind.BRANCH: (_BRANCHES,),
    None: (f"+HEAD:{_DEFAULT_BRANCH}",),
}

# How git is asked for the commit of each kind of reference, and of the default
# branch.
_REVISIONS: dict[package_lib.ReferenceKind | None, str] = {
    package_lib.ReferenceKind.TAG: "refs/tags/{}^{{commit}}",
    package_lib.ReferenceKind.REV: "{}^{{commit}}",
    package_lib.ReferenceKind.BRANCH: "refs/heads/{}^{{commit}}",
    None: f"{_DEFAULT_BRANCH}^{{{{commit}}}}",
}


def home() -> pathlib.Path:
    """Returns the directory that holds the clones and the builds.

    It is the one that `SACRIST_HOME` names, from the current directory if
    it is relative, and `~/.sacrist` without the variable.

    Raises:
        errors.SacristError: There is no home directory to put it in.
    """
    chosen = os.environ.get("SACRIST_HOME")
    path = os.path.abspath(chosen) if chosen else os.path.expanduser("~")
    if not os.path.isabs(path):
        raise errors.SacristError(
            "could not find the home directory: set SACRIST_HOME to the "
            "directory for the dependencies"
        )
    return pathlib.Path(path) if chosen else pathlib.Path(path) / ".sacrist"


def may_clone(
    package: package_lib.Package, purpose: package_lib.Purpose | None
) -> bool:
    """Returns whether `build` may have to clone a dependency.

    That is one that it needs, even if its clone is there, or one whose commit
    the lockfile lacks.

    Args:
        package: The package.
        purpose: What is built besides the library and the binaries, if
            anything.

    Raises:
        errors.SacristError: The lockfile cannot be used.
    """
    lockfile = lockfile_lib.Lockfile(package.root)
    return bool(package.dependencies_for(purpose)) or any(
        lockfile.commit(each) is None for each in package.dev_dependencies
    )


def build(
    package: package_lib.Package,
    profile: profiles.Profile,
    toolchain: toolchain_lib.Toolchain,
    profile_flags: str,
    cxx_flags: tuple[str, ...],
    project: pathlib.Path,
    locked: bool,
    verbose: bool,
    recording: timings.Recording,
    purpose: package_lib.Purpose | None = None,
) -> Packages:
    """Clones and builds the dependencies of a package.

    Of the dev-dependencies, it clones and builds those for the purpose. Any
    other is not built, and is only cloned if the lockfile lacks its commit.

    Each library is built by itself, as a static one, and installed beside
    its build. One with `deps` is built after them, and finds those builds. What
    git, CMake and the compiler say is only shown when they fail, or with
    `verbose`.

    The commits come from the lockfile of the package, which is written if
    the manifest asks for something else by now. That is done once every
    commit is known, and before any library is built.

    Args:
        package: The package.
        profile: The profile to build in.
        toolchain: The tools to build with. They include a C compiler if
            there is any dependency to build.
        profile_flags: The compiler flags of the profile, for C++ and C.
        cxx_flags: The compiler flags that the whole graph must share, for
            C++ alone.
        project: The directory of the generated project, as the last builds
            left it. The user is not told again of the builds that it uses.
        locked: Whether to fail if the lockfile needs to change.
        verbose: Whether to show the commands and their output.
        recording: What took how long is added to it.
        purpose: What is built besides the library and the binaries, if
            anything.

    Returns:
        The CMake packages of each dependency that was built.

    Raises:
        errors.SacristError: A dependency cannot be cloned or built, or
            has neither a CMake package nor a recipe, and the message names
            it. So it is when a recipe cannot be read, when there is no
            directory to keep the dependencies in, as `home` says, and when
            the lockfile cannot be used or, with `locked`, needs to change.
    """
    lockfile = lockfile_lib.Lockfile(package.root)
    if locked:
        lockfile.check(package.all_dependencies)
    if not package.all_dependencies:
        lockfile.update((), {})
        return {}
    directory = home()
    git_environment = git_lib.without_repository(toolchain.environment)

    def find_sources(dependency: package_lib.Dependency) -> pathlib.Path:
        with recording.sources(dependency.name):
            return _sources(
                dependency,
                lockfile.commit(dependency),
                package.root,
                directory / "git",
                git_environment,
                verbose,
            )

    needed = package.dependencies_for(purpose)
    sources = {each.name: find_sources(each) for each in needed}
    # The directory of the sources has the name of their commit.
    commits = {name: path.name for name, path in sources.items()}
    for each in package.dev_dependencies:
        if each not in needed:
            commits[each.name] = (
                lockfile.commit(each) or find_sources(each).name
            )
    lockfile.update(package.all_dependencies, commits)
    if not needed:
        return {}
    environment = cache_lib.build_environment(git_environment, toolchain)
    arguments = _configure_arguments(
        package, profile, toolchain, profile_flags, cxx_flags
    )
    hardening_files = (
        hardening.dependency_files(profile, platform.machine())
        if package.lints.strict
        else {}
    )
    shared_key = cache_lib.shared_key(
        arguments, hardening_files, toolchain, package.stdlib, environment
    )
    used = "".join(
        path.read_text(encoding="utf-8")
        for path in project.rglob("CMakeLists.txt")
    )
    packages: Packages = {}
    for dependency in package_lib.in_build_order(needed):
        start = recording.now()
        found = itertools.chain.from_iterable(
            packages[name] for name in sorted(dependency.deps)
        )
        packages[dependency.name], reused = _build(
            dependency,
            sources[dependency.name],
            recipes.find(package.root, dependency.name, tuple(found)),
            _provider(package, packages, dependency),
            directory / "build",
            arguments,
            hardening_files,
            shared_key,
            environment,
            used,
            verbose,
        )
        recording.add_dependency(dependency.name, start, reused)
    return packages


def provider(package: package_lib.Package, packages: Packages) -> str:
    """Returns the dependency provider of the generated project.

    It answers the CMake package of a library that looks for its `deps`.

    Args:
        package: The package.
        packages: The CMake packages of each dependency that the project has.

    Returns:
        The CMake code, for a file that the project has to include in its
        `project()`. Empty for a project without dependencies.
    """
    return provider_lib.cmake(_copies(package, packages)) if packages else ""


def _provider(
    package: package_lib.Package,
    packages: Packages,
    dependency: package_lib.Dependency,
) -> str | None:
    """Returns the dependency provider of the isolated build of a library.

    Args:
        package: The package.
        packages: The CMake packages of each dependency that is built, which
            include the `deps` of the library.
        dependency: The library.

    Returns:
        The CMake code. It has nothing of a dependency that the library does
        not need, as the key of the build has the code. None for a library
        without `deps`, which is built as if there were no provider.
    """
    if not dependency.deps:
        return None
    copies = {copy.name: copy for copy in _copies(package, packages)}
    needed: dict[str, provider_lib.Copy] = {}
    waiting = list(dependency.deps)
    for name in waiting:
        if name not in needed:
            needed[name] = copies[name]
            waiting += copies[name].deps
    return provider_lib.cmake(needed.values(), dependency.name, dependency.deps)


def _copies(
    package: package_lib.Package, packages: Packages
) -> list[provider_lib.Copy]:
    """Returns the dependencies that are built, as the provider takes them."""
    return [
        provider_lib.Copy(
            each.name, each.deps, packages[each.name], _entry_of(packages, each)
        )
        for each in package.all_dependencies
        if each.name in packages
    ]


def _entry_of(
    packages: Packages, dependency: package_lib.Dependency
) -> pathlib.Path:
    """Returns the directory of the cache with the build of a dependency."""
    builds = home() / "build"
    directory = next(iter(packages[dependency.name].values()))
    return builds / directory.relative_to(builds).parts[0]


def resolve(
    package: package_lib.Package,
    lockfile: lockfile_lib.Lockfile,
    verbose: bool,
) -> dict[str, str]:
    """Finds the commit of each dependency of a package, and builds nothing.

    One that the lockfile lacks is cloned, as a build does.

    Args:
        package: The package.
        lockfile: Its lockfile, which is not written.
        verbose: Whether to show the commands of git and their output.

    Returns:
        The commit of each dependency, by its name.

    Raises:
        errors.SacristError: A dependency cannot be cloned or lacks what the
            manifest asks for, git cannot be used, or there is no directory to
            keep the clones in, as `home` says.
    """
    commits = {
        each.name: lockfile.commit(each) for each in package.all_dependencies
    }
    if None in commits.values():
        toolchain_lib.check_git()
    environment = git_lib.without_repository(os.environ)
    return {
        each.name: commits[each.name]
        or _sources(
            each, None, package.root, home() / "git", environment, verbose
        ).name
        for each in package.all_dependencies
    }


def cmake(
    package: package_lib.Package,
    packages: Packages,
    purpose: package_lib.Purpose | None = None,
) -> str:
    """Returns the CMake code that finds some dependencies of a package.

    The code fails when a dependency lacks a target to link, and
    `configure_error` then returns the error. Each one comes after its `deps`,
    and asks the provider for them: see `provider`.

    Args:
        package: The package.
        packages: The CMake packages of each dependency, as `build` returns
            them.
        purpose: What to find the dev-dependencies for, or None to find those
            of `[dependencies]`.

    Returns:
        The CMake code, for the directory that it is in.
    """
    wanted = package.dependencies
    if purpose:
        wanted = package.dependencies_for(purpose)[len(wanted) :]
    if not wanted:
        return ""
    # A package may look for others, as the isolated builds do.
    lines = ["", *(f"set({name} OFF)" for name in _REGISTRIES_TO_SEARCH)]
    # CMake remembers where a package was when it runs again. A library that
    # looks for a dev-dependency would find it once that was built, although it
    # is for the tests or the benchmarks alone.
    for dependency in package.dev_dependencies:
        lines += [
            f"unset({name}_DIR CACHE)" for name in dependency.cmake_packages
        ]
    lines += [
        _CHECK_TARGETS,
        "",
        # The headers of an imported target are SYSTEM headers by default, and
        # those of any other target that is defined from here on are too.
        "set_property(DIRECTORY PROPERTY SYSTEM ON)",
    ]
    for dependency in package_lib.in_build_order(wanted):
        lines.append("")
        found = packages[dependency.name]
        # CMake remembers where a package was, and looks nowhere else. All of
        # them are set first, as one may look for another.
        lines += [
            f"set({name}_DIR {cmake_lib.quoted(directory.as_posix())} "
            'CACHE PATH "" FORCE)'
            for name, directory in found.items()
        ]
        lines.append(f"sacrist_enter({dependency.name})")
        # The place is known: there is nothing to ask the provider, which would
        # find the deps of the library once more.
        for name, directory in found.items():
            lines += [
                f"find_package({name} CONFIG REQUIRED BYPASS_PROVIDER",
                f"  {_paths(directory)}",
                "  NO_DEFAULT_PATH)",
            ]
        lines.append("sacrist_leave()")
        targets = " ".join(dependency.targets)
        lines.append(f"sacrist_check_targets({dependency.name} {targets})")
    lines += [
        "",
        "set_property(DIRECTORY PROPERTY SYSTEM OFF)",
        # A library can have its imported targets say that they are not.
        "get_property(imported DIRECTORY PROPERTY IMPORTED_TARGETS)",
        "set_property(TARGET ${imported} PROPERTY SYSTEM ON)",
        "set_property(TARGET ${imported} PROPERTY IMPORTED_NO_SYSTEM OFF)",
    ]
    return "".join(f"{line}\n" for line in lines)


def _paths(directory: pathlib.Path) -> str:
    """Returns where the generated project finds a CMake package."""
    return f"PATHS {cmake_lib.quoted(directory.as_posix())}"


def remember(
    package: package_lib.Package,
    packages: Packages,
    purpose: package_lib.Purpose,
    record: pathlib.Path,
) -> None:
    """Records the dependencies for a purpose, which CMake found.

    Args:
        package: The package.
        packages: The CMake packages of each dependency, as `build` returns
            them for the purpose.
        purpose: The purpose.
        record: The file to record them in.
    """
    record.write_text(
        json.dumps(_description(package, packages, purpose), indent=2),
        encoding="utf-8",
    )


def recall(
    package: package_lib.Package,
    packages: Packages,
    purpose: package_lib.Purpose,
    record: pathlib.Path,
) -> Packages | None:
    """Returns the dependencies for a purpose that a build does not have.

    The generated project can then go on having the tests or the benchmarks, so
    that clangd knows how to compile them, and nothing of theirs is built. Nor
    can they make the build fail: CMake got the same the last time, and found
    everything.

    Args:
        package: The package.
        packages: The CMake packages of each dependency that the build has.
        purpose: The purpose.
        record: The file that `remember` wrote, which may not be there.

    Returns:
        The CMake packages of each dependency for the purpose, or None if they
        are not the recorded ones or are no longer there.
    """
    used = package.dependencies_for(purpose)
    if used == package.dependencies:
        return packages
    found = {}
    try:
        recorded = json.loads(record.read_text(encoding="utf-8"))
        for each in used:
            found[each.name] = packages.get(each.name) or {
                name: pathlib.Path(directory)
                for name, directory in recorded[each.name]["packages"].items()
            }
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None
    if recorded != _description(package, found, purpose):
        return None
    for directories in found.values():
        if not all(directory.is_dir() for directory in directories.values()):
            return None
    return found


def _description(
    package: package_lib.Package,
    packages: Packages,
    purpose: package_lib.Purpose,
) -> dict[str, Any]:
    """Returns what the record has of each dependency for a purpose.

    That is all that the manifest says of it, the commit in the lockfile, which
    has to be up to date, and where its CMake packages are.
    """
    lockfile = lockfile_lib.Lockfile(package.root)
    return {
        each.name: {
            "manifest": repr(each),
            "commit": lockfile.commit(each),
            "packages": {
                name: directory.as_posix()
                for name, directory in packages[each.name].items()
            },
        }
        for each in package.dependencies_for(purpose)
    }


def link(
    package: package_lib.Package,
    target: str,
    purpose: package_lib.Purpose | None = None,
) -> list[str]:
    """Returns the CMake lines that link a target to the dependencies.

    Args:
        package: The package.
        target: A target of the package that has sources.
        purpose: What the target is for, if it is linked to the
            dev-dependencies for that.

    Returns:
        The lines. The headers of the dependencies are `SYSTEM` headers:
        the code that `cmake` returns sees to that.
    """
    lines = []
    for dependency in package.dependencies_for(purpose):
        for linked in dependency.targets:
            # CMake takes the name for that of a library that it did not find.
            # It does not look for that in an expression.
            is_marked = linked.endswith("-NOTFOUND")
            item = f"$<TARGET_NAME:{linked}>" if is_marked else linked
            lines.append(f"target_link_libraries({target} PRIVATE {item})")
    return lines


def configure_error(
    package: package_lib.Package,
    packages: Packages,
    build_dir: pathlib.Path,
    environment: dict[str, str],
) -> errors.SacristError | None:
    """Explains why CMake could not configure the generated project.

    Args:
        package: The package.
        packages: The CMake packages of each dependency, as `build` returns
            them.
        build_dir: The CMake build directory of the generated project.
        environment: The environment to run CMake in.

    Returns:
        The error, if a dependency lacks a target to link. It lists those
        to choose from, as far as they can be found out. So it is if one of
        them asks for a version that another does not have. None if CMake
        failed for another reason.
    """
    if error := _refused_version(build_dir):
        return error
    report = build_dir / _MISSING_TARGETS
    if not report.is_file():
        return None
    # CMake has no list of the aliases, and does not say which package a target
    # is from. So it runs again, and writes down its commands with the file
    # that each one is in.
    trace = build_dir / "trace.json"
    process.output_of(
        [
            *("cmake", build_dir, "--trace-expand", "--trace-format=json-v1"),
            f"--trace-redirect={trace}",
        ],
        environment,
        verbose=False,
    )
    name, *missing = report.read_text(encoding="utf-8").split(";")
    (dependency,) = (
        each for each in package.all_dependencies if each.name == name
    )
    available = _defined_libraries(trace, _entry_of(packages, dependency))
    trace.unlink()
    report.unlink()

    problem = "the library exports no target to link named " + " or ".join(
        map(manifest_lib.show, missing)
    )
    if not dependency.chosen_targets:
        problem += ": choose those to link with targets"
    listed = ", ".join(map(manifest_lib.show, available))
    return _error(
        dependency,
        f"{problem} (available: {listed})"
        if listed
        else f"{problem} (sacrist found none to list)",
    )


def _refused_version(build_dir: pathlib.Path) -> errors.SacristError | None:
    """Explains why the provider stopped a configure step, if it did.

    Args:
        build_dir: The CMake build directory.

    Returns:
        The error of a library that cannot use one of its `deps`, or another
        package of its own. None if there is none.
    """
    report = build_dir / provider_lib.REFUSED_VERSION
    if not report.is_file():
        return None
    asker, package, asked, name, version = report.read_text(
        encoding="utf-8"
    ).split(";")
    report.unlink()
    whose = "which is its own" if name == asker else "in its deps"
    if not asked:
        return errors.SacristError(
            f"dependency {asker}: the library cannot use {package} of {name}, "
            f"{whose}: its version file says that it does not suit the build"
        )
    return errors.SacristError(
        f"dependency {asker}: the library asks for {package} {asked}, and "
        f"{name}, {whose}, "
        + (f"is {version}" if version else "does not say its version")
    )


def _defined_libraries(
    trace: pathlib.Path, directory: pathlib.Path
) -> list[str]:
    """Returns the libraries that the files of a directory define.

    Args:
        trace: The commands that CMake ran, as it writes them in JSON with
            the variables in them expanded.
        directory: The directory.

    Returns:
        The names of the libraries and of their aliases, in order. Modules,
        which cannot be linked, are left out.
    """
    directory = directory.resolve()
    libraries, modules = set(), set()
    with trace.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            # The trace is long, and little of it matters.
            if "add_library" not in line.lower():
                continue
            call = json.loads(line)
            if call.get("cmd", "").lower() != "add_library":
                continue
            # CMake writes a list that it will split as a single argument.
            name, *rest = filter(None, ";".join(call["args"]).split(";"))
            if rest[:1] == ["MODULE"] or (
                rest[:1] == ["ALIAS"] and rest[1] in modules
            ):
                modules.add(name)
            elif pathlib.Path(call["file"]).resolve().is_relative_to(directory):
                libraries.add(name)
    return sorted(libraries)


def _sources(
    dependency: package_lib.Dependency,
    locked: str | None,
    root: pathlib.Path,
    clones: pathlib.Path,
    environment: dict[str, str],
    verbose: bool,
) -> pathlib.Path:
    """Gets the sources of a dependency, one process at a time.

    Two fetches of one clone get in each other's way: one of them fails when
    the other moves a branch first. A locked commit that is checked out needs
    neither git nor its turn: it got its name once it was whole, and it is not
    deleted while the entry is in use.

    Args:
        dependency: The dependency.
        locked: The commit that the lockfile has for it, if any.
        root: The root of the package, which a relative path starts from.
        clones: The directory of the clones.
        environment: The environment to run git in.
        verbose: Whether to show the commands and their output.

    Returns:
        The directory of the sources.

    Raises:
        errors.SacristError: As `_checkout` does.
    """
    url = dependency.git
    if is_path(url):
        url = os.path.normpath(root / url)
    entry = cache_lib.Entry(clones / f"{dependency.name}-{_digest(url)}")
    if locked is not None and (entry.directory / locked).is_dir():
        return entry.directory / locked
    # git does not get the lock: it may leave a program running that keeps the
    # credentials of the user, and would keep the lock too.
    with entry.change(
        f"waiting for another sacrist to fetch {dependency.name}"
    ):
        return _checkout(
            dependency, url, entry.directory, locked, environment, verbose
        )


def _checkout(
    dependency: package_lib.Dependency,
    url: str,
    entry: pathlib.Path,
    locked: str | None,
    environment: dict[str, str],
    verbose: bool,
) -> pathlib.Path:
    """Gets the sources of a dependency, with their submodules.

    A repository is cloned once. Each commit that is asked for has a
    directory of its own, so that two projects can use different ones. A tag
    or a commit that the clone has is not looked for again, and a branch that
    is not locked is fetched each time. So is the default branch, even for a
    new clone: only the repository says which one it is.

    Args:
        dependency: The dependency.
        url: The URL or the absolute path of its repository.
        entry: The directory of the clone and of its sources.
        locked: The commit that the lockfile has for it, if any, which is
            used in place of what the manifest asks for.
        environment: The environment to run git in.
        verbose: Whether to show the commands and their output.

    Returns:
        The directory of the sources, named after the whole hash of their
        commit.

    Raises:
        errors.SacristError: git failed, or the repository does not have
            what the manifest asks for or the commit of the lockfile.
    """

    def git(problem: str, *arguments: str | pathlib.Path) -> None:
        _run(
            _git_command(*arguments), dependency, problem, environment, verbose
        )

    repository = entry / "repository"
    asked = package_lib.show_reference(dependency.kind, dependency.reference)
    if locked is not None:
        asked = f"the commit {locked} of {lockfile_lib.NAME}"
        dependency = dataclasses.replace(
            dependency, kind=package_lib.ReferenceKind.REV, reference=locked
        )

    commit = None
    if not repository.is_dir():
        _say(f"cloning {dependency.name}")
        _create(
            repository,
            lambda path: git(
                "could not clone the repository",
                *("clone", "--bare", "--", url, path),
            ),
        )
        commit = _commit(dependency, repository, environment)
    elif dependency.kind not in (None, package_lib.ReferenceKind.BRANCH):
        commit = _commit(dependency, repository, environment)
    if commit is None:
        refspecs = [
            refspec.replace("{}", dependency.reference)
            for refspec in _REFSPECS[dependency.kind]
        ]
        git(
            f"could not get {asked} from the repository",
            _git_dir(repository),
            # Without the collection of garbage, a commit that was used stays
            # when its branch is gone. A tag that nobody asked for could be in
            # the way of one that the clone has.
            *("fetch", "--prune", "--no-auto-gc", "--no-tags"),
            *(url, *refspecs),
        )
        commit = _commit(dependency, repository, environment)
    if commit is None and locked is not None:
        # A branch that was rewritten leaves a commit in no branch and no tag.
        # Many servers still give it to whoever names it.
        refspec = f"{locked}:{_COMMITS}/{locked}"
        fetch = ("fetch", "--no-auto-gc", "--no-tags", url, refspec)
        process.output_of(
            _git_command(_git_dir(repository), *fetch), environment, verbose
        )
        commit = _commit(dependency, repository, environment)
    # A tag has a hash too, which is not that of its commit.
    if commit is None or locked not in (None, commit):
        problem = f"the repository does not have {asked}"
        if locked is not None:
            problem += (
                f": remove the [[package]] of {dependency.name} from the file "
                "to lock it again"
            )
        raise _error(dependency, problem)
    if not package_lib.is_commit_of(
        dependency.kind, dependency.reference, commit
    ):
        # The hash is that of a tag, or it is the name of a branch or a tag.
        raise _error(
            dependency,
            f"{asked} is not the hash of the commit that it names, which is "
            f"{commit}: set rev to that one",
        )

    def check_out(path: pathlib.Path) -> None:
        problem = f"could not check out {asked}"
        git(problem, "clone", "--no-checkout", "--", repository, path)
        # From a shallow clone, git only takes what the branches and the tags
        # have, and the commit may be in none.
        reference = f"{_COMMITS}/{commit}"
        git(problem, _git_dir(repository), "update-ref", reference, commit)
        git(
            problem,
            *("-C", path, "fetch", "--no-tags", "--update-shallow"),
            *(repository, reference),
        )
        # A submodule may have a URL that is relative to this one.
        git(problem, "-C", path, "remote", "set-url", "origin", url)
        git(problem, "-C", path, "checkout", "--detach", commit)
        git(
            "could not clone the submodules",
            *("-C", path, "submodule", "update", "--init", "--recursive"),
        )

    sources = entry / commit
    if not sources.is_dir():
        _create(sources, check_out)
    return sources


def _commit(
    dependency: package_lib.Dependency,
    repository: pathlib.Path,
    environment: dict[str, str],
) -> str | None:
    """Returns the commit that a dependency asks for.

    Args:
        dependency: The dependency.
        repository: The clone of its repository.
        environment: The environment to run git in.

    Returns:
        The whole hash of the commit, or None if the clone does not have it.
    """
    revision = _REVISIONS[dependency.kind].format(dependency.reference)
    finished = subprocess.run(
        _git_command(
            _git_dir(repository), "rev-parse", "--verify", "--quiet", revision
        ),
        check=False,
        env=environment,
        capture_output=True,
        text=True,
    )
    return None if finished.returncode else finished.stdout.strip()


def _git_command(*arguments: str | pathlib.Path) -> list[str | pathlib.Path]:
    """Returns a command of git, with the settings that a clone needs.

    git passes the settings on to the commands that it runs in submodules.
    """
    command: list[str | pathlib.Path] = ["git"]
    for key, value in _GIT_SETTINGS.items():
        command += ["-c", f"{key}={value}"]
    return [*command, *arguments]


def _git_dir(repository: pathlib.Path) -> str:
    """Returns the option that runs git in a bare repository.

    git may be configured to refuse one that is not named this way.
    """
    return f"--git-dir={repository}"


def _build(
    dependency: package_lib.Dependency,
    sources: pathlib.Path,
    recipe: recipes.Recipe | None,
    provider_code: str | None,
    builds: pathlib.Path,
    arguments: list[str],
    hardening_files: dict[str, str],
    shared_key: dict[str, Any],
    environment: dict[str, str],
    used: str,
    verbose: bool,
) -> tuple[dict[str, pathlib.Path], bool]:
    """Builds a library and its CMake packages, unless they are there.

    With a recipe, there is one package, in the build directory. Without one,
    they are what the library installs, beside its build.

    The user is told of a build that is there if the package did not have it,
    and of the options that the library does not use. That comes before its
    packages are looked for: one may be missing because of such an option.

    Args:
        dependency: The dependency.
        sources: The directory of its sources.
        recipe: Its recipe, if the package has one.
        provider_code: The dependency provider, for a library with `deps`.
        builds: The directory of the isolated builds.
        arguments: What CMake gets to configure any dependency.
        hardening_files: The content of each file that hardens any dependency,
            by its name. Empty for a package without the strict preset.
        shared_key: The part of the key that any dependency has.
        environment: The environment to run CMake in.
        used: The generated project of the last builds of the package.
        verbose: Whether to show the commands and their output.

    Returns:
        The directory of each CMake package that the library is found by, by
        the name of the package, and whether they were there.

    Raises:
        errors.SacristError: CMake or the compiler failed, or the library
            lacks one of its CMake packages.
    """
    if recipe is not None and dependency.provides:
        raise _error(
            dependency,
            "provides is for the CMake packages that a library installs, and "
            f"the recipe {recipe.path} makes one named {dependency.name}: "
            "remove provides",
        )
    if recipe is None and not (sources / "CMakeLists.txt").is_file():
        raise _needs_recipe(dependency, "the library has no CMakeLists.txt")
    key = cache_lib.key(
        sources,
        recipe.key() if recipe is not None else None,
        {option.name: option.value for option in dependency.options},
        provider_code,
        shared_key,
    )
    entry = cache_lib.Entry(builds / f"{dependency.name}-{_digest(key)}")
    build_dir = entry.directory / "build"
    prefix = entry.directory / "install"
    # Where the CMake package is.
    output = prefix if recipe is None else build_dir / recipes.PACKAGE

    def is_built() -> bool:
        return entry.is_complete() and output.is_dir()

    reused = True
    if not is_built():
        with entry.change(
            f"waiting for another sacrist to build {dependency.name}"
        ) as lock:
            # The other one may have built it.
            reused = is_built()
            if not reused:
                _say(f"building {dependency.name}")
                entry.clear()
                # A library may write to its sources, as some do when they are
                # configured, and would change the next build of the commit.
                copy = entry.directory / "source"
                shutil.copytree(
                    sources, copy, symlinks=True, copy_function=_copy
                )
                project = copy
                if recipe is not None:
                    project = entry.directory / "recipe"
                    recipe.write(project)
                _install(
                    dependency,
                    project,
                    recipe,
                    build_dir,
                    prefix,
                    arguments,
                    _harden(entry.directory / "hardening", hardening_files),
                    _write_provider(entry.directory, provider_code),
                    environment,
                    verbose,
                    lock,
                )
                entry.complete()
    # The project has the directory of each package in quotes.
    start = cmake_lib.quoted(f"{entry.directory.as_posix()}/")[:-1]
    if reused and start not in used:
        _say(f"reusing the build of {dependency.name}")
        with contextlib.suppress(FileNotFoundError):
            record = entry.directory / _UNUSED_OPTIONS
            unused = record.read_text(encoding="utf-8").splitlines()
            _warn_of_unused(dependency, unused)
    if recipe is None:
        return _installed_packages(dependency, prefix), reused
    if any(
        (output / name).is_file() for name in _config_files(dependency.name)
    ):
        return {dependency.name: output}, reused
    raise _error(
        dependency,
        f"the recipe {recipe.path} defines no library that can be "
        f"exported, and writes no {dependency.name}-config.cmake in "
        f"{dependency.name}_PACKAGE_DIR",
    )


def _installed_packages(
    dependency: package_lib.Dependency, prefix: pathlib.Path
) -> dict[str, pathlib.Path]:
    """Finds the CMake packages of a library among what it installed.

    Args:
        dependency: The dependency.
        prefix: The directory that the library is installed in.

    Returns:
        The directory of each package that the library is found by, by the
        name of the package.

    Raises:
        errors.SacristError: The library lacks one of them.
    """
    files = sorted(prefix.rglob("*.cmake"))
    packages = {}
    for name in dependency.cmake_packages:
        directories = [
            file.parent for file in files if file.name in _config_files(name)
        ]
        if directories:
            packages[name] = directories[0]
            continue
        problem = (
            f"the library installs no CMake package named {name}"
            f"{_with_choices(dependency)}"
        )
        listed = ", ".join(map(manifest_lib.show, _available(files)))
        if not listed:
            raise _needs_recipe(dependency, problem)
        raise _error(
            dependency,
            f"{problem}: name those to use in provides (available: {listed})",
        )
    return packages


def _available(files: list[pathlib.Path]) -> list[str]:
    """Returns the CMake packages among some files that `provides` can name."""
    names = set()
    for file in files:
        if file.name.endswith("Config.cmake"):
            names.add(file.name.removesuffix("Config.cmake"))
        # CMake only looks for such a file in lowercase.
        elif file.name.endswith("-config.cmake") and file.name.islower():
            names.add(file.name.removesuffix("-config.cmake"))
    return sorted(filter(package_lib.is_cmake_package, names))


def _config_files(name: str) -> tuple[str, str]:
    """Returns the files that `find_package` looks for, for a CMake package."""
    return f"{name}Config.cmake", f"{name.lower()}-config.cmake"


def _harden(
    directory: pathlib.Path, files: dict[str, str]
) -> pathlib.Path | None:
    """Writes the files that harden a library.

    They are in the entry of the library, whose key has their content. The
    flags in them do not reach the tests of the compiler that CMake runs for
    the library: what it finds out does not depend on the preset.

    Args:
        directory: The directory for the files, which is not there yet.
        files: The content of each file, by its name.

    Returns:
        The file that the project of the library has to include. None without
        files.
    """
    if not files:
        return None
    directory.mkdir()
    for name, content in files.items():
        (directory / name).write_text(content, encoding="utf-8")
    return directory / hardening.DEPENDENCY_PROJECT


def _write_provider(
    entry: pathlib.Path, code: str | None
) -> pathlib.Path | None:
    """Writes the dependency provider of a library, in its entry.

    Args:
        entry: The directory of the entry.
        code: The CMake code, or None for a library without one.

    Returns:
        The file that the project of the library has to include, or None
        without the code.
    """
    if code is None:
        return None
    project = entry / "provider" / provider_lib.PROJECT
    project.parent.mkdir()
    project.write_text(code, encoding="utf-8")
    return project


def _copy(source: str, target: str) -> None:
    """Copies a file of the sources of a library.

    What git stores under `.git` is the history, which may be larger than the
    sources. git never writes to those files, so a link will do.
    """
    if {".git", "objects"} <= {*pathlib.Path(source).parts}:
        with contextlib.suppress(OSError):
            os.link(source, target)
            return
    shutil.copy2(source, target)


def _install(
    dependency: package_lib.Dependency,
    project: pathlib.Path,
    recipe: recipes.Recipe | None,
    build_dir: pathlib.Path,
    prefix: pathlib.Path,
    arguments: list[str],
    hardening_project: pathlib.Path | None,
    provider_project: pathlib.Path | None,
    environment: dict[str, str],
    verbose: bool,
    lock: int,
) -> None:
    """Builds a library and installs it, unless it has a recipe.

    Only the targets that the library installs are built, and what they need:
    its tests and examples may not even compile here. With a recipe, they are
    the ones that it exports, which are used from the build directory.

    The options that the library does not use are recorded beside the build
    directory. The user is told of them before the library is compiled, which
    may fail because of them.

    Args:
        dependency: The dependency.
        project: The directory of its sources, or of the project around its
            recipe.
        recipe: Its recipe, if the package has one.
        build_dir: The CMake build directory, which is not there yet.
        prefix: The directory to install the library in.
        arguments: What CMake gets to configure any dependency.
        hardening_project: The file that hardens the library, which its project
            has to include, if the package has the strict preset.
        provider_project: The file with the dependency provider, which its
            project has to include too, if the library has `deps`.
        environment: The environment to run CMake in.
        verbose: Whether to show the commands and their output.
        lock: The file descriptor of the lock of the entry. CMake and what it
            runs get it: if sacrist is killed, they may go on writing.

    Raises:
        errors.SacristError: CMake or the compiler failed, or the library did
            not include what hardens it or what finds its `deps`.
    """
    query = build_dir / _DESCRIPTIONS / "query" / "codemodel-v2"
    query.parent.mkdir(parents=True)
    query.touch()

    def run(
        problem: str, *command: str | pathlib.Path, is_read: bool = False
    ) -> str:
        # A relative path in the environment would start from the directory of
        # sacrist, which is not in the key.
        return _run(
            [*command],
            dependency,
            problem,
            environment,
            verbose,
            build_dir,
            lock,
            is_read,
        )

    # CMake includes them in this order.
    included = ";".join(
        str(file)
        for file in (hardening_project, provider_project)
        if file is not None
    )
    configured = run(
        "CMake could not configure the library"
        f"{_with_choices(dependency, recipe)}",
        *("cmake", "-S", project, "-B", build_dir, "-G", "Ninja"),
        f"-DCMAKE_INSTALL_PREFIX={prefix}",
        *arguments,
        # The last value of a variable counts.
        *(option.argument for option in dependency.options),
        *(
            [f"-DCMAKE_PROJECT_TOP_LEVEL_INCLUDES={included}"]
            if included
            else []
        ),
        is_read=bool(dependency.options),
    )
    unused = options_lib.unused(
        dependency.options, configured, build_dir.parent
    )
    if unused:
        (build_dir.parent / _UNUSED_OPTIONS).write_text(
            "".join(f"{name}\n" for name in unused), encoding="utf-8"
        )
        _warn_of_unused(dependency, unused)
    # A variable of the same name in the library hides that of sacrist.
    if (
        hardening_project is not None
        and not hardening_project.with_name(
            hardening.DEPENDENCY_MARKER
        ).is_file()
    ):
        raise _needs_recipe(
            dependency,
            "the hardening of the strict preset did not reach the library, "
            "which may set CMAKE_PROJECT_TOP_LEVEL_INCLUDES itself",
        )
    if (
        provider_project is not None
        and not provider_project.with_name(provider_lib.MARKER).is_file()
    ):
        raise _needs_recipe(
            dependency,
            "the library cannot find its deps: it may set "
            "CMAKE_PROJECT_TOP_LEVEL_INCLUDES itself",
        )
    compile_all: list[str | pathlib.Path] = ["cmake", "--build", build_dir]
    if verbose:
        compile_all.append("--verbose")
    install = ("cmake", "--install", build_dir)
    failed = f"the build of the library failed{_with_choices(dependency)}"
    if recipe is not None:
        run(failed, *compile_all, "--target", recipes.TARGET)
        return
    targets, destinations = _installation(build_dir)
    for destination in destinations:
        path = pathlib.Path(os.path.normpath(prefix / destination))
        if not path.is_relative_to(prefix):
            raise _error(
                dependency,
                "the library would install files outside its directory in the "
                f"cache, in {path}{_with_choices(dependency)}",
            )
    if targets:
        run(failed, *compile_all, "--target", *targets)
    is_installed, _ = process.output_of(
        install, environment, verbose, build_dir, lock
    )
    if not is_installed:
        # A file that no installed target needs, such as a generated header,
        # is only there once everything is built.
        run(failed, *compile_all)
        run(
            f"the library could not be installed{_with_choices(dependency)}",
            *install,
        )


def _installation(build_dir: pathlib.Path) -> tuple[list[str], list[str]]:
    """Returns what a library installs, and where.

    Args:
        build_dir: The CMake build directory, which is configured.

    Returns:
        The names of the targets that are built and have an install rule,
        which are none for a library that only installs headers, and the
        directories that its rules install to. Most are relative to that of
        the library. What the code of an `install(CODE)` does is not known.
    """
    reply = build_dir / _DESCRIPTIONS / "reply"

    def read(name: str) -> Any:
        return json.loads((reply / name).read_text(encoding="utf-8"))

    # The last one in the order of the names is the current one.
    index = read(max(path.name for path in reply.glob("index-*.json")))
    model = read(index["reply"]["codemodel-v2"]["jsonFile"])
    (configuration,) = model["configurations"]
    targets = [
        target["name"]
        for target in configuration["targets"]
        if "install" in read(target["jsonFile"])
    ]
    destinations = []
    for directory in configuration["directories"]:
        destinations += [
            installer["destination"]
            for installer in read(directory["jsonFile"])["installers"]
            if "destination" in installer
            and not installer.get("isExcludeFromAll", False)
        ]
    return targets, destinations


def _configure_arguments(
    package: package_lib.Package,
    profile: profiles.Profile,
    toolchain: toolchain_lib.Toolchain,
    profile_flags: str,
    cxx_flags: tuple[str, ...],
) -> list[str]:
    """Returns what CMake gets to configure the build of any dependency.

    Args:
        package: The package that the dependencies are for.
        profile: The profile to build in.
        toolchain: The tools to build with.
        profile_flags: The compiler flags of the profile, for C++ and C.
        cxx_flags: The compiler flags for C++ alone.

    Returns:
        The arguments.

    Raises:
        ValueError: There is no C compiler.
    """
    if toolchain.cc is None:
        raise ValueError("a dependency needs a C compiler")
    build_type = _BUILD_TYPES[profile]
    variables = {
        "CMAKE_C_COMPILER": toolchain.cc,
        "CMAKE_CXX_COMPILER": toolchain.cxx,
        "CMAKE_BUILD_TYPE": build_type,
        "CMAKE_C_FLAGS": "",
        "CMAKE_CXX_FLAGS": " ".join(cxx_flags),
        # In place of the flags that CMake has for the build type.
        f"CMAKE_C_FLAGS_{build_type.upper()}": profile_flags,
        f"CMAKE_CXX_FLAGS_{build_type.upper()}": profile_flags,
        "CMAKE_EXE_LINKER_FLAGS": "-fuse-ld=lld",
        "CMAKE_SHARED_LINKER_FLAGS": "-fuse-ld=lld",
        "CMAKE_MODULE_LINKER_FLAGS": "-fuse-ld=lld",
        "CMAKE_CXX_STANDARD": package.cxx,
        "CMAKE_CXX_STANDARD_REQUIRED": "ON",
        "CMAKE_CXX_EXTENSIONS": "OFF",
        # The library of the package may be a shared one.
        "CMAKE_POSITION_INDEPENDENT_CODE": "ON",
        "BUILD_SHARED_LIBS": "OFF",
        # The tests of a library are for its authors.
        "BUILD_TESTING": "OFF",
        # What one library registers, another would find. The first one is for
        # the policies of CMake before 3.15, and the second for the others.
        "CMAKE_EXPORT_NO_PACKAGE_REGISTRY": "ON",
        "CMAKE_EXPORT_PACKAGE_REGISTRY": "OFF",
        **dict.fromkeys(_REGISTRIES_TO_SEARCH, "OFF"),
    }
    return [f"-D{name}={value}" for name, value in variables.items()]


def _run(
    command: list[str | pathlib.Path],
    dependency: package_lib.Dependency,
    problem: str,
    environment: dict[str, str],
    verbose: bool,
    directory: pathlib.Path | None = None,
    lock: int | None = None,
    is_read: bool = False,
) -> str:
    """Runs a command for a dependency, and shows its output if it fails.

    Args:
        command: The command.
        dependency: The dependency.
        problem: What a failure means, for the user.
        environment: The environment to run the command in.
        verbose: Whether to show the command, and its output as it runs.
        directory: The directory to run it in, if not the current one.
        lock: The file descriptor of a lock that the command gets, if any.
        is_read: Whether the output is needed although the user sees it.

    Returns:
        What the command printed, as `process.output_of` does.

    Raises:
        errors.SacristError: The command failed.
    """
    succeeded, output = process.output_of(
        command, environment, verbose, directory, lock, is_read
    )
    if not succeeded:
        if directory and (error := _refused_version(directory)):
            raise error
        if not verbose:
            sys.stderr.write(output)
        raise _error(dependency, problem)
    return output


def _create(path: pathlib.Path, fill: Callable[[pathlib.Path], None]) -> None:
    """Creates a directory that is only there once it is complete.

    Args:
        path: The directory.
        fill: Fills an empty directory, which then takes the place of
            `path`.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = pathlib.Path(
        tempfile.mkdtemp(prefix=f".{path.name}.", dir=path.parent)
    )
    try:
        fill(temporary)
        temporary.rename(path)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def is_path(url: str) -> bool:
    """Returns whether git takes a URL for a path of this machine.

    That is one with no `:` before its first `/`, as in `host:path`.
    """
    return ":" not in url.split("/", maxsplit=1)[0]


def _digest(text: str) -> str:
    """Returns the hash of a text, as the name of a directory has it.

    `hardening.IGNORE_LIST` knows a dependency by it.
    """
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _say(message: str) -> None:
    """Tells the user what takes long, on stderr."""
    print(message, file=sys.stderr, flush=True)


def _warn_of_unused(
    dependency: package_lib.Dependency, names: Sequence[str]
) -> None:
    """Warns of the options that a library does not use, if there are any."""
    if names:
        which = "option" if len(names) == 1 else "options"
        _say(
            f"warning: dependency {dependency.name} does not use the {which} "
            f"{', '.join(names)}"
        )


def _error(
    dependency: package_lib.Dependency, problem: str
) -> errors.SacristError:
    """Returns an error that names the dependency it is about."""
    return errors.SacristError(f"dependency {dependency.name}: {problem}")


def _with_choices(
    dependency: package_lib.Dependency, recipe: recipes.Recipe | None = None
) -> str:
    """Returns what the package chose for a library, which may be the mistake.

    Args:
        dependency: The dependency.
        recipe: Its recipe, if that is to be named.

    Returns:
        The end of a sentence, such as ` with the options A = true`. Empty
        when nothing was chosen.
    """
    choices = []
    if recipe is not None:
        choices.append(f"the recipe {recipe.path}")
    if dependency.options:
        listed = ", ".join(option.shown for option in dependency.options)
        choices.append(f"the options {listed}")
    return f" with {' and '.join(choices)}" if choices else ""


def _needs_recipe(
    dependency: package_lib.Dependency, reason: str
) -> errors.SacristError:
    """Returns the error of a library that cannot be used as it is.

    Args:
        dependency: The dependency.
        reason: What the library lacks.

    Returns:
        The error, which asks for a recipe.
    """
    return _error(
        dependency,
        f"{reason}, so it needs a recipe: write the CMake code that defines "
        f"its targets in {recipes.path_of(dependency.name)}",
    )
