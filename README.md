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
uv run ruff check src tests
uv run ruff format --check src tests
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
