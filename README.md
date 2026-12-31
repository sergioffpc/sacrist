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

sacrist needs Python 3.11 or later and, to build projects, Clang, lld, CMake 3.25
or later and Ninja. Install it from a clone of this repository, with
[uv](https://docs.astral.sh/uv/) or with [pipx](https://pipx.pypa.io):

```sh
uv tool install .
pipx install .
```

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
- Commit messages follow
  [Conventional Commits](https://www.conventionalcommits.org).
- Versions follow [Semantic Versioning](https://semver.org). Before 1.0.0, a
  minor version may break compatibility.
- Every change that a user can notice goes into
  [CHANGELOG.md](CHANGELOG.md), under `Unreleased`, in the branch that makes
  the change.

### Releases

Releases follow git flow. For a version `X.Y.Z`:

1. Create `release/X.Y.Z` from `develop`.
2. Set the version in `pyproject.toml`, run `uv lock`, and in `CHANGELOG.md`
   rename `Unreleased` to `[X.Y.Z] - <date>` and add an empty `Unreleased`
   above it. Commit as `chore(release): X.Y.Z`.
3. Merge the branch into `main` with `git merge --no-ff` and tag the merge
   commit `vX.Y.Z`.
4. Merge the branch into `develop` with `git merge --no-ff` and delete it.

A fix to a released version goes the same way, in a `hotfix/X.Y.Z` branch
created from `main`.
