"""The command line of sacrist."""

import argparse
import os
import pathlib
import re
import sys

from sacrist import benchmarks as benchmarks_lib
from sacrist import binaries as binaries_lib
from sacrist import build as build_lib
from sacrist import dependencies
from sacrist import disk
from sacrist import edit
from sacrist import editions
from sacrist import errors
from sacrist import housekeeping
from sacrist import manifest as manifest_lib
from sacrist import new
from sacrist import package as package_lib
from sacrist import profiles
from sacrist import programs
from sacrist import tests as tests_lib
from sacrist import usage

# The seconds of each unit of an age. Minutes are of no use here, and `m` could
# be months.
_UNITS = {"h": 60 * 60, "d": 24 * 60 * 60, "w": 7 * 24 * 60 * 60}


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
    # argparse has its own idea of `--`, which changed between versions.
    separator = argv.index("--") if "--" in argv else len(argv)
    argv, after_separator = argv[:separator], argv[separator:]

    parser, commands = _parsers()
    args, unknown = parser.parse_known_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    command = commands[args.command]
    if unknown:
        command.error(f"unexpected argument '{unknown[0]}' found")
    # argparse takes one such as `-1` for an argument, and not for an option.
    if args.command == "test" and (args.filter or "").startswith("-"):
        command.error(f"unexpected argument '{args.filter}' found")
    if args.command == "run" and len(args.bin) > 1:
        command.error(
            "`sacrist run` can run at most one binary, but --bin was given "
            "more than once"
        )
    if after_separator[1:] and args.command not in ("run", "test", "bench"):
        command.error(f"`sacrist {args.command}` takes no arguments after `--`")

    try:
        if args.command == "new":
            new.new_package(args.path, new.Vcs(args.vcs), args.preset, args.lib)
        elif args.command == "add":
            # The command line takes one of them at most.
            references = [
                (kind, value)
                for kind in package_lib.ReferenceKind
                if (value := getattr(args, kind.value)) is not None
            ]
            edit.add(
                pathlib.Path.cwd(),
                args.name,
                args.git,
                references[0] if references else None,
                args.dev,
                args.locked,
                args.verbose,
            )
        elif args.command == "remove":
            edit.remove(pathlib.Path.cwd(), args.name, args.dev, args.locked)
        elif args.command == "build":
            package, binaries = binaries_lib.load(pathlib.Path.cwd())
            build = (
                build_lib.build_and_report if args.timings else build_lib.build
            )
            build(package, args.profile, binaries, args.locked, args.verbose)
        elif args.command == "run":
            package, binaries = binaries_lib.load(pathlib.Path.cwd())
            name = args.bin[0] if args.bin else None
            # A binary that cannot be chosen fails before anything is built.
            # A package with no binary is built first: it has a library.
            if binaries:
                binaries_lib.select(binaries, name)
            outputs = build_lib.build(
                package, args.profile, binaries, args.locked, args.verbose
            )
            binary = outputs[binaries_lib.select(binaries, name).name]
            # A `--` after the first argument of the program is one of them.
            program_args = (
                [*args.program_args, *after_separator]
                if args.program_args
                else after_separator[1:]
            )
            # The program replaces sacrist, so its exit code and its signals
            # reach the caller as they are.
            sys.stdout.flush()
            sys.stderr.flush()
            os.execv(binary, [str(binary), *program_args])
        elif args.command == "test":
            package, binaries = binaries_lib.load(pathlib.Path.cwd())
            # One that cannot be chosen fails before anything is built.
            tests = tests_lib.choose(package, binaries, args.lib, args.test)
            if not tests:
                print(
                    "no tests to run: the package has no *_test.cpp in src/"
                    + ("" if args.lib else " and no test in tests/"),
                    file=sys.stderr,
                )
                return 0
            targets = tests_lib.targets(package, tests, binaries)
            outputs = build_lib.build(
                package,
                args.profile,
                binaries,
                args.locked,
                args.verbose,
                build_lib.Goal(package_lib.Purpose.TEST, targets),
            )
            test_args = after_separator[1:]
            if args.filter is not None:
                test_args.insert(0, tests_lib.filter_argument(args.filter))
            programs.run(package, tests, outputs, test_args, "test binaries")
        elif args.command == "bench":
            package, binaries = binaries_lib.load(pathlib.Path.cwd())
            benchmarks = benchmarks_lib.find(package)
            # One that cannot be chosen fails before anything is built.
            chosen = benchmarks_lib.select(benchmarks, args.bench)
            if not chosen:
                print("no benchmarks to run: bench/ has none", file=sys.stderr)
                return 0
            targets = tuple(benchmark.target for benchmark in chosen)
            outputs = build_lib.build(
                package,
                profiles.Profile.RELEASE,
                binaries,
                args.locked,
                args.verbose,
                build_lib.Goal(package_lib.Purpose.BENCH, targets),
            )
            programs.run(
                package, chosen, outputs, after_separator[1:], "benchmarks"
            )
        elif args.command == "clean":
            package, manifest = package_lib.read_package(pathlib.Path.cwd())
            manifest.check()
            removal = build_lib.clean(package)
            files = "file" if removal.files == 1 else "files"
            disk.say_removed(f"{removal.files} {files}", removal)
        elif args.command == "cache":
            home = dependencies.home()
            if args.prune is None:
                housekeeping.show(home)
            else:
                housekeeping.prune(home, args.prune)
    except manifest_lib.ManifestError as error:
        for problem in error.problems:
            print(f"error: {problem}", file=sys.stderr)
        return 1
    except (errors.SacristError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def _parsers() -> tuple[usage.Parser, dict[str, usage.Parser]]:
    """Returns the parser of sacrist, and that of each command by its name."""
    parser = usage.Parser(
        prog="sacrist",
        usage="sacrist [OPTIONS] <COMMAND>",
        description="Build C++ projects",
        epilog="See 'sacrist <command> --help' for more information on a "
        "specific command.",
        add_help=False,
        allow_abbrev=False,
    )
    options = parser.add_argument_group("Options")
    _add_verbose(options, default=False)
    _add_locked(options, default=False)
    _add_help(options)
    subparsers = parser.add_subparsers(
        title="Commands", dest="command", metavar="<COMMAND>", prog="sacrist"
    )

    def command(name: str, arguments: str, description: str) -> usage.Parser:
        return subparsers.add_parser(
            name,
            usage=f"sacrist {name} {arguments}",
            help=description,
            description=description,
            add_help=False,
            allow_abbrev=False,
        )

    new_parser = command(
        "new", "[OPTIONS] <PATH>", "Create a package in a new directory"
    )
    new_parser.add_argument_group("Arguments").add_argument(
        "path",
        metavar="<PATH>",
        type=pathlib.Path,
        help="The directory to create",
    )
    options = new_parser.add_argument_group("Options")
    options.add_argument(
        "--vcs",
        metavar="<VCS>",
        choices=[vcs.value for vcs in new.Vcs],
        default=new.Vcs.GIT.value,
        help="The repository to create, unless the directory is in one",
    )
    template = options.add_mutually_exclusive_group()
    template.add_argument(
        "--bin",
        action="store_true",
        help="Use a binary (application) template [default]",
    )
    template.add_argument(
        "--lib", action="store_true", help="Use a library template"
    )
    options.add_argument(
        "--preset",
        metavar="<PRESET>",
        choices=editions.PRESETS,
        default=editions.DEFAULT_PRESET,
        help="The preset of the warnings and the checks of the package",
    )
    _add_help(options)

    add_parser = command(
        "add",
        "[OPTIONS] <DEP> --git <URL>",
        "Add a dependency to the manifest",
    )
    add_parser.add_argument_group("Arguments").add_argument(
        "name", metavar="<DEP>", help="The name of the dependency to add"
    )
    options = add_parser.add_argument_group("Options")
    _add_verbose(
        options,
        default=argparse.SUPPRESS,
        text="Show the commands of git and all that they print",
    )
    _add_help(options)
    source = add_parser.add_argument_group("Source")
    source.add_argument(
        "--git",
        metavar="<URL>",
        required=True,
        help="The URL or the path of the git repository",
    )
    reference = source.add_mutually_exclusive_group()
    for kind, text in (
        (package_lib.ReferenceKind.BRANCH, "The branch to build"),
        (package_lib.ReferenceKind.TAG, "The tag to build"),
        (package_lib.ReferenceKind.REV, "The hash of the commit to build"),
    ):
        reference.add_argument(
            f"--{kind.value}", metavar=f"<{kind.name}>", help=text
        )
    _add_dev(add_parser, "Add to [dev-dependencies]")
    _add_locked(
        add_parser.add_argument_group("Manifest Options"),
        default=argparse.SUPPRESS,
    )

    remove_parser = command(
        "remove", "[OPTIONS] <DEP>", "Remove a dependency from the manifest"
    )
    remove_parser.add_argument_group("Arguments").add_argument(
        "name", metavar="<DEP>", help="The name of the dependency to remove"
    )
    _add_help(remove_parser.add_argument_group("Options"))
    _add_dev(remove_parser, "Remove from [dev-dependencies]")
    _add_locked(
        remove_parser.add_argument_group("Manifest Options"),
        default=argparse.SUPPRESS,
    )

    build_parser = command(
        "build", "[OPTIONS]", "Build the package and its dependencies"
    )
    _add_options(build_parser, has_timings=True)

    run_parser = command(
        "run",
        "[OPTIONS] [ARGS]...",
        "Build the package and run its binary",
    )
    program_args = run_parser.add_argument_group("Arguments").add_argument(
        "program_args",
        metavar="[ARGS]...",
        # The first one and whatever follows it, options included.
        nargs=argparse.PARSER,
        help="The arguments of the program",
    )
    program_args.required = False
    _add_options(
        run_parser,
        target=("--bin", "The binary to run, when the package has several"),
    )

    test_parser = command(
        "test",
        "[OPTIONS] [FILTER] [-- [ARGS]...]",
        "Build the package and run its tests",
    )
    arguments = test_parser.add_argument_group("Arguments")
    arguments.add_argument(
        "filter",
        metavar="[FILTER]",
        nargs="?",
        help="A part of the names of the tests to run, or a GoogleTest filter",
    )
    # Only the help needs it, as in `bench`.
    test_args = arguments.add_argument(
        "test_args",
        metavar="[ARGS]...",
        nargs=argparse.SUPPRESS,
        help="The arguments of each test binary",
    )
    test_args.required = False
    _add_options(
        test_parser,
        target=("--test", "Test only the specified integration test"),
        has_lib=True,
    )
    bench_parser = command(
        "bench",
        "[OPTIONS] [-- [ARGS]...]",
        "Build the benchmarks in release and run them",
    )
    # Only the help needs it: nothing but what follows `--` is for them.
    bench_args = bench_parser.add_argument_group("Arguments").add_argument(
        "bench_args",
        metavar="[ARGS]...",
        nargs=argparse.SUPPRESS,
        help="The arguments of each benchmark",
    )
    bench_args.required = False
    options = bench_parser.add_argument_group("Options")
    _add_verbose(options, default=argparse.SUPPRESS)
    _add_help(options)
    bench_parser.add_argument_group("Target Selection").add_argument(
        "--bench",
        metavar="<NAME>",
        action="append",
        default=[],
        help="Benchmark only the specified benchmark",
    )
    _add_locked(
        bench_parser.add_argument_group("Manifest Options"),
        default=argparse.SUPPRESS,
    )

    clean_parser = command(
        "clean", "[OPTIONS]", "Delete the build directory of the package"
    )
    _add_help(clean_parser.add_argument_group("Options"))

    cache_parser = command(
        "cache",
        "[OPTIONS]",
        "Show the space that cloned and built dependencies take",
    )
    options = cache_parser.add_argument_group("Options")
    options.add_argument(
        "--prune",
        metavar="<AGE>",
        type=_age,
        help="Delete what was not used for this long, such as 12h, 30d or 4w",
    )
    _add_help(options)
    return parser, dict(subparsers.choices)


def _age(text: str) -> int:
    """Returns the seconds of an age that the user gives, such as `30d`.

    Raises:
        argparse.ArgumentTypeError: It is not an age.
    """
    age = re.fullmatch(rf"([0-9]{{1,9}})([{''.join(_UNITS)}])", text)
    if age is None:
        raise argparse.ArgumentTypeError(
            f"'{text}' is not a whole number of hours, days or weeks, such as "
            "12h, 30d or 4w"
        )
    return int(age[1]) * _UNITS[age[2]]


def _add_options(
    parser: usage.Parser,
    target: tuple[str, str] | None = None,
    has_lib: bool = False,
    has_timings: bool = False,
) -> None:
    """Adds the options of a command that builds the package.

    Args:
        parser: The parser of the command.
        target: The option that chooses what to run by its name, and the help
            of the option, if the command has one. Its value is the list of
            the names that the user gives.
        has_lib: Whether the command can choose the unit tests too.
        has_timings: Whether the command can report the time of the build.
    """
    options = parser.add_argument_group("Options")
    # Without a default, these two leave alone what came before the command.
    _add_verbose(options, default=argparse.SUPPRESS)
    _add_help(options)
    if target:
        option, text = target
        selection = parser.add_argument_group("Target Selection")
        if has_lib:
            selection.add_argument(
                "--lib",
                action="store_true",
                help="Test only this package's library",
            )
        selection.add_argument(
            option, metavar="<NAME>", action="append", default=[], help=text
        )
    options = parser.add_argument_group("Compilation Options")
    options.add_argument(
        "-r",
        "--release",
        dest="profile",
        action="store_const",
        const=profiles.Profile.RELEASE,
        default=profiles.Profile.DEBUG,
        help="Build in the release profile, with optimizations",
    )
    if has_timings:
        options.add_argument(
            "--timings",
            action="store_true",
            help="Output a build timing report at the end of the build",
        )
    _add_locked(
        parser.add_argument_group("Manifest Options"), default=argparse.SUPPRESS
    )


def _add_dev(parser: usage.Parser, text: str) -> None:
    """Adds `--dev`, which chooses a table of the manifest, with its help."""
    parser.add_argument_group("Section").add_argument(
        "--dev", action="store_true", help=text
    )


def _add_verbose(
    group: argparse._ArgumentGroup,
    default: bool | str,
    text: str = "Show the commands of the build and all that they print",
) -> None:
    """Adds `--verbose`, with its value when it is not given, and its help."""
    group.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=default,
        help=text,
    )


def _add_locked(group: argparse._ArgumentGroup, default: bool | str) -> None:
    """Adds `--locked`, with its value when it is not given."""
    group.add_argument(
        "--locked",
        action="store_true",
        default=default,
        help="Assert that `sacrist.lock` will remain unchanged",
    )


def _add_help(group: argparse._ArgumentGroup) -> None:
    """Adds `--help`, which comes last among the options."""
    group.add_argument("-h", "--help", action="help", help="Print help")


if __name__ == "__main__":
    sys.exit(main())
