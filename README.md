# sacrist

sacrist is a command-line build tool and package manager for C++ projects: a
manifest, commands to build, test and benchmark, and git dependencies, without
writing CMake by hand.

sacrist compiles nothing itself. It fetches the dependencies, generates a CMake
project and has CMake build it, with Ninja and Clang.

**Status:** early development. `sacrist new`, `sacrist build` and `sacrist run`
work for a package with a single binary, in the `dev` profile.

The design and the release plan are in [docs/design.md](docs/design.md).

## Installation

sacrist needs Python 3.11 or later. Install it from a clone of this repository,
with [uv](https://docs.astral.sh/uv/) or with [pipx](https://pipx.pypa.io):

```sh
uv tool install .
pipx install .
```

To build projects, it needs these tools:

| Tool | Version | Where sacrist looks for it |
| --- | --- | --- |
| Clang | 19 or later | `clang++` in `PATH`, or the compiler that `CXX` names |
| lld | 19 or later | `ld.lld` beside Clang, or in `PATH` |
| CMake | 3.25 or later | `cmake` in `PATH` |
| Ninja | 1.11 or later | `ninja` in `PATH` |

`sacrist build` and `sacrist run` check them first, and report in one message
every tool that is missing, too old or does not answer. A check that passed is
remembered in `build/`, and is only repeated when a tool or one of `CC`, `CXX`
and `PATH` changes.

## Usage

```sh
sacrist new hello     # creates hello/ with sacrist.toml, src/main.cpp and .gitignore
cd hello
sacrist build         # builds the binary in build/dev/
sacrist run           # builds, then runs the binary
sacrist run -- a b    # whatever follows -- goes to the program
```

`build` and `run` work from the package root and from any directory below it.
`run` returns the exit code of the program.

### Environment

- `CXX` chooses the C++ compiler, by a name in `PATH` or by a path, which may be
  relative to the directory sacrist is started in. It has to be a single
  program, without arguments, and it has to be Clang: any other compiler is an
  error. `CC` is held to the same rules, although sacrist compiles no C yet.
- `CXXFLAGS` and `LDFLAGS` have no effect on the build. sacrist sets every flag
  itself and warns when one of them is set.
- Building with another compiler, or with a compiler that was replaced at the
  same path, rebuilds the package from scratch.

## Development

The devcontainer has every tool. Run the tests, the type checker and the linter
with uv, which creates the virtual environment on first use:

```sh
uv run pytest
uv run mypy
uv run ruff check
uv run ruff format --check
```

The tests are end-to-end: they run the `sacrist` command line on packages
created in temporary directories, and build them with the real toolchain.

Enable the git hooks once per clone:

```sh
git config core.hooksPath .githooks
```

They require [Conventional Commits](https://www.conventionalcommits.org)
messages and git flow: work happens in `feature/*`, `release/*` and `hotfix/*`,
and `main` and `develop` only receive merge commits (`git merge --no-ff`). The
devcontainer enables them by itself.

### Conventions

- Python code follows the
  [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html).
  ruff checks the part of it that a tool can check.
- C++ code, including what `sacrist new` writes, follows the
  [Google C++ Style Guide](https://google.github.io/styleguide/cppguide.html).
- Commit messages follow
  [Conventional Commits](https://www.conventionalcommits.org).
- Versions follow [Semantic Versioning](https://semver.org). While the version
  is `0.X.Y`, any release may break compatibility, and a breaking change raises
  the minor version. From `1.0.0` on, minor and patch versions keep
  compatibility: `1.3.0` is compatible with `1.2.0`, and only a new major
  version may break it. A breaking change is marked with `!` after the type of
  its commit, as in `feat!:`.
- [commitizen](https://commitizen-tools.github.io/commitizen/) writes
  `CHANGELOG.md` and sets the version at each release, from the commit messages
  since the last one. `feat` raises the minor version and is listed under
  Added; `fix`, `perf` and `revert` raise the patch version and are listed
  under Fixed, Changed and Removed. The other types are for changes that a user
  cannot notice, and are left out, as are the merge commits. The description of
  a listed commit is the changelog entry, so write it for the user.

### Releases

Releases follow git flow:

1. See what the release would hold, and its version `X.Y.Z`:
   `uv run cz bump --dry-run --yes`.
2. Create `release/X.Y.Z` from `develop`.
3. Run `uv run cz bump --yes`. It sets the version in `pyproject.toml` and
   `uv.lock`, writes `CHANGELOG.md`, commits as `chore(release): X.Y.Z` and
   tags that commit `vX.Y.Z`.
4. Merge the branch into `main` and into `develop`, each with
   `git merge --no-ff`, and delete it.
5. Push `main`, `develop` and the tag.

The tag is on the release commit, not on the merge into `main`, so that it is
in the history of `develop` too: commitizen finds the last release through it.

A fix to a released version goes the same way, in a `hotfix/X.Y.Z` branch
created from `main`, with `uv run cz bump --yes --increment PATCH`.
