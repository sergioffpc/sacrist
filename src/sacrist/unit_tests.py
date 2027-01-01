"""The unit tests of a package: their sources, their CMake target, their run."""

import json
import os
import pathlib
import signal
import subprocess
import sys
import types
from typing import Any

from sacrist import cmake as cmake_lib
from sacrist import dependencies
from sacrist import errors
from sacrist import library
from sacrist import lockfile as lockfile_lib
from sacrist import package as package_lib


def find(package: package_lib.Package) -> list[pathlib.Path]:
    """Finds the unit tests of a package.

    They are the sources in `src/` and below whose name ends in `_test`, but
    for the binaries that the manifest declares. Hidden files and directories
    are left out.

    Args:
        package: The package.

    Returns:
        The sources, in a stable order.

    Raises:
        errors.SacristError: One is a C++ module.
    """
    declared = {binary.path for binary in package.bins}
    sources = []
    for path in library.files(package.root / "src"):
        if path.stem.endswith("_test") and path not in declared:
            library.refuse_module(package, path)
            if path.suffix in library.SOURCE_SUFFIXES:
                sources.append(path)
    return sources


def binary_name(package: package_lib.Package) -> str:
    """Returns the name of the binary of the unit tests, and of its target.

    No other binary can have it: their names have no `.`.
    """
    return f"{package.name}.test"


def cmake(
    package: package_lib.Package,
    sources: list[pathlib.Path],
    cc: pathlib.Path | None,
) -> str:
    """Returns the CMake code that defines the binary of the unit tests.

    It is linked to the library of the package, to its dependencies and to the
    dev-dependencies for tests.

    Args:
        package: The package.
        sources: The sources of the tests, at least one.
        cc: The C compiler. It is only needed for tests with C sources.

    Returns:
        The CMake code.

    Raises:
        errors.SacristError: A source has a path that CMake and Ninja cannot
            carry.
        ValueError: There are C sources and there is no C compiler.
    """
    for source in sources:
        library.check_path(source.relative_to(package.root).as_posix())
    target = binary_name(package)
    lines = [""]
    if library.has_c(sources):
        if cc is None:
            raise ValueError("a test with C sources needs a C compiler")
        lines += cmake_lib.enable_c(cc)
    lines.append(f"add_executable({target}")
    lines += [f"  {cmake_lib.quoted(source.as_posix())}" for source in sources]
    src = cmake_lib.quoted((package.root / "src").as_posix())
    lines += [
        ")",
        f"target_include_directories({target} PRIVATE {src})",
        f"target_link_libraries({target} PRIVATE {library.link_item(package)})",
        *dependencies.link(package, target, package_lib.Purpose.TEST),
    ]
    if flags := package.lints.registering_flags:
        # After the flags of the preset, which every target has.
        lines.append(
            f"target_compile_options({target} PRIVATE "
            f"{' '.join(map(cmake_lib.quoted, flags))})"
        )
    return "".join(f"{line}\n" for line in lines)


def remember(
    package: package_lib.Package,
    packages: dependencies.Packages,
    record: pathlib.Path,
) -> None:
    """Records the dependencies of the tests, which CMake found.

    Args:
        package: The package.
        packages: The CMake packages of each dependency of the tests.
        record: The file to record them in.
    """
    record.write_text(
        json.dumps(_description(package, packages), indent=2), encoding="utf-8"
    )


def recall(
    package: package_lib.Package,
    sources: list[pathlib.Path],
    packages: dependencies.Packages,
    record: pathlib.Path,
) -> dependencies.Packages | None:
    """Returns the dependencies of the tests, for a build that is not for them.

    The generated project can then go on having the tests, so that clangd knows
    how to compile them, and nothing of theirs is built. Nor can they make the
    build fail: CMake got the same the last time, and found everything.

    Args:
        package: The package.
        sources: The sources of the tests.
        packages: The CMake packages of each dependency of the package, without
            those for the tests.
        record: The file that `remember` wrote, which may not be there.

    Returns:
        The CMake packages of each dependency of the tests, or None if the
        project has to do without the tests: there are none, their
        dependencies are not the recorded ones or are no longer there, or a
        source has a path that is an error.
    """
    if not sources or any(
        library.path_problem(source.relative_to(package.root).as_posix())
        for source in sources
    ):
        return None
    used = package.dependencies_for(package_lib.Purpose.TEST)
    if used == package.dependencies:
        return packages
    found = dict(packages)
    try:
        recorded = json.loads(record.read_text(encoding="utf-8"))
        for each in used:
            if each.name not in packages:
                found[each.name] = {
                    name: pathlib.Path(directory)
                    for name, directory in recorded[each.name][
                        "packages"
                    ].items()
                }
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return None
    if recorded != _description(package, found):
        return None
    for directories in found.values():
        if not all(directory.is_dir() for directory in directories.values()):
            return None
    return found


def run(package: package_lib.Package, binary: pathlib.Path) -> None:
    """Runs the unit tests of a package, in its root.

    An interruption from the keyboard reaches the tests too. sacrist waits for
    them to end, as long as that takes, and ends by the same signal.

    Args:
        package: The package.
        binary: The binary of the tests, which is built.

    Raises:
        errors.SacristError: The tests failed: the binary did not end with
            status 0.
    """
    interrupted = False

    def remember(signum: int, frame: types.FrameType | None) -> None:
        del signum, frame
        nonlocal interrupted
        interrupted = True

    # The tests start without this handler. When sacrist was started with the
    # signal ignored, as a script does in the background, both still ignore it.
    if signal.getsignal(signal.SIGINT) is not signal.SIG_IGN:
        signal.signal(signal.SIGINT, remember)
    shown = binary.relative_to(package.root).as_posix()
    print(f"running {shown}", file=sys.stderr, flush=True)
    status = subprocess.run([binary], check=False, cwd=package.root).returncode
    if interrupted:
        # As if the tests had taken the place of sacrist.
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGINT)
    if status:
        raise errors.SacristError(f"test binary {shown} {_ending(status)}")


def say_none() -> None:
    """Tells the user that the package has no unit tests."""
    print(
        "no tests to run: the package has no *_test.cpp in src/",
        file=sys.stderr,
    )


def _description(
    package: package_lib.Package, packages: dependencies.Packages
) -> dict[str, Any]:
    """Returns what the record has of each dependency of the tests.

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
        for each in package.dependencies_for(package_lib.Purpose.TEST)
    }


def _ending(status: int) -> str:
    """Returns how a program that failed ended, as the end of a sentence.

    Args:
        status: Its exit code or, when a signal ended it, the number of the
            signal below zero.
    """
    if status > 0:
        return f"failed with status {status}"
    try:
        return f"was stopped by {signal.Signals(-status).name}"
    except ValueError:
        # Those for real-time programs have no name of their own.
        return f"was stopped by the signal {-status}"
