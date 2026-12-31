"""The command line of sacrist."""

import argparse
import os
import pathlib
import sys

from sacrist import build as build_lib
from sacrist import errors, new
from sacrist import package as package_lib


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
    build_parser = commands.add_parser("build", help="build the package")
    run_parser = commands.add_parser(
        "run",
        help="build the package and run its binary; "
        "arguments after -- go to the program",
    )
    for profile_parser in (build_parser, run_parser):
        profile_parser.add_argument(
            "--release",
            dest="profile",
            action="store_const",
            const=build_lib.Profile.RELEASE,
            default=build_lib.Profile.DEV,
            help="build in the release profile, optimized and with NDEBUG",
        )
    args = parser.parse_args(argv)
    if program_args and args.command != "run":
        parser.error(f"`sacrist {args.command}` takes no arguments after `--`")

    try:
        if args.command == "new":
            new.new_package(args.path)
        elif args.command == "build":
            build_lib.build(
                package_lib.load_package(pathlib.Path.cwd()), args.profile
            )
        elif args.command == "run":
            binary = build_lib.build(
                package_lib.load_package(pathlib.Path.cwd()), args.profile
            )
            if binary is None:
                raise errors.SacristError(
                    "the package has no binary to run: "
                    "src/main.cpp does not exist"
                )
            # The program replaces sacrist, so its exit code and its signals
            # reach the caller as they are.
            sys.stdout.flush()
            sys.stderr.flush()
            os.execv(binary, [str(binary), *program_args])
    except (errors.SacristError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
