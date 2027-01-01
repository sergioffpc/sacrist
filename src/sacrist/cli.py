"""The command line of sacrist."""

import argparse
import os
import pathlib
import sys

from sacrist import binaries as binaries_lib
from sacrist import build as build_lib
from sacrist import errors, new, profiles
from sacrist import manifest as manifest_lib


def main(argv: list[str] | None = None) -> int:
    """Runs a sacrist command.

    `sacrist run` does not return: the program it starts replaces sacrist.

    Args:
        argv: The arguments, without the name of the program. Defaults to
            those of the process.

    Returns:
        The exit code.
    """
    argv = sys.argv[1:] if argv is None else argv
    # Whatever follows the first `--` belongs to the program, untouched.
    separator = argv.index("--") if "--" in argv else len(argv)
    argv, program_args = argv[:separator], argv[separator + 1 :]

    parser = argparse.ArgumentParser(
        prog="sacrist", description="Build C++ projects."
    )
    commands = parser.add_subparsers(
        dest="command", required=True, metavar="<command>"
    )
    new_parser = commands.add_parser(
        "new", help="create a package in a new directory"
    )
    new_parser.add_argument(
        "path", type=pathlib.Path, help="the directory to create"
    )
    new_parser.add_argument(
        "--vcs",
        choices=[vcs.value for vcs in new.Vcs],
        default=new.Vcs.GIT.value,
        help="the repository to create, unless the directory is already "
        "inside one (default: %(default)s)",
    )
    build_parser = commands.add_parser("build", help="build the package")
    run_parser = commands.add_parser(
        "run",
        help="build the package and run its binary; "
        "arguments after -- go to the program",
    )
    run_parser.add_argument(
        "--bin",
        metavar="<name>",
        help="the binary to run, when the package has several",
    )
    for profile_parser in (build_parser, run_parser):
        profile_parser.add_argument(
            "--release",
            dest="profile",
            action="store_const",
            const=profiles.Profile.RELEASE,
            default=profiles.Profile.DEBUG,
            help="build in the release profile, optimized and with NDEBUG",
        )
        profile_parser.add_argument(
            "--locked",
            action="store_true",
            help="fail if sacrist.lock needs to change; it holds the exact "
            "commit of each dependency and is to be committed",
        )
        profile_parser.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="show the commands of git, CMake, the compiler and the "
            "linker, and all that they print",
        )
    args = parser.parse_args(argv)
    if program_args and args.command != "run":
        parser.error(f"`sacrist {args.command}` takes no arguments after `--`")

    try:
        if args.command == "new":
            new.new_package(args.path, new.Vcs(args.vcs))
        elif args.command == "build":
            package, binaries = binaries_lib.load(pathlib.Path.cwd())
            build_lib.build(
                package, args.profile, binaries, args.locked, args.verbose
            )
        elif args.command == "run":
            package, binaries = binaries_lib.load(pathlib.Path.cwd())
            # A binary that cannot be chosen fails before anything is built.
            # A package with no binary is built first: it has a library.
            if binaries:
                binaries_lib.select(binaries, args.bin)
            outputs = build_lib.build(
                package, args.profile, binaries, args.locked, args.verbose
            )
            binary = outputs[binaries_lib.select(binaries, args.bin).name]
            # The program replaces sacrist, so its exit code and its signals
            # reach the caller as they are.
            sys.stdout.flush()
            sys.stderr.flush()
            os.execv(binary, [str(binary), *program_args])
    except manifest_lib.ManifestError as error:
        for problem in error.problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1
    except (errors.SacristError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
