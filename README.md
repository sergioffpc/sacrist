# sacrist

[![CI](https://github.com/sergioffpc/sacrist/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/sergioffpc/sacrist/actions/workflows/ci.yml)
[![CodeQL](https://github.com/sergioffpc/sacrist/actions/workflows/codeql.yml/badge.svg?branch=develop)](https://github.com/sergioffpc/sacrist/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/sergioffpc/sacrist/badge)](https://scorecard.dev/viewer/?uri=github.com/sergioffpc/sacrist)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

sacrist is a command-line build tool and package manager for C++ projects: a
manifest, commands to build, test and benchmark, and git dependencies, without
writing CMake by hand.

sacrist compiles nothing itself. It fetches the dependencies, generates a CMake
project and has CMake build it, with Ninja and Clang.

**Status:** early development. `sacrist new`, `sacrist build` and `sacrist run`
work for a package with a library, one or more binaries or both, in the `dev`
and `release` profiles.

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
| Clang | 21 or later | `clang++` in `PATH`, or the compiler that `CXX` names |
| Clang, for `.c` sources | 21 or later | `clang` beside `clang++`, or in `PATH`, or the compiler that `CC` names |
| lld | 21 or later | `ld.lld` beside Clang, or in `PATH` |
| CMake | 3.25 or later | `cmake` in `PATH` |
| Ninja | 1.11 or later | `ninja` in `PATH` |

`sacrist build` and `sacrist run` check them first, and report in one message
every tool that is missing, too old or does not answer. A check that passed is
remembered in `build/`, and is only repeated when a tool or one of `CC`, `CXX`
and `PATH` changes.

[ccache](https://ccache.dev) 4.11 or later is optional: see
[Compiler cache](#compiler-cache).

## Usage

```sh
sacrist new hello     # creates hello/ with sacrist.toml, src/main.cpp and .gitignore
cd hello
sacrist build         # builds the binary in build/dev/
sacrist run           # builds, then runs the binary
sacrist run -- a b    # whatever follows -- goes to the program
sacrist build --release   # builds the binary in build/release/
sacrist run --release     # builds in release, then runs the binary
sacrist run --bin tool    # runs one binary of a package that has several
```

`build` and `run` work from the package root and from any directory below it.
`run` returns the exit code of the program.

A package that `sacrist new` creates has the [strict preset](#strict-preset):
its build fails on any compiler warning of a long list.

### Profiles

`build` and `run` use the `dev` profile: no optimization, with debug
information and assertions (`-O0 -g`). With `--release` they use the `release`
profile: optimized and with `NDEBUG` defined (`-O3 -DNDEBUG`). Each profile has
its own directory below `build/`, so switching between them recompiles nothing.

### Standard and standard library

The `[package]` table of `sacrist.toml` sets both:

```toml
[package]
name = "hello"
version = "0.1.0"
edition = "2027"    # see "Strict preset"
cxx = 23            # 98, 11, 14, 17, 20, 23 or 26; 20 if left out
stdlib = "libc++"   # or "libstdc++", the default
```

GNU extensions are off: the compiler gets `-std=c++23`, not `-std=gnu++23`. A
change to either field takes effect on the next build.

### Editor

Each build leaves a `compile_commands.json` link in the package root, which
points to the commands of the profile built last.
[clangd](https://clangd.llvm.org) finds it by itself and then sees the same
flags as the build. `sacrist new` lists the link in `.gitignore`. A
`compile_commands.json` of your own, a file or a link that points outside
`build/`, is left alone, with a warning.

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

The library is written to the directory of the profile, `build/dev/` or
`build/release/`, next to the binaries, as `lib<package>.a` or
`lib<package>.so`. A build removes from the directory of its profile the
binaries and the library that the package no longer produces.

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
each to `<name>` in the directory of the profile, `build/dev/` or
`build/release/`, and all are linked to the library of the package.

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
`run` fails and lists the binaries of the package. `--bin` and `--release` go
together: `sacrist run --release --bin client`.

### Environment

- `CXX` chooses the C++ compiler, by a name in `PATH` or by a path, which may be
  relative to the directory sacrist is started in. It has to be a single
  program, without arguments, and it has to be Clang: any other compiler is an
  error.
- `CC` chooses the compiler of the `.c` sources, under the same rules. Without
  it, that is the `clang` beside the C++ compiler, or else the one in `PATH`.
  A `CC` that breaks the rules is an error even in a package with no C.
- `CXXFLAGS` and `LDFLAGS` have no effect on the build. sacrist sets every flag
  itself and warns when one of them is set.
- Building with another compiler, or with a compiler that was replaced at the
  same path, rebuilds the package from scratch. So does the first `.c` source
  of a package that was built without one.

### Warnings

The `[lints]` table of `sacrist.toml` sets the compiler warnings of the
package's code. Without a `preset`, it takes a list of warnings:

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

A package with no `[lints]` table gets `all` and `extra`, not as errors. A
change takes effect on the next build.

### Strict preset

`sacrist new` writes a manifest with the strict preset:

```toml
[package]
name = "hello"
version = "0.1.0"
edition = "2027"
cxx = 20

[lints]
preset = "strict"
```

- `preset = "strict"` turns on nearly every warning that Clang has, as errors:
  implicit conversions that lose a value, a `switch` that misses an
  enumerator, values that may be uninitialized or dangling, indexing and
  arithmetic on raw pointers, data used without its lock where the code is
  annotated for it, unused results, shadowed names, unreachable code, global
  objects with a constructor or a destructor, and much more. `"strict"` is the
  only preset.
- `edition` chooses the version of the list, as in Rust. `"2027"` is the first
  and so far the only edition, and the one of a package that sets none. The
  list of an edition never changes: a warning that a newer Clang brings comes
  with a new edition, which a package moves to when it is ready.
- `warnings` now adds to the list of the preset, and a name that starts with
  `no-` takes a warning out of it. This switches one warning off and keeps the
  rest:

  ```toml
  [lints]
  preset = "strict"
  warnings = ["no-global-constructors"]
  ```

  Beside a preset, `warnings` refuses `everything` and `no-everything`: the
  list of the preset is fixed, and what `-Weverything` means is not.
- `deny = false` leaves the warnings of the preset as warnings. With a preset,
  the default is `true`.
- Two warnings are left out of the list because a package cannot always
  satisfy them, and can be switched on by name: `weak-vtables`, which
  header-only code cannot pass, and `thread-safety-negative`, which reaches
  every caller of a function that takes a lock.

The preset is strict on purpose, and some ordinary code does not pass it. To
read the arguments of the program, mark the one place that touches the raw
pointers as unsafe, and use the span from there on:

```cpp
#include <cstddef>
#include <span>

int main(int argc, char** argv) {
#pragma clang unsafe_buffer_usage begin
  const std::span<char*> arguments(argv, static_cast<std::size_t>(argc));
#pragma clang unsafe_buffer_usage end
  // ...
}
```

`printf`, `memcpy` and the other functions of C that take a pointer are
refused too: use `std::cout`, `std::format` and the standard algorithms.

The preset is not a borrow checker, and it only checks thread safety where
the code is annotated. What it covers, what it cannot check, and every warning
of Clang that is left out of the list, with the reason, are in the
["Strict preset" section of the design](docs/design.md#strict-preset).

### Manifest

`sacrist.toml`, in the package root, is the manifest of the package. These are
all the tables and keys that it takes:

| Table | Key | Type | Default | What it sets |
| --- | --- | --- | --- | --- |
| `[package]` | `name` | string | required | The name of the package, of its library and of the binary of `src/main.cpp` |
| `[package]` | `version` | string | none | The version of the package |
| `[package]` | `edition` | string: `"2027"` | `"2027"` | The edition, which fixes what a preset of `[lints]` turns on |
| `[package]` | `cxx` | integer: `98`, `11`, `14`, `17`, `20`, `23` or `26` | `20` | The C++ standard |
| `[package]` | `stdlib` | string: `"libstdc++"` or `"libc++"` | `"libstdc++"` | The C++ standard library |
| `[package.metadata]` | any | any | none | Nothing: it belongs to other tools, and sacrist does not read it |
| `[lib]` | `type` | string: `"static"` or `"shared"` | `"static"` | The type of the library |
| `[lib]` | `whole-archive` | boolean | `false` | Whether a binary keeps every object of the static library |
| `[[bin]]` | `name` | string | required | The name of a binary |
| `[[bin]]` | `path` | string | required | The source of the binary, from the package root |
| `[lints]` | `preset` | string: `"strict"` | none | The preset: a fixed list of compiler warnings, as errors |
| `[lints]` | `warnings` | array of strings | `["all", "extra"]`; `[]` with a preset | The compiler warnings, by their names without `-W`. With a preset, they come on top of its list |
| `[lints]` | `deny` | boolean | `false`; `true` with a preset | Whether a warning is an error |

`[package]` is required. The other tables may be left out, and `[[bin]]` may
be repeated, once for each binary that it declares.

The name of a package has only letters (`a` to `z` and `A` to `Z`), digits,
`-` and `_`, and starts with a letter. `sacrist new` refuses a directory whose
name breaks the rule, and the name of a binary follows it too.

A mistake in the manifest is an error, found before anything is built. Every
mistake is reported in the same run, each in a line that says where it is and
what is accepted:

```
error: /home/me/hello/sacrist.toml: [package]: cxx is 21, but must be one of 98, 11, 14, 17, 20, 23 or 26
error: /home/me/hello/sacrist.toml: [[bin]] #2: path is "tools/report.cpp", which does not exist
error: /home/me/hello/sacrist.toml: unknown table [lint]: did you mean [lints]?
```

The lines follow the order `[package]`, `[lib]`, `[[bin]]`, `[lints]` and then
what sacrist does not know, and for each table what its keys hold comes before
what only the rest of the package shows, such as a `path` that does not exist.

- Invalid TOML is reported with its line and column, as in
  `sacrist.toml:3:6: invalid TOML`, or as `at the end of the file` for what
  does not end, and by itself: nothing else can be checked until it is fixed.
- A table or a key that is not in the list above is an error, with the closest
  name that is. Only `[package.metadata]` holds whatever is put there.
- The tables planned for later versions, `[dependencies]`,
  `[dev-dependencies]`, `[profile]`, `[override]` and `[workspace]`, are
  reported as not supported yet.
- `[[bin]] #2` is the second `[[bin]]` table of the file.
- What an error quotes from the manifest is written as TOML would have it, in
  one line, with control characters as escapes such as `\u001b`. A long name
  or value is cut, followed by `...` and its length.

sacrist used to ignore the tables and keys that it did not know, such as
`description` in `[package]` or a `[tool.x]` table. It refuses them now: move
what other tools read to `[package.metadata]`.

### Debugging

The `dev` profile builds with debug information. Its paths are relative to the
package root, so that the objects do not depend on where the package is checked
out. Because of that, start lldb in the package root:

```sh
cd hello
lldb build/dev/hello
```

Started in any other directory, lldb stops at a breakpoint but shows no source,
and warns about a "source file checksum mismatch". Started in another checkout
of the package, it shows the source of that one. Tell it where the root is,
before the program runs:

```
(lldb) settings set target.source-map . /path/to/hello
```

`__FILE__` is relative to the package root too, as in `src/main.cpp`.

### Compiler cache

When [ccache](https://ccache.dev) is in `PATH`, `sacrist build` and
`sacrist run` compile through it, with nothing to configure: C++ and C
sources, in the `dev` and the `release` profile. A build then takes
from the cache the objects that were already compiled from the same sources:
after the `build` directory was deleted, or in another clone or worktree of the
same package. Without ccache, the build is the same, only slower, and the
objects are byte for byte the same.

sacrist needs ccache 4.11 or later, and was tested with 4.12.3. It checks the
`ccache` it finds together with the other tools. One that is older, fails or
does not answer is left out: the build goes on without it, and a line that
starts with `warning: building without ccache` says why. The warning is
printed when the check runs, not at every build. A package whose path has a
`:` in it is built without ccache too, which cannot handle such a path.

Installing, removing or replacing ccache takes effect on the next build, which
compiles every source of the package again.

To turn the cache off, set `CCACHE_DISABLE`:

```sh
CCACHE_DISABLE=1 sacrist build
```

The variable belongs to ccache, and so do its rules. Any value turns the cache
off, `true`, `yes` and the empty value included, except the ones that read as
"false": ccache refuses `0`, `false`, `no` and `disable`, in any case, with an
"invalid boolean" error, and the build fails. To turn the cache back on, unset
the variable.

The cache is the user's own: its directory, its size limit and the rest of the
configuration are those that `ccache --show-config` shows, and sacrist never
writes to that configuration. For its own builds only, sacrist sets three
settings on the command line of ccache, which override the configuration file
and the environment:

| Setting | Value | Overrides |
| --- | --- | --- |
| `base_dir` | the package root | `CCACHE_BASEDIR` |
| `depend_mode` | `true` | `CCACHE_DEPEND`, `CCACHE_NODEPEND` |
| `absolute_paths_in_stderr` | `true` | `CCACHE_ABSSTDERR`, `CCACHE_NOABSSTDERR` |

`ccache --show-stats` shows the hits and `ccache --clear` empties the cache.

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
3. Merge it with a merge commit, on GitHub or with `gh pr merge <number> --merge`.
   Give the pull request a Conventional Commits title: GitHub uses it, followed
   by the number of the pull request, as the message of the merge commit.

### Conventions

- Python code follows the
  [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html).
  ruff checks the part of it that a tool can check.
- C++ code, including what `sacrist new` writes, follows the
  [Google C++ Style Guide](https://google.github.io/styleguide/cppguide.html),
  with one exception: a header starts with `#pragma once` and has no include
  guard. A guard's name is one more thing to invent, keep unique and rename
  when the file moves.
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
  cannot notice, and are left out, as are the merge commits: those that say
  "merge", and those of GitHub, which end with the number of a pull request.
  The description of a listed commit is the changelog entry, so write it for
  the user.
- Between releases, `CHANGELOG.md` has an "Unreleased" section. Nobody edits
  the file: `uv run cz changelog` rewrites it from the commits, a release does
  the same, and the "Changelog" job of CI shows the section as it stands on
  `develop` after every merge.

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

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## License

sacrist is under the [MIT License](LICENSE).
