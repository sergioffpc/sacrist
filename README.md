# sacrist

sacrist is a command-line build tool and package manager for C++ projects: a
manifest, commands to build, test and benchmark, and git dependencies, without
writing CMake by hand.

sacrist compiles nothing itself. It fetches the dependencies, generates a CMake
project and has CMake build it, with Ninja and Clang.

**Status:** early development. `sacrist new`, `sacrist build` and `sacrist run`
work for a package with a library, a single binary or both, in the `dev`
profile.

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

### Library

```
hello/
├── sacrist.toml
├── include/hello/    # public headers: #include "hello/greeting.h"
└── src/
    ├── greeting.cpp  # the library, with its private headers
    └── main.cpp      # the binary, linked to the library
```

The sources in `src/` and its subdirectories are built as the library of the
package, and `src/main.cpp` as its binary, which is linked to the library.
Nothing has to be declared: a source added or removed is picked up by the next
build.

- Sources are `.cpp`, `.cc`, `.cxx` and `.c` files. A `.cppm` is an error: C++
  modules are not supported.
- `src/main.cpp`, whatever is in `src/bin/` and the tests, named `*_test.cpp`
  (or `.cc`, `.cxx`, `.c`), are not part of the library. Neither are hidden
  files and directories.
- The path of a source, from the package root, cannot have a `;`, a `\`, a
  `$`, a `|` or a line break: CMake and Ninja cannot carry them.
- The public headers go in `include/<package>/`, with the hyphens of the
  package name turned into `_`: `include/my_project/` for `my-project`. A
  header elsewhere in `include/` gives a warning.
- `src/` is an include directory for the library and the binary of the package
  only, so `src/text/words.cpp` includes `src/detail.h` as `"detail.h"`.
- A package with no `src/main.cpp` is a library alone. A package with files in
  `include/` and no library sources is header-only.

The library is static by default, and its code is always position-independent.
The `[lib]` table of `sacrist.toml` changes that:

```toml
[lib]
type = "shared"       # "static" by default
whole-archive = true  # false by default
```

The binary only takes from a static library the object files that something
refers to. A source that only registers itself, through the constructor of a
global object, is dropped, unless `whole-archive` is `true`. A shared library
keeps everything, so the option changes nothing there.

The library is written to `build/dev/`, next to the binary, as `lib<package>.a`
or `lib<package>.so`. A build removes from there the binary and the library
that the package no longer produces.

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
