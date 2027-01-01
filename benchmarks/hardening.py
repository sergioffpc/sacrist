"""Measures what the hardening of the strict preset costs at run time.

Builds `hardening.cpp` with and without the preset, runs the variants in
turns, and prints a table for `docs/design.md`:

    uv run python benchmarks/hardening.py [--rounds 15] [--cpu 5]
"""

import argparse
import math
import os
import pathlib
import statistics
import subprocess
import sys
import tempfile

_SOURCE = pathlib.Path(__file__).with_name("hardening.cpp")

# The hardening modes, in the order that a table has them.
_MODES = ("none", "fast", "extensive", "debug")

# Those measured in each profile, against a build without the preset, which
# goes by None in place of a mode.
_VARIANTS = {"debug": ("none", "debug"), "release": _MODES}


def _build(
    root: pathlib.Path, stdlib: str, profile: str, mode: str | None
) -> pathlib.Path:
    """Builds the benchmark as a package.

    Args:
        root: An empty directory for the package.
        stdlib: The standard library.
        profile: The profile.
        mode: The hardening mode, or None for no preset.

    Returns:
        The path of the program.
    """
    manifest = (
        '[package]\nname = "benchmark"\nedition = "2027"\ncxx = 20\n'
        f'stdlib = "{stdlib}"\n'
    )
    if mode:
        manifest += (
            '\n[lints]\npreset = "strict"\n'
            f'\n[profile.{profile}]\nhardening = "{mode}"\n'
        )
    (root / "src").mkdir(parents=True)
    (root / "sacrist.toml").write_text(manifest, encoding="utf-8")
    (root / "src" / "main.cpp").write_bytes(_SOURCE.read_bytes())
    options = ["--release"] if profile == "release" else []
    subprocess.run(
        [sys.executable, "-m", "sacrist", "build", *options],
        cwd=root,
        check=True,
        capture_output=True,
    )
    return root / "build" / profile / "benchmark"


def _times(program: pathlib.Path) -> dict[str, float]:
    """Runs a program that times its parts.

    Returns:
        The seconds that each part took, by its name.
    """
    ran = subprocess.run([program], check=True, capture_output=True, text=True)
    return {
        line.split()[0]: float(line.split()[1])
        for line in ran.stdout.splitlines()
    }


def _show(ratios: list[float]) -> str:
    """Returns the median of some ratios and the middle half of them."""
    low, middle, high = statistics.quantiles(ratios, n=4, method="inclusive")
    return f"{middle:.2f} ({low:.2f}-{high:.2f})"


def _mean(times: dict[str, float], base: dict[str, float]) -> dict[str, float]:
    """Compares the times of a variant with those of the same round.

    Args:
        times: The seconds that each part took.
        base: Those of the build without the preset.

    Returns:
        The ratio of each part, and their geometric mean as `all`.
    """
    ratios = {part: times[part] / seconds for part, seconds in base.items()}
    ratios["all"] = math.prod(ratios.values()) ** (1 / len(ratios))
    return ratios


def _run_in_turns(
    programs: dict[str | None, pathlib.Path], rounds: int
) -> list[dict[str | None, dict[str, float]]]:
    """Runs every variant once in each round.

    Args:
        programs: The program of each variant.
        rounds: How many rounds to run.

    Returns:
        The times of each variant, for each round.
    """
    modes = list(programs)
    measured = []
    for round_ in range(rounds):
        # Each round starts with another variant.
        first = round_ % len(modes)
        measured.append(
            {
                mode: _times(programs[mode])
                for mode in (*modes[first:], *modes[:first])
            }
        )
    return measured


def _print_table(measured: list[dict[str | None, dict[str, float]]]) -> None:
    """Prints what `_run_in_turns` returns as a table in Markdown."""
    modes = [mode for mode in _MODES if mode in measured[0]]
    ratios = {
        mode: [_mean(times[mode], times[None]) for times in measured]
        for mode in modes
    }
    titles = " | ".join(f'`"{mode}"`' for mode in modes)
    print(f"| Part | Without the preset | {titles} |")
    print("| --- " * (len(modes) + 2) + "|")
    for part in ratios[modes[0]][0]:
        base = ""
        if part != "all":
            seconds = statistics.median(t[None][part] for t in measured)
            base = f"{seconds:.3f} s"
        cells = " | ".join(
            _show([ratio[part] for ratio in ratios[mode]]) for mode in modes
        )
        print(f"| {part} | {base} | {cells} |")


def main() -> None:
    """Measures every variant and prints the tables."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=15)
    parser.add_argument("--cpu", type=int, help="the CPU to run on")
    args = parser.parse_args()
    if args.cpu is not None:
        os.sched_setaffinity(0, {args.cpu})

    with tempfile.TemporaryDirectory() as directory:
        for profile, modes in _VARIANTS.items():
            for stdlib in ("libc++", "libstdc++"):
                root = pathlib.Path(directory, profile, stdlib)
                programs = {
                    mode: _build(root / str(mode), stdlib, profile, mode)
                    for mode in (None, *modes)
                }
                print(f"\n{profile}, {stdlib}\n")
                _print_table(_run_in_turns(programs, args.rounds))
                sys.stdout.flush()


if __name__ == "__main__":
    main()
