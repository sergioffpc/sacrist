"""End-to-end tests of `sacrist cache`, which shows and prunes the cache.

Each test has a cache of its own: see `conftest.py`. The cache is filled by the
build of a library in a local repository.
"""

import fcntl
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import time

import helpers
import pytest

_TAG = 'greet = { git = "../greet", tag = "v1" }'

_DAY = 24 * 60 * 60

# What makes a deletion fail, for `helpers.deletion_that`.
_FAIL = "errno = EACCES; return -1;"

_UNITS = {"B": 1, "KiB": 1 << 10, "MiB": 1 << 20, "GiB": 1 << 30}


def _built_package(
    tmp_path: pathlib.Path, preset: str = "default"
) -> pathlib.Path:
    """Creates a package with a dependency and builds both.

    Returns:
        The root of the package.
    """
    helpers.greet(tmp_path)
    package = helpers.new_package(tmp_path, _TAG, preset=preset)
    assert helpers.run(package) == "one\n"
    return package


def _entry(kind: str) -> pathlib.Path:
    """Returns the only entry of the clones, "git", or of the builds."""
    (entry,) = (helpers.home() / kind).iterdir()
    return entry


def _disk_usage(*paths: pathlib.Path) -> list[int]:
    """Returns what du counts for each path, in bytes.

    It counts a file once, with the first path that has it.
    """
    finished = subprocess.run(
        ["du", "--summarize", "--block-size=1", *paths],
        check=True,
        capture_output=True,
        text=True,
    )
    return [int(line.split()[0]) for line in finished.stdout.splitlines()]


def _bytes(text: str) -> float:
    """Returns the bytes of a size such as `4.5MiB`."""
    size = re.fullmatch(r"([0-9.]+)([KMG]?i?B)", text)
    assert size is not None, text
    return float(size[1]) * _UNITS[size[2]]


def _cache(cwd: pathlib.Path, *options: str) -> str:
    """Runs `sacrist cache`, which must work.

    Returns:
        What stdout got, or stderr when there are options.
    """
    finished = helpers.sacrist("cache", *options, cwd=cwd)
    assert finished.returncode == 0, finished.stderr
    shown, other = finished.stdout, finished.stderr
    if options:
        shown, other = other, shown
    assert other == ""
    return shown


def test_cache_shows_the_space_of_the_clones_and_of_the_builds(
    tmp_path: pathlib.Path,
) -> None:
    package = _built_package(tmp_path)
    released = helpers.sacrist("build", "--release", cwd=package)
    assert released.returncode == 0, released.stderr
    clone = _entry("git")
    builds = [*(helpers.home() / "build").iterdir()]
    # The history of the sources is the same files in both.
    clones_size, *build_sizes = _disk_usage(clone, *builds)
    assert sum(build_sizes) < sum(_disk_usage(build)[0] for build in builds)

    shown = re.fullmatch(
        rf"{re.escape(str(helpers.home()))}:\n"
        r"  1 clone   (\S+)\n"
        r"  2 builds  (\S+)\n"
        r"  total     (\S+)\n",
        _cache(tmp_path),
    )

    assert shown is not None
    expected = (clones_size, sum(build_sizes), clones_size + sum(build_sizes))
    for text, size in zip(shown.groups(), expected, strict=True):
        assert _bytes(text) == pytest.approx(size, abs=0.06 * (1 << 20))


def test_what_hardens_a_library_counts_and_goes_with_its_build(
    tmp_path: pathlib.Path,
) -> None:
    _built_package(tmp_path, "strict")
    before = _cache(tmp_path)
    # The files of sacrist there are too small to show.
    data = _entry("build") / "hardening" / "data"
    data.write_bytes(os.urandom(4 << 20))

    sizes = [_bytes(shown.split()[-1]) for shown in (before, _cache(tmp_path))]
    assert sizes[1] - sizes[0] == pytest.approx(4 << 20, abs=0.2 * (1 << 20))

    _cache(tmp_path, "--prune", "0d")

    assert not list((helpers.home() / "build").iterdir())


@pytest.mark.parametrize("options", [[], ["--prune", "0d"]])
def test_a_home_that_does_not_exist_is_an_empty_cache(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("SACRIST_HOME", "home")

    shown = _cache(tmp_path, *options)

    assert shown == (
        "removed 0 clones and 0 builds\n"
        if options
        else f"{home}:\n  0 clones  0B\n  0 builds  0B\n  total     0B\n"
    )
    assert not home.exists()


def _set_last_use(entry: pathlib.Path, age: float) -> None:
    """Makes an entry one that was last used some time ago, in seconds."""
    moment = time.time() - age
    os.utime(entry / "lock", (moment, moment))


def _set_last_change(root: pathlib.Path, age: float) -> None:
    """Makes everything in a directory as old as some time, in seconds."""
    moment = time.time() - age
    for path in (root, *root.rglob("*")):
        os.utime(path, (moment, moment), follow_symlinks=False)


def _forget_locks(entry: pathlib.Path) -> None:
    """Makes an entry one of a version of sacrist that had no locks."""
    for name in ("lock", "change.lock", "complete"):
        (entry / name).unlink(missing_ok=True)


def _all_files(root: pathlib.Path) -> set[pathlib.Path]:
    """Returns everything below a directory."""
    return set(root.rglob("*"))


def test_prune_deletes_what_was_not_used_for_that_long(
    tmp_path: pathlib.Path,
) -> None:
    package = _built_package(tmp_path)
    debug = _entry("build")
    released = helpers.sacrist("build", "--release", cwd=package)
    assert released.returncode == 0, released.stderr
    for kind in ("git", "build"):
        for entry in (helpers.home() / kind).iterdir():
            _set_last_use(entry, 29 * _DAY)
    _set_last_use(debug, 31 * _DAY)
    ccache = _all_files(pathlib.Path(os.environ["CCACHE_DIR"]).parent)
    others = _all_files(helpers.home()) - {debug, *debug.rglob("*")}
    (before,) = _disk_usage(helpers.home())

    pruned = _cache(tmp_path, "--prune", "30d")

    removed = re.fullmatch(
        r"removed 0 clones and 1 build, (\S+) total\n", pruned
    )
    assert removed is not None, pruned
    (after,) = _disk_usage(helpers.home())
    assert _bytes(removed[1]) == pytest.approx(before - after, rel=0.06)
    assert _all_files(helpers.home()) == others
    assert _all_files(pathlib.Path(os.environ["CCACHE_DIR"]).parent) == ccache

    # What was deleted is built again, and what was not is used.
    again = helpers.sacrist("build", cwd=package)
    assert again.stderr.startswith("building greet\n")
    again = helpers.sacrist("build", "--release", cwd=package)
    assert again.stderr == "ninja: no work to do.\n"


def test_prune_counts_as_freed_only_what_the_disk_gets_back(
    tmp_path: pathlib.Path,
) -> None:
    helpers.commit(tmp_path / "greet", {"data": os.urandom(1 << 20).hex()})
    _built_package(tmp_path)
    _set_last_use(_entry("git"), 31 * _DAY)
    (size,) = _disk_usage(_entry("git"))
    (before,) = _disk_usage(helpers.home())

    pruned = _cache(tmp_path, "--prune", "30d")

    removed = re.fullmatch(
        r"removed 1 clone and 0 builds, (\S+) total\n", pruned
    )
    assert removed is not None, pruned
    (after,) = _disk_usage(helpers.home())
    # The build still has the history.
    assert before - after < size - (1 << 20)
    assert _bytes(removed[1]) == pytest.approx(before - after, rel=0.06)


def test_a_project_builds_after_all_was_deleted(tmp_path: pathlib.Path) -> None:
    package = _built_package(tmp_path)

    pruned = _cache(tmp_path, "--prune", "0d")

    assert pruned.startswith("removed 1 clone and 1 build, ")
    for kind in ("git", "build"):
        assert not list((helpers.home() / kind).iterdir())
    assert helpers.run(package) == "one\n"


@pytest.mark.parametrize(
    ("age", "option", "is_deleted"),
    [
        (_DAY - 600, "24h", False),
        (_DAY + 600, "24h", True),
        (_DAY - 600, "1d", False),
        (_DAY + 600, "1d", True),
        (7 * _DAY - 600, "1w", False),
        (7 * _DAY + 600, "1w", True),
        # By another clock, it is used tomorrow.
        (-_DAY, "1h", False),
        (-_DAY, "0h", True),
    ],
)
def test_the_units_of_an_age(
    tmp_path: pathlib.Path, age: int, option: str, is_deleted: bool
) -> None:
    entry = helpers.home() / "build" / "greet-0123456789abcdef"
    helpers.write(entry, "lock", "")
    _set_last_use(entry, age)

    _cache(tmp_path, f"--prune={option}")

    assert entry.exists() == (not is_deleted)


@pytest.mark.parametrize(
    "age", ["", "30", "d", "30m", "30D", "1.5d", "-1d", "30 d", "30d12h", "٣d"]
)
def test_what_is_not_an_age_is_refused(
    tmp_path: pathlib.Path, age: str
) -> None:
    refused = helpers.sacrist("cache", f"--prune={age}", cwd=tmp_path)

    assert refused.returncode == 2
    assert refused.stderr == (
        f"error: argument --prune: '{age}' is not a whole number of hours, "
        "days or weeks, such as 12h, 30d or 4w\n\n"
        "Usage: sacrist cache [OPTIONS]\n\n"
        "For more information, try '--help'.\n"
    )


def test_prune_leaves_alone_what_a_running_build_uses(
    tmp_path: pathlib.Path,
) -> None:
    started, gate = tmp_path / "started", tmp_path / "gate"
    wait = helpers.script(
        tmp_path / "wait",
        f'touch "{started}"\n'
        "for _ in $(seq 3000); do\n"
        f'  [ -e "{gate}" ] && exit 0\n'
        "  sleep 0.02\n"
        "done\n"
        "exit 1",
    )
    greet = helpers.greet(tmp_path)
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": f"execute_process(COMMAND {wait})\n"
            + helpers.GREET_CMAKELISTS
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG)

    with subprocess.Popen(
        [sys.executable, "-m", "sacrist", "run"],
        cwd=package,
        stdout=subprocess.PIPE,
        text=True,
    ) as build:
        try:
            deadline = time.monotonic() + 60
            while not started.exists():
                assert build.poll() is None
                assert time.monotonic() < deadline
                time.sleep(0.02)
            clone, built = _entry("git"), _entry("build")
            for entry in (clone, built):
                _set_last_use(entry, 31 * _DAY)

            pruned = _cache(tmp_path, "--prune", "30d")

            assert pruned == (
                f"keeping the clone {clone.name}, which is in use\n"
                f"keeping the build {built.name}, which is in use\n"
                "removed 0 clones and 0 builds\n"
            )
        finally:
            gate.touch()
        printed, _ = build.communicate(timeout=60)
    assert printed == "one\n"


def test_prune_leaves_alone_what_a_killed_sacrist_left_running(
    tmp_path: pathlib.Path,
) -> None:
    _built_package(tmp_path)
    entry = _entry("build")
    before = _all_files(entry)

    # As a compiler does when the sacrist that started it is killed.
    with (entry / "change.lock").open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pruned = _cache(tmp_path, "--prune", "0d")

    assert pruned.startswith(
        f"keeping the build {entry.name}, which is in use\n"
        "removed 1 clone and 0 builds, "
    )
    assert _all_files(entry) == before


@pytest.mark.parametrize("kind", ["git", "build"])
def test_a_deletion_that_was_interrupted_leaves_nothing_that_is_used(
    tmp_path: pathlib.Path, kind: str
) -> None:
    package = _built_package(tmp_path)
    entry = _entry(kind)
    _set_last_use(entry, 31 * _DAY)
    if kind == "git":
        lock = (package / "sacrist.lock").read_text(encoding="utf-8")
        commit = re.search(r'commit = "(\w+)"', lock)
        assert commit is not None
        directory = entry / commit[1]
    else:
        directory = entry / "build"
    helpers.write(directory, "many/stuck", "")

    killed = helpers.sacrist(
        *("cache", "--prune", "30d"),
        cwd=tmp_path,
        env=helpers.deletion_that(tmp_path, "raise(SIGKILL);"),
    )

    assert killed.returncode == -signal.SIGKILL
    assert (entry / "lock").exists()
    assert list(entry.rglob("many/stuck"))
    assert not directory.exists()
    built = helpers.sacrist("build", cwd=package)
    assert built.returncode == 0, built.stderr
    # The sources are checked out again, without a word.
    assert built.stderr.startswith("building greet\n") == (kind == "build")
    assert directory.is_dir()
    assert not (directory / "many").exists()

    # What is left of it goes at its own age, from an entry that is used.
    for leftover in entry.glob(".*"):
        _set_last_change(leftover, 31 * _DAY)
    _cache(tmp_path, "--prune", "30d")
    assert not list(entry.rglob("many"))
    assert helpers.sacrist("build", cwd=package).stderr == (
        "ninja: no work to do.\n"
    )


def test_leftovers_go_from_an_entry_that_is_used(
    tmp_path: pathlib.Path,
) -> None:
    package = _built_package(tmp_path)
    clone = _entry("git")
    old, new = clone / ".repository.old", clone / ".repository.new"
    for leftover in (old, new):
        helpers.write(leftover, "objects/pack", "x" * 100_000)
    _set_last_change(old, 31 * _DAY)
    used = (clone / "lock").stat().st_mtime

    # Not while another sacrist fetches.
    with (clone / "change.lock").open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _cache(tmp_path, "--prune", "30d")
        assert old.exists()

    pruned = _cache(tmp_path, "--prune", "30d")

    assert re.fullmatch(
        r"removed 0 clones and 0 builds, and the leftovers in 1 more, "
        r"\S+KiB total\n",
        pruned,
    )
    assert not old.exists()
    assert new.exists()
    # That is not a use of the clone.
    assert (clone / "lock").stat().st_mtime == used
    assert helpers.run(package) == "one\n"


@pytest.mark.parametrize("kind", ["git", "build"])
def test_an_entry_from_before_the_locks_is_as_old_as_its_last_change(
    tmp_path: pathlib.Path, kind: str
) -> None:
    package = _built_package(tmp_path)
    entry = _entry(kind)
    _forget_locks(entry)
    _set_last_change(entry, 31 * _DAY)
    (file, *_) = (path for path in entry.rglob("*.cpp"))
    moment = time.time() - 29 * _DAY
    os.utime(file, (moment, moment))
    before = _all_files(entry)

    assert _cache(tmp_path, "--prune", "30d") == (
        "removed 0 clones and 0 builds\n"
    )
    # Nothing that would make it a newer one.
    assert _all_files(entry) == before

    assert _cache(tmp_path, "--prune", "4w").startswith("removed ")
    assert not entry.exists()
    assert helpers.run(package) == "one\n"


def test_prune_deletes_what_is_read_only_and_follows_no_link(
    tmp_path: pathlib.Path,
) -> None:
    _built_package(tmp_path)
    outside = tmp_path / "outside"
    helpers.write(outside, "kept", "")
    outside.chmod(0o555)
    entry = _entry("build")
    (entry / "source" / "link").symlink_to(outside)
    (entry / "link").symlink_to(outside)
    (entry / "source").chmod(0o555)
    (helpers.home() / "build" / "link-0123456789abcdef").symlink_to(outside)

    _cache(tmp_path, "--prune", "0d")

    assert not entry.exists()
    assert (outside / "kept").is_file()
    assert outside.stat().st_mode & 0o777 == 0o555


def test_what_is_not_of_the_cache_is_left_alone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for path in ("build/debug/hello", "git/notes/one", "git/file", "other/one"):
        helpers.write(tmp_path, path, "x")
    monkeypatch.setenv("SACRIST_HOME", ".")
    before = _all_files(tmp_path)

    shown = _cache(tmp_path)
    pruned = _cache(tmp_path, "--prune", "0d")

    assert "  0 clones  0B\n  0 builds  0B\n" in shown
    assert pruned == "removed 0 clones and 0 builds\n"
    assert _all_files(tmp_path) == before


def test_an_entry_that_cannot_be_deleted_does_not_keep_the_others(
    tmp_path: pathlib.Path,
) -> None:
    builds = helpers.home() / "build"
    for name in ("a", "b", "c"):
        entry = builds / f"{name}-0123456789abcdef"
        helpers.write(entry, "lock", "")
        helpers.write(entry, "install/stuck" if name == "b" else "one", "x")

    pruned = helpers.sacrist(
        *("cache", "--prune", "0d"),
        cwd=tmp_path,
        env=helpers.deletion_that(tmp_path, _FAIL),
    )

    assert pruned.returncode == 1
    warning, removed, error = pruned.stderr.splitlines()
    assert warning.startswith(
        f"warning: could not delete {builds}/b-0123456789abcdef: "
    )
    assert removed.startswith("removed 0 clones and 2 builds, ")
    assert error == "error: some of the cache could not be deleted"
    assert [path.name[0] for path in builds.iterdir()] == ["b"]


@pytest.mark.parametrize("action", ["raise(SIGKILL);", _FAIL])
def test_a_library_is_built_again_over_what_a_deletion_left(
    tmp_path: pathlib.Path, action: str
) -> None:
    greet = helpers.greet(tmp_path)
    read_only = "${CMAKE_INSTALL_PREFIX}/ro"
    helpers.commit(
        greet,
        {
            "CMakeLists.txt": helpers.GREET_CMAKELISTS
            + f'install(CODE "file(WRITE {read_only}/sub/f one)")\n'
            + 'install(CODE "execute_process(COMMAND\n'
            + f'  chmod 555 {read_only}/sub {read_only})")\n'
        },
    )
    helpers.git(greet, "tag", "--force", "v1")
    package = helpers.new_package(tmp_path, _TAG)
    assert helpers.run(package) == "one\n"
    entry = _entry("build")
    helpers.write(entry, "build/stuck", "")
    helpers.write(entry, "file", "")
    environment = helpers.deletion_that(tmp_path, action)

    pruned = helpers.sacrist(
        *("cache", "--prune", "0d"), cwd=tmp_path, env=environment
    )

    assert pruned.returncode != 0
    assert not (entry / "complete").exists()
    assert (entry / "install" / "ro" / "sub" / "f").is_file()
    # What still cannot be deleted is in the way of nothing.
    built = helpers.sacrist(
        "build", cwd=package, env=environment if action == _FAIL else None
    )
    assert built.returncode == 0, built.stderr
    assert "building greet\n" in built.stderr
    assert not (entry / "file").exists()
    assert helpers.run(package) == "one\n"


def test_an_entry_whose_directory_stays_is_not_reported_as_removed(
    tmp_path: pathlib.Path,
) -> None:
    entry = helpers.home() / "build" / "greet-0123456789abcdef"
    helpers.write(entry, "lock", "")

    pruned = helpers.sacrist(
        *("cache", "--prune", "0d"),
        cwd=tmp_path,
        env=helpers.deletion_that(tmp_path, _FAIL, entry.name),
    )

    assert pruned.returncode == 1
    assert pruned.stderr.startswith(f"warning: could not delete {entry}: ")
    assert "removed 0 clones and 0 builds" in pruned.stderr


def test_what_was_freed_before_a_failure_counts(
    tmp_path: pathlib.Path,
) -> None:
    entry = helpers.home() / "build" / "greet-0123456789abcdef"
    for path in ("lock", "build/many", "install/many", "install/stuck"):
        helpers.write(entry, path, "x" * (1 << 20))
    helpers.write(entry, "source/many", "x" * (1 << 20))
    (before,) = _disk_usage(helpers.home())

    pruned = helpers.sacrist(
        *("cache", "--prune", "0d"),
        cwd=tmp_path,
        env=helpers.deletion_that(tmp_path, _FAIL),
    )

    assert pruned.returncode == 1
    removed = re.search(
        r"^removed 0 clones and 0 builds, (\S+) total$",
        pruned.stderr,
        re.MULTILINE,
    )
    assert removed is not None, pruned.stderr
    (after,) = _disk_usage(helpers.home())
    assert before - after >= 1 << 20
    assert _bytes(removed[1]) == pytest.approx(before - after, rel=0.06)


@pytest.mark.parametrize("options", [[], ["--prune", "0d"]])
@pytest.mark.parametrize("file", ["home", "home/git", "home/build"])
@pytest.mark.parametrize("is_link", [False, True])
def test_what_is_in_the_place_of_a_directory_of_the_cache_is_an_error(
    tmp_path: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
    options: list[str],
    file: str,
    is_link: bool,
) -> None:
    path = tmp_path / file
    path.parent.mkdir(exist_ok=True)
    if is_link:
        path.symlink_to("nothing")
    else:
        path.touch()
    clone = tmp_path / "home" / "git" / "greet-0123456789abcdef"
    if file == "home/build":
        helpers.write(clone, "lock", "")
    monkeypatch.setenv("SACRIST_HOME", str(tmp_path / "home"))

    failed = helpers.sacrist("cache", *options, cwd=tmp_path)

    assert failed.returncode == 1
    assert failed.stdout == ""
    assert failed.stderr == f"error: {path} is not a directory\n"
    # Nothing was deleted without a word.
    assert clone.exists() == (file == "home/build")


def test_a_directory_with_the_name_of_an_entry_has_to_be_one(
    tmp_path: pathlib.Path,
) -> None:
    for path in (
        "git/a-0123456789abcdef/one",
        "git/b-0123456789abcdef/build/one",
        "build/a-0123456789abcdef/one",
        "build/b-0123456789abcdef/build/one",
        "build/c-0123456789abcdef/install/one",
        "build/d-0123456789abcdef/lock/one",
    ):
        helpers.write(helpers.home(), path, "x")
    before = _all_files(helpers.home())

    shown = _cache(tmp_path)
    pruned = _cache(tmp_path, "--prune", "0d")

    assert "  0 clones  0B\n  0 builds  0B\n" in shown
    assert pruned == "removed 0 clones and 0 builds\n"
    assert _all_files(helpers.home()) == before


@pytest.mark.parametrize("kind", ["git", "build"])
def test_an_unfinished_entry_from_before_the_locks_is_deleted(
    tmp_path: pathlib.Path, kind: str
) -> None:
    _built_package(tmp_path)
    entry = _entry(kind)
    _forget_locks(entry)
    for path in entry.iterdir():
        if path.name not in ("repository", "build"):
            shutil.rmtree(path)
    if kind == "git":
        (entry / "repository").rename(entry / ".repository.a1b2c3d4")

    assert ("1 clone " if kind == "git" else "1 build ") in _cache(tmp_path)
    _cache(tmp_path, "--prune", "0d")

    assert not entry.exists()
