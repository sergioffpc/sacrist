"""The command line of sacrist."""

import argparse
import os
import sys
from pathlib import Path

from sacrist.build import build
from sacrist.errors import SacristError
from sacrist.new import new_package
from sacrist.package import load_package


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # Whatever follows the first `--` belongs to the program, untouched.
    separator = argv.index("--") if "--" in argv else len(argv)
    argv, program_args = argv[:separator], argv[separator + 1 :]

    parser = argparse.ArgumentParser(prog="sacrist", description="Build C++ projects.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")
    new = commands.add_parser("new", help="create a package in a new directory")
    new.add_argument("path", type=Path, help="the directory to create")
    commands.add_parser("build", help="build the package")
    commands.add_parser("run", help="build the package and run its binary")
    args = parser.parse_args(argv)
    if program_args and args.command != "run":
        parser.error(f"`sacrist {args.command}` takes no arguments after `--`")

    try:
        if args.command == "new":
            new_package(args.path)
        elif args.command == "build":
            build(load_package(Path.cwd()))
        elif args.command == "run":
            binary = build(load_package(Path.cwd()))
            # The program replaces sacrist, so its exit code and its signals
            # reach the caller as they are.
            sys.stdout.flush()
            sys.stderr.flush()
            os.execv(binary, [str(binary), *program_args])
    except SacristError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
