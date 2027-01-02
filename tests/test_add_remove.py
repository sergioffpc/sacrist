"""End-to-end tests of `sacrist add` and `sacrist remove`.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import os
import pathlib
import signal
import subprocess
import sys
import time
import tomllib

import helpers
import pytest

_PACKAGE = '[package]\nname = "hello"\n'

# How `add` writes the dependency that the tests add, in a line.
_GREET = 'greet = { git = "../greet", tag = "v1" }'


def _manifest(package: pathlib.Path) -> str:
    """Returns the content of the manifest of a package."""
    return (package / "sacrist.toml").read_text(encoding="utf-8")


def _lock(package: pathlib.Path) -> str:
    """Returns the content of the lockfile of a package."""
    return (package / "sacrist.lock").read_text(encoding="utf-8")


def _locked(package: pathlib.Path) -> dict[str, str]:
    """Returns the commits in the lockfile of a package, by name."""
    return {
        entry["name"]: entry["commit"]
        for entry in tomllib.loads(_lock(package)).get("package", [])
    }


def _package(tmp_path: pathlib.Path, manifest: str) -> pathlib.Path:
    """Writes a package that is nothing but a manifest.

    Returns:
        Its root.
    """
    helpers.write(tmp_path, "hello/sacrist.toml", manifest)
    return tmp_path / "hello"


def _edit(package: pathlib.Path, *args: str) -> str:
    """Runs a command that edits the manifest, which must not fail.

    Returns:
        What it says.
    """
    edited = helpers.sacrist(*args, cwd=package)
    assert edited.returncode == 0, edited.stderr
    assert edited.stdout == ""
    return edited.stderr


def _add_greet(package: pathlib.Path, *args: str) -> str:
    """Adds the library of `helpers.greet`, as `_edit` does.

    Returns:
        What it says.
    """
    return _edit(
        package, "add", "greet", "--git", "../greet", "--tag", "v1", *args
    )


def _refusal(
    package: pathlib.Path, *args: str, env: dict[str, str] | None = None
) -> str:
    """Runs a command that must fail, and leave every file as it was.

    Returns:
        What it says, with the paths from the package root.
    """

    def state() -> dict[str, tuple[int, bytes | None]]:
        return {
            path.name: (
                path.lstat().st_mtime_ns,
                path.read_bytes() if path.is_file() else None,
            )
            for path in package.iterdir()
        }

    before = state()
    failed = helpers.sacrist(*args, cwd=package, env=env)
    assert failed.returncode == 1, failed.stderr
    assert failed.stdout == ""
    assert "Traceback" not in failed.stderr
    assert state() == before
    return failed.stderr.replace(f"{package}/", "")


def _patched(tmp_path: pathlib.Path, code: str) -> dict[str, str]:
    """Has Python run some code before sacrist, to make something fail.

    Returns:
        The environment to run sacrist in.
    """
    helpers.write(tmp_path, "patch/sitecustomize.py", code)
    path = filter(None, [str(tmp_path / "patch"), os.environ.get("PYTHONPATH")])
    return {**os.environ, "PYTHONPATH": os.pathsep.join(path)}


def _with_git(tmp_path: pathlib.Path, first: str) -> dict[str, str]:
    """Has git do something else first, each time that it runs.

    Args:
        tmp_path: The directory to write the program in.
        first: What it does, for the shell.

    Returns:
        The environment to run sacrist in.
    """
    programs = tmp_path / "programs"
    programs.mkdir()
    helpers.script(
        programs / "git", f'{first}\nexec {helpers.real("git")} "$@"'
    )
    path = f"{programs}{os.pathsep}{os.environ['PATH']}"
    return {**os.environ, "PATH": path}


def test_add_writes_the_manifest_and_the_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    commit = helpers.git(helpers.greet(tmp_path), "rev-parse", "HEAD")
    package = helpers.hello_world(tmp_path)
    before = _manifest(package)

    said = _add_greet(package)

    assert said == (
        'cloning greet\nadded greet to [dependencies], at the tag "v1"\n'
    )
    assert _manifest(package) == f"{before}\n[dependencies]\n{_GREET}\n"
    assert _lock(package) == (
        'version = 1\n\n[[package]]\nname = "greet"\n'
        'source = { git = "../greet", tag = "v1" }\n'
        f'commit = "{commit}"\n'
    )
    # Nothing was built, and the next build finds all that it needs.
    assert not (package / "build").exists()
    assert not (helpers.home() / "build").exists()
    helpers.write_main(package, helpers.GREET_MAIN)
    ran = helpers.sacrist("run", "--locked", cwd=package)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "one\n"


def test_add_takes_a_tag_a_commit_a_branch_or_the_default_one(
    tmp_path: pathlib.Path,
) -> None:
    repository = helpers.greet(tmp_path)
    first = helpers.git(repository, "rev-parse", "HEAD")
    helpers.git(repository, "branch", "old")
    last = helpers.commit(repository, {"new.txt": "new"})
    package = _package(tmp_path, _PACKAGE)
    said = ""
    for name, *reference in (
        ("a", "--tag", "v1"),
        ("b", "--rev", first[:9]),
        ("c", "--branch", "old"),
        ("d",),
    ):
        said += _edit(package, "add", name, "--git", "../greet", *reference)

    assert _manifest(package) == (
        f"{_PACKAGE}\n[dependencies]\n"
        'a = { git = "../greet", tag = "v1" }\n'
        f'b = {{ git = "../greet", rev = "{first[:9]}" }}\n'
        'c = { git = "../greet", branch = "old" }\n'
        'd = { git = "../greet" }\n'
    )
    assert _locked(package) == {"a": first, "b": first, "c": first, "d": last}
    assert said.splitlines()[1::2] == [
        'added a to [dependencies], at the tag "v1"',
        f'added b to [dependencies], at the rev "{first[:9]}"',
        'added c to [dependencies], at the branch "old"',
        "added d to [dependencies], at the default branch",
    ]


def test_dev_chooses_the_other_table(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    manifest = f'{_PACKAGE}\n[dependencies]\nother = {{ git = "../greet" }}\n'
    package = _package(tmp_path, manifest)

    said = _add_greet(package, "--dev")

    assert said.endswith('added greet to [dev-dependencies], at the tag "v1"\n')
    assert _manifest(package) == f"{manifest}\n[dev-dependencies]\n{_GREET}\n"
    # Whatever the lockfile lacks is added, as a build does.
    assert list(_locked(package)) == ["greet", "other"]

    assert _refusal(package, "remove", "greet") == (
        "error: sacrist.toml: [dependencies] has no greet: it is in "
        "[dev-dependencies], which is edited with --dev\n"
    )
    assert _refusal(package, "remove", "other", "--dev") == (
        "error: sacrist.toml: [dev-dependencies] has no other: it is in "
        "[dependencies], which is edited without --dev\n"
    )
    said = _edit(package, "remove", "--dev", "greet")
    assert said == "removed greet from [dev-dependencies]\n"
    assert _manifest(package) == f"{manifest}\n[dev-dependencies]\n"
    assert list(_locked(package)) == ["other"]


def test_remove_takes_it_out_of_the_manifest_and_the_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    repository = helpers.greet(tmp_path)
    manifest = f'{_PACKAGE}\n[dependencies]\none = {{ git = "../greet" }}\n'
    package = _package(tmp_path, manifest)
    _add_greet(package)
    commits = _locked(package)
    # A newer commit is of no interest, and neither is the repository.
    helpers.commit(repository, {"new.txt": "new"})
    repository.rename(tmp_path / "moved")

    assert _edit(package, "remove", "greet") == (
        "removed greet from [dependencies]\n"
    )

    assert _manifest(package) == manifest
    assert _locked(package) == {"one": commits["one"]}
    _edit(package, "remove", "one")
    assert _manifest(package) == f"{_PACKAGE}\n[dependencies]\n"
    assert _lock(package) == "version = 1\n"


def test_remove_leaves_what_is_not_locked_to_a_build(
    tmp_path: pathlib.Path,
) -> None:
    package = _package(
        tmp_path,
        f"{_PACKAGE}\n[dependencies]\n{_GREET}\n"
        'other = { git = "../nowhere" }\n',
    )

    assert _edit(package, "remove", "--locked", "greet") == (
        "removed greet from [dependencies]\n"
    )

    assert not (package / "sacrist.lock").exists()
    assert not any(helpers.home().iterdir())


def test_a_path_starts_where_the_user_is(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    (package / "src" / "deep").mkdir(parents=True)

    _edit(package / "src" / "deep", "add", "a", "--git", "../../../greet")
    # In the root, it is written as it is given.
    _edit(package, "add", "b", "--git", "./../greet/")
    _edit(package / "src", "add", "c", "--git", str(tmp_path / "greet"))
    _edit(package / "src", "add", "d", "--git", f"file://{tmp_path}/greet")

    assert _manifest(package).partition("[dependencies]\n")[2] == (
        'a = { git = "../greet" }\n'
        'b = { git = "./../greet/" }\n'
        f'c = {{ git = "{tmp_path}/greet" }}\n'
        f'd = {{ git = "file://{tmp_path}/greet" }}\n'
    )
    # By itself, `we:ird` would be a directory of the server `we`.
    (tmp_path / "greet").rename(package / "we:ird")
    _edit(package / "src", "add", "e", "--git", "../we:ird")
    assert _manifest(package).endswith('e = { git = "./we:ird" }\n')
    _edit(package / "src", "remove", "a")
    assert "a = " not in _manifest(package).partition("[dependencies]\n")[2]


# A manifest without the dependency, and the same one with it where `add` puts
# it. `remove` has to give back the first one.
@pytest.mark.parametrize(
    ("without", "with_it"),
    [
        pytest.param(
            f"# The package.\n{_PACKAGE}\n[dependencies] # Few.\n"
            "  # The first.\n"
            "  'one'   =   {git='../greet'}  # Beside it.\n"
            "  # two = {}\n\n\n"
            "# The warnings.\n[lints]\npreset = 'strict'\n",
            f"# The package.\n{_PACKAGE}\n[dependencies] # Few.\n"
            "  # The first.\n"
            "  'one'   =   {git='../greet'}  # Beside it.\n"
            f"  {_GREET}\n"
            "  # two = {}\n\n\n"
            "# The warnings.\n[lints]\npreset = 'strict'\n",
            id="lines",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dependencies]\n# The libraries.\n\n"
            "# The warnings.\n[lints]\n",
            f"{_PACKAGE}\n[dependencies]\n# The libraries.\n{_GREET}\n\n"
            "# The warnings.\n[lints]\n",
            id="empty table",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dependencies]\n# The libraries.\n",
            f"{_PACKAGE}\n[dependencies]\n# The libraries.\n{_GREET}\n",
            id="empty table at the end",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dependencies]\n  one = {{ git = '../greet', "
            "targets = [\n    'a::b',\n      ] }\n",
            f"{_PACKAGE}\n[dependencies]\n  one = {{ git = '../greet', "
            f"targets = [\n    'a::b',\n      ] }}\n  {_GREET}\n",
            id="after an array in several lines",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dependencies.one]\n  git = '../greet'\n"
            "  targets = [\n    'a::b',\n  ]\n",
            f"{_PACKAGE}\n[dependencies.one]\n  git = '../greet'\n"
            "  targets = [\n    'a::b',\n  ]\n\n"
            '[dependencies.greet]\ngit = "../greet"\ntag = "v1"\n',
            id="after an array under a header",
        ),
        pytest.param(
            f"{_PACKAGE}\n  [dependencies.one]\n  git = '../greet'\n",
            f"{_PACKAGE}\n  [dependencies.one]\n  git = '../greet'\n\n"
            '  [dependencies.greet]\n  git = "../greet"\n  tag = "v1"\n',
            id="headers with an indent",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dependencies]\n# The warnings.\n[lints]\n",
            f"{_PACKAGE}\n[dependencies]\n{_GREET}\n# The warnings.\n[lints]\n",
            id="empty table before a comment of the next one",
        ),
        pytest.param(
            "[dependencies.one]\ngit = '../greet' # Here.\n"
            "[dependencies.one.options]\nA = 1.10\n\n"
            f"# The package.\n{_PACKAGE}",
            "[dependencies.one]\ngit = '../greet' # Here.\n"
            "[dependencies.one.options]\nA = 1.10\n\n"
            '[dependencies.greet]\ngit = "../greet"\ntag = "v1"\n\n'
            f"# The package.\n{_PACKAGE}",
            id="headers",
        ),
        pytest.param(
            f"[dependencies]\none = {{ git = '../greet' }}\n\n{_PACKAGE}\n"
            "[dependencies.two]\ngit = '../greet'\n\n[lints]\ndeny = true\n",
            f"[dependencies]\none = {{ git = '../greet' }}\n\n{_PACKAGE}\n"
            "[dependencies.two]\ngit = '../greet'\n\n"
            '[dependencies.greet]\ngit = "../greet"\ntag = "v1"\n\n'
            "[lints]\ndeny = true\n",
            id="a table in two places",
        ),
        pytest.param(
            f"[dependencies]\none.git = '../greet'\n# Of one.\n"
            f"one.options.A = 1\n\n{_PACKAGE}",
            f"[dependencies]\none.git = '../greet'\n# Of one.\n"
            f"one.options.A = 1\n{_GREET}\n\n{_PACKAGE}",
            id="dotted keys",
        ),
        pytest.param(
            f"dependencies.one.git = '../greet'\n\n{_PACKAGE}",
            f"dependencies.one.git = '../greet'\ndependencies.{_GREET}\n\n"
            f"{_PACKAGE}",
            id="dotted keys outside a table",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dev-dependencies]\none = {{ git = '../greet' }}\n\n"
            "[package.metadata]\nx = [nan, 1.10, 1979-05-27]\n"
            "[dependencies]\n",
            f"{_PACKAGE}\n[dev-dependencies]\none = {{ git = '../greet' }}\n\n"
            "[package.metadata]\nx = [nan, 1.10, 1979-05-27]\n"
            f"[dependencies]\n{_GREET}\n",
            id="values that are not equal to themselves",
        ),
    ],
)
def test_the_rest_of_the_manifest_stays(
    tmp_path: pathlib.Path, without: str, with_it: str
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, without)

    _add_greet(package)
    assert _manifest(package) == with_it

    _edit(package, "remove", "greet")
    assert _manifest(package) == without


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            "[dependencies]\n"
            "# Above it.\n"
            '"greet" = { git = "../greet", targets = [\n'
            "  # In it.\n"
            '  "greet::greet",\n'
            "] } # Beside it.\n"
            "# Below it.\n"
            'two = { git = "../two" }\n\n',
            "[dependencies]\n"
            "# Above it.\n"
            "# Below it.\n"
            'two = { git = "../two" }\n\n',
            id="a line with comments",
        ),
        pytest.param(
            "[dependencies]\n"
            'greet.git = "../greet"\n'
            'two = { git = "../two" }\n'
            'greet.tag = "v1"\n'
            "greet.options.A = 1\n\n",
            '[dependencies]\ntwo = { git = "../two" }\n\n',
            id="dotted keys apart",
        ),
        pytest.param(
            'dependencies.greet.git = "../greet"\n'
            'dependencies.two = { git = "../two" }\n'
            'dependencies.greet.tag = "v1"\n\n',
            'dependencies.two = { git = "../two" }\n\n',
            id="dotted keys outside a table",
        ),
        pytest.param(
            "[dependencies.greet.options]\n"
            "A = 1\n\n"
            "[dev-dependencies]\n\n"
            "[ dependencies . 'greet' ]\n"
            "# In it.\n"
            'git = "../greet"\n\n'
            "# Of what follows.\n",
            "[dev-dependencies]\n\n# Of what follows.\n",
            id="headers apart",
        ),
        # That is a mistake, which goes with it.
        pytest.param(
            "[dependencies.greet]\n\n[[dependencies.greet.options]]\nA = 1\n"
            "# Of what follows.\n",
            "# Of what follows.\n",
            id="an array of tables",
        ),
    ],
)
def test_remove_finds_it_however_it_is_written(
    tmp_path: pathlib.Path, before: str, after: str
) -> None:
    package = _package(tmp_path, before + _PACKAGE)

    _edit(package, "remove", "greet")

    assert _manifest(package) == after + _PACKAGE


def test_the_file_stays_what_it_was(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, "")
    manifest, target = package / "sacrist.toml", tmp_path / "shared.toml"
    # Neither the last line nor the others end as sacrist would end them.
    content = b'[package]\r\nname = "hello"'
    target.write_bytes(content)
    target.chmod(0o640)
    manifest.unlink()
    manifest.symlink_to("../shared.toml")

    _add_greet(package)

    line = _GREET.encode()
    added = content + b"\r\n\r\n[dependencies]\r\n" + line
    assert target.read_bytes() == added
    assert manifest.is_symlink()
    assert target.stat().st_mode & 0o777 == 0o640

    _edit(package, "remove", "greet")

    assert target.read_bytes() == added.removesuffix(b"\r\n" + line)
    assert manifest.is_symlink()
    assert target.stat().st_mode & 0o777 == 0o640
    # Nothing else is left behind.
    assert sorted(os.listdir(package)) == ["sacrist.lock", "sacrist.toml"]


def test_a_new_line_ends_as_the_one_before_it(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, "")
    line = _GREET.encode()
    old = b"one = { git = '../greet' }"
    for before, after, end in (
        (
            b"[package]\nname = 'hello'\n[dependencies]\r\n",
            b"[lints]\n",
            b"\r\n",
        ),
        (b"[package]\r\nname = 'hello'\r\n[dependencies]\n", b"[lints]", b"\n"),
    ):
        start = before + old + end
        (package / "sacrist.toml").write_bytes(start + after)

        _add_greet(package)

        added = start + line + end + after
        assert (package / "sacrist.toml").read_bytes() == added


@pytest.mark.parametrize("table", ["dependencies", "dev-dependencies"])
@pytest.mark.parametrize("dev", [[], ["--dev"]])
def test_add_shows_the_entry_that_is_there(
    tmp_path: pathlib.Path, table: str, dev: list[str]
) -> None:
    package = _package(
        tmp_path,
        f'{_PACKAGE}\n[{table}.greet]\ngit = "../old"\nrev = "1234567"\n'
        'targets = ["a::b"]\noptions."A.B" = true\n',
    )

    assert _refusal(
        package, "add", "greet", "--git", "../greet", "--tag", "v1", *dev
    ) == (
        f"error: sacrist.toml: [{table}] already has greet = "
        '{ git = "../old", rev = "1234567", targets = ["a::b"], '
        'options = { "A.B" = true } }\n'
    )
    assert not any(helpers.home().iterdir())


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ["add", "1st", "--git", "../greet"],
            (
                "'1st' is not a valid dependency name: it must have only "
                "letters, digits, '-' and '_', and start with a letter"
            ),
        ),
        (
            ["add", "greet", "--git", ""],
            (
                'sacrist.toml: [dependencies.greet]: git is "", but must be '
                "the URL or the path of a git repository"
            ),
        ),
        (
            ["add", "greet", "--git", "../greet", "--rev", "v1", "--dev"],
            (
                'sacrist.toml: [dev-dependencies.greet]: rev is "v1", but '
                "must be the hash of a commit, with at least 7 digits"
            ),
        ),
        (
            ["add", "GTest", "--git", "../greet"],
            (
                'sacrist.toml: [dependencies.one]: provides has "GTest", which '
                "is the name of [dependencies.GTest]"
            ),
        ),
        (
            ["remove", "on"],
            "sacrist.toml: [dependencies] has no on: did you mean one?",
        ),
        (["remove", "greet"], "sacrist.toml: [dependencies] has no greet"),
        (
            ["remove", "greet", "--dev"],
            "sacrist.toml: [dev-dependencies] has no greet",
        ),
    ],
)
def test_what_is_refused_before_anything_is_cloned(
    tmp_path: pathlib.Path, args: list[str], message: str
) -> None:
    package = _package(
        tmp_path,
        f'{_PACKAGE}\n[dependencies]\none = {{ git = "../greet", '
        'provides = ["GTest"] }\n',
    )

    assert _refusal(package, *args) == f"error: {message}\n"
    assert not any(helpers.home().iterdir())


def test_remove_leaves_what_another_dependency_uses(
    tmp_path: pathlib.Path,
) -> None:
    package = _package(
        tmp_path,
        f'{_PACKAGE}\n[dependencies]\none = {{ git = "../greet" }}\n'
        'two = { git = "../greet", deps = ["one"] }\n\n'
        '[dev-dependencies]\nthree = { git = "../greet", deps = ["one"] }\n',
    )

    assert _refusal(package, "remove", "one") == (
        "error: sacrist.toml: one is in the deps of two and three: take it "
        "out of there first\n"
    )
    _edit(package, "remove", "two")
    _edit(package, "remove", "three", "--dev")
    _edit(package, "remove", "one")


def test_add_fails_without_the_commit(tmp_path: pathlib.Path) -> None:
    repository = helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    _edit(package, "add", "one", "--git", "../greet")
    add = ("add", "greet", "--git")

    said = _refusal(package, *add, "../greet", "--tag", "v2")
    assert said.endswith(
        "error: dependency greet: could not get the tag "
        '"v2" from the repository\n'
    )
    said = _refusal(package, *add, "../nowhere", "--tag", "v1")
    assert said.endswith(
        "error: dependency greet: could not clone the repository\n"
    )
    no_git = helpers.without(tmp_path, "git")
    assert _refusal(package, *add, "../greet", env=no_git) == (
        "error: git was not found: sacrist needs git 2.29 or later, as `git` "
        "in PATH\n"
    )
    # A tag that was cloned needs no repository, as in a build.
    repository.rename(tmp_path / "moved")
    _add_greet(package)
    assert list(_locked(package)) == ["greet", "one"]


def test_a_manifest_with_a_mistake(tmp_path: pathlib.Path) -> None:
    lints = "[lints]\ndeny = 1\n"
    package = _package(tmp_path, f"{_PACKAGE}\n[dependencies]\n{_GREET}\n")
    manifest = package / "sacrist.toml"
    manifest.write_text(f"{_manifest(package)}\n{lints}", encoding="utf-8")
    problem = "error: sacrist.toml: [lints]: deny is 1, but must be true or "
    for args in (
        ["add", "one", "--git", "../greet"],
        ["remove", "greet"],
        ["remove", "one"],
    ):
        assert _refusal(package, *args) == f"{problem}false\n"

    # A mistake that goes with the dependency is no reason to keep it.
    manifest.write_text(
        f"{_PACKAGE}\n[dependencies]\ngreet = {{ tag = 1 }}\n", encoding="utf-8"
    )
    _edit(package, "remove", "greet")
    assert _manifest(package) == f"{_PACKAGE}\n[dependencies]\n"


@pytest.mark.parametrize(
    "manifest",
    [
        # tomlkit would bring the two [[bin]] together.
        pytest.param(
            f'{_PACKAGE}\n[[bin]]\nname = "a"\npath = "a.cpp"\n\n'
            f"[dependencies]\n{_GREET}\n\n"
            '[[bin]]\nname = "b"\npath = "b.cpp"\n',
            id="tables of an array apart",
        ),
        pytest.param(
            f"dependencies = {{ {_GREET} }}\n\n{_PACKAGE}",
            id="a table in a line",
        ),
        pytest.param(
            f"{_PACKAGE}\n[dependencies]\n{_GREET}\n\n"
            f"[package.metadata]\nx = {'[' * 150}{']' * 150}\n",
            id="arrays that tomlkit does not read",
        ),
        pytest.param(
            f"[dependencies]\n{_GREET}\n\n{_PACKAGE}metadata = "
            f"{('{' + '.'.join('x' * 50) + ' = ') * 40}1{'}' * 40}\n",
            id="tables that tomlkit reads and does not write",
        ),
    ],
)
def test_a_manifest_that_cannot_be_edited(
    tmp_path: pathlib.Path, manifest: str
) -> None:
    package = _package(tmp_path, manifest)
    problem = (
        "error: sacrist.toml: sacrist cannot edit this file without changing "
        "something else in it: "
    )

    assert _refusal(package, "remove", "greet") == (
        f"{problem}remove greet by hand\n"
    )
    assert _refusal(package, "add", "one", "--git", "../greet") == (
        f"{problem}add one by hand\n"
    )


def test_add_writes_nothing_that_remove_could_not_take_out(
    tmp_path: pathlib.Path,
) -> None:
    package = _package(
        tmp_path,
        f'{_PACKAGE}\n[[bin]]\nname = "a"\n\n[lib]\n\n[[bin]]\nname = "b"\n',
    )

    assert _refusal(package, "add", "one", "--git", "../greet").endswith(
        "something else in it: add one by hand\n"
    )


@pytest.mark.parametrize(
    "greet",
    [
        # What is left is TOML, without the wrong dependency.
        _GREET,
        # What is left is no TOML.
        'greet = { git = "../greet", targets = [\n  "a::b",\n] }',
    ],
)
def test_a_mark_in_the_wrong_place_changes_nothing(
    tmp_path: pathlib.Path, greet: str
) -> None:
    package = _package(
        tmp_path,
        f'{_PACKAGE}\n[dependencies]\none = {{ git = "../one" }}\n{greet}\n',
    )
    # A tomlkit that has both marks around the line before.
    env = _patched(
        tmp_path,
        "from tomlkit import container\n"
        "real = container.Container.as_string\n"
        "def as_string(self):\n"
        '    lines = real(self).split("\\n")\n'
        '    for mark in "\\x00\\x01":\n'
        "        if mark in lines:\n"
        "            lines.insert(lines.index(mark) - 1, mark)\n"
        "            del lines[len(lines) - 1 - lines[::-1].index(mark)]\n"
        '    return "\\n".join(lines)\n'
        "container.Container.as_string = as_string\n",
    )

    assert _refusal(package, "remove", "greet", env=env).endswith(
        "something else in it: remove greet by hand\n"
    )


def test_locked_lets_nothing_change_the_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    header = (
        "error: sacrist.lock needs to change, which --locked does not allow. "
        "Without it, this command would:\n"
    )
    add = ("add", "greet", "--git", "../greet", "--tag", "v1")

    assert _refusal(package, *add, "--locked") == (
        f'{header}  add greet, at the tag "v1" of "../greet"\n'
    )
    assert not any(helpers.home().iterdir())
    _add_greet(package)
    assert _refusal(package, "--locked", "remove", "greet") == (
        f"{header}  remove greet\n"
    )

    # One that is locked already does not change the file.
    lock = _lock(package)
    (package / "sacrist.toml").write_text(_PACKAGE, encoding="utf-8")
    _add_greet(package, "--locked")
    assert _lock(package) == lock


def test_the_manifest_is_put_back_without_the_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    (package / "sacrist.lock").symlink_to("missing/sacrist.lock")

    failed = helpers.sacrist("add", "greet", "--git", "../greet", cwd=package)

    assert failed.returncode == 1
    assert failed.stderr == (
        f"cloning greet\nerror: could not write {package}/sacrist.lock: "
        "No such file or directory\n"
    )
    assert _manifest(package) == _PACKAGE
    assert sorted(os.listdir(package)) == ["sacrist.lock", "sacrist.toml"]


def test_a_manifest_that_cannot_be_put_back_is_an_error_of_its_own(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    _add_greet(package)
    (package / "sacrist.toml").write_text(_PACKAGE, encoding="utf-8")
    (package / "sacrist.lock").unlink()
    # The disk is full once the manifest is written.
    env = _patched(
        tmp_path,
        "import errno, os\n"
        "real = os.replace\n"
        "def replace(source, target):\n"
        "    real(source, target)\n"
        "    def fail(source, target):\n"
        "        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))\n"
        "    os.replace = fail\n"
        "os.replace = replace\n",
    )

    failed = helpers.sacrist(
        "add", "greet", "--git", "../greet", "--tag", "v1", cwd=package, env=env
    )

    assert failed.returncode == 1
    full = "No space left on device"
    assert failed.stderr == (
        f"error: could not write {package}/sacrist.lock: {full}, and "
        f"{package}/sacrist.toml stays changed: could not write "
        f"{package}/sacrist.toml: {full}\n"
    )
    assert _GREET in _manifest(package)
    assert os.listdir(package) == ["sacrist.toml"]


def test_an_interruption_waits_for_both_files(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    env = _patched(
        tmp_path,
        "import os, signal\n"
        "real = os.replace\n"
        "def replace(source, target):\n"
        "    real(source, target)\n"
        '    if str(target).endswith("sacrist.toml"):\n'
        "        os.kill(os.getpid(), signal.SIGINT)\n"
        "os.replace = replace\n",
    )

    stopped = helpers.sacrist(
        "add", "greet", "--git", "../greet", cwd=package, env=env
    )

    assert stopped.returncode == -signal.SIGINT
    assert "greet = " in _manifest(package)
    assert list(_locked(package)) == ["greet"]


@pytest.mark.parametrize("file", ["sacrist.toml", "sacrist.lock"])
def test_what_the_user_writes_during_a_clone_stays(
    tmp_path: pathlib.Path, file: str
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    env = _with_git(tmp_path, f"echo '# New.' >> '{package / file}'")

    failed = helpers.sacrist(
        "add", "greet", "--git", "../greet", cwd=package, env=env
    )

    assert failed.returncode == 1
    assert failed.stderr == (
        f"cloning greet\nerror: {package / file} was changed by "
        "something else in the meantime, and was left as it is: run the "
        "command again\n"
    )
    assert _manifest(package).startswith(_PACKAGE)
    added = (package / file).read_text(encoding="utf-8")
    assert set(added.removeprefix(_PACKAGE).splitlines()) == {"# New."}
    other = {"sacrist.toml": "sacrist.lock"}.get(file, "sacrist.toml")
    assert not (package / other).exists() or _manifest(package) == _PACKAGE


@pytest.mark.parametrize(
    ("second", "names"),
    [
        (["add", "other", "--git", "../greet"], ["greet", "other"]),
        # It is there once the first command is over, and not before.
        (["remove", "greet"], []),
    ],
)
def test_one_command_at_a_time_edits_a_package(
    tmp_path: pathlib.Path, second: list[str], names: list[str]
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    started, go = tmp_path / "started", tmp_path / "go"
    env = _with_git(
        tmp_path,
        f"touch '{started}'\n"
        f"n=0; while [ ! -e '{go}' ] && [ $n -lt 300 ]; do\n"
        "  sleep 0.1; n=$((n + 1))\ndone",
    )
    command = [sys.executable, "-m", "sacrist"]
    with (
        subprocess.Popen(
            [*command, "add", "greet", "--git", "../greet"],
            cwd=package,
            env=env,
            stderr=subprocess.DEVNULL,
        ) as first,
    ):
        try:
            limit = time.monotonic() + 30
            while not started.exists() and time.monotonic() < limit:
                time.sleep(0.01)
            with subprocess.Popen(
                [*command, *second],
                cwd=package,
                stderr=subprocess.PIPE,
                text=True,
            ) as waiting:
                # The first one goes on by itself in the end.
                assert waiting.stderr is not None
                said = waiting.stderr.readline()
                go.touch()
                rest = waiting.communicate(timeout=60)[1]
        finally:
            go.touch()
        assert first.wait(timeout=60) == 0

    assert said == "waiting for another sacrist to edit sacrist.toml\n"
    assert waiting.returncode == 0, rest
    assert list(_locked(package)) == names
    dependencies = tomllib.loads(_manifest(package))["dependencies"]
    assert list(dependencies) == names
    # Nothing is left of the lock.
    assert sorted(os.listdir(package)) == ["sacrist.lock", "sacrist.toml"]


def test_a_directory_without_locks_is_edited_all_the_same(
    tmp_path: pathlib.Path,
) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)
    # As NFS says of a directory. The cache is on another file system.
    env = _patched(
        tmp_path,
        "import errno, fcntl, os, stat\n"
        "real = fcntl.flock\n"
        "def flock(file, operation):\n"
        "    if stat.S_ISDIR(os.fstat(file).st_mode):\n"
        "        raise OSError(errno.EBADF, os.strerror(errno.EBADF))\n"
        "    real(file, operation)\n"
        "fcntl.flock = flock\n",
    )

    added = helpers.sacrist(
        "add", "greet", "--git", "../greet", cwd=package, env=env
    )

    assert added.returncode == 0, added.stderr
    assert list(_locked(package)) == ["greet"]


def test_add_shows_the_commands_of_git(tmp_path: pathlib.Path) -> None:
    helpers.greet(tmp_path)
    package = _package(tmp_path, _PACKAGE)

    for args in (["-v", "add", "a"], ["add", "-v", "b"]):
        assert "+ git " in _edit(package, *args, "--git", "../greet")
