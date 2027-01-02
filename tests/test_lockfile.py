"""End-to-end tests of `sacrist.lock`.

The repositories are local ones, made by the tests: nothing here uses the
network.
"""

import os
import pathlib
import shutil
import tomllib

import helpers
import pytest

# A library of one header, which is quick to build.
_CMAKELISTS = """\
cmake_minimum_required(VERSION 3.25)
project(@ LANGUAGES CXX)
add_library(@ INTERFACE)
target_include_directories(@ INTERFACE $<INSTALL_INTERFACE:include>)
install(TARGETS @ EXPORT @-targets)
install(FILES @.h DESTINATION include)
install(EXPORT @-targets
  FILE @-config.cmake
  NAMESPACE @::
  DESTINATION lib/cmake/@)
"""


def _library(tmp_path: pathlib.Path, name: str, text: str) -> str:
    """Commits a library with a header that defines its name as a text.

    Args:
        tmp_path: The directory that the repository is in, or is created in.
        name: The name of the library, in lowercase.
        text: The text.

    Returns:
        The hash of the commit.
    """
    return helpers.commit(
        tmp_path / name,
        {
            "CMakeLists.txt": _CMAKELISTS.replace("@", name),
            f"{name}.h": f'#pragma once\n\n#define {name.upper()} "{text}"\n',
        },
    )


def _package(tmp_path: pathlib.Path, dependencies: str) -> pathlib.Path:
    """Creates a package that prints the texts of the libraries it has.

    Args:
        tmp_path: The directory to create the package in.
        dependencies: What `[dependencies]` holds, with one in each line.

    Returns:
        The root of the package.
    """
    package = helpers.hello_world(tmp_path)
    names = [line.split(" = ")[0] for line in dependencies.splitlines()]
    includes = "".join(f"#include <{name}.h>\n" for name in names)
    texts = ' << " "'.join(f" << {name.upper()}" for name in names)
    helpers.write_main(
        package,
        f"#include <iostream>\n\n{includes}\n"
        f'int main() {{ std::cout{texts} << "\\n"; }}\n',
    )
    helpers.set_dependencies(package, dependencies)
    return package


def _lock(package: pathlib.Path) -> str:
    """Returns the content of the lockfile of a package."""
    return (package / "sacrist.lock").read_text(encoding="utf-8")


def _commits(package: pathlib.Path) -> dict[str, str]:
    """Returns the commits in the lockfile of a package, by name."""
    return {
        entry["name"]: entry["commit"]
        for entry in tomllib.loads(_lock(package))["package"]
    }


def _new_home(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Has sacrist start with no clones and no builds, as elsewhere."""
    monkeypatch.setenv("SACRIST_HOME", str(tmp_path / "another-home"))


def test_a_build_writes_the_commit_of_each_dependency(
    tmp_path: pathlib.Path,
) -> None:
    tagged = _library(tmp_path, "one", "1")
    helpers.git(tmp_path / "one", "tag", "--no-sign", "v1")
    _library(tmp_path, "one", "1 later")
    exact = _library(tmp_path, "two", "2")
    _library(tmp_path, "two", "2 later")
    newest = _library(tmp_path, "three", "3")
    # Neither the order of the manifest nor the directory counts.
    package = _package(
        tmp_path,
        f'two = {{ git = "{tmp_path}/two", rev = "{exact[:10].upper()}" }}\n'
        'one = { git = "../one", tag = "v1" }\n'
        'three = { git = "../three", branch = "main" }',
    )

    ran = helpers.sacrist("run", cwd=package / "src")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "2 1 3\n"
    assert (
        _lock(package)
        == f"""\
version = 1

[[package]]
name = "one"
source = {{ git = "../one", tag = "v1" }}
commit = "{tagged}"

[[package]]
name = "three"
source = {{ git = "../three", branch = "main" }}
commit = "{newest}"

[[package]]
name = "two"
source = {{ git = "{tmp_path}/two", rev = "{exact[:10].upper()}" }}
commit = "{exact}"
"""
    )


@pytest.mark.parametrize("elsewhere", [False, True])
def test_a_later_build_uses_the_commits_of_the_lockfile(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, elsewhere: bool
) -> None:
    for name in ("one", "two"):
        _library(tmp_path, name, "old")
        helpers.git(tmp_path / name, "tag", "--no-sign", "v1")
    package = _package(
        tmp_path,
        'one = { git = "../one", tag = "v1" }\n'
        'two = { git = "../two", branch = "main" }',
    )
    assert helpers.run(package) == "old old\n"
    lock = _lock(package)

    for name in ("one", "two"):
        _library(tmp_path, name, "new")
        helpers.git(tmp_path / name, "tag", "--no-sign", "--force", "v1")
    if elsewhere:
        _new_home(tmp_path, monkeypatch)

    assert helpers.run(package) == "old old\n"
    assert _lock(package) == lock

    # Without the lockfile, the commits are those of now. A tag that was
    # cloned does not move.
    (package / "sacrist.lock").unlink()
    assert helpers.run(package) == ("new new\n" if elsewhere else "old new\n")


def test_a_locked_commit_that_is_cloned_needs_no_repository(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "old")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    assert helpers.run(package) == "old\n"

    (tmp_path / "one").rename(tmp_path / "moved")

    assert helpers.run(package) == "old\n"
    # It is in the clone, even if its sources have to be checked out again.
    (clone,) = (pathlib.Path(os.environ["SACRIST_HOME"]) / "git").iterdir()
    shutil.rmtree(clone / _commits(package)["one"])
    assert helpers.run(package) == "old\n"


def test_a_change_of_the_manifest_changes_only_that_entry(
    tmp_path: pathlib.Path,
) -> None:
    for name in ("one", "two"):
        _library(tmp_path, name, "old")
    manifest = (
        'one = { git = "../one", branch = "main" }\n'
        'two = { git = "../two", branch = "main" }'
    )
    package = _package(tmp_path, manifest)
    assert helpers.run(package) == "old old\n"
    old = _commits(package)
    new = {name: _library(tmp_path, name, "new") for name in ("one", "two")}
    helpers.git(tmp_path / "one", "branch", "next")
    shutil.copytree(tmp_path / "two", tmp_path / "copy")

    # Another reference, and another repository.
    helpers.set_dependencies(
        package,
        manifest.replace('one", branch = "main"', 'one", branch = "next"'),
    )
    assert helpers.run(package) == "new old\n"
    assert _commits(package) == {"one": new["one"], "two": old["two"]}
    helpers.set_dependencies(package, manifest.replace("../two", "../copy"))
    assert helpers.run(package) == "new new\n"
    assert _commits(package) == new

    # A dependency that is taken out of the manifest, and the last one.
    first, _ = manifest.splitlines()
    helpers.write_main(package, "int main() { return 0; }\n")
    helpers.set_dependencies(package, first)
    assert helpers.run(package) == ""
    assert _commits(package) == {"one": new["one"]}
    helpers.set_dependencies(package, "")
    assert helpers.run(package) == ""
    assert _lock(package) == "version = 1\n"


def test_a_build_with_no_changes_does_not_write_the_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    for name in ("one", "two"):
        _library(tmp_path, name, "old")
    package = _package(
        tmp_path,
        'one = { git = "../one", branch = "main" }\n'
        'two = { git = "../two", branch = "main" }',
    )
    assert helpers.run(package) == "old old\n"
    lockfile = package / "sacrist.lock"
    before = lockfile.stat()

    for arguments in (["build"], ["run", "--release"]):
        built = helpers.sacrist(*arguments, cwd=package)
        assert built.returncode == 0, built.stderr
    # The order of the manifest does not count, nor how a string is quoted.
    helpers.set_dependencies(
        package,
        "two = { git = '../two', branch = 'main' }\n"
        "one = { git = '../one', branch = 'main' }",
    )
    assert helpers.run(package) == "old old\n"

    after = lockfile.stat()
    assert (after.st_ino, after.st_mtime_ns) == (
        before.st_ino,
        before.st_mtime_ns,
    )
    # Nor do the ends of the lines, which git may change.
    content = lockfile.read_bytes().replace(b"\n", b"\r\n")
    lockfile.write_bytes(content)
    assert helpers.run(package) == "old old\n"
    assert lockfile.read_bytes() == content


@pytest.mark.parametrize("command", ["build", "run"])
def test_locked_fails_if_the_lockfile_needs_to_change(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    for name in ("one", "two", "three"):
        _library(tmp_path, name, "old")
        helpers.git(tmp_path / name, "tag", "--no-sign", "v1")
    package = _package(
        tmp_path,
        'one = { git = "../one", branch = "main" }\n'
        'two = { git = "../two", branch = "main" }',
    )
    lockfile = package / "sacrist.lock"
    header = (
        f"error: {lockfile} needs to change, which --locked does not allow. "
        "Without it, this command would:\n"
    )
    locked = helpers.sacrist(command, "--locked", cwd=package)
    assert locked.returncode == 1
    assert locked.stderr == (
        f'{header}  add one, at the branch "main" of "../one"\n'
        '  add two, at the branch "main" of "../two"\n'
    )
    assert not lockfile.exists()

    assert helpers.run(package) == "old old\n"
    lock = _lock(package)
    helpers.set_dependencies(
        package,
        'two = { git = "../two", tag = "v1" }\n'
        'three = { git = "../three", tag = "v1" }',
    )
    _new_home(tmp_path, monkeypatch)
    locked = helpers.sacrist(command, "--locked", cwd=package)

    assert locked.returncode == 1
    assert locked.stderr == (
        f"{header}  remove one\n"
        '  add three, at the tag "v1" of "../three"\n'
        '  change two, from the branch "main" of "../two" to the tag "v1" of '
        '"../two"\n'
    )
    assert _lock(package) == lock
    # Nothing was cloned to find it out.
    assert not (tmp_path / "another-home").exists()

    helpers.set_dependencies(package, "")
    locked = helpers.sacrist(command, "--locked", cwd=package)
    assert locked.returncode == 1
    assert locked.stderr == f"{header}  remove one\n  remove two\n"


def test_the_lockfile_has_git_alone_for_the_default_branch(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _library(tmp_path, "one", "old")
    package = _package(tmp_path, 'one = { git = "../one" }')
    assert helpers.run(package) == "old\n"
    lock = f"""\
version = 1

[[package]]
name = "one"
source = {{ git = "../one" }}
commit = "{old}"
"""
    assert _lock(package) == lock

    # The commit counts, and not what the default branch is by now.
    helpers.git(tmp_path / "one", "switch", "--create", "next")
    _library(tmp_path, "one", "new")
    _new_home(tmp_path, monkeypatch)
    ran = helpers.sacrist("run", "--locked", cwd=package)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "old\n"
    assert _lock(package) == lock


def test_to_name_the_branch_or_not_changes_the_entry(
    tmp_path: pathlib.Path,
) -> None:
    alone, named = '{ git = "../one" }', '{ git = "../one", branch = "main" }'
    shown = {
        alone: 'the default branch of "../one"',
        named: 'the branch "main" of "../one"',
    }
    _library(tmp_path, "one", "0")
    package = _package(tmp_path, f"one = {alone}")
    locked = helpers.sacrist("build", "--locked", cwd=package)
    assert locked.returncode == 1
    assert locked.stderr.endswith(f":\n  add one, at {shown[alone]}\n")
    assert helpers.run(package) == "0\n"

    for text, before, after in (("1", alone, named), ("2", named, alone)):
        commit = _library(tmp_path, "one", text)
        helpers.set_dependencies(package, f"one = {after}")
        locked = helpers.sacrist("build", "--locked", cwd=package)
        assert locked.returncode == 1
        assert locked.stderr.endswith(
            f":\n  change one, from {shown[before]} to {shown[after]}\n"
        )

        assert helpers.run(package) == f"{text}\n"
        assert _commits(package) == {"one": commit}


def test_locked_builds_with_a_lockfile_that_needs_no_change(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _library(tmp_path, "one", "old")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    assert helpers.run(package) == "old\n"
    lock = _lock(package)
    _library(tmp_path, "one", "new")
    _new_home(tmp_path, monkeypatch)

    ran = helpers.sacrist("run", "--locked", cwd=package)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout == "old\n"
    assert _lock(package) == lock


def test_a_package_without_dependencies_has_no_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    package = helpers.hello_world(tmp_path)

    for arguments in (["build"], ["build", "--locked"]):
        built = helpers.sacrist(*arguments, cwd=package)
        assert built.returncode == 0, built.stderr

    assert not (package / "sacrist.lock").exists()


def test_the_lockfile_is_not_ignored_by_git(tmp_path: pathlib.Path) -> None:
    created = helpers.sacrist("new", "hello", cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    package = tmp_path / "hello"
    assert helpers.run(package) == "Hello, world!\n"

    status = helpers.git(package, "status", "--porcelain")

    # Nothing else is left beside it.
    assert status.splitlines() == [
        "?? .gitignore",
        "?? bench/",
        "?? include/",
        "?? sacrist.lock",
        "?? sacrist.toml",
        "?? src/",
    ]


def test_the_strings_of_the_lockfile_are_escaped(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "1")
    branch = 'a"b\u00e9\U0001f600'
    helpers.git(tmp_path / "one", "branch", branch)
    (tmp_path / "one").rename(tmp_path / 'o"n\\e')
    package = _package(
        tmp_path, f"one = {{ git = '../o\"n\\e', branch = '{branch}' }}"
    )
    assert helpers.run(package) == "1\n"

    (entry,) = tomllib.loads(_lock(package))["package"]
    assert entry["source"] == {"git": '../o"n\\e', "branch": branch}
    locked = helpers.sacrist("build", "--locked", cwd=package)
    assert locked.returncode == 0, locked.stderr


def test_the_lockfile_is_only_written_once_every_dependency_is_resolved(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "1")
    one = 'one = { git = "../one", branch = "main" }'
    package = _package(
        tmp_path, f'{one}\ntwo = {{ git = "../two", branch = "main" }}'
    )
    assert helpers.errors(package) == [
        "dependency two: could not clone the repository"
    ]
    assert not (package / "sacrist.lock").exists()

    _library(tmp_path, "two", "2")
    assert helpers.run(package) == "1 2\n"
    lock = _lock(package)
    helpers.set_dependencies(
        package, f'{one}\ntwo = {{ git = "../two", branch = "gone" }}'
    )
    assert helpers.errors(package) == [
        'dependency two: the repository does not have the branch "gone"'
    ]
    assert _lock(package) == lock


def test_the_lockfile_is_replaced_and_not_written_over(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "1")
    helpers.git(tmp_path / "one", "tag", "--no-sign", "v1")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    assert helpers.run(package) == "1\n"
    old = _lock(package)
    # Another name of the same file, which shows what is written to it.
    (tmp_path / "old.lock").hardlink_to(package / "sacrist.lock")

    helpers.set_dependencies(package, 'one = { git = "../one", tag = "v1" }')
    assert helpers.run(package) == "1\n"

    assert _lock(package) != old
    assert (tmp_path / "old.lock").read_text(encoding="utf-8") == old


def test_a_library_that_does_not_build_is_locked(
    tmp_path: pathlib.Path,
) -> None:
    broken = helpers.commit(
        tmp_path / "one", {"CMakeLists.txt": 'message(FATAL_ERROR "broken")\n'}
    )
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    error = "dependency one: CMake could not configure the library"
    assert helpers.errors(package) == [error]
    assert _commits(package) == {"one": broken}

    _library(tmp_path, "one", "fixed")
    assert helpers.errors(package) == [error]
    # An entry that is removed is locked again.
    (package / "sacrist.lock").write_text("version = 1\n", encoding="utf-8")
    assert helpers.run(package) == "fixed\n"


def test_a_locked_commit_of_no_branch_or_tag_is_fetched(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _library(tmp_path, "one", "first")
    old = _library(tmp_path, "one", "old")
    # git clones a path with every commit in it, and a URL without these.
    url = (tmp_path / "one").as_uri()
    package = _package(tmp_path, f'one = {{ git = "{url}", branch = "main" }}')
    assert helpers.run(package) == "old\n"

    helpers.git(tmp_path / "one", "reset", "--hard", "HEAD~1")
    _library(tmp_path, "one", "new")
    _new_home(tmp_path, monkeypatch)

    assert helpers.run(package) == "old\n"
    assert _commits(package) == {"one": old}


def test_a_locked_commit_that_the_repository_lost_is_an_error(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lost = _library(tmp_path, "one", "old")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    assert helpers.run(package) == "old\n"
    lock = _lock(package)
    shutil.rmtree(tmp_path / "one")
    _library(tmp_path, "one", "new")
    _new_home(tmp_path, monkeypatch)

    # With the clone and without it.
    for _ in range(2):
        assert helpers.errors(package) == [
            (
                f"dependency one: the repository does not have the commit "
                f"{lost} of sacrist.lock: remove the [[package]] of one from "
                "the file to lock it again"
            )
        ]
    assert _lock(package) == lock

    (package / "sacrist.lock").write_text("version = 1\n", encoding="utf-8")
    assert helpers.run(package) == "new\n"


def test_the_hash_of_a_tag_is_not_a_locked_commit(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "1")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    helpers.git(
        tmp_path / "one",
        *("-c", "user.name=Test", "-c", "user.email=test@example.com"),
        *("tag", "--annotate", "--message=One", "v1"),
    )
    tag = helpers.git(tmp_path / "one", "rev-parse", "v1")
    lock = (
        'version = 1\n\n[[package]]\nname = "one"\n'
        'source = { git = "../one", branch = "main" }\n'
        f'commit = "{tag}"\n'
    )
    helpers.write(package, "sacrist.lock", lock)

    locked = helpers.sacrist("build", "--locked", cwd=package)

    assert locked.returncode == 1
    assert f"the repository does not have the commit {tag}" in locked.stderr
    assert _lock(package) == lock


@pytest.mark.parametrize("digits", [40, 10])
def test_a_commit_that_is_not_the_rev_of_its_entry_is_an_error(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, digits: int
) -> None:
    asked = _library(tmp_path, "one", "asked")
    other = _library(tmp_path, "one", "other")
    package = _package(
        tmp_path, f'one = {{ git = "../one", rev = "{asked[:digits]}" }}'
    )
    assert helpers.run(package) == "asked\n"
    # As a merge that was resolved badly leaves it.
    lock = _lock(package).replace(f'commit = "{asked}', f'commit = "{other}')
    helpers.write(package, "sacrist.lock", lock)
    _new_home(tmp_path, monkeypatch)

    for arguments in ((), ("--locked",)):
        built = helpers.sacrist("build", *arguments, cwd=package)
        assert built.returncode == 1
        assert built.stderr == (
            f"error: {package}/sacrist.lock: [[package]] #1: commit is "
            f'"{other}", which is not the rev of its source. Restore the '
            "file, or delete it to lock every dependency again\n"
        )
    assert _lock(package) == lock
    assert not (tmp_path / "another-home").exists()


def test_a_rev_that_is_not_the_hash_of_its_commit_is_refused(
    tmp_path: pathlib.Path,
) -> None:
    commit = _library(tmp_path, "one", "1")
    helpers.git(
        tmp_path / "one",
        *("-c", "user.name=Test", "-c", "user.email=test@example.com"),
        *("tag", "--annotate", "--message=One", "v1"),
    )
    tag = helpers.git(tmp_path / "one", "rev-parse", "v1")
    # A name that could be that of a hash.
    helpers.git(tmp_path / "one", "branch", "fffffff")
    package = _package(tmp_path, "one = {}")

    for rev in (tag, tag[:10], "fffffff"):
        helpers.set_dependencies(
            package, f'one = {{ git = "../one", rev = "{rev}" }}'
        )
        assert helpers.errors(package) == [
            (
                f'dependency one: the rev "{rev}" is not the hash of the '
                f"commit that it names, which is {commit}: set rev to that one"
            )
        ]
        assert not (package / "sacrist.lock").exists()


def test_the_file_that_a_linked_lockfile_points_to_is_written(
    tmp_path: pathlib.Path,
) -> None:
    for name in ("one", "two"):
        _library(tmp_path, name, "1")
    one = 'one = { git = "../one", branch = "main" }'
    package = _package(tmp_path, one)
    shared = tmp_path / "shared"
    shared.mkdir()
    link = package / "sacrist.lock"
    # The file is not there at first.
    link.symlink_to("../shared/locked")

    assert helpers.run(package) == "1\n"
    assert list(_commits(package)) == ["one"]
    helpers.set_dependencies(
        package, f'{one}\ntwo = {{ git = "../two", branch = "main" }}'
    )
    assert helpers.run(package) == "1\n"

    assert link.is_symlink()
    assert list(_commits(package)) == ["one", "two"]
    assert [path.name for path in shared.iterdir()] == ["locked"]


def test_a_lockfile_that_cannot_be_written_is_named(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "1")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    (package / "sacrist.lock").symlink_to("nowhere/sacrist.lock")

    assert helpers.errors(package) == [
        "could not write sacrist.lock: No such file or directory"
    ]


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes anywhere")
def test_a_directory_that_cannot_be_written_names_the_lockfile(
    tmp_path: pathlib.Path,
) -> None:
    _library(tmp_path, "one", "1")
    package = _package(tmp_path, "one = {}")
    (package / "build").mkdir()
    helpers.set_dependencies(
        package, 'one = { git = "../one", branch = "main" }'
    )
    package.chmod(0o555)
    try:
        assert helpers.errors(package) == [
            "could not write sacrist.lock: Permission denied"
        ]
    finally:
        package.chmod(0o755)


_ENTRY = f"""\
[[package]]
name = "one"
source = {{ git = "../one", branch = "main" }}
commit = "{"0" * 40}"
"""
_COMMIT_RULE = "but must be the whole hash of a commit, in lowercase"


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (
            "version = 1\n\n<<<<<<< HEAD\n",
            ":3:1: invalid TOML: Invalid statement",
        ),
        (
            "\ufeffversion = 1\n",
            (
                ":1:1: the file starts with a byte order mark, which a "
                "lockfile must not have"
            ),
        ),
        ("", ": version is missing: it must be an integer"),
        ('version = "1"', ': version is "1", but must be an integer'),
        ("version = true", ": version is true, but must be an integer"),
        (
            "version = 1\npackage = 1\n",
            ": package is 1, but must be an array of tables",
        ),
        (
            "version = 1\n[[packages]]\n",
            (
                ": packages is an array of tables, which the file does not "
                "take: did you mean package?"
            ),
        ),
        (
            "version = 1\n" + _ENTRY.replace("name", "nam"),
            ": [[package]] #1: unknown key nam: did you mean name?",
        ),
        (
            "version = 1\n" + _ENTRY.replace('"one"', '"../one"'),
            (
                ': [[package]] #1: name is "../one", but must be the name of a '
                "dependency"
            ),
        ),
        (
            "version = 1\n" + _ENTRY.replace("0" * 40, "../../src"),
            f': [[package]] #1: commit is "../../src", {_COMMIT_RULE}',
        ),
        (
            "version = 1\n" + _ENTRY.replace("0" * 40, "0" * 39),
            f': [[package]] #1: commit is "{"0" * 39}", {_COMMIT_RULE}',
        ),
        (
            # Longer than one hash and shorter than the other.
            "version = 1\n" + _ENTRY.replace("0" * 40, "0" * 41),
            f': [[package]] #1: commit is "{"0" * 41}", {_COMMIT_RULE}',
        ),
        (
            "version = 1\n" + _ENTRY.replace("{ git", '{ tag = "v1", git'),
            (
                ": the source of [[package]] #1: only one of tag, rev and "
                "branch may be set"
            ),
        ),
        (
            "version = 1\n" + _ENTRY.replace('git = "../one", ', ""),
            (
                ": the source of [[package]] #1: git is missing: it must be a "
                "string"
            ),
        ),
        (
            f"version = 1\n{_ENTRY}{_ENTRY}",
            ': [[package]] #2: name is "one", which another one has',
        ),
    ],
)
def test_a_damaged_lockfile_is_an_error(
    tmp_path: pathlib.Path, content: str, error: str
) -> None:
    _library(tmp_path, "one", "1")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    helpers.write(package, "sacrist.lock", content)

    expected = (
        f"sacrist.lock{error}. Restore the file, or delete it to lock every "
        "dependency again"
    )
    assert helpers.errors(package) == [expected]
    assert _lock(package) == content

    (package / "sacrist.lock").unlink()
    assert helpers.run(package) == "1\n"


def test_a_lockfile_that_is_not_text_is_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    (package / "sacrist.lock").write_bytes(b"\xff\xfe")

    assert helpers.errors(package) == [
        (
            "sacrist.lock: the file is not UTF-8 text. Restore the file, or "
            "delete it to lock every dependency again"
        )
    ]


def test_a_lockfile_with_a_carriage_return_alone_is_an_error(
    tmp_path: pathlib.Path,
) -> None:
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    (package / "sacrist.lock").write_bytes(b"version = 1 # x\r")

    (error,) = helpers.errors(package)
    assert error.startswith("sacrist.lock:1:16: invalid TOML: ")
    assert "character '\\r'. Restore the file, or delete it" in error


@pytest.mark.parametrize("version", [0, 2])
def test_a_lockfile_of_another_version_is_refused(
    tmp_path: pathlib.Path, version: int
) -> None:
    _library(tmp_path, "one", "1")
    package = _package(tmp_path, 'one = { git = "../one", branch = "main" }')
    # What the rest of it means is not known.
    content = f"version = {version}\nformat = 'new'\n"
    helpers.write(package, "sacrist.lock", content)

    assert helpers.errors(package) == [
        (
            f"sacrist.lock: the file has version {version} of the format, and "
            "this sacrist only knows version 1. Use a newer sacrist, or delete "
            "the file to lock every dependency again"
        )
    ]
    assert _lock(package) == content
