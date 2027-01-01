"""The report of `sacrist build --timings`, which says where the time goes."""

from collections.abc import Iterable, Iterator, Mapping, Sequence
import contextlib
import dataclasses
import datetime
import enum
import html
import json
import math
import os
import pathlib
import shutil
import subprocess
import time

# Has Clang write what it spent its time on, beside each object.
COMPILER_FLAG = "-ftime-trace"

# The last report, which also has a name of its own.
_LATEST = "sacrist-timing.html"

# How many headers and templates the report lists.
_LISTED = 50

# The seconds between two ticks of the timeline are one of these, times a power
# of ten.
_TICKS = (1, 2, 5, 10)


class Kind(enum.Enum):
    """What a step of a build does, as the report names it."""

    DEPENDENCY = "Dependency"
    SETUP = "Setup"
    COMPILE = "Compile"
    LINK = "Link"


@dataclasses.dataclass(frozen=True)
class _Step:
    """Something that a build did.

    Attributes:
        kind: What it does.
        name: What it is done to.
        start: When it started, in seconds from the start of the build.
        end: When it ended.
        front_end: The seconds that Clang took to read and check a source, or
            None if it did not say.
        back_end: Those that it took to optimize it and write the object.
    """

    kind: Kind
    name: str
    start: float
    end: float
    front_end: float | None = None
    back_end: float | None = None

    @property
    def time(self) -> float:
        """The seconds that it took."""
        return self.end - self.start


@dataclasses.dataclass
class _Cost:
    """What a header or a template cost in all the sources together.

    Attributes:
        time: The seconds that it took.
        sources: The sources that have it.
    """

    time: float = 0.0
    sources: set[str] = dataclasses.field(default_factory=set)


class Recording:
    """What is known of the time of a build, from its start."""

    def __init__(self, root: pathlib.Path) -> None:
        """Starts the clock.

        Args:
            root: The root of the package. What is below it is shown from it.
        """
        self._root = root
        self._clock = time.monotonic()
        self._steps: list[_Step] = []
        # The seconds that it took to have the sources of each dependency.
        self._fetched: dict[str, float] = {}
        # The seconds of each build, or None for one that was there already.
        self._built: dict[str, float | None] = {}
        self._headers: dict[str, _Cost] = {}
        self._templates: dict[str, _Cost] = {}

    @property
    def has_compiled(self) -> bool:
        """Whether a source of the package or a dependency was compiled."""
        return any(self._built.values()) or any(
            step.kind is Kind.COMPILE for step in self._steps
        )

    @property
    def _total(self) -> float:
        """The seconds until the last step ended."""
        return max(step.end for step in self._steps)

    def now(self) -> float:
        """Returns the seconds since the start of the build."""
        return time.monotonic() - self._clock

    @contextlib.contextmanager
    def step(self, kind: Kind, name: str) -> Iterator[None]:
        """Records what is done in a `with` block, unless it raises.

        Args:
            kind: What is done.
            name: What it is done to.
        """
        start = self.now()
        yield
        self._steps.append(_Step(kind, name, start, self.now()))

    @contextlib.contextmanager
    def sources(self, dependency: str) -> Iterator[None]:
        """Records a `with` block that gets the sources of a dependency.

        Args:
            dependency: The name of the dependency.
        """
        start = self.now()
        with self.step(Kind.DEPENDENCY, f"{dependency} (sources)"):
            yield
        self._fetched[dependency] = self.now() - start

    def add_dependency(self, name: str, start: float, reused: bool) -> None:
        """Records that a dependency is there, as it was or built just now.

        Args:
            name: Its name.
            start: When its build started.
            reused: Whether it was there already.
        """
        if reused:
            self._built[name] = None
            return
        step = _Step(Kind.DEPENDENCY, name, start, self.now())
        self._steps.append(step)
        self._built[name] = step.time

    def read(
        self,
        build_dir: pathlib.Path,
        start: float,
        environment: Mapping[str, str],
    ) -> None:
        """Reads what Ninja and Clang recorded of the build of the package.

        Args:
            build_dir: The build directory of CMake, where nothing was built
                before.
            start: When Ninja started.
            environment: The environment to run Ninja in.
        """
        sources = _sources(build_dir, environment)
        for output, began, ended in _ninja_log(build_dir):
            path = build_dir / output
            source = sources.get(path)
            if source is None:
                self._steps.append(
                    _Step(Kind.LINK, path.name, start + began, start + ended)
                )
                continue
            name = self._shown(source)
            phases = self._read_trace(path.with_suffix(".json"), name)
            self._steps.append(
                _Step(Kind.COMPILE, name, start + began, start + ended, *phases)
            )
        # Clang leaves out of the trace what takes next to no time, and the
        # header may have taken long in another source.
        for output, files in _included(build_dir, environment):
            source = sources.get(build_dir / output)
            if source is not None:
                for file in files:
                    header = self._shown(build_dir / file)
                    if header in self._headers:
                        self._headers[header].sources.add(self._shown(source))

    def write(
        self, directory: pathlib.Path, title: str, failed: bool
    ) -> pathlib.Path:
        """Writes the report.

        Args:
            directory: The directory to write it in.
            title: What was built.
            failed: Whether the build failed.

        Returns:
            The path of the report. A copy has the same name every time.

        Raises:
            OSError: It cannot be written.
        """
        now = datetime.datetime.now(datetime.UTC)
        page = _PAGE.format(
            title=html.escape(title),
            date=now.strftime("%Y-%m-%d %H:%M:%S UTC"),
            failure=_FAILURE if failed else "",
            tiles=self._tiles(),
            timeline=_timeline(self._steps, self._total),
            tables=self._tables(),
        )
        path = directory / now.strftime("sacrist-timing-%Y%m%dT%H%M%SZ.html")
        path.write_text(page, encoding="utf-8")
        latest = directory / _LATEST
        # It may be a link, and what that points to is not of sacrist.
        latest.unlink(missing_ok=True)
        shutil.copyfile(path, latest)
        return path

    def _shown(self, path: pathlib.Path) -> str:
        """Returns a path as the report shows it."""
        normal = pathlib.Path(os.path.normpath(path))
        if normal.is_relative_to(self._root):
            normal = normal.relative_to(self._root)
        return normal.as_posix()

    def _read_trace(
        self, trace: pathlib.Path, source: str
    ) -> tuple[float | None, float | None]:
        """Reads what Clang wrote about a source.

        Args:
            trace: The file that it wrote.
            source: The source, as the report shows it.

        Returns:
            The seconds of the front end and of the back end.
        """
        try:
            events = json.loads(trace.read_bytes())["traceEvents"]
        except (OSError, ValueError, KeyError):
            return None, None
        phases = {"Total Frontend": 0.0, "Total Backend": 0.0}
        headers: list[tuple[str, int, int]] = []
        templates: list[tuple[str, int, int]] = []
        opened: list[tuple[str, int]] = []
        for event in events:
            name, start = event["name"], event.get("ts", 0)
            if name in phases:
                phases[name] = event["dur"] / 1e6
            elif name == "Source" and event["ph"] == "b":
                opened.append((event["args"]["detail"], start))
            elif name == "Source" and event["ph"] == "e":
                file, began = opened.pop()
                path = self._shown(trace.parent / file)
                headers.append((path, began, start))
            elif name in ("InstantiateClass", "InstantiateFunction"):
                detail = event["args"]["detail"]
                templates.append((detail, start, start + event["dur"]))
        _add(self._headers, headers, source)
        _add(self._templates, templates, source)
        return phases["Total Frontend"], phases["Total Backend"]

    def _tiles(self) -> str:
        """Returns the numbers that sum the build up."""
        kinds = [step.kind for step in self._steps]
        compiled = [step for step in self._steps if step.kind is Kind.COMPILE]
        tiles = [
            ("Total time", _seconds(self._total)),
            ("Sources compiled", str(kinds.count(Kind.COMPILE))),
            (
                "Time of all the sources",
                _seconds(sum(step.time for step in compiled)),
            ),
            ("Most at once", str(len(_lanes(self._steps)))),
        ]
        return "".join(
            f"<div><span>{name}</span><strong>{value}</strong></div>\n"
            for name, value in tiles
        )

    def _tables(self) -> str:
        """Returns the tables of the report, without those that are empty."""
        dependencies = _table(
            "dependencies",
            "Dependencies",
            "The sources are cloned and checked out, unless they are there. "
            "A build is for every project, and stays in the cache.",
            ("Dependency", "Sources", "Build"),
            [
                (
                    name,
                    _seconds(self._fetched[name]),
                    "from the cache" if built is None else _seconds(built),
                )
                for name, built in self._built.items()
            ],
        )
        files = _table(
            "files",
            "Sources and links",
            "The front end of Clang reads a source and its headers, checks "
            "them and instantiates the templates. The back end optimizes the "
            "code and writes the object.",
            ("File", "Kind", "Time", "Front end", "Back end", "Start"),
            [
                (
                    step.name,
                    step.kind.value,
                    _seconds(step.time),
                    _seconds(step.front_end),
                    _seconds(step.back_end),
                    _seconds(step.start),
                )
                for step in sorted(self._steps, key=lambda step: -step.time)
                if step.kind in (Kind.COMPILE, Kind.LINK)
            ],
        )
        headers = _costs_table(
            "Header",
            "The time of a header has that of the headers that it includes, "
            "in all the sources together.",
            self._headers,
        )
        templates = _costs_table(
            "Template",
            "The time of a template has that of the templates that it "
            "instantiates, in all the sources together. A source where it "
            "took less than half a millisecond does not count.",
            self._templates,
        )
        return dependencies + files + headers + templates


def _sources(
    build_dir: pathlib.Path, environment: Mapping[str, str]
) -> dict[pathlib.Path, pathlib.Path]:
    """Returns the source of each object that a build makes.

    Args:
        build_dir: The build directory of CMake.
        environment: The environment to run Ninja in.
    """
    file = build_dir / "compile_commands.json"
    # CMake does not write it for a package with nothing to compile.
    if not file.is_file():
        return {}
    # An old CMake does not write the objects there. Ninja knows them, but not
    # which of its commands compile.
    commands = json.loads(file.read_text(encoding="utf-8"))
    sources = {build_dir / command["file"] for command in commands}
    edges = json.loads(
        subprocess.run(
            ["ninja", "-t", "compdb"],
            check=True,
            cwd=build_dir,
            env=environment,
            capture_output=True,
            encoding="utf-8",
        ).stdout
    )
    return {
        build_dir / edge["output"]: build_dir / edge["file"]
        for edge in edges
        if build_dir / edge["file"] in sources
    }


def _ninja_log(build_dir: pathlib.Path) -> Iterator[tuple[str, float, float]]:
    """Reads what Ninja built, from the record that it keeps.

    Args:
        build_dir: The directory that Ninja built in.

    Yields:
        The first output of each command that did not fail, and the seconds
        from the start of Ninja to the start and the end of the command.
    """
    try:
        log = (build_dir / ".ninja_log").read_text(encoding="utf-8")
    except FileNotFoundError:
        return
    seen = set()
    for line in log.splitlines():
        if line.startswith("#"):
            continue
        start, end, _, output, command = line.split("\t")
        # A command with several outputs has a line for each.
        if (start, end, command) not in seen:
            seen.add((start, end, command))
            yield output, int(start) / 1000, int(end) / 1000


def _included(
    build_dir: pathlib.Path, environment: Mapping[str, str]
) -> Iterator[tuple[str, list[str]]]:
    """Asks Ninja for the files that each object was compiled from.

    Args:
        build_dir: The directory that Ninja built in.
        environment: The environment to run Ninja in.

    Yields:
        Each object and its files.
    """
    listed = subprocess.run(
        ["ninja", "-C", build_dir, "-t", "deps"],
        check=False,
        env=environment,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    ).stdout
    for block in listed.split("\n\n"):
        # Ninja may say first which directory it is in.
        lines = [
            line
            for line in block.splitlines()
            if not line.startswith("ninja: ")
        ]
        if lines:
            output, _, _ = lines[0].rpartition(": #deps ")
            yield output, [line.strip() for line in lines[1:]]


def _add(
    costs: dict[str, _Cost], events: list[tuple[str, int, int]], source: str
) -> None:
    """Adds what a source spent to the costs of all of them.

    Args:
        costs: The cost of each header or of each template.
        events: The name, the start and the end of each time that Clang was
            busy with one, in microseconds.
        source: The source.
    """
    ends: dict[str, int] = {}
    for name, start, end in sorted(events, key=lambda event: event[1:]):
        cost = costs.setdefault(name, _Cost())
        cost.sources.add(source)
        # One that is inside another of the same name, such as an overload, is
        # in the time of that one.
        if end > ends.get(name, 0):
            cost.time += (end - max(start, ends.get(name, 0))) / 1e6
            ends[name] = end


def _lanes(steps: Iterable[_Step]) -> list[list[_Step]]:
    """Puts steps in as few lanes as they fit in, one after the other.

    Returns:
        The steps of each lane. There are as many lanes as steps at the same
        time, where there are the most.
    """
    lanes: list[list[_Step]] = []
    for step in sorted(steps, key=lambda step: step.start):
        for lane in lanes:
            if lane[-1].end <= step.start:
                lane.append(step)
                break
        else:
            lanes.append([step])
    return lanes


def _timeline(steps: Sequence[_Step], total: float) -> str:
    """Returns the chart of what was done when.

    Args:
        steps: What was done.
        total: The seconds that the whole build took.
    """

    def percent(seconds: float) -> str:
        return f"{100 * seconds / total:.3f}%"

    power = 10.0 ** math.floor(math.log10(total / 5))
    tick = next(power * size for size in _TICKS if power * size >= total / 5)
    ticks = "".join(
        f'<i style="left:{percent(tick * number)}">{tick * number:g} s</i>\n'
        for number in range(int(total / tick) + 1)
    )
    lanes = "".join(
        '<div class="lane">'
        + "".join(
            f'<b class="{step.kind.name.lower()}" tabindex="0" '
            f'style="left:{percent(step.start)};width:{percent(step.time)}" '
            f'data-name="{html.escape(step.name)}" '
            f'data-time="{step.kind.value}, {_seconds(step.time)}, from '
            f'{_seconds(step.start)}"></b>'
            for step in lane
        )
        + "</div>\n"
        for lane in _lanes(steps)
    )
    legend = "".join(
        f'<span><u class="{kind.name.lower()}"></u>{kind.value}</span>\n'
        for kind in Kind
        if any(step.kind is kind for step in steps)
    )
    return (
        f'<div class="legend">{legend}</div>\n'
        f'<div class="chart"><div class="ticks">{ticks}</div>\n{lanes}</div>'
    )


def _table(
    name: str,
    title: str,
    text: str,
    header: tuple[str, ...],
    rows: list[tuple[str, ...]],
) -> str:
    """Returns a section with a table, or nothing without any row.

    Args:
        name: The id of the table.
        title: The title of the section.
        text: What the reader has to know of the numbers.
        header: The names of the columns.
        rows: The cells of each row.
    """
    if not rows:
        return ""

    def row(tag: str, cells: tuple[str, ...]) -> str:
        inner = "".join(f"<{tag}>{html.escape(cell)}</{tag}>" for cell in cells)
        return f"<tr>{inner}</tr>\n"

    return (
        f"<h2>{title}</h2>\n<p>{text}</p>\n"
        f'<div class="wide"><table id="{name}">\n<thead>{row("th", header)}'
        f"</thead>\n<tbody>{''.join(row('td', cells) for cells in rows)}"
        "</tbody></table></div>\n"
    )


def _costs_table(what: str, text: str, costs: dict[str, _Cost]) -> str:
    """Returns the section with the headers or the templates that cost most.

    Args:
        what: What they are, in the singular.
        text: What the reader has to know of the numbers.
        costs: The cost of each one.
    """
    listed = sorted(costs.items(), key=lambda cost: -cost[1].time)
    if len(listed) > _LISTED:
        text = f"{text} These are the first {_LISTED} of {len(listed)}."
    return _table(
        f"{what.lower()}s",
        f"{what}s",
        text,
        (what, "Time", "Sources"),
        [
            (name, _seconds(cost.time), str(len(cost.sources)))
            for name, cost in listed[:_LISTED]
        ],
    )


def _seconds(time_taken: float | None) -> str:
    """Returns a time as the report shows it, or nothing if it has none."""
    return "" if time_taken is None else f"{time_taken:.2f} s"


_FAILURE = (
    '<p class="failure">\N{WARNING SIGN} The build failed. This is what was '
    "done until then, without what failed.</p>\n"
)

# It loads nothing: the report may be read without the network, or by somebody
# else. Without JavaScript, the timeline has neither names nor times.
_PAGE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Timing report: {title}</title>
<style>
:root {{
  color-scheme: light dark;
  --page: light-dark(#f9f9f9, #0b0b0b);
  --surface: light-dark(#ffffff, #191919);
  --ink: light-dark(#191919, #efefef);
  --quiet: light-dark(#666666, #9c9c9c);
  --grid: light-dark(#e7e7e7, #303030);
  --compile: light-dark(#257de0, #338ced);
  --link: light-dark(#f47230, #e76624);
  --dependency: light-dark(#00b894, #00a888);
  --setup: light-dark(#767676, #8a8a8a);
  --critical: #dc3c3d;
}}
body {{
  margin: 0 auto; padding: 24px 16px 64px; max-width: 1100px;
  background: var(--page); color: var(--ink);
  font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif;
}}
h1 {{ font-size: 22px; margin: 0; }}
h2 {{ font-size: 17px; margin: 36px 0 0; }}
p {{ color: var(--quiet); margin: 4px 0 12px; max-width: 75ch; }}
.failure {{
  color: var(--ink); border-left: 4px solid var(--critical);
  padding: 4px 12px; margin: 16px 0;
}}
.tiles {{ display: flex; flex-wrap: wrap; gap: 12px; margin: 20px 0; }}
.tiles div {{
  background: var(--surface); border-radius: 8px; padding: 10px 16px;
  flex: 1 1 150px;
}}
.tiles span {{ display: block; color: var(--quiet); }}
.tiles strong {{ font-size: 24px; font-weight: 600; }}
.legend {{ display: flex; gap: 16px; margin: 12px 0 8px; }}
.legend u {{
  display: inline-block; width: 10px; height: 10px; border-radius: 2px;
  margin-right: 6px;
}}
.chart {{
  position: relative; background: var(--surface); border-radius: 8px;
  padding: 28px 0 8px; overflow: hidden;
}}
.ticks i {{
  position: absolute; top: 0; bottom: 0; padding: 4px 0 0 4px;
  border-left: 1px solid var(--grid); color: var(--quiet);
  font: 12px system-ui, sans-serif; font-variant-numeric: tabular-nums;
}}
.lane {{ position: relative; height: 20px; margin-bottom: 2px; }}
.lane b {{
  position: absolute; top: 0; height: 20px; box-sizing: border-box;
  min-width: 2px; border-right: 2px solid var(--surface);
  border-radius: 3px 5px 5px 3px; color: #ffffff;
  font: 12px/20px system-ui, sans-serif; white-space: nowrap;
}}
.lane b:hover, .lane b:focus {{ filter: brightness(1.15); outline: none; }}
.lane b span {{ padding: 0 6px; }}
.compile {{ background: var(--compile); }}
.link {{ background: var(--link); }}
.dependency {{ background: var(--dependency); }}
.setup {{ background: var(--setup); }}
#tip {{
  position: fixed; pointer-events: none; background: var(--surface);
  border: 1px solid var(--grid); border-radius: 6px; padding: 6px 10px;
  max-width: 480px; overflow-wrap: anywhere;
}}
#tip span {{ display: block; color: var(--quiet); }}
.wide {{ overflow-x: auto; background: var(--surface); border-radius: 8px; }}
table {{ border-collapse: collapse; width: 100%; }}
th, td {{
  padding: 6px 12px; text-align: right; white-space: nowrap;
  border-bottom: 1px solid var(--grid); font-variant-numeric: tabular-nums;
}}
th {{ color: var(--quiet); font-weight: 500; }}
tr:last-child td {{ border-bottom: 0; }}
th:first-child, td:first-child {{
  text-align: left; white-space: normal; overflow-wrap: anywhere;
  min-width: 240px;
}}
</style>
</head>
<body>
<h1>{title}</h1>
<p>{date}</p>
{failure}<div class="tiles">
{tiles}</div>
<h2>Timeline</h2>
<p>Each row has one thing at a time, so there are as many rows as things that
ran at once. The build of a dependency counts as one.</p>
{timeline}
{tables}<div id="tip" hidden></div>
<script>
const tip = document.getElementById("tip");
const bars = document.querySelectorAll(".lane b");
function show(bar) {{
  const time = document.createElement("span");
  time.textContent = bar.dataset.time;
  tip.replaceChildren(bar.dataset.name, time);
  tip.hidden = false;
  const at = bar.getBoundingClientRect();
  const left = Math.min(at.left, innerWidth - tip.offsetWidth - 8);
  const below = at.bottom + 6;
  const fits = below + tip.offsetHeight < innerHeight;
  tip.style.left = Math.max(8, left) + "px";
  tip.style.top = (fits ? below : at.top - tip.offsetHeight - 6) + "px";
}}
function label() {{
  for (const bar of bars) {{
    const name = document.createElement("span");
    name.textContent = bar.dataset.name.split("/").pop();
    bar.replaceChildren(name);
    if (name.offsetWidth > bar.clientWidth) bar.replaceChildren();
  }}
}}
for (const bar of bars) {{
  for (const event of ["pointerenter", "focus"]) {{
    bar.addEventListener(event, () => show(bar));
  }}
  for (const event of ["pointerleave", "blur"]) {{
    bar.addEventListener(event, () => {{ tip.hidden = true; }});
  }}
}}
label();
addEventListener("resize", label);
</script>
</body>
</html>
"""
