# sacrist

[![CI](https://github.com/sergioffpc/sacrist/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/sergioffpc/sacrist/actions/workflows/ci.yml)
[![CodeQL](https://github.com/sergioffpc/sacrist/actions/workflows/codeql.yml/badge.svg?branch=develop)](https://github.com/sergioffpc/sacrist/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/sergioffpc/sacrist/badge)](https://scorecard.dev/viewer/?uri=github.com/sergioffpc/sacrist)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/19119/badge)](https://www.bestpractices.dev/projects/19119)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

sacrist is a command-line build tool and package manager for C++ projects.
You write a short manifest and put your sources where sacrist expects them;
it builds, runs and, as it grows, tests your code and fetches its
dependencies, without a line of CMake written by hand.

- [Why sacrist](#why-sacrist)
- [Installation](#installation): [requirements](#requirements),
  [installing](#installing), [updating](#updating),
  [uninstalling](#uninstalling)
- [Usage](#usage): [a first package](#a-first-package),
  [commands](#commands), and one section for each thing sacrist does
- [Contributing](#contributing), [Security](#security), [License](#license)

## Why sacrist

Starting a C++ project means writing a build before writing any code: which
generator, which flags, where the outputs go, how the editor finds the
compile commands, how a dependency is fetched and built. Every project
answers these again, each a little differently, and none of the answers is
what the project is about.

sacrist answers them once:

- **Convention instead of configuration.** `src/main.cpp` is the binary,
  the rest of `src/` is the library, `include/<package>/` holds the public
  headers. A source that is added is built; nothing is declared.
- **One small manifest.** `sacrist.toml` says the name of the package, the
  C++ standard and what differs from the defaults. A mistake in it is
  reported with what is accepted, all mistakes at once.
- **The same build everywhere.** sacrist sets every flag itself, ignores
  `CXXFLAGS` and `LDFLAGS`, and makes the paths in the objects relative to the
  package: two checkouts of a package produce the same objects, and share them
  through ccache. Only the tests that [run its binaries](#running-the-binaries)
  have the path of the package in them.
- **One toolchain, checked.** Clang, lld, CMake and Ninja, tested before every
  build that could be affected, with one message that names everything that
  is missing or too old.

sacrist compiles nothing itself. It generates a CMake project in `build/` and
has CMake build it, with Ninja and Clang. It runs on Linux, on x86-64 and
arm64; macOS is untested.

**Status:** early development, released as `0.X.Y`. `sacrist new`,
`sacrist build` and `sacrist run` work for a package with a library, one or
more binaries or both, in the `debug` and `release` profiles, with
[dependencies](#dependencies) from git that install a CMake package.
`sacrist test` runs the [unit tests](#unit-tests) and the
[integration tests](#integration-tests) of a package, and `sacrist bench` its
[benchmarks](#benchmarks). Workspaces and plugins are planned: the design and
the release plan are in [docs/design.md](docs/design.md), and what changed is in
[CHANGELOG.md](CHANGELOG.md).

## Installation

### Requirements

sacrist itself needs Python 3.11 or later, and one of
[pipx](https://pipx.pypa.io) and [uv](https://docs.astral.sh/uv/) to install
it. To build projects, it needs these tools:

| Tool | Version | Where sacrist looks for it |
| --- | --- | --- |
| Clang | 22 | `clang++` in `PATH`, or the compiler that `CXX` names |
| Clang, for `.c` sources | 22 | `clang` beside `clang++`, or in `PATH`, or the compiler that `CC` names |
| lld | 22 | `ld.lld` beside Clang, or in `PATH` |
| CMake | 4.2.3 or later | `cmake` in `PATH` |
| Ninja | 1.11 or later | `ninja` in `PATH` |
| git, to clone [dependencies](#dependencies) | 2.29 or later | `git` in `PATH` |

`sacrist build`, `run`, `test` and `bench` check them first, and report in one
message every tool that is missing, of another version or does not answer. A
check that passed is remembered in `build/`, and is only repeated when a tool or
one of `CC`, `CXX` and `PATH` changes.

CMake 4.2.3 is that of Ubuntu 26.04, which sacrist is tested with: if yours is
older, get another from <https://cmake.org/download/> or with
`pip install cmake`.

git is only needed by a command that uses a dependency, or has to find the commit
of one for [the lockfile](#the-lockfile). In a new package, `sacrist test` and
`sacrist bench` need it, and `sacrist build` and `sacrist run` do not.

A package from `sacrist new` needs these and nothing else. One with the
[strict preset](#strict-preset) also needs libc++ 22, the standard library of
LLVM, and the sanitizer runtimes of Clang 22. The same check says when libc++ is
missing. A strict package that sets `stdlib = "libstdc++"` does not need it. Any
other package only needs it for `stdlib = "libc++"`, and the check does not look
for it.

A package with `[dependencies]` or `[dev-dependencies]`, as a new one has, also
needs the C compiler, whether it has `.c` sources or not: a dependency may have
some.

[ccache](https://ccache.dev) 4.11 or later is optional: see
[Compiler cache](#compiler-cache).

On Ubuntu 26.04, the packages are `clang-22`, `lld-22`, `cmake`,
`ninja-build` and `git`. The [strict preset](#strict-preset) also needs
`libc++-22-dev`, `libc++abi-22-dev` and `libclang-rt-22-dev`, and `ccache` is
optional. The compiler is then called `clang++-22`, so set `CXX=clang++-22`. The
`.devcontainer/` of this repository is a working environment with all of them.

### Installing

sacrist is not on PyPI yet: it is installed from this repository. Both ways
below put a `sacrist` command in your `PATH` and keep sacrist in an
environment of its own, apart from the Python packages of the system.

With pipx, straight from GitHub:

```sh
pipx install git+https://github.com/sergioffpc/sacrist
```

With uv, from a clone:

```sh
git clone https://github.com/sergioffpc/sacrist
uv tool install ./sacrist
```

uv cannot install from the URL: the repository uses SHA-256 object names,
which the git cache of uv does not handle, and `uv tool install git+https://...`
fails with "mismatched algorithms". pipx from a clone works too:
`pipx install ./sacrist`.

Check that it works:

```sh
sacrist --help
```

If the shell does not find `sacrist`, the directory of the tools is not in
`PATH`: run `pipx ensurepath` or `uv tool update-shell`, and open a new shell.

### Updating

With pipx, when it was installed from GitHub:

```sh
pipx upgrade sacrist
```

From a clone, bring the clone up to date and install again:

```sh
git -C sacrist pull
uv tool install --reinstall ./sacrist    # or: pipx install --force ./sacrist
```

An update may change the flags of a build, and then the next `sacrist build`
of a package recompiles it. While the version is `0.X.Y`, an update may also
refuse a manifest that the version before accepted:
[CHANGELOG.md](CHANGELOG.md) says what changed.

### Uninstalling

```sh
pipx uninstall sacrist      # if it was installed with pipx
uv tool uninstall sacrist   # if it was installed with uv
```

That removes the command and its environment. sacrist keeps no configuration.
What is left is safe to delete:

- the `build/` directory of each package;
- the `compile_commands.json` link in the root of each package;
- `~/.sacrist`, or the directory that `SACRIST_HOME` names, with the clones
  and the builds of the [dependencies](#dependencies).

The objects that ccache stored belong to ccache: `ccache --clear` empties its
cache. The clone, if there is one, is an ordinary directory.

## Usage

### A first package

```sh
sacrist new hello
cd hello
sacrist run
sacrist test
sacrist bench
```

`sacrist new hello` creates the directory `hello/`, with a git repository and a
package that has one function, and a test and a benchmark of it:

```
hello/
├── .git/
├── .gitignore
├── sacrist.toml           # the manifest
├── sacrist.lock           # the commits of the dependencies
├── include/hello/
│   └── hello.h
├── src/
│   ├── hello.cpp          # the library
│   ├── hello_test.cpp     # a unit test of the library
│   └── main.cpp           # the binary
└── bench/
    └── hello_bench.cpp    # a benchmark of the library
```

The files of the library and its namespace have the name of the package, with a
`-` as a `_`: the function is `hello::Hello`. If a keyword, a macro, a function of
the C library or another file has that name, they are called `<name>_lib`. In a
package named `log`, the function is `log_lib::Hello`. Of a name with more than
54 characters, they have the first 54.

- `sacrist run` builds the library and the binary, `build/debug/hello`, and runs
  it: it prints `Hello, world!`.
- `sacrist test` builds and runs the [unit tests](#unit-tests), with
  [GoogleTest](https://github.com/google/googletest).
- `sacrist bench` builds and runs the [benchmarks](#benchmarks), with
  [Google Benchmark](https://github.com/google/benchmark).

The two libraries are
[dependencies](#dependencies-for-tests-and-benchmarks) like any other. The first
`sacrist test` clones and builds one, and the first `sacrist bench` the other.
`sacrist run` needs neither of them, nor the network. From here, edit the
sources, add others beside them, and run again: only what changed is compiled.

An [editor](#editor) with clangd sees what the last command built: it finds the
headers of GoogleTest after `sacrist test`, and those of Google Benchmark after
`sacrist bench`.

The package has the [default preset](#presets): the usual compiler warnings,
which do not fail the build. In place of the first command above,
`sacrist new --preset strict hello` creates a package that refuses unsafe code
from its first line, with the [strict preset](#strict-preset). That one
[needs more to be installed](#requirements).

For a library with no binary, use `sacrist new --lib`: see
[A package that is a library](#a-package-that-is-a-library).

The repository has no commit and nothing staged: what goes in the first one is
up to you. The name of its branch comes from your git configuration. Inside an
existing repository, `sacrist new` creates no other, and with `--vcs none` it
never does; `.gitignore` is written all the same. If git is missing or fails,
the package is created without a repository, and a warning says why.

### Commands

| Command | What it does |
| --- | --- |
| `sacrist new <name>` | Creates the package `<name>` in a new directory of that name, with a git repository |
| `sacrist new --lib <name>` | Creates it as a [library](#a-package-that-is-a-library), with no binary. `--bin` is the default |
| `sacrist new --vcs none <name>` | Creates it without a git repository |
| `sacrist new --preset strict <name>` | Creates it with the [strict preset](#strict-preset) |
| `sacrist add <name> --git <url>` | Adds a [dependency](#adding-and-removing-dependencies) to `sacrist.toml` and to `sacrist.lock`. `--tag`, `--rev` or `--branch` chooses the commit, and `--dev` adds it to `[dev-dependencies]` |
| `sacrist remove <name>` | Takes a dependency out of both files. `--dev` takes it from `[dev-dependencies]` |
| `sacrist build` | Builds the library and every binary of the package, in `build/debug/` |
| `sacrist build --release`, `sacrist build -r` | Builds them optimized, in `build/release/` |
| `sacrist run` | Builds, then runs the binary of the package |
| `sacrist run a b` | Passes `a b` to the program |
| `sacrist run -- --help` | Passes whatever follows `--`. It is needed when the first argument starts with `-` |
| `sacrist run --release` | Builds in release, then runs the binary |
| `sacrist build --locked`, `sacrist run --locked` | Fails if [`sacrist.lock`](#the-lockfile) needs to change |
| `sacrist build -v`, `sacrist run -v` | Shows the [commands](#the-commands-of-a-build) of the build. `--verbose` is the same |
| `sacrist build --timings` | Builds from nothing, and reports [where the time goes](#where-the-time-of-a-build-goes) |
| `sacrist run --bin <name>` | Runs one binary of a package that has several |
| `sacrist test` | Builds the [unit tests](#unit-tests) and the [integration tests](#integration-tests) of the package, with the [binaries that these may run](#running-the-binaries), then runs them. It takes `--release`, `--locked` and `-v`, as `sacrist build` does |
| `sacrist test Hello` | Runs the tests with `Hello` in their names, or those that a [GoogleTest filter](#choosing-the-tests-to-run) matches |
| `sacrist test --lib` | Builds and runs the unit tests alone |
| `sacrist test --test <name>` | Builds and runs one integration test, or several if it is repeated |
| `sacrist test -- a b` | Passes `a b` to each test binary |
| `sacrist bench` | Builds the [benchmarks](#benchmarks) of the package in release, then runs them one by one. It takes `--locked` and `-v` too |
| `sacrist bench --bench <name>` | Builds and runs one benchmark, or several if it is repeated |
| `sacrist bench -- a b` | Passes `a b` to each benchmark |
| `sacrist clean` | Deletes the `build/` directory of the package |
| `sacrist cache` | Shows the space that the [clones and the builds](#the-cache) of dependencies take |
| `sacrist cache --prune 30d` | Deletes those that were not used for 30 days |
| `sacrist --help`, `sacrist <command> --help` | Shows the commands, or the options of one |

The options of sacrist come before the first argument of the program, and
whatever comes after it is for the program. `test` and `bench` take the
arguments of the tests and of the benchmarks after `--` alone. `--verbose` and
`--locked` may come before the command too, as in `sacrist -v build`. The name of
an option cannot be cut: `--rel` is an error.

`add`, `remove`, `build`, `run`, `test`, `bench` and `clean` work from the
package root and from any directory below it. `run` returns the exit code of the
program. A command that fails prints lines that start with `error:` and returns a
status that is not zero.

`sacrist clean` deletes `build/` and nothing else: the dependencies stay in
[the cache](#the-cache), and the `compile_commands.json` link stays for the next
build, which fills `build/` again. It follows no link, so if `build` itself is
one, the link goes and what it points to stays. As for a build, a mistake in
`sacrist.toml` is an error.

#### The commands of a build

A build shows its progress and what the compiler has to say. With `-v`, or
`--verbose`, it also shows each command that builds the package and its
dependencies, and all that it prints: those of git and of CMake, which start
with `+`, and those of the compiler and the linker, with every flag. Only what
the build has to do is shown: to see the command of a source that is up to date,
look for it in `compile_commands.json`.

All of it goes to stderr, so with `sacrist run -v` stdout still has only what the
program prints. The option changes nothing in what is built.

#### Where the time of a build goes

`sacrist build --timings` builds the package and writes a report of what took
how long, a page to open in a browser:

```
timing report saved to /home/me/hello/build/timings/sacrist-timing-20270101T173850Z.html
```

The last report is also in `build/timings/sacrist-timing.html`. It has:

- a timeline, with what ran at the same time;
- the dependencies, and which ones came from [the cache](#the-cache);
- each source and each link, with the time that Clang took to read the source
  and to optimize it;
- the headers and the templates that took the longest in all the sources
  together, and in how many sources each one is.

The report is one file that loads nothing, so it can be sent to somebody else.

To measure a whole build, the option compiles every source of the package again,
without [ccache](#compiler-cache), in a directory of its own that it then
deletes. The usual build, its binaries and `compile_commands.json` stay as they
were. The dependencies are the exception: they come from the cache, or are built
and stay there for the next build. `--release` measures a build in release.

If the build fails, the report has what was done until then, without what
failed. There is none if nothing was compiled before that, or if the build was
interrupted. `sacrist clean` deletes the reports with the rest of `build/`.

The sections below describe one thing each: [profiles](#profiles),
[the standard and its library](#standard-and-standard-library),
[the editor](#editor), [the library](#library), [binaries](#binaries),
[unit tests](#unit-tests), [integration tests](#integration-tests),
[benchmarks](#benchmarks), [dependencies](#dependencies),
[the environment](#environment), [warnings](#warnings), [presets](#presets),
[errors as values](#errors-as-values), [the manifest](#manifest),
[debugging](#debugging) and [the compiler cache](#compiler-cache).

### Profiles

`build`, `run` and `test` use the `debug` profile: no optimization, with debug
information and assertions (`-O0 -g`). With `--release` they use the `release`
profile: optimized and with `NDEBUG` defined (`-O3 -DNDEBUG`). `bench` always
uses `release`. Each profile has its own directory below `build/`, so switching
between them recompiles nothing.

The `[profile.debug]` and `[profile.release]` tables of `sacrist.toml` take one
key so far, `hardening`, which sets how much the standard library checks in
that profile:

```toml
[profile.release]
hardening = "fast"   # "none", "fast", "extensive" or "debug"
```

| Value | With libc++ | With libstdc++ |
| --- | --- | --- |
| `"none"` | No checks | No checks |
| `"fast"` | The checks that matter for security and cost little, such as an index out of the bounds of a `std::vector` or a `std::span` | `_GLIBCXX_ASSERTIONS` |
| `"extensive"` | Those, and more that cost little | `_GLIBCXX_ASSERTIONS`: libstdc++ has nothing between it and the next one |
| `"debug"` | Every check, with a message | `_GLIBCXX_ASSERTIONS` and `_GLIBCXX_DEBUG`, which also checks iterators and is slow |

The value `"debug"` is a mode of the standard library and not the `debug`
profile: either profile can have it. With the strict preset, it is the default
of the `debug` profile, and `"extensive"` is that of `release`. Without the
strict preset, a profile that does not set `hardening` has what the standard
library does by itself. With libstdc++, `"debug"` changes the layout of the
containers: code that was built without it cannot be given a container of the
package.

### Standard and standard library

The `[package]` table of `sacrist.toml` sets both:

```toml
[package]
name = "hello"
version = "0.1.0"
edition = "2027"    # see "Presets"
cxx = 23            # 98, 11, 14, 17, 20, 23 or 26; 23 if left out
stdlib = "libc++"   # or "libstdc++"
```

Without `stdlib`, a package with the [strict preset](#strict-preset) gets
libc++, and any other package gets libstdc++.

GNU extensions are off: the compiler gets `-std=c++23`, not `-std=gnu++23`. A
change to either field takes effect on the next build. The sources that
`sacrist new` writes need C++17 or later, and so does GoogleTest.

### Editor

Each build leaves a `compile_commands.json` link in the package root, which
points to the commands of the profile built last. Those of the
[unit tests](#unit-tests), the [integration tests](#integration-tests) and the
[benchmarks](#benchmarks) are among them, but if they need a library of their
own, only once `sacrist test` or `sacrist bench` has built it in that profile.
[clangd](https://clangd.llvm.org) finds it by itself and then sees the same
flags as the build. `sacrist new` lists the link in `.gitignore`. A
`compile_commands.json` of your own, a file or a link that points outside
`build/`, is left alone, with a warning.

### Library

```
hello/
├── sacrist.toml
├── include/hello/    # public headers: #include "hello/hello.h"
└── src/
    ├── hello.cpp     # the library, with its private headers
    └── main.cpp      # the binary, linked to the library
```

The sources in `src/` and its subdirectories are built as the library of the
package, and `src/main.cpp` as its binary, which is linked to the library.
Nothing has to be declared: a source added or removed is picked up by the next
build.

- Sources are `.cpp`, `.cc`, `.cxx` and `.c` files. A `.cppm` is an error: C++
  modules are not supported.
- `src/main.cpp`, whatever is in `src/bin/`, the binaries declared in
  `[[bin]]` and the [unit tests](#unit-tests), named `*_test.cpp` (or `.cc`,
  `.cxx`, `.c`), are not part of the library. Neither are hidden files and
  directories.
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
keeps everything, so the option changes nothing there, with one exception:
under the [strict preset](#strict-preset), a binary that refers to nothing in
the shared library is not linked to it at all, unless `whole-archive` is
`true`.

The library is written to the directory of the profile, `build/debug/` or
`build/release/`, next to the binaries, as `lib<package>.a` or
`lib<package>.so`. A build removes from the directory of its profile the
binaries and the library that the package no longer produces.

#### A package that is a library

```sh
sacrist new --lib shapes
```

It creates what [`sacrist new`](#a-first-package) does, without `src/main.cpp`:

```
shapes/
├── .git/
├── .gitignore
├── sacrist.toml
├── sacrist.lock
├── include/shapes/
│   └── shapes.h           # the public header
├── src/
│   ├── shapes.cpp         # the library
│   └── shapes_test.cpp    # a unit test of the library
└── bench/
    └── shapes_bench.cpp   # a benchmark of the library
```

`sacrist build` builds `build/debug/libshapes.a`, and `sacrist test` and
`sacrist bench` work as in any package. `sacrist run` is an error, as there is
no binary to run. Nothing in `sacrist.toml` says that the package is a library:
add a `src/main.cpp`, and it has a binary too.

Another package can use the library once it is committed and has a tag, here
`v0.1.0`. sacrist does not read the `sacrist.toml` of a dependency yet, so for
now that package needs a [recipe](#libraries-without-a-cmake-package), which
names each source of the library:

```toml
[dependencies]
shapes = { git = "../shapes", tag = "v0.1.0" }
```

```cmake
# cmake/shapes.cmake
add_library(shapes ${shapes_SOURCE_DIR}/src/shapes.cpp)
target_include_directories(shapes PUBLIC ${shapes_SOURCE_DIR}/include)
```

```cpp
#include <iostream>

#include "shapes/shapes.h"

int main() { std::cout << shapes::Hello("shapes") << "\n"; }
```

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
each to `<name>` in the directory of the profile, `build/debug/` or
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
- A `[[bin]]` table with no `path` is the binary that one of the first three
  cases gives that `name`, and changes nothing in it:

  ```toml
  [[bin]]
  name = "client"
  ```

  This is `src/bin/client.cpp`, or `.cc`, `.cxx` or `.c`, or the directory
  `src/bin/client/` with its `main.cpp`. With the name of the package, it may
  be `src/main.cpp` too. The name has to be the same, with `-` and `_` as they
  are. It is an error if there is none of them, if there is more than one, or
  if the only one is the `path` of another table.

The name of a binary follows the rules of the name of a package: letters,
digits, `-` and `_`, starting with a letter. Two binaries with the same name
are an error. Hidden files and directories and the tests, named `*_test.cpp`,
are not binaries, and the paths of the sources have the limits of those of the
library.

`sacrist run` runs the binary of a package that has only one. With several,
`--bin <name>` chooses one; without it, or with a name that no binary has,
`run` fails and lists the binaries of the package. It runs one, so `--bin` given
twice is an error. `--bin` and `--release` go together:
`sacrist run --release --bin client`.

### Unit tests

The sources in `src/` and its subdirectories whose name ends in `_test`, such as
`hello_test.cpp`, are the unit tests of the package. `sacrist test` builds all of
them as one binary and runs it. The one that `sacrist new` writes is this:

```cpp
#include "hello/hello.h"

#include <gtest/gtest.h>

namespace hello {
namespace {

TEST(HelloTest, GreetsByName) { EXPECT_EQ(Hello("world"), "Hello, world!"); }

}  // namespace
}  // namespace hello
```

The framework is a library like any other, which the package names in
[`[dev-dependencies]`](#dependencies-for-tests-and-benchmarks). That of a new
package is GoogleTest, with its `main`.

- The tests include the headers of `src/`, the private ones too, and those of
  `include/`. They are linked to the library of the package, to its
  `[dependencies]` and to the
  [`[dev-dependencies]` for tests](#dependencies-for-tests-and-benchmarks).
- They are not linked to `src/main.cpp`, nor to any other source of a binary:
  what is to be tested goes in the library. `sacrist test` only builds the
  binaries for the [integration tests](#running-the-binaries).
- One of the tests, or a library, has to have the `main`. The tests fail if it
  returns anything but 0.
- The tests run in the root of the package, wherever sacrist is started. What
  they print goes to stdout, and what the build prints to stderr.
- If the tests fail, `sacrist test` returns a status that is not zero. An error
  gives the status of their binary, or the signal that stopped it, as when a test
  crashes.
- A package with no tests is not an error: `sacrist test` says so, and builds
  nothing.
- `sacrist build` and `sacrist run` do not build the tests, so a test that does
  not compile is not in their way.
- The warnings of [`[lints]`](#warnings) are on in the tests too, as errors where
  the package has them as errors. The [strict preset](#strict-preset) leaves out
  one of them there, `global-constructors`.

The binary is `build/debug/<package>.test` or `build/release/<package>.test`, to
start by hand or in a debugger. If [clangd](#editor) does not find the headers of
the framework, run `sacrist test` in the profile that was built last, with
`--release` or without it: that is what builds the framework. It is needed once
for each profile, and again when something changes in the `[dependencies]` or the
`[dev-dependencies]` for tests, or `sacrist cache --prune` deletes one of them.

### Integration tests

```
hello/
├── sacrist.toml
├── include/hello/
├── src/
└── tests/
    ├── common/
    │   └── files.h       # for the tests that include it
    ├── roundtrip.cpp     # the test roundtrip
    └── server/           # the test server, made of every source here
        ├── main.cpp
        └── client.cpp
```

An integration test uses the library of the package as another package does. Each
source in `tests/` is a test with the name of the file, and so is each directory
there with a `main.cpp`, by the rules of [`src/bin/`](#binaries), with two
differences:

- A name may end in `_test`: `tests/parse_test.cpp` is the test `parse_test`.
- A source that a `[[bin]]` table declares is a binary and not a test, and is not
  part of the test whose directory it is in.

Each test is a program of its own, with its own `main` or that of a library.
`sacrist new` writes none, but the GoogleTest of a new package is for them too:

```cpp
// tests/roundtrip.cpp
#include <gtest/gtest.h>

#include "hello/message.h"

TEST(Message, SurvivesARoundTrip) {
  EXPECT_EQ(hello::Decode(hello::Encode("one")), "one");
}
```

- A test finds the public headers, in `include/`, and not those in `src/`. It is
  linked to the library of the package, to its `[dependencies]` and to the
  [`[dev-dependencies]` for tests](#dependencies-for-tests-and-benchmarks).
- As with the unit tests, the [warnings](#warnings) of the package apply, the
  tests run in the root of the package, and `sacrist build` and `sacrist run` do
  not build them.
- `sacrist test` runs the unit tests first, then the integration tests one by
  one, in the order of their names. If one of those to run does not compile, none
  runs: `sacrist test --lib` still
  [runs the unit tests](#choosing-the-tests-to-run).
- One that fails does not keep the others from running. With more than one to
  run, the last line names those that failed:

  ```
  error: 2 of 4 test binaries failed: unit tests, roundtrip
  ```

- Ctrl-C stops the test that is running, and the others do not run.
- Anything else in `tests/` is left alone, such as files of data, scripts, and a
  directory with no `main.cpp`. Such a directory can have headers that several
  tests share: `tests/roundtrip.cpp` includes `"common/files.h"`, and
  `tests/server/main.cpp` includes `"../common/files.h"`. A source there is part
  of no test, so what the tests share has to be in the headers.

A test is built as `<package>.test.<name>` in `build/debug/` or `build/release/`,
so it may have the name of a binary, of a benchmark or of the package.

#### Running the binaries

An integration test can run the [binaries](#binaries) of the package, which is
how a command-line tool is tested. `sacrist test` builds them first, in the same
profile, and each test has a macro with the path of each one:

```cpp
// tests/cli.cpp
#include <cstdlib>

int main() { return std::system(SACRIST_BIN_EXE_hello) == 0 ? 0 : 1; }
```

- The macro is `SACRIST_BIN_EXE_<name>`, with the name of the binary as it is
  written, but for each `-`, which becomes `_`: that of `port-scan` is
  `SACRIST_BIN_EXE_port_scan`. A mistake in the name does not compile.
- It is a string literal with the absolute path, so the test also works when it
  is started by hand, in a debugger, or from another directory. A shell, such as
  that of `std::system`, splits a path with a space in it, unless it is quoted:
  `"'" SACRIST_BIN_EXE_hello "' --version"`.
- All the binaries are built, also with `--test <name>`, and if one does not
  compile, no test runs. `sacrist test --lib` is the way out: it runs the
  [unit tests alone](#choosing-the-tests-to-run), and does not build the
  binaries. Nor does `sacrist test` in a package with no integration test.
- A change in a binary does not compile the tests again. One that is added,
  removed or renamed does.
- Two binaries whose macros would be the same, such as `a-b` and `a_b`, are an
  error of `sacrist test`. The other commands, and `sacrist test --lib`, go on
  without the integration tests, which [clangd](#editor) then does not know.
- A package may have binaries and integration tests alone, with no library.
- The unit tests and the benchmarks do not have the macros.

### Choosing the tests to run

```sh
sacrist test Hello                 # the tests with Hello in their names
sacrist test 'Greeting.*'          # those that a GoogleTest filter matches
sacrist test --lib                 # the unit tests
sacrist test --test roundtrip      # one integration test
sacrist test -- --gtest_list_tests # flags of the framework
```

- The name of a test is `<suite>.<test>`, as in `Greeting.SaysHello`. A filter
  with a `*`, a `?`, a `:` or a `-` is one in the
  [syntax of GoogleTest](https://google.github.io/googletest/advanced.html#running-a-subset-of-the-tests),
  which has to match the whole name. Quote it, or the shell may change it.
- A filter cannot start with `-`. To leave tests out, write `'*-Slow.*'`. To run
  the test with exactly one name, write
  `sacrist test -- --gtest_filter=Greeting.SaysHello`.
- Every test binary is built and runs with the filter. In one where no test
  matches, GoogleTest says that it ran none, and that is not a failure: after a
  mistake in the filter, `sacrist test` succeeds.
- `--lib` builds and runs the [unit tests](#unit-tests) alone. Nothing in
  `tests/` is in their way, be it a test that does not compile or one whose name
  is refused, and neither is a [binary](#running-the-binaries) that does not
  compile. In a package without unit tests, `test` says so and succeeds.
- `--test <name>` builds and runs one [integration test](#integration-tests),
  with the [binaries](#running-the-binaries) of the package, so another test that
  does not compile is not in its way. With a name that none has, `test` fails,
  builds nothing, and lists those of the package.
- `--test` can be repeated, and goes with `--lib`:
  `sacrist test --lib --test roundtrip --test server` runs the unit tests and
  these two. What is chosen runs in the same order as without a choice, and
  once, even if it is named twice.
- A filter goes with a choice: `sacrist test --test roundtrip Message`.
- Whatever follows `--` is passed to each test binary that runs, as it is and
  after the filter.

The filter is for GoogleTest: each binary gets it as `--gtest_filter`. One with
another framework, or with a `main` of its own, may refuse that argument or
ignore it. For these, use the flags of the framework, after `--`.

### Benchmarks

```
hello/
├── sacrist.toml
├── include/hello/
├── src/
└── bench/
    ├── hello_bench.cpp  # the benchmark hello_bench
    └── sort/            # the benchmark sort, made of every source here
        ├── main.cpp
        └── data.cpp
```

Each source in `bench/` is a benchmark with the name of the file, and so is each
directory there with a `main.cpp`, by the rules of [`src/bin/`](#binaries). A
benchmark is a program of its own. `sacrist bench` builds them in the `release`
profile, always, and runs them one by one, in the order of their names:

- `--bench <name>` builds and runs one of them, and can be repeated to choose
  several. They run in the same order, each one once. With a name that no
  benchmark has, `bench` fails, builds nothing, and lists those of the package.
- Whatever follows `--` is passed to each benchmark that runs, as it is.
- They run in the root of the package, wherever `sacrist bench` is called from.
- If one does not compile, none of them runs. One that fails when it runs does
  not keep the others from running: `bench` then names those that failed, and
  returns a status that is not zero.
- Ctrl-C stops the benchmark that is running, and the others do not run. One
  that handles the signal has the time that it needs, to print what it has.
- A package with no benchmarks is not an error: `bench` says that there are none.

A benchmark is linked to the library of the package, to its
[dependencies](#dependencies) and to the
[dev-dependencies for `bench`](#dependencies-for-tests-and-benchmarks). It finds
the public headers, in `include/`, and not those in `src/`. The
[warnings](#warnings) of the package apply to it.

It is built as `build/release/<name>.bench`, so it may have the name of a binary.
`sacrist build`, `sacrist run` and `sacrist test` do not build the benchmarks,
and leave those files where they are. `bench` does not build the binaries of the
package. It compiles nothing again that a build in `release` has compiled, and
the other way round.

The one that `sacrist new` writes uses Google Benchmark, which has the `main`:

```cpp
#include <benchmark/benchmark.h>

#include "hello/hello.h"

namespace hello {
namespace {

void BM_Hello(benchmark::State& state) {
  for (auto _ : state) {
    benchmark::DoNotOptimize(Hello("world"));
  }
}

BENCHMARK(BM_Hello);

}  // namespace
}  // namespace hello
```

`sacrist bench -- --benchmark_filter=Hello` runs the benchmarks with a name that
has `Hello` in it.

### Dependencies

The `[dependencies]` table of `sacrist.toml` names the libraries that the
package uses. Each one comes from a git repository, and `tag`, `rev` or
`branch` may say which commit:

```toml
[dependencies]
fmt = { git = "https://github.com/fmtlib/fmt", tag = "12.1.0" }
```

Write it by hand, or have sacrist do it, with
[`sacrist add`](#adding-and-removing-dependencies):

```sh
sacrist add fmt --git https://github.com/fmtlib/fmt --tag 12.1.0
```

```cpp
#include <fmt/core.h>

int main() { fmt::print("Hello from {}!\n", "fmt"); }
```

There is nothing else to write: the next `sacrist build` or `sacrist run`
clones the library with its submodules, builds it and links it into the
library and the binaries of the package.

- `git` is whatever `git clone` takes, with the credentials that git has. A
  path of the machine may be relative to the package root.
- With `git` alone, the dependency is the default branch of the repository,
  whatever its name is. In a repository of the machine, that is what is checked
  out there. The first build uses its last commit, and the builds after it that
  same one: see [the lockfile](#the-lockfile).
- To choose something else, set one of these, and only one:
  - `tag` is the name of a tag.
  - `rev` is the hash of a commit, whole or cut to at least 7 digits. The commit
    has to be in the history of a branch or of a tag. The hash of an annotated
    tag is not that of its commit, and is an error.
  - `branch` is the name of a branch. The first build uses its last commit, and
    the builds after it that same one, as with the default branch.
- The name of the dependency is the name of its CMake package: with `fmt`,
  sacrist looks for the package that `find_package(fmt)` finds, and links the
  target `fmt::fmt`. A library that installs no CMake package needs a recipe:
  see [Libraries without a CMake package](#libraries-without-a-cmake-package).
- `provides` names the CMake packages of a library that installs them under
  other names. See
  [Naming the CMake packages](#naming-the-cmake-packages).
- `targets` names the CMake targets to link, in place of that one. See
  [Choosing the targets](#choosing-the-targets).
- `options` sets CMake options of the library. See
  [Setting the CMake options](#setting-the-cmake-options).
- `deps` names the other dependencies that the library itself uses. See
  [Libraries that use other libraries](#libraries-that-use-other-libraries).
- The headers of a dependency are system headers: they give no warnings,
  whatever `[lints]` says.

#### Adding and removing dependencies

`sacrist add` writes a dependency in `sacrist.toml` and its commit in
[the lockfile](#the-lockfile), and `sacrist remove` takes it out of both:

```sh
sacrist add fmt --git https://github.com/fmtlib/fmt --tag 12.1.0
sacrist add googletest --git https://github.com/google/googletest --dev
sacrist remove fmt
sacrist remove googletest --dev
```

- `--tag`, `--rev` and `--branch` are the keys of the same names, and only one
  may be given. Without any, it is the default branch.
- `--dev` is for [`[dev-dependencies]`](#dependencies-for-tests-and-benchmarks).
  `remove` needs it too, to take a dependency out of that table.
- Anything else, such as `targets`, `deps` or `for`, is added by hand.
- `remove` leaves a dependency that another one has in its `deps`, and says which
  one that is.
- A path in `--git` may be relative to the directory that you are in. In
  `sacrist.toml`, it is from the package root.
- `add` clones the repository to find the commit, as a build does, and so it does
  for any other dependency that the lockfile lacks. It builds nothing. `remove`
  needs no network.
- The rest of `sacrist.toml` stays as it is, with its comments. A new dependency
  comes after the others, written as the last one is: in a line, or under a
  header such as `[dependencies.fmt]`. What goes takes the comments in it and
  beside it along. Those above and below it stay, and so does a table that is
  left empty.
- To add a name that is in one of the two tables is an error, which shows what is
  there. To change a dependency, edit `sacrist.toml`.

  ```
  error: /home/me/hello/sacrist.toml: [dependencies] already has fmt = { git = "https://github.com/fmtlib/fmt", tag = "12.0.0" }
  ```

- With an error, both files stay as they were: when there is no such tag or the
  repository cannot be reached, or when the new `sacrist.toml` would have
  [a mistake](#manifest). One that is there already has to be fixed first, unless
  it goes with the dependency that is removed. Only if the lockfile cannot be
  written and `sacrist.toml` cannot be put back either, as on a disk that is
  full by then, does the change stay in the latter, and the error says so.
- Two of these commands in the same package wait for each other. If one of the two
  files is changed by something else while `add` clones, be it an editor or a
  build, it is left alone and the command has to be run again.
- sacrist does not edit a file when it would have to change something else in it,
  and says so. That is the case with `[[bin]]` tables that have another table
  between them, and with all the dependencies in a line, as in
  `dependencies = { fmt = { ... } }`.

#### Naming the CMake packages

GoogleTest installs a CMake package named `GTest`, for `find_package(GTest)`.
Either name the dependency `GTest`, or give it any name and set `provides`:

```toml
[dependencies]
googletest = { git = "https://github.com/google/googletest", tag = "v1.17.0", provides = ["GTest"], targets = ["GTest::gtest"] }
```

The list has the exact names, at least one and none twice, and the library has
to install every one of them. Without `targets`, the target to link is still
`<name>::<name>`, with the name of the dependency. When a name is missing, the
error lists those that the library has:

```
error: dependency googletest: the library installs no CMake package named googletest: name those to use in provides (available: "GTest")
```

The order does not count, even if one of the CMake packages needs another.
Two dependencies cannot provide the same CMake package, and one cannot provide
the name of another. A library with a
[recipe](#libraries-without-a-cmake-package) takes no `provides`: its CMake
package has the name of the dependency.

#### Choosing the targets

Many libraries export several CMake targets, or none that is named after the
library. `targets` lists those to link:

```toml
[dependencies]
absl = { git = "https://github.com/abseil/abseil-cpp", tag = "20250814.1", targets = ["absl::strings", "absl::flat_hash_map"] }
```

The list takes the place of `<name>::<name>`: to link that one too, name it. It
has at least one target, and none twice. A change of `targets` takes effect on
the next build, and the library is not built again.

A target that does not exist, or that cannot be linked, such as a program or a
plugin, is an error that lists those of the library to choose from. So is a
library with no `<name>::<name>` when there is no `targets`:

```
error: dependency fmt: the library exports no target to link named "fmt::headers" (available: "fmt::fmt", "fmt::fmt-header-only")
error: dependency shapes: the library exports no target to link named "shapes::shapes": choose those to link with targets (available: "shapes::circle", "shapes::square")
```

A target that the CMake package of the library brings from elsewhere, such as
`Threads::Threads`, can be named too, although the list leaves it out. So can
a target of a dependency that is in the
[`deps`](#libraries-that-use-other-libraries) of this one. Without `deps`, the
other dependency has to come before this one in the manifest.

#### Setting the CMake options

A library is built with the defaults of its CMake options. `options` sets
others, as `-D` does in the command line of CMake. Google Benchmark, for
example, needs GoogleTest to be configured, unless its tests are off:

```toml
[dependencies]
benchmark = { git = "https://github.com/google/benchmark", tag = "v1.9.5", targets = ["benchmark::benchmark_main"], options = { BENCHMARK_ENABLE_TESTING = false } }
```

- A value is a boolean, which CMake gets as `ON` or `OFF`, a number or a string.
  A number with a fraction stays as it is written: `1.10` is not `1.1`. A string
  is never CMake code, and one such as `"a;b"` is a list for CMake. It has no
  line break and no other control character.
- The name of an option has only letters, digits and the characters
  `_ - . + /`. Write one with a `.`, a `+` or a `/` in quotes.
- After a change of the options, the next build builds the library again. The old
  build stays, for when they change back and for other projects. The order of the
  options does not count, and [the lockfile](#the-lockfile) does not have them.
- A [recipe](#libraries-without-a-cmake-package) gets the options too, as
  variables, and so does a library that it adds with `add_subdirectory`.
- A variable that the library sets itself, with a plain `set`, hides the option,
  and there is no warning. A relative path for a variable that the library
  declares as a `PATH` or a `FILEPATH` starts from its build directory, as with
  `-D`.
- The options of CMake that are known to break what the package and its libraries
  have to share are an error that says why. They are those of the compilers and
  the other tools, the flags, link-time optimization, the C++ standard, the build
  type, `CMAKE_POSITION_INDEPENDENT_CODE`, `BUILD_SHARED_LIBS`, the install
  prefix, the package registries and `CMAKE_PROJECT_TOP_LEVEL_INCLUDES`, which
  hardens the library and finds its `deps`. sacrist does not know them all, nor
  what the options of a library mean: one may still break the build.

  ```
  error: /home/me/hello/sacrist.toml: [dependencies.fmt]: options has BUILD_SHARED_LIBS, which an option cannot set: dependencies are built as static libraries
  ```

- `CMAKE_INSTALL_LIBDIR` and the like take a relative path with no `..`, such as
  `"lib64"`. A library that would install files outside its directory in the cache
  is an error, whatever its options are called.
- An option that the library does not use is a warning, and the build goes on:

  ```
  warning: dependency benchmark does not use the option BENCHMARK_ENABLE_TESTNG
  ```

  It may have a mistake in its name, or the library may only look at it in some
  cases, such as on another system. The warning comes after `building <name>` or
  `reusing the build of <name>`, when the package gets a build of the library
  that it did not have, and is not repeated in the builds after that. To see it
  again, run `sacrist clean` and build. The variables of CMake itself, whose
  names start with `CMAKE_`, are never in it.

When the library cannot be configured or built, or installs no CMake package, the
error has the options:

```
error: dependency benchmark: CMake could not configure the library with the options BENCHMARK_ENABLE_TESTING = true
```

#### Libraries that use other libraries

spdlog brings a copy of fmt, and can use another one. In a package that uses fmt
too, both should use the same. `deps` names the dependencies of the package that
a library uses, and its build then gets those:

```toml
[dependencies]
spdlog = { git = "https://github.com/gabime/spdlog", tag = "v1.17.0", deps = ["fmt"], options = { SPDLOG_FMT_EXTERNAL = true } }
fmt = { git = "https://github.com/fmtlib/fmt", tag = "12.1.0" }
```

- The order of the manifest does not matter: fmt is built before spdlog. After a
  change to the commit or the options of fmt, the next build builds both again.
- The list has the names of other dependencies, at least one and none twice, and
  no two libraries can need each other. A library of `[dependencies]` cannot use
  a [dev-dependency](#dependencies-for-tests-and-benchmarks).
- Some libraries need an option to look for another one, as spdlog does. `deps`
  does not set it.
- A library that calls `find_package` gets the library in `deps` whose CMake
  package has that name: see [Naming the CMake
  packages](#naming-the-cmake-packages). It gets that one wherever it says to
  search, and even if the machine has another. In another case, such as `FMT` for
  `fmt`, the name may not be the same for CMake: it then counts as one that is
  not in `deps`.
- A library that downloads another with `FetchContent_MakeAvailable` gets the
  one in `deps` in its place. The name that it fetches can be that of the
  dependency or one of its `provides`, in upper or lower case. If it is another
  name, which the other library does not install and so cannot be in `provides`,
  give the dependency that name.
- After such a download, only the targets that the other library installs are
  there: `GTest::gtest_main`, but not `gtest_main`. For a library that uses
  others, that sets `FETCHCONTENT_SOURCE_DIR_<NAME>` or that downloads in
  another way, write a [recipe](#libraries-without-a-cmake-package).
- What is not in `deps` is left to the library: it looks for it on the machine,
  or downloads it, as its CMake code says. Nothing warns of it.

A library that asks for a version that the other one does not have is an error:

```
error: dependency spdlog: the library asks for fmt 13, and fmt, in its deps, is 12.1.0
```

So are the mistakes in the list:

```
error: /home/me/hello/sacrist.toml: [dependencies.spdlog]: deps has "ftm", which is in neither [dependencies] nor [dev-dependencies]: did you mean fmt?
error: /home/me/hello/sacrist.toml: [dependencies.spdlog]: deps has "fmt", which needs this one in turn: spdlog -> fmt -> spdlog
```

#### Libraries without a CMake package

Some libraries, such as [stb](https://github.com/nothings/stb), do not use
CMake, and others install no CMake package. For one of them, write a recipe:
the file `cmake/<name>.cmake` in the package, with the name of the dependency,
which defines the targets of the library in CMake. It needs no `install()`.

```toml
[dependencies]
stb = { git = "https://github.com/nothings/stb", rev = "21866938dc8288aec83f31bb02e655a0d3847cd7" }
```

```cmake
# cmake/stb.cmake
add_library(stb ${CMAKE_CURRENT_LIST_DIR}/stb/stb.c)
target_include_directories(stb PUBLIC ${stb_SOURCE_DIR})
```

```c
/* cmake/stb/stb.c */
#define STB_IMAGE_IMPLEMENTATION
#include "stb_image.h"
```

The package can then include `stb_image.h`. Without a recipe, the error says
which file to write:

```
error: dependency stb: the library has no CMakeLists.txt, so it needs a recipe: write the CMake code that defines its targets in cmake/stb.cmake
```

- `<name>_SOURCE_DIR` is the directory with the sources of the library.
- Any other file that the recipe needs goes in `cmake/<name>/`, which is
  `${CMAKE_CURRENT_LIST_DIR}/<name>` in the recipe. sacrist builds from a copy
  of the recipe and of that directory: a recipe cannot use other files of the
  package, and the messages of CMake and of the compiler name the copy. Hidden
  files and directories, names that end with `~` and `__pycache__` are left
  out: a recipe cannot use them, and a change in them builds nothing again.
- Each library that the recipe defines is a target `<name>::<target>` for the
  package, such as `stb::stb`, and [`targets`](#choosing-the-targets) chooses
  among them. Only these libraries are built, with what they need. Plugins,
  which are `MODULE` libraries, and programs are left out.
- A header that a custom target generates needs an `add_dependencies` from the
  library to that target, or it is not generated.
- To give a target another name for the package, set its `EXPORT_NAME`. An
  `ALIAS` is not exported, and cannot do that.
  `sacrist_list_targets(<variable>)` sets a variable to the list of the
  libraries defined so far. With it, a recipe takes the prefix off the targets
  of a library that has a `CMakeLists.txt`:

  ```cmake
  # cmake/shapes.cmake: shapes_circle becomes shapes::circle
  add_subdirectory(${shapes_SOURCE_DIR} upstream)
  sacrist_list_targets(targets)
  foreach(target IN LISTS targets)
    string(REGEX REPLACE "^shapes_(.*)" "\\1" name ${target})
    set_target_properties(${target} PROPERTIES EXPORT_NAME ${name})
  endforeach()
  ```

- A library with a recipe is used through it, even if the library installs a
  CMake package.
- The CMake packages of the [`deps`](#libraries-that-use-other-libraries) of the
  library are found before the recipe runs, so its targets can link to theirs,
  such as `fmt::fmt`.
- sacrist writes the CMake package. A recipe can write its config file instead,
  `<name>-config.cmake` in the directory `<name>_PACKAGE_DIR`, where the targets
  are in `<name>-targets.cmake`. It has to do so when a target links to one that
  a `find_package` in the recipe brought, which the package has to find too. The
  file then calls `find_dependency` for the `deps` as well:

  ```cmake
  # cmake/sqlite3.cmake
  find_package(Threads REQUIRED)
  add_library(sqlite3 ${sqlite3_SOURCE_DIR}/sqlite3.c)
  target_include_directories(sqlite3 PUBLIC ${sqlite3_SOURCE_DIR})
  target_link_libraries(sqlite3 PRIVATE Threads::Threads)
  file(WRITE ${sqlite3_PACKAGE_DIR}/sqlite3-config.cmake [[
  include(CMakeFindDependencyMacro)
  find_dependency(Threads)
  include(${CMAKE_CURRENT_LIST_DIR}/sqlite3-targets.cmake)
  ]])
  ```

- Another library that has this one in its `deps` may ask for a version of it.
  The recipe has to say which one it is, in `<name>-config-version.cmake`:

  ```cmake
  include(CMakePackageConfigHelpers)
  write_basic_package_version_file(
    ${sqlite3_PACKAGE_DIR}/sqlite3-config-version.cmake
    VERSION 3.51.0 COMPATIBILITY SameMajorVersion)
  ```

After a change to the recipe, or to a file in `cmake/<name>/`, the next build
builds the library again. Two projects with the same recipe share the build.

#### Dependencies for tests and benchmarks

`[dev-dependencies]` names the libraries that only the tests and the benchmarks
of the package need, with the keys of `[dependencies]` and one more, `for`.
`sacrist new` writes these two:

```toml
[dev-dependencies]
googletest = { git = "https://github.com/google/googletest", tag = "v1.17.0", provides = ["GTest"], targets = ["GTest::gtest_main"], for = ["test"] }
benchmark = { git = "https://github.com/google/benchmark", tag = "v1.9.5", targets = ["benchmark::benchmark_main"], options = { BENCHMARK_ENABLE_TESTING = false }, for = ["bench"] }
```

They can be changed or taken out like any other. Google Benchmark has to be
1.9.5 or later: 1.9.4 does not build with Clang 22. Its option is there because
it needs GoogleTest unless
[its own tests are off](#setting-the-cmake-options).

- The library and the binaries of the package are not linked to them and do not
  find their headers. `sacrist build` and `sacrist run` do not build them.
- `for` says what needs the library: `["test"]`, `["bench"]` or both, which is
  the default.
- [`sacrist test`](#unit-tests) builds those for `"test"`, and links them to the
  unit tests and to each [integration test](#integration-tests).
  [`sacrist bench`](#benchmarks) builds those for `"bench"`, and links them to
  each benchmark.
- They are in [the lockfile](#the-lockfile) with the others. A build that does
  not need one only clones it to find out its commit, when the lockfile does not
  have it.
- A library is in one of the two tables, and not in both: tests and benchmarks
  have those of `[dependencies]` too.

#### How a library is built

Each library is built by itself, apart from the package, with CMake and Ninja.
It gets the compiler, the standard library and its `hardening`, and the flags
of [the profile](#profiles) from the package, and the C++ standard too, unless
it sets its own. It does not get the warnings of `[lints]`, and it may use
exceptions and RTTI. It is a static library, with position-independent code.
Only what the library installs is built, so its tests and examples are not. The
output of its build is only shown when it fails. A library with a
[recipe](#libraries-without-a-cmake-package) is built in the same way, except
that nothing is installed.

The libraries of a package with the [strict preset](#strict-preset) are hardened
as the package is. In the `debug` profile, a library that does something that
C++ leaves undefined, such as a signed overflow or an access out of the bounds
of an array, [stops the program](#what-stops-the-program) with a message that
names its source and the line. What is defined does not stop it, in the sources
of the library nor in its headers: an unsigned number that wraps around, or an
implicit conversion that loses a value. A library whose `CMakeLists.txt` keeps
sacrist from hardening it is an error, and builds with a
[recipe](#libraries-without-a-cmake-package).

What a library uses is built before it, if it is in its
[`deps`](#libraries-that-use-other-libraries). Anything else it looks for on the
machine.

A library is built once. Another project that has the same dependency, at the
same commit and with the same configuration, gets the build that is there, and
so does the same project after its `build` directory was deleted. sacrist then
says `reusing the build of fmt`, once. Two sacrist processes that need the same
library build it once too: one of them waits for the other. A build that was
interrupted is never used: the library is built again from nothing.

The clones and the builds are kept in `~/.sacrist`, outside the package:

| Directory | What it holds |
| --- | --- |
| `~/.sacrist/git/<name>-<hash>/` | The clone of a repository, and the sources of each commit that was asked for |
| `~/.sacrist/build/<name>-<hash>/` | The build of a library, with a copy of its sources, and what it installs. Another commit, recipe, profile, build of one of its `deps`, `cxx`, `stdlib`, `hardening` or compiler is another directory, and so is another version of the standard library. A package with the strict preset and one without it do not share a build |

`SACRIST_HOME` names another directory in its place. It may be relative to the
directory sacrist is started in. Its file system needs to have locks, which
some network ones lack. Nothing in it has to be kept: what was deleted is cloned
and built again. It cannot be moved, so after a change of `SACRIST_HOME` the
libraries are cloned and built again too.

A library that was built is not looked at again. If it used something that it
found on the machine and that has changed since, delete its directory in
`~/.sacrist/build`, while no sacrist is running, to have it built again.

#### The cache

`~/.sacrist` only grows by itself. `sacrist cache` shows the space that it takes
on the disk, from any directory:

```
/home/me/.sacrist:
  2 clones  41.3MiB
  5 builds  118.0MiB
  total     159.3MiB
```

A build shares the files of the history of the library with its clone. They
count once, with the clones.

`sacrist cache --prune 30d` deletes each clone and each build that no build of a
package used in the last 30 days, and says how much space the disk got back. The
age is a whole number of hours, days or weeks, as in `12h`, `30d` or `4w`. With
`0d`, everything goes. What a running sacrist uses is left alone, whatever its
age, so the command is safe at any moment. What is missing later is cloned and
built again.

- What an interrupted clone left behind goes too, once nothing was written to it
  for that long.
- A clone or a build from a version of sacrist that did not record its use counts
  as used when something in it was last written.
- Neither `sacrist cache` nor `sacrist clean` touches the cache of
  [ccache](#compiler-cache).

#### The lockfile

`sacrist.lock`, beside `sacrist.toml`, has the exact commit of each dependency.
`sacrist new` writes it,
[`add` and `remove`](#adding-and-removing-dependencies) change it with the
manifest, and a build adds what it lacks. Commit it to the repository of the
package: every build after that, on any machine, uses those commits, even if a
branch or a tag has moved. A build that changes nothing in the file does not
write it, and a commit that is already in `~/.sacrist` is used without reaching
its repository.

- After a change to the `git`, `tag`, `rev` or `branch` of a dependency in
  `sacrist.toml`, or after one of them is added or taken out, the next build
  finds the commit of that dependency again and leaves the others as they are. A
  dependency that is added or removed is added to the file or removed from it.
- To move a dependency to the last commit of its branch, delete its
  `[[package]]` from `sacrist.lock` and build. Delete the file to do it for all
  of them. With `git` alone, that is the branch that is the default one by then.
  A tag that was cloned on this machine stays where it was.
- With `--locked`, `sacrist build`, `run`, `test` and `bench` fail if the file
  needs to change, before anything is cloned, and say what would change. So do
  `add` and `remove`, which then leave `sacrist.toml` as it is too. Use it in
  continuous integration, where nobody commits the new file:

  ```
  error: /home/me/hello/sacrist.lock needs to change, which --locked does not allow. Without it, this command would:
    change fmt, from the tag "12.0.0" of "https://github.com/fmtlib/fmt" to the tag "12.1.0" of "https://github.com/fmtlib/fmt"
  ```

The file is TOML:

```toml
version = 1

[[package]]
name = "fmt"
source = { git = "https://github.com/fmtlib/fmt", tag = "12.1.0" }
commit = "407c905e45ad75fc29bf0f9bb7c5c2fd3475976f"
```

| Key | Type | What it holds |
| --- | --- | --- |
| `version` | integer: `1` | The version of the format. sacrist refuses a file with one that it does not know |
| `[[package]]` | array of tables | One for each dependency, those of `[dev-dependencies]` included, sorted by name |
| `name` | string | The name of the dependency |
| `source` | table | `git` and, if there is one, the `tag`, `rev` or `branch`, as `sacrist.toml` has them |
| `commit` | string | The whole hash of the commit, in lowercase |

A file with anything else in it, such as the marks of a merge conflict, is an
error: restore it, or delete it to lock every dependency again. So is a
`commit` that is not the `rev` beside it, and one that a build needs and the
repository no longer has.

`sacrist.lock` may be a symbolic link: sacrist writes the file that it points
to.

### Environment

- `SACRIST_HOME` is the directory for the clones and the builds of the
  [dependencies](#dependencies), `~/.sacrist` without it.
- `CXX` chooses the C++ compiler, by a name in `PATH` or by a path, which may be
  relative to the directory sacrist is started in. It has to be a single
  program, without arguments, and it has to be Clang: any other compiler is an
  error.
- `CC` chooses the compiler of the `.c` sources, under the same rules. Without
  it, that is the `clang` beside the C++ compiler, or else the one in `PATH`.
  A `CC` that breaks the rules is an error even in a package with no C.
- `CXXFLAGS` and `LDFLAGS` have no effect on the build. sacrist sets every flag
  itself and warns when one of them is set.
- The build of a dependency gets few variables, so that projects can share it.
  Another value of one of these is another build, and a path in it has to be
  absolute:
  - `CPATH`, `C_INCLUDE_PATH`, `CPLUS_INCLUDE_PATH`, `LIBRARY_PATH`,
    `SOURCE_DATE_EPOCH` and `CLANG_NO_DEFAULT_CONFIG`, for Clang.
  - `CMAKE_PREFIX_PATH`, `CMAKE_INCLUDE_PATH`, `CMAKE_LIBRARY_PATH`,
    `CMAKE_PROGRAM_PATH` and `CMAKE_POLICY_VERSION_MINIMUM`, for CMake.
  - `PKG_CONFIG_PATH`, `PKG_CONFIG_LIBDIR`, `LD_LIBRARY_PATH`, `HOME` and
    `XDG_CONFIG_HOME`.

  `TMPDIR`, `CMAKE_BUILD_PARALLEL_LEVEL`, and the variables of proxies, SSH and
  certificates get there too, and change nothing. All others do not. In place of
  `<name>_DIR` or `<name>_ROOT`, use `CMAKE_PREFIX_PATH`. A program that a
  library needs and that is not in a directory of the system, such as
  `/usr/bin`, is not found through `PATH`: name its directory in
  `CMAKE_PROGRAM_PATH`.
- Building with another compiler, or with a compiler that was replaced at the
  same path, rebuilds the package from scratch. So does the first `.c` source
  or the first dependency of a package that was built without one. A test and a
  dev-dependency count too.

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
  empty list leaves only the warnings that the compiler has on by itself. The
  order counts: the last entry of a warning decides whether it is on.
- `deny = true` turns the warnings into errors, so that a build with a warning
  fails. The default is `false`. It is the only way to do so, and it covers
  every warning: `warnings` refuses `error`, `no-error` and their
  `error=<name>` and `no-error=<name>` forms.

A package with no `[lints]` table gets `all` and `extra`, not as errors. A
change takes effect on the next build.

### Presets

`preset` in `[lints]` chooses how much is asked of the code. `sacrist new`
writes `"default"`, or the one that `--preset` names:

| | `preset = "default"` | `preset = "strict"` |
| --- | --- | --- |
| What for | Any C++ code, new or not | New code that is written to pass it, and has to be safe |
| Warnings | `all` and `extra` | Nearly all those of Clang |
| A warning is an error | No | Yes |
| Standard library | libstdc++ | libc++ |
| Exceptions | Yes | No |
| The program stops at [what goes wrong](#what-stops-the-program) | No | Yes |

- A package without a `preset` is built as one with `"default"`: to add the line
  compiles nothing again. The one difference is `warnings`, which is then no
  longer the whole list.
- With either preset, `warnings` adds to its list, and a name that starts with
  `no-` takes a warning out of it. So `everything` and `no-everything`, which
  would replace the list, are refused:

  ```toml
  [lints]
  preset = "default"
  warnings = ["shadow", "no-unused-parameter"]
  ```

- `deny`, and `stdlib` and `exceptions` in `[package]`, win over the preset.
- `edition` in `[package]` only changes the list of `"strict"`. What `all` and
  `extra` hold is up to Clang.

### Strict preset

The manifest that `sacrist new --preset strict` writes starts with this:

```toml
[package]
name = "hello"
version = "0.1.0"
edition = "2027"
cxx = 23

[lints]
preset = "strict"
```

- `preset = "strict"` turns on nearly every warning that Clang has, as errors:
  implicit conversions that lose a value, a `switch` that misses an
  enumerator, values that may be uninitialized or dangling, indexing and
  arithmetic on raw pointers, data used without its lock where the code is
  annotated for it, unused results, shadowed names, unreachable code, global
  objects with a constructor or a destructor, and much more.
- `edition` chooses the version of the list. `"2027"` is the first and so far
  the only edition, and the one of a package that sets none. The list of an
  edition never changes: a warning that a newer Clang brings comes with a new
  edition, which a package moves to when it is ready.
- `warnings` can switch one warning of the list off everywhere and keep the rest:

  ```toml
  [lints]
  preset = "strict"
  warnings = ["no-global-constructors"]
  ```

- The [unit tests](#unit-tests), the [integration tests](#integration-tests) and
  the [benchmarks](#benchmarks) are built without `global-constructors`, and
  with every other warning of the list: the `TEST` of GoogleTest, the
  `BENCHMARK` of Google Benchmark, and what other frameworks have like them,
  keep each test or benchmark in a global object. In the library and in the
  binaries, such an object is still an error.
  `warnings = ["global-constructors"]` makes it one in the tests and the
  benchmarks too.
- `deny = false` leaves the warnings of the preset as warnings.
- Two warnings are left out of the list because a package cannot always
  satisfy them, and can be switched on by name: `weak-vtables`, which
  header-only code cannot pass, and `thread-safety-negative`, which reaches
  every caller of a function that takes a lock.

The preset also changes how the C++ code is built:

- The standard library is libc++, whose `std::mutex`, `std::lock_guard` and
  `std::scoped_lock` are annotated: the warnings see data that is used
  without its lock, and a mutex that is locked and never unlocked.
  `std::unique_lock` is not annotated, so data that is guarded by a mutex
  cannot be used under one. `stdlib = "libstdc++"` in `[package]` chooses the
  other library, which has no annotations.
- There are no exceptions: a `throw` or a `try` does not compile. See
  [Errors as values](#errors-as-values).

RTTI stays on, as in any package. `rtti = false` in `[package]` turns it off: a
`dynamic_cast` that needs the type of the object and a `typeid` do not compile
then. In a package with dependencies, leave it on: a library that is built with
RTTI may crash at a `dynamic_cast` of its own, if the package uses the same
class without it. The exception is a library that is built without RTTI by its
own `CMakeLists.txt`, which has the same trouble the other way around. A class
of the package that derives from one of its classes may fail to link, with
`undefined symbol: typeinfo for ...`, and with libc++ `std::any_cast` may find
nothing in a `std::any` that it made. Both work with `rtti = false`.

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

#### What stops the program

What the compiler cannot refuse is checked while the program runs. When a
check fails, the program stops, with a status that is not zero:

- In `debug`, with a message that names a line: an access out of the bounds of
  a container or of an array, an overflow of a signed or an unsigned number, a
  left shift that loses bits, an implicit conversion that loses a value, a null
  pointer that is used, a division by zero, and the rest of what Clang's
  undefined behaviour sanitizer finds. A check of a container names the line in
  the header of the standard library.
- These checks are for the code of the package, its headers included. A
  [dependency](#how-a-library-is-built) only has those for what C++ leaves
  undefined, so an unsigned overflow in it does not stop the program. What
  happens inside a header of the standard library is not reported, such as the
  overflow of a `std::accumulate` over numbers of type `int`.
- In `release`, an access out of the bounds of a container, and the other
  checks of the `hardening` of [the profile](#profiles). With libc++ there is
  no message: the program stops at an illegal instruction. Integers are not
  checked, and an overflow wraps around.
- In both, a variable without a value is filled, with a pattern in `debug` and
  with zeros in `release`. That does not stop the program that reads it.

The binaries and shared libraries also get the protections of the stack, of
the control flow and of the linker that the [OpenSSF
guide](https://best.openssf.org/Compiler-Hardening-Guides/Compiler-Options-Hardening-Guide-for-C-and-C++.html)
recommends. The [design](docs/design.md#hardening) lists every flag, what they
cost, and what of the guide is left out.

An unsigned number that is meant to wrap around, as in a hash or a sequence
number, has to say so. For one operation, use `__builtin_add_overflow`,
`__builtin_sub_overflow` or `__builtin_mul_overflow`, which store the result
that wrapped around:

```cpp
std::uint32_t Next(std::uint32_t sequence) {
  std::uint32_t next = 0;
  static_cast<void>(__builtin_add_overflow(sequence, 1U, &next));
  return next;
}
```

For a function that is all about it, switch the checks off there. The second
name is for left shifts that lose bits on purpose, as in `x ^= x << 13U`, which
have a check of their own. To rotate bits, `std::rotl` needs none of this.

```cpp
[[clang::no_sanitize("unsigned-integer-overflow", "unsigned-shift-base")]]
std::uint32_t Hash(std::string_view text) {
  std::uint32_t hash = 2166136261U;
  for (const char character : text) {
    hash ^= static_cast<unsigned char>(character);
    hash *= 16777619U;
  }
  return hash;
}
```

The preset does not follow how long an object lives, and it only checks thread
safety where the code is annotated. What it covers, what it cannot check, and
every warning of Clang that is left out of the list, with the reason, are in the
["Strict preset" section of the design](docs/design.md#strict-preset).

### Errors as values

A strict package has no exceptions. A function that can fail returns
`std::expected`, which holds the value or the error:

```cpp
#include <expected>
#include <iostream>
#include <string_view>

namespace {

enum class PortError { kNotANumber, kTooLarge };

std::expected<int, PortError> ParsePort(std::string_view text) {
  if (text.empty()) {
    return std::unexpected(PortError::kNotANumber);
  }
  int port = 0;
  for (const char digit : text) {
    if (digit < '0' || digit > '9') {
      return std::unexpected(PortError::kNotANumber);
    }
    port = port * 10 + (digit - '0');
    if (port > 65535) {
      return std::unexpected(PortError::kTooLarge);
    }
  }
  return port;
}

std::string_view Message(PortError error) {
  switch (error) {
    case PortError::kNotANumber:
      return "not a number";
    case PortError::kTooLarge:
      return "too large";
  }
}

}  // namespace

int main() {
  for (const std::string_view text : {"8080", "80a"}) {
    const std::expected<int, PortError> port = ParsePort(text);
    if (port) {
      std::cout << text << ": port " << *port << "\n";
    } else {
      std::cout << text << ": " << Message(port.error()) << "\n";
    }
  }
  return 0;
}
```

What would throw in the standard library, such as `at` with an index out of
range, ends the program instead.

Code that wraps a library that throws needs exceptions, to catch every one of
them and return a `std::expected`. A package turns them on for all of its
code:

```toml
[package]
name = "wrapper"
exceptions = true

[lints]
preset = "strict"
```

### Manifest

`sacrist.toml`, in the package root, is the manifest of the package. These are
all the tables and keys that it takes:

| Table | Key | Type | Default | What it sets |
| --- | --- | --- | --- | --- |
| `[package]` | `name` | string | required | The name of the package, of its library and of the binary of `src/main.cpp` |
| `[package]` | `version` | string | none | The version of the package |
| `[package]` | `edition` | string: `"2027"` | `"2027"` | The edition, which fixes the warnings of the strict preset |
| `[package]` | `cxx` | integer: `98`, `11`, `14`, `17`, `20`, `23` or `26` | `23` | The C++ standard |
| `[package]` | `stdlib` | string: `"libstdc++"` or `"libc++"` | `"libstdc++"`; `"libc++"` with the strict preset | The C++ standard library |
| `[package]` | `exceptions` | boolean | `true`; `false` with the strict preset | Whether the C++ code may use `throw` and `try` |
| `[package]` | `rtti` | boolean | `true` | Whether the C++ code may use `dynamic_cast` and `typeid` |
| `[package.metadata]` | any | any | none | Nothing: it belongs to other tools, and sacrist does not read it |
| `[lib]` | `type` | string: `"static"` or `"shared"` | `"static"` | The type of the library |
| `[lib]` | `whole-archive` | boolean | `false` | Whether a binary keeps what it refers to nothing of: every object of a static library and, with the strict preset, the shared library |
| `[[bin]]` | `name` | string | required | The name of a binary |
| `[[bin]]` | `path` | string | the source in `src/main.cpp` or `src/bin/` that the `name` has | The source of the binary, from the package root |
| `[lints]` | `preset` | string: `"default"` or `"strict"` | none, which builds as `"default"` | The [preset](#presets): the list of compiler warnings, whether they are errors, the checks that stop the program, and the defaults of `stdlib` and `exceptions` |
| `[lints]` | `warnings` | array of strings | `["all", "extra"]`; `[]` with a preset | The compiler warnings, by their names without `-W`. With a preset, they come on top of its list |
| `[lints]` | `deny` | boolean | `false`; `true` with the strict preset | Whether a warning is an error |
| `[profile.debug]`, `[profile.release]` | `hardening` | string: `"none"`, `"fast"`, `"extensive"` or `"debug"` | none; with the strict preset, `"debug"` in the `debug` profile and `"extensive"` in `release` | How much the standard library checks in the profile |
| `[dependencies]` | `<name>` | table | none | A library that the package uses. The name follows the rule of the name of a package |
| `[dependencies.<name>]` | `git` | string | required | The URL or the path of the git repository |
| `[dependencies.<name>]` | `tag`, `rev` or `branch` | string | the default branch of the repository | The tag, the hash of the commit or the branch to build. Only one may be set |
| `[dependencies.<name>]` | `provides` | array of strings | `["<name>"]` | The names of the CMake packages that the library installs, at least one |
| `[dependencies.<name>]` | `targets` | array of strings | `["<name>::<name>"]` | The CMake targets of the library to link, at least one |
| `[dependencies.<name>]` | `options` | table of booleans, numbers and strings | `{}` | The CMake options of the library, by their names |
| `[dev-dependencies]` | `<name>` | table | none | A library that only the tests and the benchmarks use. It has the keys of `[dependencies.<name>]`, and `for` |
| `[dev-dependencies.<name>]` | `for` | array with `"test"`, `"bench"` or both | `["test", "bench"]` | What uses the library |

`[dependencies.fmt]` is the same table as `fmt = { ... }` in `[dependencies]`:
TOML has both ways to write it, and errors use the first.

`[package]` is required. The other tables may be left out, and `[[bin]]` may
be repeated, once for each binary that it declares.

The name of a package has only letters (`a` to `z` and `A` to `Z`), digits,
`-` and `_`, starts with a letter and has at most 64 characters. `sacrist new`
refuses a directory whose name breaks the rule. The names of the binaries, the
tests, the benchmarks and the dependencies follow it too, whether the manifest
gives them or a file does, as in `src/bin/<name>.cpp`.

A mistake in the manifest is an error, found before anything is built. Every
mistake is reported in the same run, each in a line that says where it is and
what is accepted:

```
error: /home/me/hello/sacrist.toml: [package]: cxx is 21, but must be one of 98, 11, 14, 17, 20, 23 or 26
error: /home/me/hello/sacrist.toml: [[bin]] #2: path is "tools/report.cpp", which does not exist
error: /home/me/hello/sacrist.toml: unknown table [lint]: did you mean [lints]?
```

The lines follow the order `[package]`, `[lib]`, `[[bin]]`, `[lints]`,
`[profile]`, `[dependencies]`, `[dev-dependencies]` and then what sacrist does
not know, and for each table what its keys hold comes before what only the rest
of the package shows, such as a `path` that does not exist.

- Invalid TOML is reported with its line and column, as in
  `sacrist.toml:3:6: invalid TOML`, or as `at the end of the file` for what
  does not end, and by itself: nothing else can be checked until it is fixed.
- A table or a key that is not in the list above is an error, with the closest
  name that is. Only `[package.metadata]` holds whatever is put there.
- The tables planned for later versions, `[override]` and `[workspace]`, are
  reported as not supported yet.
- `[[bin]] #2` is the second `[[bin]]` table of the file.
- What an error quotes from the manifest is written as TOML would have it, in
  one line, with control characters as escapes such as `\u001b`. A long name
  or value is cut, followed by `...` and its length.

sacrist used to ignore the tables and keys that it did not know, such as
`description` in `[package]` or a `[tool.x]` table. It refuses them now: move
what other tools read to `[package.metadata]`.

### Debugging

The `debug` profile builds with debug information. Its paths are relative to
the package root, so that the objects do not depend on where the package is
checked out. Because of that, start lldb in the package root:

```sh
cd hello
lldb build/debug/hello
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

When [ccache](https://ccache.dev) is in `PATH`, `sacrist build`, `run`, `test` and
`bench` compile through it, with nothing to configure: C++ and C
sources, in the `debug` and the `release` profile. A build then takes
from the cache the objects that were already compiled from the same sources:
after the `build` directory was deleted, or in another clone or worktree of the
same package. Only the integration tests of a package with binaries are compiled
again in each clone, because they have
[the paths of these](#running-the-binaries). Without ccache, the build is the
same, only slower, and the objects are byte for byte the same.

sacrist needs ccache 4.11 or later, and was tested with 4.12.3. It checks the
`ccache` it finds together with the other tools. One that is older, fails or
does not answer is left out: the build goes on without it, and a line that
starts with `warning: building without ccache` says why. The warning is
printed when the check runs, not at every build. A package whose path has a
`:` in it is built without ccache too, which cannot handle such a path.

The [dependencies](#dependencies) are built without ccache: `~/.sacrist`
already keeps what was built.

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

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) says how to report a bug, how to set up a
development environment, and the conventions that a change follows.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## License

sacrist is under the [MIT License](LICENSE).
