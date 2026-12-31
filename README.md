# sacrist

sacrist is a command-line build tool and package manager for C++ projects: a
manifest, commands to build, test and benchmark, and git dependencies, without
writing CMake by hand.

sacrist compiles nothing itself. It fetches the dependencies, generates a CMake
project and has CMake build it, with Ninja and Clang.

**Status:** early development. `sacrist new`, `sacrist build` and `sacrist run`
work for a package with a library, one or more binaries or both, in the `dev`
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
sacrist run --bin tool  # runs one binary of a package that has several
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
- `src/main.cpp`, whatever is in `src/bin/`, the binaries declared in
  `[[bin]]` and the tests, named `*_test.cpp` (or `.cc`, `.cxx`, `.c`), are
  not part of the library. Neither are hidden files and directories.
- The path of a source, from the package root, cannot have a `;`, a `\`, a
  `$`, a `|` or a line break: CMake and Ninja cannot carry them.
- The public headers go in `include/<package>/`, with the hyphens of the
  package name turned into `_`: `include/my_project/` for `my-project`. A
  header elsewhere in `include/` gives a warning.
- `src/` is an include directory for the library and the binaries of the
  package only, so `src/text/words.cpp` includes `src/detail.h` as `"detail.h"`.
- A package with no binary is a library alone. A package with files in
  `include/` and no library sources is header-only.

The library is static by default, and its code is always position-independent.
The `[lib]` table of `sacrist.toml` changes that:

```toml
[lib]
type = "shared"       # "static" by default
whole-archive = true  # false by default
```

A binary only takes from a static library the object files that something
refers to. A source that only registers itself, through the constructor of a
global object, is dropped, unless `whole-archive` is `true`. A shared library
keeps everything, so the option changes nothing there.

The library is written to `build/dev/`, next to the binaries, as
`lib<package>.a` or `lib<package>.so`. A build removes from there the binaries
and the library that the package no longer produces.

### Binaries

```
hello/
├── sacrist.toml
├── src/
│   ├── main.cpp      # the binary hello
│   └── bin/
│       ├── client.cpp    # the binary client
│       └── server/       # the binary server, made of every source here
│           ├── main.cpp
│           └── port.cpp
└── tools/
    └── report.cpp    # a binary, once declared in [[bin]]
```

A package can have several binaries. All of them are built by `sacrist build`,
each to `build/dev/<name>`, and all are linked to the library of the package.

- `src/main.cpp` is the binary with the name of the package.
- Each source in `src/bin/` is a binary with the name of the file, without
  its extension.
- Each directory in `src/bin/` with a `main.cpp` is a binary with the name of
  the directory. Every source in the directory and below is part of it, and
  the directory is one of its include directories. A directory with no
  `main.cpp` is ignored.
- A `[[bin]]` table of `sacrist.toml` declares a binary anywhere else, with
  its `name` and the `path` of its source from the package root:

  ```toml
  [[bin]]
  name = "report"
  path = "tools/report.cpp"
  ```

  The `path` is a source file inside the package. With the `path` of a binary
  of the cases above, the table gives that binary another name, which is also
  how a file whose name cannot name a binary gets one. Two tables with the
  same `path` are an error.

The name of a binary follows the rules of the name of a package: letters,
digits, `-` and `_`, starting with a letter. Two binaries with the same name
are an error. Hidden files and directories and the tests, named `*_test.cpp`,
are not binaries, and the paths of the sources have the limits of those of the
library.

`sacrist run` runs the binary of a package that has only one. With several,
`--bin <name>` chooses one; without it, or with a name that no binary has,
`run` fails and lists the binaries of the package.

### Warnings

The `[lints]` table of `sacrist.toml` sets the compiler warnings of the
package's code:

```toml
[lints]
warnings = ["all", "extra", "no-unused-parameter"]
deny = true
```

- `warnings` lists the warnings by the name the compiler gives them, without
  the `-W` of the flag: `"shadow"` switches `-Wshadow` on and
  `"no-unused-parameter"` switches `-Wunused-parameter` off. The list replaces
  the default, `["all", "extra"]`, so keep those two in it to add to them. An
  empty list leaves only the warnings that the compiler has on by itself.
- `deny = true` turns the warnings into errors, so that a build with a warning
  fails. The default is `false`. It is the only way to do so, and it covers
  every warning: `warnings` refuses `error`, `no-error` and their
  `error=<name>` and `no-error=<name>` forms.

A change takes effect on the next build.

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
and `main` and `develop` only receive merge commits. The devcontainer enables
them by itself.

### Pull requests

`main` and `develop` only change through pull requests. A ruleset on GitHub
refuses a direct push to them, their deletion and a rewrite of their history,
and only allows merge commits.

1. Push the branch and open a pull request against `develop`.
2. Have it reviewed, and resolve every review thread: GitHub does not merge a
   pull request with an open one.
3. Merge it with a merge commit whose message follows the convention:

   ```sh
   gh pr merge <number> --merge --subject "<type>: merge <branch> into develop"
   ```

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
4. Push the branch and the tag, and open two pull requests from the branch:
   one against `main` and one against `develop`.
5. Merge both, as in "Pull requests", and delete the branch.

The tag is on the release commit, not on the merge into `main`, so that it is
in the history of `develop` too: commitizen finds the last release through it.

A fix to a released version goes the same way, in a `hotfix/X.Y.Z` branch
created from `main`, with `uv run cz bump --yes --increment PATCH`.
