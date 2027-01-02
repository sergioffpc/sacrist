# sacrist design

This document records the design agreed before any code was written. Whatever is
still undecided or unverified is under [Open questions](#open-questions).

Prototypes with Abseil, RE2, GoogleTest and FuzzTest confirmed the isolated
builds, the provider and the recipes, on x86-64 with CMake 3.25.0 and 4.2.3. With
the whole graph built for fuzzing, a target found a planted bug. The code and the
findings are in `prototype/` on the branch `feature/prototype-dependency-provider`.

## Overview

- **Who it is for:** the author's own projects.
- **Why:** C++ has no official build tool or package manager, and every project
  repeats the same setup.
- **How:** sacrist fetches the dependencies, generates a CMake project and has
  CMake build it.

## Platform

- Linux on x86-64 and arm64. CI runs all the tests on both. macOS is untested.
- Clang 22 only. A `CC` or a `CXX` that points to another compiler is an error.
- libstdc++ by default, and libc++ for a package with the
  [strict preset](#strict-preset). `stdlib` chooses either one, and that of the
  root applies to the whole graph.
- lld as the linker, Ninja as the generator, CMake 4.2.3 or later.
- Python 3.11 or later. The only dependency is `tomlkit`, to edit manifests
  without losing comments.
- sacrist checks the tools before it builds and reports, in one message, every
  tool that is missing or of another version. See [Toolchain check](#toolchain-check).

### Toolchain check

| Tool | Version | Where sacrist looks for it |
| --- | --- | --- |
| Clang | 22 | `clang++` in `PATH`, or the compiler that `CXX` names |
| Clang, for `.c` sources | 22 | The compiler that `CC` names, or `clang` beside the C++ compiler, then in `PATH` |
| lld | 22 | Where Clang does: `ld.lld` beside Clang, then in `PATH` |
| CMake | 4.2.3 or later | `cmake` in `PATH` |
| Ninja | 1.11 or later | `ninja` in `PATH` |
| git, to clone dependencies | 2.29 or later | `git` in `PATH` |
| ccache, optional | 4.11 or later | `ccache` in `PATH` |

- The check runs before `build`, `run`, `test` and `bench` generate anything.
  Commands that do not build, such as `new`, do not need the tools.
- The version of each tool is read from the output of its `--version`. A
  compiler whose output does not say `clang version` is not Clang.
- Clang is asked for the linker, with `-print-prog-name=ld.lld`, because that is
  how `-fuse-ld=lld` finds it.
- CMake's own test of the compiler links with lld too. Otherwise the system's
  `ld` would be a fifth tool, needed only at configure time.
- `CC` and `CXX` each name a single program, without arguments. A relative path
  is relative to the directory sacrist is started in.
- The C compiler is only looked for when the package has a `.c` source, a
  dependency or a dev-dependency, which may have one, or `CC` is set. A wrong
  `CC` is an error even when nothing is compiled as C. The tests, the
  benchmarks and the dev-dependencies count in every command, also in those that
  do not build them: a C compiler that comes and goes from one command to the
  next would have each of them build the package from scratch.
- git is only looked for when something may have to be cloned: a dependency that
  the command needs, or one whose commit the lockfile lacks. So `run` works in a
  new package without git, and `test` does not. A record that has git counts for
  a command that does not need it, so the tools are not asked again each time
  that the two kinds of command alternate.
- A tool that does not state its version in 10 seconds is reported as not
  answering.
- A check that passed is recorded in `build/<profile>/.cmake/toolchain.json`:
  the values of `CC`, `CXX` and `PATH` and, for each tool, its path, the file
  that the path leads to, with its size and modification time, and the minimum
  it was checked against. While the record matches, no tool is run to be
  checked. A failed check is not recorded.
- ccache is checked with the other tools and kept in the same record, with
  the version it stated. One that is too old, fails or does not answer in
  time is not an error: sacrist builds without it, and warns in one line when
  the check finds it so. The record remembers that too, so the warning is not
  repeated at every build.
- The tools are asked for their versions without the `CCACHE_*` variables and
  with an empty ccache configuration file. ccache reads its settings whatever
  it is asked, and refuses to answer when one is wrong, such as
  `CCACHE_DISABLE=0`. The check is about the program: a wrong setting is left
  for ccache to report at each build, in its own words, and is not remembered
  as a ccache that cannot be used.
- libc++ is checked for a package with the strict preset that has C++, or a
  dependency to build, to compile with it. Clang has to compile and link a program that
  includes `<version>`, which takes the headers, `libc++` and `libc++abi`.
  Without the strict preset nothing is checked, even with `stdlib = "libc++"`:
  what is missing is left for the compiler to report. The error of the check
  quotes the first mistake of the compiler, and names the packages of Ubuntu
  26.04.
- The record keeps the `libc++.so` and the `libc++abi.so` that Clang finds, as
  it keeps the tools. The headers are not followed. A record without the two
  does not count for a package that is checked for libc++, so a change of
  `stdlib` or of the preset cannot skip the check.
- CMake detects a compiler once per build directory. When the C++ compiler or
  the C compiler is not the recorded one, by any part of that record, sacrist
  removes the CMake build directory and the package is built from scratch. A
  C compiler that the record does not have yet counts as another one.

#### Where the versions come from

**Clang 22 and lld 22** are the only versions that sacrist supports, and the
ones that it is tested with. Any other major version is an error. The list of
the [strict preset](#strict-preset) names the warnings of Clang 22, and with
another Clang the same list would not mean the same.

**CMake 4.2.3** is the version of Ubuntu 26.04, which the devcontainer and CI
use. So the oldest version that sacrist accepts is one that all the tests run
with. The generated projects ask for it too: see
[The policies of CMake](#the-policies-of-cmake).

**Ninja 1.11** is the newest Ninja that CMake 4.2.3 has a special case for
(`RequiredNinjaVersionFor...` in `Source/cmGlobalNinjaGenerator.h`): from there
on, CMake 4.2.3 generates the same build for every Ninja. CMake itself accepts
Ninja from 1.3. Nothing older than Ninja 1.13.2 was tested.

**git 2.29** is the first version that reads a repository with SHA-256 object
names, such as that of sacrist. Nothing else that sacrist asks of git is as
new. Only git 2.53.0 was run.

**ccache 4.11** is the first version whose release notes list everything that
sacrist asks of it (https://ccache.dev/releasenotes.html):

- Settings on the command line, as in `ccache hash_dir=false gcc -c example.c`,
  came in 4.8. sacrist gives `base_dir`, `depend_mode` and
  `absolute_paths_in_stderr` that way. The settings themselves are older:
  `depend_mode` is from 3.6 and `absolute_paths_in_stderr` from 4.0.
- Support for Clang's `-fdebug-compilation-dir`, which every build gets, came
  in 4.11.
- 4.12 made `base_dir` a list of directories. That is why a root with `:` is
  built without ccache, whatever the version.

Only ccache 4.12.3 was run. That 4.11 works, and that the versions before it
do not share results between worktrees or keep the objects identical, follows
from the release notes, not from a test. The tests stand in for other versions
with a script that states one.

#### The policies of CMake

The generated projects ask for CMake 4.2.3, and then for the policies of 3.25,
with `cmake_policy(VERSION 3.25)`: the first is about the program, and the second
about how it behaves. The policies reach more than the code of sacrist: a
[recipe](#recipes) runs with them, and so does the config file of each dependency,
whatever version its library asks for. To raise them changes what both get, and
may break them: later policies take commands and modules away, choose another
file of an imported target, or search every source for C++ modules. sacrist needs
nothing of that, so it is a decision of its own, and does not come with a new
minimum.

## Build flow

```
sacrist.toml + sacrist.lock
        |
        v
clone each dependency into ~/.sacrist/git, at the lockfile's commit
        |
        v
isolated build of each third-party library, in graph order
   already in the cache -> reuse it
        |
        v
CMake project generated in build/, with the sacrist packages only
        |
        v
CMake + Ninja -> lib, bin, test, bench
```

Third-party libraries are built in isolation and consumed with `find_package`.
sacrist packages, from git or from a path, stay in the project's graph, so that
they can be edited and rebuilt incrementally.

## Layout

```
my-project/
├── sacrist.toml
├── sacrist.lock
├── sacrist.cmake          # optional
├── include/my_project/    # public headers
├── src/                   # lib and private headers; *_test.cpp are tests
│   ├── main.cpp           # binary
│   └── bin/               # more binaries
├── tests/                 # integration tests
├── bench/                 # benchmarks
├── cmake/                 # recipes: <dependency>.cmake and <dependency>/
└── build/                 # generated, not in git
```

- In `tests/`, `bench/` and `src/bin/`, each source is a binary, and so is each
  directory with a `main.cpp`.
- Sources are `.cpp`, `.cc`, `.cxx` and `.c`. A `.cppm` is an error.
- A public header outside `include/<package>/` is a warning. A hyphen in the
  package name becomes `_` in the directory.
- Two sacrist packages in the graph with the same header path are an error.
- Internal targets carry the package and the kind in their name, as in
  `net.test.roundtrip`. That of the unit tests is `net.test`. The binaries of the
  tests are named as their targets, and a benchmark is built as `<name>.bench`.
  The name of a package, a binary, a test or a benchmark has no `.`, so none of
  these files collides with another, and a test may have the name of the package.
- The target of a binary is `net.bin.server`, and its file has the name alone, in
  `build/<profile>/`. CMake also gives Ninja a rule named as the file of each
  target, and has some of its own: `all`, `clean`, `help`, `edit_cache` and
  `rebuild_cache`, and with later [policies](#the-policies-of-cmake) `codegen`. A
  binary may have any of these names: sacrist sets its `OUTPUT_NAME` to the path
  from the root of the package, such as `build/debug/all`, and the rule gets that
  name too. The files of the library, the tests and the benchmarks have a `.` in
  the name, and need nothing of the kind.
- CMake does not document an `OUTPUT_NAME` with directories. It was tried with
  CMake 4.2.3. What is documented does not do it: the rule follows the name of the
  file and not that of the target, `PREFIX` and `SUFFIX` are part of that name,
  and `RUNTIME_OUTPUT_DIRECTORY` is not in the rule. To build the file under
  another name and then rename it takes one more command for each binary,
  and Ninja would not know the file that the user runs.

### A new package

`sacrist new` writes a package that shows how each part is done, and where it
goes: a library with one function, a binary that calls it, a unit test and a
benchmark of it, with GoogleTest and Google Benchmark in `[dev-dependencies]`.
It has nothing else, because it is the first thing that a user reads.

- The first `run` is quick, and needs neither the network nor git. `build` and
  `run` do not build the dev-dependencies, but clone one whose commit is not in
  [the lockfile](#the-lockfile). So `sacrist new` writes the lockfile too, with
  the commits of the two tags, which are in `new.py` beside them. It is the file
  that a build would write, and the next commands leave it as it is, with
  `--locked` or without it.
- It also means that every new package of one version of sacrist has the same
  two libraries, even if a tag moves. Nothing of them comes with sacrist: the
  first `test` and the first `bench` clone them, as any other dependency.
- The header is public, in `include/<package>/`, because a benchmark only sees
  those.
- The sources are the same with each preset.
- `--lib` writes the same package without `src/main.cpp`, and `--bin`, the
  default, writes all of it. The manifest is the same: the files of a package
  say what it is.
- The files of the library and its namespace have the name of the package, by
  decision of the maintainer on 2027-01-01: `include/hello/hello.h`,
  `src/hello.cpp`, `src/hello_test.cpp`, `bench/hello_bench.cpp` and
  `hello::Hello`. A `-` in the name is a `_`, and several in a row are one,
  because C++ reserves a name with two together. The directory in `include/`
  keeps them all, as in any package.
- The benchmark has the name of its file, which has to follow
  [the rule of a name](#manifest) too. So the files and the namespace have only
  the first 54 characters of a longer name, which leaves room for `_lib_bench`.
- Some names cannot name all of that. The files and the namespace are then
  `<name>_lib`, and the directory in `include/` and the binary stay as they
  were. These are:
  - `main`, whose source is that of the binary, and a name that ends in `_test`,
    whose source would be a test. With `--lib` too, as a `src/main.cpp` would
    make the library a binary;
  - `gtest`, `gmock` and `benchmark`, whose header would hide
    `<gtest/gtest.h>` and the like;
  - the keywords of C++, and whatever the headers that the sources, GoogleTest
    and Google Benchmark include declare in the global namespace or define as a
    macro, such as `log`, `signal` and `errno`. In a source that has both, a
    namespace of that name does not compile.
- The last group has about 4000 names, listed by Clang with each standard
  library, on x86-64 and on arm64. Two thirds of them have a few forms, such as
  macros, with no lowercase letter, and types that end in `_t`. Those go by their
  form, in `namespaces.py`, which takes some free names too: a package named `SDL`
  has `SDL_lib`. The other names are in a list there, and
  `tools/taken_names.py` writes it again.
- No test of sacrist has the network, so none knows whether the commits are
  those of the tags. CI does: it creates a package, deletes the lockfile, and
  compares the one that `test` and `bench` write, with the real libraries.

### The repository of a new package

`sacrist new` runs `git init` in the package, unless `--vcs none` is given:

- There is no first commit, and nothing is staged. The user decides what goes
  in it, and a commit needs a name and an email that may not be configured.
- The name of the first branch, the object format and the template come from
  the git configuration of the user. sacrist sets none of them.
- Inside an existing repository no other is created, even if git refuses to
  read the one that is there. Only the directory counts: `GIT_DIR` and the
  other variables that a git hook sets, which name another repository, are
  ignored.
- Without git, or when it fails, the package is created and a warning says why
  it has no repository. `sacrist new` needs git for nothing else, so this is
  not an error.
- `.gitignore` is written in every case: it is useful if the user creates the
  repository later.

## The command line

Every command, those of later versions included, follows the same rules.

- The help has, in this order: what the command does, `Usage:`, `Arguments:`,
  `Options:` and then the options of each subject under a heading of their own:
  `Source:`, `Section:`, `Package Selection:`, `Target Selection:`,
  `Compilation Options:` and `Manifest Options:`. That of sacrist ends with
  `Commands:`. An empty heading is left out.
- Each argument has one line, with a description that starts with a capital and
  has no full stop. The name of a value is in capitals, as in `--bin <NAME>`.
  What is optional is in `[ ]`, and `...` is for what can be repeated. The
  default and the accepted values come last: `[default: git] [possible values:
  git, none]`.
- An option has the same name and the same meaning in every command that takes
  it, and a short name only if it is used often: `-v, --verbose`,
  `-r, --release`, `-p, --package <SPEC>`, `-h, --help`.
- `--verbose` and `--locked` are accepted before the command too.
- An option that chooses by name what to test or to measure, `--test` or
  `--bench`, can be repeated, and chooses each one that it names. `run` starts
  one program, so `--bin` given twice is a mistake in its arguments, even with
  the same name. An option without a value means the same however often it is
  given.
- The name of an option cannot be cut, or a new option would break the commands
  of those who did.
- In a command that starts a program, what follows `--` is for the program. In
  `run`, so are the first argument that is not an option of sacrist and whatever
  follows it. `test` and `bench` may start several programs, and take their
  arguments after the `--` alone. Before it, `test` takes one argument, the
  filter, and `bench` takes none.
- A mistake ends with status 2, and says on stderr what it is, the usage of the
  command, and where the help is. Without any command, sacrist shows its help.

`usage.py` has the form of the help, and `cli.py` the options.

## Manifest

The example shows the fields that are decided. The README specifies the tables
and keys that version 0.1 supports, with their types and defaults; the rest of
the specification is open.

```toml
[package]
name = "net"
version = "0.1.0"
edition = "2027"
cxx = 23

[lib]
type = "static"          # or "shared"
whole-archive = false

[dependencies]
fmt     = { git = "https://github.com/fmtlib/fmt", tag = "11.0.2", public = true }
spdlog  = { git = "https://github.com/gabime/spdlog", tag = "v1.15.0", deps = ["fmt"], options = { SPDLOG_FMT_EXTERNAL = true } }
stb     = { git = "https://github.com/nothings/stb", rev = "<commit>" }
openssl = { system = true, version = "3.0", provides = ["OpenSSL"], targets = ["OpenSSL::SSL"] }
core    = { path = "../core" }

[dev-dependencies]
googletest = { git = "https://github.com/google/googletest", tag = "v1.17.0", provides = ["GTest"], targets = ["GTest::gtest_main"], for = ["test"] }

[profile.release]
hardening = "extensive"

[profile.asan]
inherits = "debug"
cxxflags = ["-fsanitize=address", "-fno-omit-frame-pointer"]
ldflags = ["-fsanitize=address"]

[profile.debug.package."*"]
opt-level = 2

[lints]
preset = "strict"
warnings = ["no-padded"]
deny = true

[override]
fmt = { git = "https://github.com/fmtlib/fmt", tag = "11.0.2" }
```

A `[[bin]]` table with `name` and `path` declares binaries outside the
convention. Without `path`, it is the binary that the convention gives that
name: `src/bin/<name>` with the extension of a source, `src/bin/<name>/` with a
`main.cpp` or, with the name of the package, `src/main.cpp`. None of them, or
more than one, is an error. The core ignores `[package.metadata]`, which belongs
to plugins.

A mistake in the manifest is an error before CMake runs:

- Invalid TOML is reported with the file, the line and the column.
- Every other mistake is reported in one run, each with the file, the table
  and the key, what was found and what is accepted.
- An unknown table or key is an error that suggests the closest valid name.
  `[package.metadata]` is the exception: nothing in it is ever an error.
- A table that is planned for a later version, such as `[override]`, is
  an error that says it is not supported yet.
- A package name has only letters, digits, `-` and `_`, starts with a letter
  and has at most 64 characters. `sacrist new` applies the same rule, and so do
  the names of the dependencies, and those of the binaries, the tests and the
  benchmarks, from the manifest or from a file.
- The limit is one number for every name and every machine, so that a package
  that builds on one of them builds on the others. A name ends up in the names
  of files, which have 255 bytes at most on Linux, and sacrist, CMake and Ninja
  add to it. The longest one that they make has two names in it:
  `cmake_object_order_depends_target_<package>.bench.<benchmark>`, which Ninja
  looks for in the build directory. That is 41 characters and the names, 169 at
  most. A dependency is never beside another name, and its directory in
  [the cache](#cache) has 17 characters more than its name.
- Some file systems take less, such as eCryptfs, in an encrypted home directory,
  with 143 bytes. Every file with one name in it fits there too. Those with two
  do while the names have 102 characters together. A limit of 50 would make sure
  of that, and would refuse names of tests that build everywhere else.
- A name may end in `-NOTFOUND`, which is how CMake marks what it did not find:
  it refuses to configure a project with such an include directory, as that of
  `src/bin/x-NOTFOUND/main.cpp` is. So each include directory of a binary has a
  `/` at its end in the generated project. CMake drops it, and the compiler gets
  the path without it. It refuses to link a target with such a name too, as that
  of a dependency may be, unless the name is in a generator expression:
  `$<TARGET_NAME:x::x-NOTFOUND>`.

## Dependencies

### Sources and versions

- The sources are `git` (alone, or with `tag`, `rev` or `branch`), `path` and
  `system`.
- A `git` dependency has at most one of `tag`, `rev` and `branch`. `rev` is the
  hash of a commit, which may be cut to 7 digits. The hash of an annotated tag
  is an error that gives the hash of its commit, and so is the name of a branch
  or a tag that could be a hash.
- With none of them, it is the default branch of the repository: the one that
  the `HEAD` of the repository points to. It is asked of the repository each
  time that the dependency is resolved, and never of the clone, so that a
  repository can choose another one. A detached `HEAD`, which a local repository
  may have, is used as it is, as `git clone` does. A `HEAD` that points to no
  commit, as in an empty repository, is an error.
- A `git` that is a path may be relative to the root of the package.
- The name of a dependency follows [the rule of every name](#manifest), with its
  limit of 64 characters. `sacrist add` checks it before it clones anything.
- A tag or a commit that the clone has is not looked for again. A tag in the
  clone is never moved. For a commit that the clone does not have, the branches
  and the tags of the repository are fetched, and these tags are kept apart. A
  branch that is not locked is fetched, the default one included.
- There is no semver. [The lockfile](#the-lockfile) keeps the exact commit, and
  only the root's lockfile counts.
- `sacrist update [name]` resolves again what the manifest says. A tag that has
  moved is only accepted when the name is given explicitly.
- `sacrist update --list` shows the latest tags, without choosing one.
- `--locked`, on the commands that build and on
  [`add` and `remove`](#adding-and-removing), fails if the lockfile needs to
  change.
- A sacrist package inside a workspace fetched from git is found by name.
  Packages of the same repository come from the same commit.
- A `path` that leaves the repository of a package fetched from git is an error.

### The lockfile

`sacrist.lock` is beside the root manifest and is to be committed: the
`.gitignore` of `sacrist new` does not list it. It is TOML:

```toml
version = 1

[[package]]
name = "fmt"
source = { git = "https://github.com/fmtlib/fmt", tag = "12.1.0" }
commit = "407c905e45ad75fc29bf0f9bb7c5c2fd3475976f"
```

- `version` is the version of the format, an integer. Any change to the format
  raises it, a new key included. A sacrist that reads a version it does not
  know refuses the file, before it looks at the rest.
- There is one `[[package]]` for each dependency, sorted by name, with these
  three keys and no other:
  - `name` is the name of the dependency. No two entries have the same.
  - `source` is a table with `git` and, if the manifest has one of them, `tag`,
    `rev` or `branch`, just as they are there. `git` alone is the default
    branch, whose name is not kept. A relative path stays relative, so the file
    does not depend on the machine.
  - `commit` is the whole hash of the commit, in lowercase: 40 digits, or 64 in
    a repository with SHA-256. With a `rev`, it starts with the digits of the
    `rev`.
- The dev-dependencies are there too, and nothing says which ones they are: to
  move one to the other table of the manifest does not change the file.
- A file that breaks these rules is an error, and sacrist does not repair it: it
  may be half of a merge. The error says to restore it or to delete it.

How a build uses it:

- An entry counts while its `source` is that of the manifest. The build then
  uses `commit` and does not look at the tag or the branch. What has no such
  entry is resolved, and only that entry changes. An entry that is no longer in
  the manifest is removed.
- A locked commit that is in the clone needs no access to the repository, and
  one that is checked out is used without looking in the clone. So a project
  with a lockfile builds without the network what another one has built. For a
  commit that is not in the clone, the branches and the tags are fetched, and
  then the commit by its hash: when a branch is rewritten, its old commits are
  in no branch, and many servers still have them. A commit that is not found is
  an error, and never replaced by another.
- The file is written once every dependency is resolved and those to build are
  checked out, and before any is built: a library that does not build is locked
  too. It is written under another name and then renamed, so that an interrupted
  build leaves the old one or the new one. If it is a symbolic link, that is
  done to the file that it points to, and the link stays.
- It is only written if an entry changes. Its comments, the order of its entries
  and the ends of its lines are no reason to write it, and are lost when it is
  written.
- A package with no dependencies gets no lockfile. When the last dependency is
  removed, the file stays, with the `version` alone.
- `--locked` compares the file with the manifest, before anything is cloned, and
  the error lists each entry that would be added, changed or removed.

### Adding and removing

`sacrist add <name> --git <url>` and `sacrist remove <name>` edit the manifest,
in `[dependencies]` or, with `--dev`, in `[dev-dependencies]`, and bring the
lockfile up to date. They build nothing.

- `add` takes at most one of `--tag`, `--rev` and `--branch`. There is no option
  for the other keys of a dependency, nor for `path` and `system`.
- A name is added once. One that is in any of the two tables is an error that
  shows its entry: `add` never changes one.
- `remove` looks in one table, and says so if the name is in the other. To take
  a dependency from a table that the user did not name could be a surprise. One
  that is in the [`deps`](#transitive-dependencies) of another is an error.
- A relative path in `--git` starts from the directory that the user is in, where
  the shell completes it. The manifest gets it from the root of the package, with
  a `./` if it would be the address of a server without it, as `host:name` is. In
  the root, and for a URL, it is written as it was given.
- `add` finds the commit as a build does, with the clone and its checkout, so
  that the next build needs nothing else. It does so for every dependency that
  the lockfile lacks, and leaves the file that a build would. A tag or a commit
  that is in the clone needs no access to the repository.
- `remove` has to work without the network. It keeps the entries that count, and
  leaves what is not locked to the next build.
- With `--locked`, the lockfile that the command would leave is compared with the
  one that is there, before anything is cloned. If they differ, it is an error,
  and the manifest does not change either.

What is written, and when:

- What the manifest becomes is read first by the code that reads it for a build.
  So neither command leaves a mistake, be it a new one or one that was there. To
  remove a dependency with a mistake in it is a way to fix the manifest. The
  sources are not looked at, as in `clean`.
- Nothing is written before every commit is known. The manifest is then written
  first, and put back if the lockfile cannot be written. If it cannot be put back
  either, it stays changed, and the error says so.
- An interruption, or another signal that asks sacrist to end, waits until both
  are written. If sacrist is killed between the two, the next build finds a
  lockfile that lacks an entry or has one too many, which is nothing new to it.
- Each file is written under another name and then renamed, as
  [the lockfile](#the-lockfile) is. It keeps its permissions, and a link stays.
- One `add` or `remove` at a time edits a package: it has an exclusive lock of
  flock(2) on the root directory, from before it reads the manifest until both
  files are written. That leaves no file behind. Whoever waits for it says so in
  one line, as for [the locks of the cache](#locks), and then reads what the
  other one wrote. A network file system may have no such lock for a directory.
  The command goes on without it, where the cache would fail: a package cannot be
  moved elsewhere as the cache can.
- An editor and a build do not take that lock, and a clone may take minutes. So
  both files are read again right before the first one is written, and if one is
  not what it was, it is an error and neither is written. A change in the instant
  between that and the writing is not seen.

The text is changed in place, in `toml_edit.py`:

- tomlkit, the only dependency that sacrist has at run time, finds where things
  are. tomllib, which reads the manifest for everything else, gives no positions.
- No text comes from tomlkit: the characters outside the edit are those that were
  there, the ends of the lines and a missing one at the end of the file included.
  A new line ends as the one before it, and has the indent of the entry before
  it.
- So a file that tomlkit does not write back as it was is an error, as the places
  would be wrong: it brings together the `[[bin]]` tables that have another table
  between them. This sees a comment or a space that moved, which are nothing to
  tomllib.
- All the dependencies in a line, as in `dependencies = { ... }`, are an error
  too: tomlkit would have to write that line, and it does not keep its spaces.
- What tomllib reads in the new text has to be what it read in the old one, in
  the same order, with the one change. This sees a place that is wrong, which the
  check before does not.
- `pyproject.toml` has an upper bound for tomlkit, as the code changes the
  `Container.body` of its documents. Every minor version has to be tried first.
- A new dependency is the last of its table, because the order can count: its
  `targets` may name a target of one that comes before it. It has the form of the
  one before it, a line or a header of its own.
- A comment inside what is removed, or beside it, goes too. One above or below
  stays, as it may be about what follows or about several dependencies. So does
  a table that is left empty.

### One configuration

Each dependency has a single revision, a single set of options and a single
recipe in the whole graph.

- The name is the identity, including the names in `provides`. Commits are what
  is compared, so https against ssh is not a conflict.
- The same third-party library under two names is an error.
- The options of all packages are merged. The same option with different values
  is an error.
- An [option](#options) cannot set what the whole graph has to share.
- Conflicts are resolved with `[override]` in the root.
- If two options with different names exclude each other, it is the library's
  configure step that fails. sacrist adds to the error who asked for each option.
  For now only the root asks, and the error has the options of its manifest.

### Options

`options` in a dependency or in a dev-dependency sets CMake options of its
build. Each goes to the configure step as a cache variable, as with `-D`, so a
[recipe](#recipes) gets it too, and so does what it brings with
`add_subdirectory`.

- A value is a boolean, which CMake gets as `ON` or `OFF`, a number or a string.
  An integer is given in decimal, and has at most 64 bits. A number with a
  fraction or an exponent is given as it is written, without its `_`: 1.10 is
  often a version.
- The library sees a string as the manifest has it, `;` and `$` included. CMake
  drops the spaces after a value in its command line, and a pair of single
  quotes around it: sacrist adds a pair to such a value.
- There is one exception, of CMake itself: when the library declares the
  variable as a `PATH` or a `FILEPATH`, a relative value becomes a path in the
  build directory, as with any `-D` that has no type. With a type, as in
  `-DNAME:STRING=`, the value would stay as it is. But a library with the
  policies of a CMake before 3.21 may have a plain `set` before it declares the
  variable: `-D` alone wins over it, and with a type it would not. `-D` alone is
  what the documentation of libraries counts on.
- In any other case, a plain `set` of the same name in the library hides the
  option, and CMake says nothing.
- A string has no control character. CMake keeps the variables in a file, with
  one in each line, and would cut the value the next time that it runs.
- A name has only the characters that CMake takes in the name of a variable with
  no escape: letters, digits and `_ - . + /`. So a name cannot have the `:TYPE`
  that `-D` takes.
- The options are in [the key](#the-key) and not in the lockfile, which has what
  was resolved and not how it is built.
- An option that the library does not use is a warning, and no error: see
  [below](#options-that-a-library-does-not-use).

The options that are known to break what sacrist guarantees are an error, found
with the other mistakes of the manifest. The error says why:

| Option | Why |
| --- | --- |
| `CMAKE_<LANG>_COMPILER` and `CMAKE_SYSROOT`, and what starts with them and `_`, such as a launcher; `CMAKE_TOOLCHAIN_FILE`, `CMAKE_MAKE_PROGRAM`, `CMAKE_LINKER_TYPE`, `CMAKE_AR`, `CMAKE_RANLIB` | The whole graph is built with the tools that passed the [toolchain check](#toolchain-check), which are in the key |
| `CMAKE_<LANG>_FLAGS`, `CMAKE_<TYPE>_LINKER_FLAGS`, `CMAKE_INTERPROCEDURAL_OPTIMIZATION`, and those of each build type; `CMAKE_BUILD_TYPE` | They are those of the profile, and some change the binary interface |
| `CMAKE_CXX_STANDARD`, `CMAKE_CXX_STANDARD_REQUIRED`, `CMAKE_CXX_EXTENSIONS` | The standard is `cxx` of the package |
| `BUILD_SHARED_LIBS` | Dependencies are static libraries: a binary that needs a shared one in the cache would stop working when the cache is pruned |
| `CMAKE_POSITION_INDEPENDENT_CODE` | The library of the package may be a shared one |
| `CMAKE_INSTALL_PREFIX`, `CMAKE_STAGING_PREFIX` | The library is built and installed in its entry of the cache |
| `CMAKE_INSTALL_<NAME>DIR`, such as `CMAKE_INSTALL_LIBDIR`, and `CMAKE_<KIND>_OUTPUT_DIRECTORY`, with anything but a relative path with no `..` | The same: an absolute path, `~` or an expression of CMake could lead out of it. `lib64` is fine |
| `CMAKE_PROJECT_TOP_LEVEL_INCLUDES` | The [hardening](#the-dependencies-of-a-strict-package) and the [dependency provider](#transitive-dependencies) go through it |
| `FETCHCONTENT_SOURCE_DIR_<NAME>`, for what is in [`deps`](#transitive-dependencies) | The library would get other sources than those of the dependency |
| The variables of the package registries | No library finds what another one registered |

`<LANG>` is `C` or `CXX`. `BUILD_TESTING`, which sacrist sets too, may be set: the
tests of a library change nothing for the rest of the graph.

The list is not complete, and cannot be. CMake has other variables that reach
the same, such as `CMAKE_CXX_COMPILE_OBJECT`, and so may an option of the
library itself, such as one that makes it a shared library: sacrist does not
know what it means.

#### Options that a library does not use

```
warning: dependency benchmark does not use the option BENCHMARK_ENABLE_TESTNG
```

It is most often a mistake in the name. It is no error, as a library may only
read an option under a condition, such as on another system. Several options of
one library are in one line.

CMake is what knows it. It watches the variables of its command line, and once
it has configured a project it prints those that nothing used, under
`Manually-specified variables were not used by the project:`. sacrist reads the
names there and keeps those of the manifest: the variables that it sets itself
are often in the list too. `BUILD_TESTING` counts when the manifest sets it.

- No other source is better. `CMakeCache.txt`, which the file API also gives,
  only tells which variables were declared, and not that an `if()` read one.
  `variable_watch` needs code of sacrist in the library, and has the same gaps.
  `--sarif-output` has the same text in a file.
- CMake has no translations, and the text has been the same since 3.25 at least.
  If it changes, sacrist warns of nothing, and its tests fail.
- A library may run CMake for another project while it is configured, and the
  output of that is there too. Only what comes after the last
  `-- Configuring done` is of the library.

An option counts as used when it is read or set anywhere while the library is
configured: by `option()`, `set(... CACHE)`, an `if()`, `${...}`, CMake itself
or its modules, in any directory or file, before `project()` too, and in a
recipe. The policies of an old library change nothing in this. What the warning
cannot know:

- An option under a condition that was false is not used, and there is a
  warning, although the name is right.
- A plain `set` of the same name counts as a use, even if it hides the option.
  So does code that goes through all the variables. There is no warning.
- To CMake, `if(DEFINED <name>)` and `$CACHE{<name>}` are not a use. A false
  warning is worse than none, so an option with either of them in a
  `CMakeLists.txt` or a `*.cmake` of the library or the recipe gets no warning,
  even if that code did not run. The files are only searched when CMake lists an
  option. Rarer ways are not looked for, such as `get_property()` with
  `CACHE <name>`, or a name that is put together after `DEFINED`: one of them
  alone gives a false warning.
- CMake uses some of its own variables without counting it, such as
  `CMAKE_NINJA_FORCE_RESPONSE_FILE`, and others only in some cases, such as
  `CMAKE_TLS_VERIFY`. So no name that starts with `CMAKE_` is in the warning. A
  mistake in one goes unseen, which matters less than a false warning: they are
  documented in one place, and most options are of the library.
- When the configure step fails, CMake does not say what was not used.

The warning comes when a package gets a build of the library that it did not
have, just after `building <name>` or `reusing the build of <name>`, as
[the cache](#cache) describes. So it reaches each project, and each profile,
once. In every build it would be noise for an option that is right and not used
here, and nothing could silence it. `sacrist clean` brings it back. `--timings`
says both lines, the warning too, for as long as the usual build did not get
that build of the library. That of a dev-dependency comes from the command that
builds it.

- A library that is built now gives the warning before it is compiled, and one
  from the cache before its CMake package is looked for: if that fails, the
  option may be why. Until it works, the package does not have the build, and
  the warning comes each time.
- The names are kept in the entry of the cache, in the file `unused-options`,
  one in each line. It is written before `complete`, so whoever finds the build
  finds it. It is only there if there are such options.
- With `--verbose`, the output of CMake is shown as it comes and read too. For a
  library with options it goes through sacrist, and CMake uses no colors.

### Linking

- `find_package` looks for the name of the dependency, or for each of the names
  in `provides`: a list with at least one and none repeated. The library has to
  install all of them, and the error lists those that it does install.
- No two dependencies provide the same name, and none provides the name of
  another. `provides` does not change the default target.
- A library with a [recipe](#recipes) takes no `provides`: sacrist makes its
  CMake package, with the name of the dependency.
- By default, `<name>::<name>` is linked. `targets` replaces that rule: it is a
  list of names, with at least one and none repeated. A name has only the
  characters that CMake takes in the name of a target, and does not start with
  `-`, so that it can be neither CMake code nor a flag of the linker.
- CMake decides whether a target can be linked. The generated project asks it,
  right after the `find_package` of each dependency, whether the target exists
  and of which type it is. A `MODULE` library, an executable without
  `ENABLE_EXPORTS` and a custom target are refused, as a target that does not
  exist is. Without the check, CMake would take a name with no `::` for a
  library of the machine.
- So a target that the CMake package brings from elsewhere, such as
  `Threads::Threads`, can be named in `targets`, and so can one of a dependency
  that is found before. They are found in the order of the manifest, except that
  the [`deps`](#transitive-dependencies) of each one come before it: to name a
  target of a dependency that is in `deps` always works.
- The error names the dependency and lists the targets to choose from. Only then
  does CMake run once more, with `--trace-expand`: it has no property that lists
  the aliases, nor one that says which package a target is from. The list has
  the libraries that a file of the dependency defines, and may miss one that is
  defined in another way. It never decides what can be linked.
- Dependencies are private. `public = true` propagates the headers to whoever
  depends on the package.
- Third-party libraries are built static, unless an option that only the library
  has says otherwise, and their headers are `SYSTEM` headers. The generated
  project sets that on every target that it finds: a CMake package may define
  one that is not imported, also through `add_subdirectory`, or one exported
  with `EXPORT_NO_SYSTEM`.
- The library of the package and each of its binaries are linked to all of
  `[dependencies]`. A library with no sources is not: whatever uses its headers
  is. None of them is linked to a [dev-dependency](#tests-and-benchmarks): only
  the tests and the benchmarks are, each to those with its purpose in `for`.

### Isolated builds

CMake configures each third-party library as a project of its own, builds it
and installs it in the [cache](#cache), once for every project. The generated
project gets its CMake package with `find_package`, from the directory where it
was installed and nowhere else. A library with a [recipe](#recipes) is not
installed: its CMake package is in its build directory.

- The library gets what the whole graph has to share: the compilers, `cxx`,
  `-stdlib`, the flags of the profile and the macros of
  [`hardening`](#the-standard-library). With `_GLIBCXX_DEBUG` on one side
  only, a container could not cross from the library to the package.
- It is position-independent code, because the library of the package may be a
  shared one.
- It gets no warnings of `[lints]`, no `-fno-exceptions` and no `-fno-rtti`.
  For a strict package it is hardened: see
  [The dependencies of a strict package](#the-dependencies-of-a-strict-package).
- `debug` is the build type `Debug` and `release` is `Release`, with the flags
  of the profile in place of those of CMake. Without a build type, many
  libraries choose one, and its flags with it.
- Only the targets with an `install()` rule are built, with what they need.
  CMake's file API, cmake-file-api(7), lists them. A library that is configured
  as a project of its own often builds its tests too, through an option that
  only it has: those of fmt 11.0.2 do not compile in C++23 with Clang 22. When
  a file to install is missing, such as a header that only a custom target
  generates, everything is built and the install is tried again.
- `BUILD_TESTING` is off, so that a library does not look for what only its
  tests need. [`options`](#options) may set it, and other CMake options.
- The variables that tie git to a repository, such as `GIT_DIR`, are removed
  from the environment: in a hook of git, they would have the clone of a
  dependency change the repository of the user.
- CMake gets another environment than git: see
  [The environment of a build](#the-environment-of-a-build).
- Each build has its own copy of the sources. Some libraries write into them
  when they are configured, such as a header with the build type: with one
  directory for all, `debug` could be built with what `release` wrote, and be
  kept that way. The history in `.git` is linked and not copied.
- git runs with the configuration of the user, which may hold credentials and
  says which protocols are allowed. What would break a clone or change its
  files is overridden: the name of the remote, hooks and the ends of lines.
- The package registries of CMake, that of the user and that of the system,
  are neither written nor searched, or a library would find what another one
  left there. The generated project does not search them either.
- A build that failed, at any step, is not resumed: the next one starts from
  nothing. What CMake had found out may have changed.
- The output of git, CMake and the compiler is only shown when they fail, or
  with `--verbose`, which also shows their commands. The error names the
  dependency.
- Once a library is configured, CMake's file API also says where each of its
  install rules writes, whatever decided it: an option, or the library itself.
  If one leads out of `install/` in its entry, it is an error and nothing is
  built. sacrist does not prevent what the code of the library writes by itself,
  when it is configured, built, or installed with `install(CODE)` or
  `install(SCRIPT)`.
- A library that is built is not looked at again: neither CMake nor Ninja runs
  for it. What the key does not cover is only noticed when the entry is
  deleted.

### Transitive dependencies

A third-party library has no `sacrist.toml`, so whoever consumes it declares in
`deps` which of the other dependencies it uses. Its build then gets the copies
of the project, and not one of the machine or of the network:

```toml
spdlog = { git = "https://github.com/gabime/spdlog", tag = "v1.17.0", deps = ["fmt"], options = { SPDLOG_FMT_EXTERNAL = true } }
fmt    = { git = "https://github.com/fmtlib/fmt", tag = "12.1.0" }
```

- A library is built after its `deps`, whatever the order of the manifest, which
  otherwise stays. Their keys are part of [its own](#the-key).
- `deps` has the names of dependencies, at least one and none twice. A name that
  is no other dependency of the package and a cycle are errors, found with the
  other mistakes of the manifest.
- What a library uses has to be there in every build that has the library. So
  one of `[dependencies]` cannot name a dev-dependency, which a plain build does
  not have, and a dev-dependency can only name another if that one is for the
  same purposes, or more. sacrist could build it anyway, but the manifest would
  then be wrong about which libraries reach the program.
- The [lockfile](#the-lockfile) has nothing of `deps`, which say how a library
  is built and not what was resolved.

What a library asks for is matched by name:

- `find_package` by the names of the CMake packages: those in `provides`, or the
  name of the dependency. They are compared as CMake does: another case, as in
  `find_package(FMT)`, only matches a copy whose file is `fmt-config.cmake`, in
  lowercase. The names after `NAMES` count too.
- `FetchContent` by the same names and that of the dependency, in any case, as
  CMake takes them. `provides` stays the list of what the library installs, so
  that a mistake in it is found. A name that is neither is not matched: call the
  dependency by it, as in `googletest` with `provides = ["GTest"]`.

A library with `deps`, or its [recipe](#recipes), is configured with a sacrist
dependency provider, `cmake_language(SET_DEPENDENCY_PROVIDER)`, which answers
what the library declares. It is in the file `provider/provider.cmake`, which
`CMAKE_PROJECT_TOP_LEVEL_INCLUDES` has CMake include in the first `project()`,
after that of the [hardening](#the-dependencies-of-a-strict-package). A library
without `deps` has no provider, for now: its build, and its key, are those that
it had before there were `deps`.

- A declared `find_package` uses the copy already built, whatever the library
  says of where to search: `HINTS`, `PATHS`, `NO_DEFAULT_PATH`, `MODULE`,
  `CONFIGS`, `<name>_DIR`, or a `Find<name>.cmake` of its own. CMake looks first
  in `CMAKE_FIND_PACKAGE_REDIRECTS_DIR`: the provider writes a config file there
  that loads the one of the copy and deletes itself, and leaves the rest to
  `find_package`. So the version, the components, `QUIET` and `REQUIRED` mean
  what they always do. `<name>_DIR` is the directory of the copy, but
  `<name>_CONFIG` names the file that was deleted. What a `Find<name>.cmake`
  sets and the config file of the copy does not, such as `<NAME>_LIBRARIES`, is
  not there.
- If the copy does not have the version that is asked for, it is an error that
  names both, also for a request that is optional: CMake would search the
  machine. So it is for a copy that does not say its version, or whose version
  file says that it does not suit the build. One with a [recipe](#recipes) has
  to write `<name>-config-version.cmake`.
- Each library only gets what it declares. While the config file of a copy is
  loaded, what it asks for is looked up in the `deps` of that copy, and among
  the CMake packages of that copy: one that `provides` has may look for another.
- Before the config file of a copy, the provider finds the `deps` of the copy. A
  library that fetches what it needs may install a config file that does not ask
  for it.
- A declared `FetchContent_MakeAvailable` finds the copy too, with the version
  and the components after `FIND_PACKAGE_ARGS`. It only gets the names that the
  installation exports: `GTest::gtest_main`, but not `gtest_main`.
  `<name>_POPULATED` is true, and `<name>_SOURCE_DIR` and `<name>_BINARY_DIR`
  are those of the copy in the cache, which others share: a library can read
  them, and must not write there or add them with `add_subdirectory`.
- What is not declared is left to CMake, which searches as if there were no
  provider, on the machine and on the network. There is one case for which the
  provider has to do something: CMake takes a request for answered if
  `<name>_FOUND` is true when the provider returns, as an earlier request leaves
  it. The provider then hides the variable, and writes a config file that gives
  it back its value and calls `find_package` again with the same arguments, this
  time past the provider. Three things are not the same after such a request.
  `<name>_CONFIG` names that file. `<name>_FOUND` is `1` where it may have been
  another true value. If nothing is found, CMake has a second warning, which
  says that the file set `<name>_FOUND` to false.
- A library with `deps` that sets `CMAKE_PROJECT_TOP_LEVEL_INCLUDES` before its
  `project()` does not get the provider. That is an error that asks for a
  recipe.
- Git submodules are cloned with the package.

The project of the package has the provider too. It finds each dependency after
its `deps`, and the config file of one that looks for another gets the same
copy, even if CMake has a module for that name.

Planned, for what is not declared. All the libraries then get the provider, and
new keys:

- An undeclared `FetchContent` or `find_package(... REQUIRED)` is an error, with
  the line to add.
- An undeclared optional `find_package` counts as not found. CMake ignores a
  false `<name>_FOUND` from a provider and searches the machine, so the provider
  writes a config file that says "not found" in
  `CMAKE_FIND_PACKAGE_REDIRECTS_DIR`, and removes it before the next request.
- `Threads` is always allowed and does not have to be declared in `deps`. A
  [recipe](#recipes) still has to ask CMake for it, for now. It is part of the
  toolchain, and without it GoogleTest builds without thread support, with only a
  CMake warning, while its headers still claim to have it. Every other CMake
  module, such as `OpenSSL`, has to be declared.

The provider does not see `ExternalProject`, `file(DOWNLOAD)`, `find_library`,
`pkg-config`, `FetchContent_Populate` called directly, a `find_package` before
the first `project()`, or a `FetchContent` for which the library sets
`FETCHCONTENT_SOURCE_DIR_<NAME>`: CMake then takes the sources from there and
asks nobody. Those cases need a recipe. As an [option](#options) in the
manifest, that variable is an error when it names one of the `deps`.

### System dependencies

They use CMake's `find_package`, with `version` as a minimum. sacrist does not
install system packages. The version and path found are part of the cache key of
whatever depends on them, but the version does not go into the lockfile.

### Recipes

A recipe is a `cmake/<name>.cmake` that defines targets. It needs no
`install()`:

```cmake
# cmake/stb.cmake
add_library(stb INTERFACE)
target_include_directories(stb SYSTEM INTERFACE ${stb_SOURCE_DIR})
add_library(stb::stb ALIAS stb)
```

1. If there is a recipe, sacrist exports its targets as `<name>::<target>`, from
   the build directory in the cache.
2. Without a recipe, if the library installs a CMake package, that installation
   is used.
3. With neither, it is an error that asks for a recipe and names the file to
   write.

sacrist generates a CMake project around the recipe:

- Its name is not the package's, because `project(<name>)` would replace
  `<name>_SOURCE_DIR`, which the recipe uses. That variable is the copy of the
  sources of this build, which the recipe may write to.
- It is configured as any [isolated build](#isolated-builds) is, with the same
  flags, the same environment and the [options](#options) of the dependency.
- It has a copy of the recipe and of `cmake/<name>/`, at the same paths from its
  root. The build is shared, so it cannot depend on the files of one project:
  they may change or go away.
- What an editor or Python leaves in `cmake/<name>/` is neither in the copy nor
  in the key: names that start with a dot, names that end with `~` and
  `__pycache__`. Anything else that is not a regular file, such as a named
  pipe, is an error.
- It calls `find_package` for each of the library's
  [`deps`](#transitive-dependencies) before it includes the recipe, and the
  `<name>-config.cmake` it writes calls `find_dependency` for the same ones.
  Both use the CMake names of those dependencies: the ones in their `provides`,
  or else the name of the dependency. That is also the name of a dependency with
  a recipe of its own, which takes no `provides`: if a library looks for it by
  another name, such as `SQLite3`, the dependency has to be called that.
- It gives the recipe a function, `sacrist_list_targets(<variable>)`, that lists
  the targets defined so far, also in the directories that were added. A recipe
  whose targets already have a prefix, such as `fuzztest_domain`, uses it to set
  their `EXPORT_NAME`. sacrist does not guess prefixes.

The targets that it lists and exports are the libraries, but for the `MODULE`
ones, which cannot be linked. Only they are built, with what they need: with
`add_subdirectory`, a recipe may bring the tests of the library too. Two targets
that would be exported with the same name are an error when the recipe is
configured.

A recipe may write `<name>-config.cmake` itself, for example for libraries
without CMake. It goes in the directory `<name>_PACKAGE_DIR`, and can include
`<name>-targets.cmake`, which sacrist writes there. The name may also be
`<name>Config.cmake` or have `<name>` in lowercase: those are the ones that
`find_package` looks for. The directory is `sacrist-package/` in the build
directory, and sacrist looks nowhere else: a library may write a CMake package
of its own in `CMAKE_BINARY_DIR`, and would win over the recipe there.
Auxiliary files go in `cmake/<name>/`.

For what is not in `deps`, `Threads` included, a recipe has to ask by itself:
with `find_package` in the recipe, and with `find_dependency` in a config file
that it writes. Such a config file is the whole of it: sacrist adds nothing for
the `deps` there, and the recipe asks for them as for the rest. It may be loaded
more than once in a project, by the package and by each library that uses it, so
what it defines besides has to be guarded with `if(NOT TARGET ...)`.

A recipe that has no library to export and writes no config file is an error.

The root's recipe wins. Without one, the recipe of the packages that declare the
dependency is used, and recipes that differ are an error. Workspace members have
no recipes of their own, except `fuzz/`; in any other member, a recipe is a
warning.

### Cache

- `~/.sacrist/git/` holds the clones and `~/.sacrist/build/<name>-<hash>/` the
  builds. `SACRIST_HOME` changes the location.
- `git/<name>-<hash>/` belongs to one repository, and the hash is that of its
  URL. `repository/` in it is a bare clone, and each commit that was asked for
  has a directory with its sources and submodules, named after the whole hash
  of the commit: two projects can use two commits at the same time.
- A clone and the sources of a commit are made in a temporary directory beside
  their place and then renamed, so what is there is complete.
- `build/<name>-<hash>/` has the copy of the sources in `source/`, the CMake
  build directory in `build/` and what the library installs in `install/`. With
  a [recipe](#recipes), the generated project is in `recipe/`, and there is no
  `install/`: the library is used from `build/`, and its CMake package is in
  `build/sacrist-package/`. For a strict package, `hardening/` has the files
  that [harden the library](#the-dependencies-of-a-strict-package). `provider/`
  has what [answers a library with `deps`](#transitive-dependencies) when it
  looks for what it uses. `unused-options` has the names of the [options that
  the library does not use](#options-that-a-library-does-not-use), if there are
  any. The hash is that of the [key](#the-key).
- A build is only valid once its final marker, the empty file `complete`, is
  written, and while `install/`, or `build/sacrist-package/` with a recipe, is
  there. What is found without them is deleted, and the library is built from
  nothing. The marker covers a process that stops halfway, not a machine that
  loses power: nothing is flushed to the disk before it.
- sacrist says `building <name>` when it builds a library, and `reusing the
  build of <name>` when a project gets a build that it did not have: that of
  another project, or its own after its `build/` was deleted. The generated
  project of the last build tells which ones it had. At the next builds there
  is nothing to say.
- Entries contain absolute paths and cannot be moved.
- `sacrist cache` shows the space used and `sacrist cache --prune 30d` deletes
  what is unused: see [Pruning](#pruning). `sacrist clean` only cleans the
  project's `build/`.

#### The key

`cache.py` has the whole key in one place. It covers:

| What | How |
| --- | --- |
| Commit | The directory of the sources, whose path has the hash of the URL and that of the commit. The same commit from another URL is another build |
| Recipe | The content of each file of the generated project, and whether it can be run, by its path in it: that is `cmake/<name>.cmake`, what `cmake/<name>/` has, but for what an editor leaves there, and the code that sacrist puts around them. Where the package is does not count, so two projects with the same recipe share the build |
| [Options](#options) | The name and the value of each, as CMake gets them: their order does not count, and `true` is the same as `"ON"`. A dependency without options has nothing of them in its key |
| Profile, standard, `stdlib`, `hardening` | What CMake is given to configure the library |
| [Hardening of the strict preset](#the-dependencies-of-a-strict-package) | The content of the files in `hardening/`: the flags, and the list of what the sanitizers ignore. No path is in them, so strict projects share their builds |
| [`deps`](#transitive-dependencies) | The code of the dependency provider, which has the directory in the cache of each library that this one needs, through several levels. The hash in its name is that of a key, so a change of one reaches all those above it. The order of the `deps` does not count. A dependency without `deps` is built without the provider, and has nothing of it in its key |
| Clang, for C++ and for C | The path, size and modification time of its file, what `--version` prints, with the version and the target, and the content of each configuration file that it names there. The file alone is not enough: it may be a script, and a configuration file may give any flag |
| lld | The path, size and modification time of its file |
| Version of the standard library | The macros that Clang has after `#include <version>`. It can be updated without the compiler |
| Environment | The variables below |

The compilers are asked at every build of a package with dependencies, which
takes some 20 ms.

The key does not cover:

- The versions of CMake and Ninja.
- The runtime of the sanitizers, which comes with Clang.
- What a library finds on the machine by itself. A system library or program
  that is updated does not build again what was built with the old one.
- What is in the directories that a variable names: only its text counts. So it
  is with an option that names a file or a directory.
- The files that a configuration file of Clang includes with `@file`.

#### The environment of a build

A variable never changes a build in silence. The ones that can change it and
are of use are in the key, a few others are known to change nothing, and the
rest does not reach CMake. The lists are short and closed, in `cache.py`:

| In the key | Why |
| --- | --- |
| `CPATH`, `C_INCLUDE_PATH`, `CPLUS_INCLUDE_PATH`, `LIBRARY_PATH` | Where Clang looks for headers and libraries |
| `SOURCE_DATE_EPOCH` | What Clang gives to `__DATE__` and `__TIME__` |
| `CLANG_NO_DEFAULT_CONFIG` | Whether Clang reads its configuration files. The package is compiled with the same answer |
| `CMAKE_PREFIX_PATH`, `CMAKE_INCLUDE_PATH`, `CMAKE_LIBRARY_PATH`, `CMAKE_PROGRAM_PATH` | Where CMake looks for what a library asks for, in cmake-env-variables(7) |
| `CMAKE_POLICY_VERSION_MINIMUM` | It lets CMake 4 configure a library that asks for the policies of a version before 3.5 |
| `PKG_CONFIG_PATH`, `PKG_CONFIG_LIBDIR` | Where pkg-config looks for packages |
| `LD_LIBRARY_PATH` | Where the programs that run find their libraries, the compiler included |
| `HOME`, `XDG_CONFIG_HOME` | Where programs have their settings |
| `PATH`, which sacrist writes | See below |

| Passed on, and not in the key | Why |
| --- | --- |
| `TMPDIR` | Where temporary files go |
| `CMAKE_BUILD_PARALLEL_LEVEL` | How many commands run at once |
| `GIT_SSH_COMMAND`, `SSH_AUTH_SOCK`, `SSL_CERT_FILE`, `SSL_CERT_DIR`, `http_proxy` and the other proxies | How a library that downloads something reaches it |

- What is left out includes flags, compiler launchers, `DESTDIR` and
  `CMAKE_INSTALL_MODE`, which are for sacrist to decide, and the variables of
  the shell and of the editor, which differ between projects and sessions.
- It includes `<name>_DIR` and `<name>_ROOT` too. CMake reads them for any
  package, and nothing tells them from `PYENV_DIR` or `DEVENV_ROOT`.
  `CMAKE_PREFIX_PATH` does the same job.
- `PATH` has the directories of the tools that passed the
  [toolchain check](#toolchain-check), then those of `CMAKE_PROGRAM_PATH`, and
  then those of the system: `/usr/local/sbin`, `/usr/local/bin`, `/usr/sbin`,
  `/usr/bin`, `/sbin` and `/bin`. That of the user changes from one shell to
  the next. CMake also looks for packages beside each of its directories, so
  that an active conda environment would end up in a build that others share.
- `LC_ALL` is `C.UTF-8`.
- `CCACHE_DISABLE` is `1` and the settings of ccache are empty: a library may
  look for ccache by itself, and the `clang++` in `PATH` may be a link to it.
- CMake runs in the build directory of the library, so that a relative path in
  a variable does not mean another directory in each project.
- The compilers are asked about themselves in this same environment.

#### Locks

Each entry, of `git/` and of `build/`, has two lock files. The locks are those
of flock(2), which the system releases when the process that holds them ends,
however it ends.

- `lock` says that the entry is in use. A process takes it shared before it
  looks at the entry, and keeps it until it ends, so that what a package is
  built from stays there. `sacrist run` lets go when the program starts.
- The modification time of `lock` says when the entry was last used. Each use
  sets it.
- `change.lock` is for the one that changes the entry: it clones, fetches,
  checks out or builds. It is exclusive, and only held for that long. Whoever
  waits for it says so in one line, looks at the entry again once it has the
  lock, and finds the library built.
- What is already there needs `lock` alone. So a [locked](#the-lockfile) commit
  that is checked out does not wait for a process that fetches: its directory
  got its name once it was whole, and whoever deletes it needs `lock` exclusive
  and takes the name away first.
- The build of a library with [`deps`](#transitive-dependencies) refers to the
  entries of those. A process takes them all, each one before the library that
  uses it, as they are dependencies of the package too: what a library was built
  with is in use for as long as the library is.
- CMake and what it runs inherit `change.lock`. If sacrist alone is killed, the
  compiler may go on writing, and the next process waits until it stops.
- A library may also leave a program running, such as a daemon, which has the
  lock too. sacrist unlocks it when the build ends, well or badly, which counts
  for everyone who inherited it. Only when sacrist was killed or interrupted
  does such a program keep others waiting, until it ends: nothing tells it from
  a compiler that still writes.
- git does not inherit the lock. It may start a program that outlives it, such
  as `git credential-cache`. What is in the clone stays whole without it: see
  the temporary directories above.
- Two fetches of the same clone do disturb each other: when both move a
  branch, git refuses the second one, and that build would fail. That is why
  the clones have a lock too.

- On a file system without these locks, the build fails with the path of the
  lock and asks for another `SACRIST_HOME`.

To delete an entry:

1. Take `lock` exclusive, then `change.lock`, without waiting for either. If one
   fails, the entry is in use.
2. Delete `complete` first. A deletion that stops halfway then leaves a build
   that is not valid, and not one that lacks files.
3. A clone has no marker: what is in `git/<name>-<hash>/` is whole if it has its
   name. Rename `repository/` and the directory of each commit to a name that
   starts with a dot before deleting them.
4. Delete the rest, then `change.lock`, then `lock`, and last the directory, if
   it is still empty.

A process may have opened `lock` before it was deleted. So, once it has the
lock, it checks that the file in the entry is still the one it locked, and
starts over if not: two processes never hold locks on two files for the same
entry.

#### Pruning

`sacrist cache --prune <age>` deletes each entry that was last used that long
ago or more, in the order above.

- An age is a whole number with a unit: `h`, `d` or `w`. There are no minutes,
  which are of no use here, because `m` could be months. `0d` is everything that
  is not in use.
- An entry is deleted whole or not at all. The commits of a clone have no age of
  their own.
- An entry from before the locks has no `lock`. It counts as used when something
  in it was last written, which is the least that is known. If it stays, it gets
  no lock, which would make it a new one. If it goes, its new lock first gets the
  old time, for when the deletion is interrupted.
- An entry knows nothing of those that refer to it, and each one goes at its own
  age. The `deps` of a library are used by every build that uses the library,
  and a moment before it, so one of them may go alone. The next build makes it
  again: its directory has the same name, as the key is the same, and the
  library that refers to it is not built again.
- A build without `complete` has a lock, and goes at its age like any other.
- What has a name that starts with a dot, in an entry that stays, is the leftover
  of a clone or of a deletion that was interrupted. It goes when nothing in it
  was written for that long, with `change.lock`, and with `lock` shared. That does
  not count as a use.
- A use that is still to come, by another clock, counts as now.
- `SACRIST_HOME` may name a directory that has a `build/` of something else. So
  a directory is only counted or deleted if it has the name of an entry,
  `<name>-<hash>`, is not a link, and has something that only an entry has:
  - the file `lock`;
  - in `git/`, from before the locks, the bare repository in `repository/`, or
    the `.repository.*` of a clone that was not finished;
  - in `build/`, from before the locks, `build/.cmake/api/v1/query/codemodel-v2`,
    which sacrist writes before CMake runs.
- An empty directory is therefore no entry, and one is left when a deletion is
  interrupted at its last step. The next build of that library uses it.
- A directory of a library may be read-only. It gets the permission to write
  before it is deleted.
- An entry that cannot be deleted is a warning, the others are deleted, and the
  command fails at the end. What was freed of it until then counts.
- A build starts by deleting what such an entry still has, in the same way. What
  still cannot be deleted only loses its name, and is in the way of nothing.

Sizes are those of the blocks on the disk, directories included, as du counts
them. The history in `source/` of a build is hard links to the files of the
clone, and so is that of the sources of each commit:

- `sacrist cache` counts a file once, with the clones if it is in both, so that
  the lines add up to the total.
- What was freed has only the files whose last name was deleted. Pruning a clone
  whose builds stay therefore frees less than its line shows.

A home that does not exist is an empty cache, and the command does not create it.
Anything else in the place of the home, of `git/` or of `build/`, such as a file
or a link to nothing, is an error, before anything is deleted.

#### `sacrist clean`

It deletes `build/` in the root of the package, found as `sacrist build` finds
it, and says how many files went and the space that they took.

- It reads the manifest as a build does, and a mistake there is an error before
  anything is deleted.
- `compile_commands.json` stays, as a link to nothing. The next build needs the
  same link, and there is nothing for clangd to read until then.
- No link is followed. If `build` is a link, only the link goes, with a warning.
  If it is a file, sacrist did not make it, and it is an error. If a link takes
  the place of `build/` during the deletion, which is checked before each thing
  in it is deleted, the command stops with an error.
- Each directory in `build/` loses its name before its files, as in the cache: a
  build would take a CMake directory that lacks files for one that is configured.
- There is no lock in `build/`: a build that runs at the same time may fail.

### A build directory that Ninja cannot read

Ninja runs CMake again when the generated project changes, but only if it can
read the `build.ninja` of the last time. It refuses a file where two rules have
the same name, as an older sacrist left for a binary named `all`, and one that
ends in the middle of a rule. One that ends between two rules is worse, as Ninja
takes it for whole. For an empty one, it finds nothing to do and calls it a
success.

So each build first asks Ninja for two rules, with
`ninja -t query build.ninja help`. That reads the file and builds nothing. The
first rule is the one that runs CMake again, and the second is the last that
CMake writes. If one is missing, or Ninja refuses the file, sacrist runs CMake as
in a new directory. The objects stay, and nothing is compiled again because of
it.

- Only the line after the last rule can be lost unseen: `default all`. Without
  it, Ninja builds every rule that no other needs, and `clean` is one. So sacrist
  always names what to build, and that is `all` for the library and the binaries.
- A cut is all that is looked for. A file with other damage that Ninja still
  reads, with every rule in its place, is used as it is.
- A mistake in the code does not make Ninja refuse the file. One in the CMake
  code of the user or of a dependency may, such as two custom targets with the
  same `BYPRODUCTS`. CMake then runs at each build, and Ninja reports the mistake,
  until it is corrected.

### Timing reports

`sacrist build --timings` writes `build/timings/sacrist-timing-<time>.html`, and
a copy of it as `sacrist-timing.html`. `timings.py` makes the report from:

- what sacrist measures by itself: the sources and the build of each dependency,
  and CMake;
- `.ninja_log`, which has the start and the end of each command;
- what Clang writes beside each object with `-ftime-trace`: the front end, the
  back end, and each header and template that took more than half a millisecond;
- `ninja -t deps`, for the number of sources of each header. The trace would
  miss the sources where the header took less than that. Without the limit, the
  trace of a source with `<regex>` grows from 0.4 to 58 MB.

The build is one from nothing, in `build/timings/.build/`, which is deleted
before and after it:

- ccache does not support `-ftime-trace`, and compiles without the cache. In the
  usual directory, the flag would have every source compiled again, and once
  more in the next build without it.
- From nothing, two reports can be compared, and no time is that of an older
  build.
- `compile_commands.json` stays a link to the usual build.
- The dependencies are built as always, without the flag, or their keys would
  change. The report has the time to get the sources of each one and the time to
  build it, and nothing of its files.

The time of a header or of a template includes that of what it brings. It is the
most that could be gained without it: another header may bring the same. So the
times of a table overlap, and do not add up to the total.

The report is written for a build that fails too, if a source or a dependency
was compiled. What failed is not in it: Ninja does not record it. A build that
is interrupted has no report.

The page loads nothing from the network, and the names of files and templates
are escaped.

As for any build, there is no lock: two reports at the same time of the same
package get in the way of each other. A profile of the manifest cannot be named
`timings`, once there are [named profiles](#profiles-and-warnings): the
directory is taken.

### Compiler cache

[ccache](https://ccache.dev) speeds up the builds of the sacrist packages. It
helps when objects are gone or out of date: after a change of branch, after
`sacrist clean`, or in another clone or worktree of the same project.

- It is used when it is in `PATH`, as the compiler launcher of the generated
  CMake project. Without it, the build runs the same way and says nothing.
- sacrist looks for it at every build and writes the launcher into the
  generated project. Installing or removing ccache therefore changes the
  project: Ninja runs CMake again by itself, and compiles every source of the
  sacrist packages once more, because the command of each object changed.
- `CCACHE_DISABLE=1` turns it off. That is ccache's own setting: the launcher
  stays, so nothing is compiled again when the variable is set or unset. Its
  rule is ccache's too: any value means off, except `0`, `false`, `no` and
  `disable`, which ccache refuses with an error, and the build fails.
- The launcher is the path of the ccache that passed the
  [toolchain check](#toolchain-check). One that did not pass is left out, as
  if it were not installed.
- It is the launcher of the C++ compiler and of the C compiler, in every
  profile. A profile has flags of its own, so `debug` and `release` never get
  each other's objects.
- It does not cover the isolated builds of third-party libraries, which
  `~/.sacrist/build` already shares. It is turned off there, however it gets in:
  see [The environment of a build](#the-environment-of-a-build).
- It keeps its data in the user's own ccache directory, with the user's
  configuration and size limit. `sacrist cache` does not touch it.
- Sharing between worktrees covers what is inside the workspace root. A `path`
  dependency outside it is cached too, but without guaranteed hits in another
  worktree.
- Installing ccache does not change the binaries: the objects are identical with
  and without it, and no path in them depends on the worktree. The integration
  tests are the exception: they have the absolute paths of the binaries of the
  package, if it has any, and so each worktree compiles its own.
- To debug, lldb has to start in the workspace root, because the paths in the
  debug information are relative. From elsewhere it needs
  `settings set target.source-map . <root>`. Without it, lldb may show the source
  of another worktree.
- `__FILE__`, and with it the path in a GoogleTest failure, is relative to the
  workspace root. For a file generated in the build directory, it is relative to
  that directory.

A prototype with two worktrees confirmed this with ccache 4.12.3.
ccache gets its settings on the command line of the launcher, so the user's
configuration is not changed:

- `base_dir=<root>`, to share results between worktrees. Until there are
  workspaces, the root is that of the package.
- `depend_mode=true`. By default, a change in a comment gets the old object, with
  the checksum of the old source, and lldb warns about it.
- `absolute_paths_in_stderr=true`, so that a warning repeated from the cache has
  the full path in the current worktree.

These three override what the user's configuration and environment say for the
same settings. Everything else, such as the directory and the size limit, is
left to them.

The compiler gets these flags in this order, with or without ccache. With
`base_dir`, ccache turns CMake's absolute paths into paths relative to the build
directory, and the flags map both forms to the same text. `<build>` is CMake's
build directory relative to the root, and `<up>` is the way back from it, with
one `..` for each directory of `<build>`:

```
-fdebug-compilation-dir=<build>
-fdebug-prefix-map=<root>=<up>
-fdebug-prefix-map=<root>/<build>/=
-fmacro-prefix-map=<up>/=
-fmacro-prefix-map=<root>/=
-fmacro-prefix-map=<root>/<build>/=
```

The prototype had its build directory in `<root>/build`, so `<build>` was
`build` and `<up>` was `..`. sacrist has it in `<root>/build/<profile>/.cmake/build`:
in the `debug` profile, `<build>` is `build/debug/.cmake/build` and `<up>` is
`../../../..`. With these values, an object is byte for byte the same in two
checkouts, with and without ccache as the launcher. Only the integration tests of
a package with binaries differ, as they have the paths of these.

The sanitizers of the [strict preset](#hardening) put the path of a source in
the object too, for their messages, and no prefix map applies to it.
`-fsanitize-undefined-strip-path-components` cuts what comes before the root:
as many components as `<up>` has when ccache is the launcher, and as many as
the root has when it is not. With `CCACHE_DISABLE=1`, ccache stays the launcher
and gives the compiler the absolute path. A message of the `debug` profile then
shows some of the path of the root before that of the source, or less than the
path of the source, and the objects of two checkouts may differ.

The two maps of `<root>/<build>/`, and the order of the maps, only matter for a
file in the build directory, where two maps match the same path. sacrist
generates no such file yet, so no test can tell whether they are there: the
tests need a case for them when the first generated header arrives. The other
flags and the three settings are each covered by a test that fails without
them.

A root with `:` in its path is built without ccache, which takes `:` for the
end of a path, both in `base_dir` and in the dependencies that the compiler
lists. A `$` in the root is doubled in `base_dir`, where ccache would read it
as an environment variable.

The flags go to the compiler as separate arguments, so a root with spaces works.
A root with `=` in its path builds, but the compiler splits each map at the
first `=`: the paths come out wrong and lldb finds no source.

The build directory itself cannot be an include directory, or the objects differ
without ccache. Generated headers go in a subdirectory.

## Packages and workspaces

A workspace has a shared lockfile and build directory, `-p`, `default-members`,
and inheritance with `<name>.workspace = true`. Dependencies are only fetched and
built when a selected package needs them.

- **Standard:** the root sets a single standard for the whole graph. In the other
  packages, `cxx` is a minimum. GNU extensions are off. A recipe may set another
  standard, as an explicit exception.
- **Lib:** everything in `src/`, except `main.cpp`, `bin/` and `*_test.cpp`, is
  built as a static lib with `-fPIC`. With no sources, the lib is `INTERFACE`.
- **`whole-archive`:** stops the linker from dropping files that only register
  themselves.
- **Binaries with the same name:** they are allowed in different packages. Only a
  command that cannot choose between them fails.

### Profiles and warnings

- `debug` and `release` are built in. Others are declared in the root and
  selected with `--profile`. `--config` defines or changes a profile on the
  command line.
- A profile applies to the whole graph. Only `opt-level` can differ per
  dependency.
- `[profile.debug]` and `[profile.release]` take `hardening`, the hardening mode
  of the standard library. It belongs to the profile because it applies to the
  whole graph. So far it is the only key, and these are the only profiles. See
  [Hardening](#hardening).
- CMake puts the flags of its build type after `CMAKE_CXX_FLAGS`, so the `-O3` and
  `-DNDEBUG` of `Release` would undo an `opt-level` or a `-UNDEBUG` given there.
  sacrist sets the flags of the build type itself, instead of using the defaults.
- The compiler comes from the profile, then `CC` and `CXX`, then the system,
  which means `clang` and `clang++` in `PATH`. `CXXFLAGS` and `LDFLAGS` from the
  environment are ignored, with a warning: sacrist removes them from the
  environment that CMake runs in.
- `[lints]` applies only to the project's sacrist packages. Without a
  `preset`, `warnings` is the whole list, `all` and `extra` by default, and a
  warning is not an error. See [Presets](#presets).

### `sacrist.cmake`

Each package may have one. It is included once the package's targets exist, in
its own scope, and gets their names in variables such as `SACRIST_LIB`. It is for
generated sources, defines, flags and build steps of its own package. It does not
fetch dependencies or change global flags. It also runs when the package is used
as a dependency.

## Presets

`preset` in `[lints]` says how much is asked of a package. There are two, and
`sacrist new` writes the one that `--preset` names, `"default"` if it names none:

| | `"default"` | `"strict"` |
| --- | --- | --- |
| Warnings | `all` and `extra` | [Nearly all those of Clang](#strict-preset) |
| A warning is an error | No | Yes |
| Standard library | libstdc++ | libc++ |
| Exceptions | Yes | No |
| Hardening, and the sanitizers in `debug` | No | [Yes](#hardening) |

- `"default"` is for any code, such as what exists already or has to use a
  library that throws. It needs nothing but the tools of the
  [toolchain check](#toolchain-check). `"strict"` is for new code that is
  written to pass it. Before, a new package was always strict. That changed by
  decision of the maintainer on 2027-01-01.
- `"default"` is the name of how a package without a `preset` is built: the
  flags are the same, and so are the keys of the caches. To add the line
  compiles nothing again.
- With each preset, `warnings` adds to its list: a name switches one more
  warning on, and a name that starts with `no-` switches one off. The compiler
  gets the names of the manifest after those of the preset, and the later one
  wins. Without a preset, `warnings` is the whole list.
- So the last entry of a warning counts: `["shadow", "no-shadow", "shadow"]`
  switches it on. CMake only keeps the first of two equal flags, so sacrist
  leaves out every entry that comes again later. To the compiler, those change
  nothing. A list with no repeated entry stays as it is.
- `everything` and `no-everything` are refused beside each preset: they would
  replace its list by all that the installed compiler has, or switch it all
  off. For `"strict"`, that would undo a list that is fixed. That of `"default"`
  is not, but `warnings` has one meaning beside a preset, and a package that
  wants to set the whole list does so by leaving `"default"` out.
- `deny` is false by default with `"default"`, and true with `"strict"`. The
  manifest can set it with each.
- The list of `"default"` belongs to no [edition](#strict-preset). It is two
  names, `all` and `extra`, which are groups that Clang fills: another Clang may
  have more in them. That an edition never changes is a promise about
  `"strict"`, where a new warning would be an error and break a package that
  built. With `"default"` it is only a warning, unless the package sets `deny`.
- What only a strict package has, such as libc++ and the hardening, goes by
  whether the preset is `"strict"`, and never by whether there is a preset.
- An unknown preset is an error that lists the ones there are, in the manifest
  and in `sacrist new`, which then creates nothing.

## Strict preset

`preset = "strict"` in `[lints]` turns on a fixed list of compiler warnings, as
errors, and changes [how the C++ code is built](#how-a-strict-package-is-built).
It refuses the unsafe code that Clang can find. `sacrist new --preset strict`
writes it, so the package is strict from its first build.

- The list belongs to an edition, which `edition` in `[package]` names. The
  first edition is `"2027"`, and a package without `edition` gets the first
  one: a new edition changes nothing for a package that exists.
  `sacrist new` writes the newest.
- The list of an edition is fixed. It does not depend on the installed
  compiler, and it has no experimental warnings. A warning that only a newer
  Clang has comes with a new edition.
- `deny` and `warnings` are as [with each preset](#presets).
- An unknown edition is an error that lists the ones there are.
- The preset is for the sacrist packages of the project, and only its hardening
  reaches [their dependencies](#the-dependencies-of-a-strict-package). The
  warnings are for their `.c` sources too, where those that are about C++ never
  fire.
- In the tests and the benchmarks, `global-constructors` is off, and every
  other warning of the list is on. `TEST`, `BENCHMARK` and the macros like them
  register a test or a benchmark in a global object, so its code cannot avoid
  the warning. It is the only one in the way, with Clang 22.1.2: with GoogleTest
  1.17.0, `TEST`, `TEST_F`, `TEST_P`, `TYPED_TEST`, `MOCK_METHOD`, `EXPECT_CALL`
  and `EXPECT_DEATH` compile with the others, in both profiles, and so do the
  macros and the loop of Google Benchmark 1.9.5. The flag goes to the targets of
  the tests and the benchmarks, after those of the preset, so the library and
  the binaries keep the warning. If `warnings` has `global-constructors`, no
  target gets the flag: what the manifest names wins over the preset there too.
- The preset hardens the build, so that what the warnings cannot refuse stops
  the program. See [Hardening](#hardening).

### How a strict package is built

| What for | A strict package | To opt out, in `[package]` |
| --- | --- | --- |
| Data is only used under its lock | libc++, whose mutexes the thread-safety warnings know | `stdlib = "libstdc++"` |
| Errors are values | `-fno-exceptions`: a function returns `std::expected` | `exceptions = true` |

- The preset only changes the defaults of the two keys: what the manifest
  sets always wins, with the preset and without it.
- `exceptions = true` is for code that wraps a library that throws: it catches
  every exception and returns `std::expected`. It is for the whole package.
  Opting in per target is left for when a package needs it.
- `throw` and `try` do not compile.
- RTTI stays on, because the dependencies of the package have it, unless they
  turn it off themselves, and
  [the two settings do not mix](#what-changes-the-binary-interface). It does not
  depend on whether there are dependencies: adding one would then change which
  code of the package compiles.
- `rtti = false` is `-fno-rtti`, with the preset and without it. `typeid` does
  not compile then, nor does a `dynamic_cast` that has to look at the object.
  One to a base class does: the compiler knows the answer.
- `-fno-exceptions` and `-fno-rtti` are for C++ alone. A `.c` source does not
  get them.
- With libc++, the compiler gets `_LIBCPP_ENABLE_THREAD_SAFETY_ANNOTATIONS`.
  Only the frozen headers of libc++ for C++98, which a build has to ask for,
  read it: in the others the annotations are always on.

### What the warnings cover

| Guarantee | Clang warnings |
| --- | --- |
| No implicit lossy conversions | `conversion`, `sign-conversion`, `implicit-int-conversion`, `shorten-64-to-32`, `implicit-float-conversion`, `implicit-int-float-conversion`, `float-conversion`, `double-promotion`, `float-equal`, `old-style-cast`, `cast-qual`, `cast-align` |
| Exhaustive `switch` | `switch-enum`, `covered-switch-default`, `implicit-fallthrough` |
| No use of uninitialized or dangling values | `uninitialized`, `sometimes-uninitialized`, `conditional-uninitialized`, `uninitialized-const-reference`, `dangling`, `dangling-gsl`, `dangling-capture`, `return-stack-address`, `null-dereference` |
| Null pointers only where they are declared | `nullability`, `nullability-completeness`, `nullable-to-nonnull-conversion` |
| Bounds-checked access | `unsafe-buffer-usage`, `unsafe-buffer-usage-in-libc-call`, `unsafe-buffer-usage-in-format-attr-call`, `unsafe-buffer-usage-in-unique-ptr-array-access`, `array-bounds-pointer-arithmetic`, `vla`, `alloca` |
| Data-race freedom | `thread-safety`, `thread-safety-beta` |
| No ignored results, no shadowing surprises, no dead code | `unused-result`, `unused`, `shadow-all`, `unreachable-code-aggressive` |
| No mutable global state at start-up or exit | `global-constructors`, `exit-time-destructors` |
| Checked format strings | `format=2`, `missing-format-attribute` |
| Functions that declare their effects | `function-effects`, `function-effect-redeclarations` |

The list holds much more than this table: everything else that Clang can
warn about, such as `missing-prototypes`, `comma` and `extra-semi`.

### What Clang cannot check

The guarantees of the table are not complete, and these are their limits:

- **Lifetimes are not checked.** Nothing follows who owns an object, how long
  a reference lives or whether two references alias. The `dangling` warnings
  only see what is in one expression or one function, such as the address of a
  local that is returned. A reference kept past the life of its object, an
  iterator used after its container changed and a value used after it was
  moved from all build without a warning.
- **Thread safety is only checked where the code is annotated.** The analysis
  follows the attributes of Clang, such as `guarded_by`, on the mutexes and
  the data of the package. Data without the attribute is not checked, and
  the mutexes of libstdc++ have none. Those of libc++ do, with
  `std::lock_guard` and `std::scoped_lock`, but not `std::unique_lock`: data
  used under one is refused, as if there were no lock. A `lock()` with its
  `unlock()` on every path is accepted: the analysis asks for the lock, not
  for a guard. Nothing says which types may cross threads.
- **A null pointer is only checked where the code is annotated**, with
  `_Nonnull` and `_Nullable`.
- **Uninitialized values** are found by an analysis of one function at a time:
  a value that another function was meant to set is not followed.
- **Bounds:** `unsafe-buffer-usage` refuses arithmetic and indexing on raw
  pointers, which pushes the code to containers and `std::span`. Their
  `operator[]` is checked when the program runs, by the
  [hardening](#hardening) of the standard library.
- **Exceptions of the standard library** still happen where it would throw, as
  in `std::vector::at`. A package without exceptions cannot catch them, and
  the program ends.
- **Integer overflow** is not found by the compiler. In `debug` it stops the
  program, and in `release` it wraps around.
- **A read of an uninitialized local** that no warning finds is not stopped.
  The [hardening](#hardening) fills the variable, so the value is always the
  same.
- **A warning can be switched off in the source**, with
  `#pragma clang diagnostic`, and in the manifest, with a `no-` name.

Two warnings of the table make ordinary code impossible, and that is on
purpose:

- `unsafe-buffer-usage` refuses `argv[1]` and `argv + argc`, and making a
  `std::span` out of the two is refused too. The way through is a region that
  says it is unsafe, as small as possible:

  ```cpp
  #pragma clang unsafe_buffer_usage begin
    const std::span<char*> arguments(argv, static_cast<std::size_t>(argc));
  #pragma clang unsafe_buffer_usage end
  ```

- `unsafe-buffer-usage-in-libc-call` refuses `printf`, `memcpy` and most of
  what C does with pointers. `std::cout`, `std::format` and the algorithms of
  the standard library replace them.

### Hardening

The warnings refuse what the compiler can see. The rest is checked when the
program runs: if a check fails, the program stops instead of carrying on with
corrupt state. `preset = "strict"` turns this on, in both profiles, for the
C++ and the `.c` sources of the package, and for
[its dependencies](#the-dependencies-of-a-strict-package). A package without
the preset is built as before.

| Behaviour | `debug` profile | `release` profile |
| --- | --- | --- |
| Bounds and precondition checks in the standard library | `hardening = "debug"` | `hardening = "extensive"` |
| Overflow and invalid operations stop the program | `-fsanitize=undefined,integer,implicit-conversion,nullability,local-bounds,float-divide-by-zero`, `-fno-sanitize-recover=all` | Nothing: `-fno-strict-overflow` makes a signed overflow wrap around |
| No uninitialized variables | `-ftrivial-auto-var-init=pattern` | `-ftrivial-auto-var-init=zero` |
| No undefined behaviour that the optimizer turns into something else | Nothing: `debug` does not optimize | `-fno-delete-null-pointer-checks`, `-fno-strict-overflow`, `-fno-strict-aliasing` |
| Bounds in the functions of C | Nothing: the sanitizers and `_FORTIFY_SOURCE` do not work together, and it needs optimization | `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3` |

These are the same in both profiles:

| What for | Flags |
| --- | --- |
| Bounds of arrays at the end of structs | `-fstrict-flex-arrays=3` |
| Protection of the stack | `-fstack-protector-strong`, `-fstack-clash-protection`, `-Wl,-z,noexecstack` |
| Protection of the control flow | `-fcf-protection=full` on x86-64 and `-mbranch-protection=standard` on arm64, and `-fzero-call-used-regs=used-gpr` on both |
| Addresses that cannot be guessed or written over | `-fPIE` and `-pie` for binaries, `-fPIC` for the library, `-Wl,-z,relro`, `-Wl,-z,now` |
| What is loaded with the program | `-Wl,--as-needed`, `-Wl,--no-copy-dt-needed-entries` and, for binaries alone, `-Wl,-z,nodlopen` |
| The same floating-point results in both profiles | `-ffp-contract=on`, `-fno-math-errno`, `-fno-trapping-math`, and nothing of fast-math |

The architecture is that of the machine, as `uname -m` gives it: there is no
cross-compilation. On another architecture, the flags of that row are left
out.

The tests pass on arm64 as they do on x86-64, with the same Clang 22.1.2. This
is all that differs there:

- `-mbranch-protection=standard` takes the place of `-fcf-protection=full`,
  which Clang only has for x86. Clang accepts every other flag of the two
  tables on both.
- The binary is marked `BTI, PAC`, where on x86-64 it is marked `IBT, SHSTK`.
  The linker only keeps the mark when every object has it, those of the system
  included, and on Ubuntu 26.04 they do.

What the hardening costs was not measured on arm64.

#### The standard library

`hardening` in `[profile.debug]` and `[profile.release]` sets the mode. The four
values are the hardening modes of libc++, and `"debug"` is one of them: it has
nothing to do with the name of the `debug` profile, and any profile can have it.
libstdc++ has two levels, and the nearest one stands for each value:

| `hardening` | libc++ | libstdc++ |
| --- | --- | --- |
| `"none"` | `_LIBCPP_HARDENING_MODE_NONE` | `_GLIBCXX_NO_ASSERTIONS` |
| `"fast"` | `_LIBCPP_HARDENING_MODE_FAST` | `_GLIBCXX_ASSERTIONS` |
| `"extensive"` | `_LIBCPP_HARDENING_MODE_EXTENSIVE` | `_GLIBCXX_ASSERTIONS` |
| `"debug"` | `_LIBCPP_HARDENING_MODE_DEBUG` | `_GLIBCXX_ASSERTIONS` and `_GLIBCXX_DEBUG` |

- `"none"` needs a macro with libstdc++, which otherwise switches its
  assertions on by itself in a build without optimization.
- A failed check prints the line of the header and what was wrong, except in
  the modes of libc++ below `"debug"`: there the program stops at an illegal
  instruction, with no message.
- The whole graph has the same mode: see
  [What changes the binary interface](#what-changes-the-binary-interface).
- The key works without the preset too, where it changes the standard library
  and nothing else. A profile without the key, in a package without the
  preset, is left to the default of the library.

#### What changes the binary interface

Code that is built one way cannot share the objects of the standard library
with code that is built another way, if the two ways give them another layout.
So what changes it has to be the same in the package and in its dependencies:

| What | Changes it | Source |
| --- | --- | --- |
| `-stdlib` | Yes: they are two libraries | - |
| `_GLIBCXX_DEBUG` | Yes. It "changes the sizes and behavior of standard class templates such as `std::vector`", and code with it and without it can only be linked "if no instantiation of a container is passed between the two translation units" | [Manual of libstdc++](https://gcc.gnu.org/onlinedocs/libstdc++/manual/debug_mode_using.html) |
| `_GLIBCXX_ASSERTIONS`, `_GLIBCXX_NO_ASSERTIONS` | No: they are not among those that the manual marks as "ABI-changing" | [Macros of libstdc++](https://gcc.gnu.org/onlinedocs/gcc-15.1.0/libstdc++/manual/manual/using_macros.html) |
| `_LIBCPP_HARDENING_MODE` | No. "Setting a hardening mode does not affect the ABI", and its ABI tags "allow translation units built with different hardening modes to interact with each other without causing ODR violations" | [Hardening in libc++ 22.1.2](https://github.com/llvm/llvm-project/blob/llvmorg-22.1.2/libcxx/docs/Hardening.rst), and `_LIBCPP_ODR_SIGNATURE` in its `__config` |
| `_LIBCPP_ABI_BOUNDED_ITERATORS` and the other `_LIBCPP_ABI_BOUNDED_*` | Yes. They are for whoever builds libc++, and sacrist sets none | The same page |
| `-fno-rtti` | Yes, with both libraries, and for the classes of a dependency too: see below | Programs with Clang 22.1.2, and `__functional/function.h` of libc++ 22 |
| The flags of the preset | No: they change the code of functions, and no type | - |

- The modes of libc++ were tried too, with the 22.1.2 of the devcontainer. The
  1437 classes that the compiler lays out for 26 containers, iterators and
  other types are the same in the four modes. A program that hands a vector, a
  map, a hash table, a `std::function`, a `std::shared_ptr` and a string to a
  library and back runs under AddressSanitizer with each of the 16 pairs of
  modes.
- The mode is the same in the whole graph all the same, and in the key: a check
  that the package asks for is for its dependencies too.

`rtti = false` gives a package `-fno-rtti`, and its dependencies do not get it,
as they may need type information. The two settings do not mix everywhere, which
is why the preset leaves RTTI on:

| What a library with type information does | With a package without it |
| --- | --- |
| Uses `dynamic_cast` on an object of its own, of a class whose virtual functions are all inline in a header | It crashes if the package makes objects of the class too, with both standard libraries |
| Calls `target` or `target_type` of a `std::function` | With libc++, it crashes if the package made the object. It may crash for one that the library made, if the package makes one of the same type from the same type of function. With libstdc++, `target` works and `target_type` gives the wrong type |
| Calls `std::any_cast` for a `std::any` that the package made | With libc++, it gets a null pointer, or `std::bad_any_cast`. With libstdc++ it works |

- The reason for the crashes is that the virtual table of such a class is in
  the objects of both, and the linker keeps one. That of the package has no
  type information, and with libc++ it also lacks the last two functions of a
  `std::function`. So it also depends on the order of the link, and on what the
  optimizer removes.
- All of it was seen in both profiles. With RTTI in the package, every one of
  these cases works.
- A library may also be built without RTTI by its own `CMakeLists.txt`, and then
  the package with RTTI is the one in trouble:
  - A class that derives from one of the library may not link, for lack of the
    type information of the base. `rtti = false` in the package avoids it.
  - With libc++, `std::any_cast` in the package gives a null pointer for a
    `std::any` that the library made. `rtti = false` avoids it too.
  - A `dynamic_cast` in the package, on an object that the library made, may
    crash in `release` if the virtual functions of its class are all inline.
    With `rtti = false` it does not compile.
- sacrist does not warn about `rtti = false` in a package with dependencies: it
  cannot tell whether a library needs the type of an object.

#### The dependencies of a strict package

A profile applies to the whole graph. A dependency is code that the project
does not own, so it is built hardened, and is not held to what is a matter of
style:

| | The package | A dependency |
| --- | --- | --- |
| The flags of the two tables above, of the compiler and of the linker | Yes | Yes, but for the sanitizers |
| The mode of the standard library | That of the profile | The same |
| Sanitizers in `debug` | `undefined`, `integer`, `implicit-conversion`, `nullability`, `local-bounds`, `float-divide-by-zero` | `undefined`, `local-bounds` |
| Warnings, `-fno-exceptions`, and `-fno-rtti` with `rtti = false` | Yes | No |
| `-Wno-macro-redefined` in `release` | No | Yes: a library may set a level of `_FORTIFY_SOURCE` itself, and have its warnings as errors |

- A dependency gets the checks for undefined behaviour. What it is not checked
  for is what the [documentation of
  Clang](https://releases.llvm.org/22.1.0/tools/clang/docs/UndefinedBehaviorSanitizer.html)
  says that is not undefined, or that Clang defines: an unsigned overflow, an
  unsigned shift that loses bits, an implicit conversion, a null pointer where
  `_Nonnull` says that there is none, and a division by zero of floating-point
  numbers. Hash functions, random numbers and numeric code count on them.
- An inline function in a header of a dependency is compiled with the package,
  with all the checks of the package. The list of what the sanitizers ignore
  has a section for those five, which matches the entries of the cache:
  `build/<name>-<hash>/`, with the sources, the generated files and what
  is installed. It does not name the home, so it works wherever that is,
  through a link too, and it is the same for everyone. A package in a directory
  with such a path is exempt too, but only when the compiler gets absolute
  paths, which is without ccache or with `CCACHE_DISABLE`. With ccache, the
  paths of the package are relative to its build directory and do not match.
- A macro of a dependency is code of whoever uses it: in the package, it has all
  the checks.
- A dependency that fails a check stops the program, in `debug`. There is no way
  to exempt one by name. A program that the library runs while it is built is
  checked too, and its build fails.
- The message has the whole path of a source of the dependency, in its entry of
  the cache. For a header that is compiled with the package, it lacks the start
  of the path, as `-fsanitize-undefined-strip-path-components` of the package
  cuts as much from every path: the file and the line are there.
- The flags reach the library through a file, `hardening.cmake`, which
  `CMAKE_PROJECT_TOP_LEVEL_INCLUDES` has CMake include in its first `project()`.
  It is the code that the generated project of the package has. Compared with
  flags in `CMAKE_CXX_FLAGS`:
  - the tests of the compiler that the library runs when it is configured do not
    get them, and find what they always found;
  - the flags of the link depend on the type of each target, and a shared
    library or a module gets its own copy of the runtime of the sanitizers, as
    [that of the package](#the-sanitizers-of-the-debug-profile) does. A library
    that is linked with `-z defs` would not build without it.
- Only C++ and C sources get the flags of the compiler: an assembler such as
  NASM does not know them. So an object from an assembler may lack the mark of
  the protection of the control flow, and the binary that it is linked into
  then lacks it too.
- The list is a file in the entry, beside `hardening.cmake`, and the content of
  both is in the key.
- A library that sets `CMAKE_PROJECT_TOP_LEVEL_INCLUDES` before its `project()`
  hides the value of sacrist, and would be built without any of the flags.
  `hardening.cmake` leaves a file beside it when it runs. If that is not there
  once the library is configured, it is an error that asks for a recipe, and
  nothing is built. `list(APPEND)` keeps both values, and works.
- A library with a [recipe](#recipes) is hardened in the same way. The
  `project()` that counts is then that of the generated project, which comes
  before the recipe, so the flags reach the targets that the recipe defines and
  those of a library that it brings with `add_subdirectory`. CMake does not
  include the files of `CMAKE_PROJECT_TOP_LEVEL_INCLUDES` again there: a recipe
  for a library that sets it has to include the library's own file.
- A project without the preset gives its dependencies none of this, and does not
  share their builds with a strict one.

Known limits, which sacrist does not notice:

- A library can drop the flags after its `project()`, with
  `set_directory_properties(PROPERTIES COMPILE_OPTIONS "")`.
- What a library builds with `ExternalProject` is a CMake run of its own, which
  gets no flag from sacrist, be it of the preset or not.
- A check that a library switches off in `CMAKE_CXX_FLAGS` is on again, because
  the options of a directory come later in the command. One that it switches
  off with `target_compile_options` stays off.

#### The sanitizers of the `debug` profile

- They leave the headers of the standard library alone. Unsigned numbers wrap
  around there on purpose: with libstdc++, `std::mt19937_64` stops in
  `bits/random.tcc`, and with libc++, `std::seed_seq` stops in
  `__random/seed_seq.h`. sacrist writes the list of what to ignore,
  `src:*/include/c++/*` and the directory of the architecture beside it, to a
  file of the generated project, with what
  [the dependencies](#the-dependencies-of-a-strict-package) are exempt from. A
  package below a directory with `include/c++/` in its path would be ignored
  too.
- The limit of that: a mistake of the package that happens inside one of those
  headers is not reported. `std::accumulate` over numbers of type `int` adds
  them up in `<numeric>`, and an overflow there wraps around. What the headers
  check by themselves is for `hardening`.
- The name of that file follows from what it holds, like that of the list of
  warnings, and the compiler reports the file as a dependency, so a change to
  it compiles again. ccache 4.12.3 does not know `-fsanitize-ignorelist`: it
  hashes the flag as text, and reads the file because it is a dependency. The
  path is relative to the build directory, or a second checkout would get
  nothing from the cache.
- Unsigned overflow stops the program as signed overflow does. The two ways to
  write one that is intended are in the README: `__builtin_add_overflow` and
  its siblings for one operation, and
  `[[clang::no_sanitize("unsigned-integer-overflow", "unsigned-shift-base")]]`
  for a function. Both are plain Clang, and work in every standard.
- `integer` has `unsigned-shift-base` too: a left shift that moves bits out of
  an unsigned number, as in `x ^= x << 13U`, stops the program. It is a check
  of its own, which `unsigned-integer-overflow` in the attribute does not
  switch off, and there is no builtin for it. `std::rotl` passes, since it is
  in a header of the standard library.
- Every check has a message that names the line, except `local-bounds`, which
  Clang can only turn into an illegal instruction. It catches `*(array + i)`.
  For `array[i]`, `array-bounds`, which is in `undefined`, reports first, with
  a message.
- Clang links the runtime of the sanitizers into binaries only. A shared
  library is left with undefined symbols, and a program that was not built
  with the sanitizers cannot load it. sacrist links a copy into the shared
  library and hides its symbols (`--exclude-libs`). Hiding them is needed: with
  a copy in the binary and another in the library, both visible, the program
  hangs when it starts.

#### Shared libraries that nothing refers to

`--as-needed` drops a shared library that the binary takes no symbol from. That
is what it is for, but a library that only registers itself, through the
constructor of a global object, is then never loaded.
`whole-archive = true` in `[lib]`, which means the same for a static library,
keeps it: the library of the package is then linked with `--no-as-needed`.

#### What it costs

Each cell is the time with the preset divided by the time of the same build
without it: the median of 11 rounds, and the middle half of them in brackets.
The columns are values of `hardening`, and the default of the profile is in
bold. `"none"` shows what everything but the standard library costs.

In the `debug` profile:

| Part | libc++, `"none"` | libc++, **`"debug"`** | libstdc++, `"none"` | libstdc++, **`"debug"`** |
| --- | --- | --- | --- | --- |
| `matrix`: indexes of vectors | 1.84 (1.81-1.84) | 3.05 (2.99-3.06) | 1.00 (0.99-1.00) | 2.29 (2.29-2.34) |
| `sort`: `std::ranges::sort` | 1.01 (1.00-1.02) | 1.12 (1.12-1.13) | 1.08 (1.07-1.08) | 11.71 (11.43-11.97) |
| `words`: strings and a hash table | 1.06 (1.05-1.07) | 1.07 (1.07-1.07) | 1.16 (1.15-1.16) | 1.10 (1.10-1.11) |
| `bodies`: floating point | 1.47 (1.46-1.49) | 1.77 (1.75-1.78) | 0.87 (0.79-0.96) | 1.07 (0.97-1.19) |
| `calls`: virtual functions | 1.21 (1.21-1.22) | 1.18 (1.18-1.19) | 1.19 (1.18-1.19) | 5.76 (5.69-5.89) |
| `checksums`: integers and spans | 0.98 (0.96-0.98) | 1.32 (1.32-1.33) | 0.76 (0.75-0.76) | 1.30 (1.27-1.36) |
| Geometric mean | 1.22 (1.22-1.23) | **1.47** (1.46-1.47) | 1.00 (0.98-1.02) | **2.51** (2.47-2.55) |

In `release`, with libc++:

| Part | `"none"` | `"fast"` | **`"extensive"`** | `"debug"` |
| --- | --- | --- | --- | --- |
| `matrix` | 3.09 (3.08-3.11) | 5.45 (5.40-5.48) | 5.50 (5.44-5.52) | 5.45 (5.42-5.49) |
| `sort` | 1.01 (1.00-1.01) | 1.01 (1.00-1.02) | 1.02 (1.00-1.02) | 1.03 (1.02-1.03) |
| `words` | 1.02 (1.01-1.02) | 1.02 (1.00-1.03) | 1.02 (1.01-1.03) | 1.02 (1.01-1.02) |
| `bodies` | 1.00 (0.99-1.00) | 1.00 (0.99-1.01) | 1.00 (0.99-1.01) | 0.99 (0.99-1.00) |
| `calls` | 1.01 (1.01-1.02) | 1.01 (1.01-1.02) | 1.02 (1.02-1.02) | 1.06 (1.05-1.06) |
| `checksums` | 1.00 (1.00-1.00) | 1.00 (1.00-1.00) | 1.00 (1.00-1.00) | 1.00 (1.00-1.00) |
| Geometric mean | 1.21 (1.21-1.22) | 1.34 (1.33-1.34) | **1.34** (1.34-1.34) | 1.35 (1.35-1.35) |

In `release`, with libstdc++, where `"fast"` and `"extensive"` are the same
build:

| Part | `"none"` | **`"extensive"`** | `"debug"` |
| --- | --- | --- | --- |
| `matrix` | 1.00 (1.00-1.00) | 1.00 (0.99-1.00) | 4.90 (4.88-4.93) |
| `sort` | 1.00 (1.00-1.01) | 1.00 (0.98-1.00) | 37.90 (33.65-39.90) |
| `words` | 0.99 (0.98-1.00) | 1.00 (0.99-1.01) | 1.00 (0.99-1.02) |
| `bodies` | 0.95 (0.95-0.95) | 0.95 (0.94-0.96) | 0.95 (0.95-0.95) |
| `calls` | 1.04 (1.03-1.04) | 1.05 (1.04-1.06) | 4.05 (3.99-4.08) |
| `checksums` | 1.00 (1.00-1.00) | 1.00 (0.99-1.01) | 1.00 (0.99-1.01) |
| Geometric mean | 1.00 (0.99-1.00) | **1.00** (0.99-1.01) | 3.00 (2.95-3.01) |

- **`-fno-strict-aliasing` is nearly all of the cost in `release`.** Five of
  the six parts lose at most 5%. The sixth, `matrix` with libc++, takes 3.1
  times as long with that flag alone, and no other flag of the preset changes
  it by more than about a tenth. The compiler reports that it no longer
  vectorizes the inner loop: a number that is written to one vector might, for
  all it knows, change where another vector begins.
- **`"extensive"` is free in that loop until the flag is there.** With only the
  checks of libc++, `matrix` takes as long as without them. With the flag and
  the checks, it takes 5 times as long. `hardening = "none"` therefore does
  not bring the speed of such a loop back.
- A hot loop avoids both with a `std::span` of each row, made before the loop:
  with all the flags and `"extensive"`, `matrix` written that way takes 1.05
  times as long as without the preset.
- `"debug"` is not for `release`: with libstdc++, sorting takes 38 times as
  long.
- In the `debug` profile, sorting with libc++ costs next to nothing because the
  function is already compiled, in the library. A build that is not optimized
  varies with the layout of the code, which is why some cells are below 1.

How it was measured:

- `benchmarks/hardening.py` builds `benchmarks/hardening.cpp` with sacrist, as
  a package with the preset and as one without it, and
  `uv run python benchmarks/hardening.py --rounds 11 --cpu 20` repeats it.
- Each part times itself with `std::chrono::steady_clock`, and takes between
  0.01 and 0.5 seconds without the preset.
- In each round, every variant runs once, right after the other, and the
  rounds start with a different one. A ratio compares two runs of the same
  round. All of them run on one CPU.
- On 2026-12-31, with Clang 22.1.2, libc++ 22.1.2 and libstdc++ 15, on an AMD
  Ryzen Threadripper PRO 3975WX with Linux 7.3.0. The machine was doing other
  work on other CPUs, and the frequency was not fixed.
- The single flags of `release`, and the loop with spans, were compared by
  hand, with the best of three and of five runs of the same program for each.

#### What is not part of it

- **Hidden visibility, whole-program vtables and CFI.** In umbra, another
  project of the maintainer, they miscompiled calls into a shared third-party
  library, with LTO. Whole-program vtables and CFI need LTO, and rely on
  hidden visibility to know which classes nothing outside the program
  derives from or defines. A shared library breaks that without an error at
  build time, and a flag that can turn a correct program into a wrong one does
  the opposite of what the preset is for.
- **`-fhardened`** is an option of GCC. Clang refuses it.
- **Reads of uninitialized variables.** No flag here stops one. Filling the
  variable makes the value recognizable in `debug` and harmless in `release`.
- **The whole of a sanitizer in `release`.** The checks of integers are for
  `debug`: in `release` an overflow wraps around.

#### The OpenSSF guide

The preset follows the
[Compiler Options Hardening Guide for C and C++](https://best.openssf.org/Compiler-Hardening-Guides/Compiler-Options-Hardening-Guide-for-C-and-C++.html)
of the OpenSSF, in its version of 2026-08-20. This is every option that it
recommends or discourages. "Preset" is a package with `preset = "strict"`:

| Option of the guide | In sacrist |
| --- | --- |
| `-O2` | `-O3` in `release`, with or without the preset. `debug` does not optimize |
| `-Wall`, `-Wextra` | Preset, and the default without one |
| `-Wformat`, `-Wformat=2`, `-Wconversion`, `-Wsign-conversion`, `-Wimplicit-fallthrough` | Preset: they are in the list of warnings |
| `-Werror=format-security`, `-Werror=implicit`, `-Werror=incompatible-pointer-types`, `-Werror=int-conversion` | Preset: the warnings are in the list, and `deny` makes all of them errors |
| `-Werror` | Preset, unless `deny` is false. The guide wants it for development and not for source that is distributed: `[lints]` applies to the packages of the project and never to a dependency |
| `-Wtrampolines`, `-Wbidi-chars=any`, `-fzero-init-padding-bits=all`, `-fhardened` | Not applied: they are options of GCC that Clang does not have |
| `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3` | Preset, in `release`. The guide advises against it with sanitizers, which the `debug` profile has |
| `-D_GLIBCXX_ASSERTIONS` | Preset, in both profiles, with `_GLIBCXX_DEBUG` too in the `debug` profile. `hardening` changes it |
| `-D_LIBCPP_HARDENING_MODE=_LIBCPP_HARDENING_MODE_FAST` | Preset, with more: `EXTENSIVE` in `release` and `DEBUG` in the `debug` profile. `hardening` changes it |
| `-fstrict-flex-arrays=3`, `-fstack-clash-protection`, `-fstack-protector-strong` | Preset, in both profiles |
| `-fcf-protection=full` | Preset, in both profiles, on x86-64 |
| `-mbranch-protection=standard` | Preset, in both profiles, on arm64 |
| `-fzero-call-used-regs=used-gpr` | Preset, in both profiles, on x86-64 and arm64 |
| `-fno-delete-null-pointer-checks`, `-fno-strict-overflow`, `-fno-strict-aliasing` | Preset, in `release`, which is what the guide calls production code. `debug` does not optimize on what they switch off |
| `-ftrivial-auto-var-init=zero` | Preset, in `release`. In `debug` it is `pattern`, so that the value stands out |
| `-Wl,-z,nodlopen` | Preset, for binaries. Not for a shared library, which may be there to be loaded with `dlopen` |
| `-Wl,-z,noexecstack`, `-Wl,-z,relro`, `-Wl,-z,now`, `-Wl,--as-needed` | Preset, in both profiles, for binaries and shared libraries |
| `-Wl,--no-copy-dt-needed-entries` | Preset, as the line above. lld takes the option and ignores it: it never links to what only another library asked for |
| `-fPIE -pie` | Preset, for binaries |
| `-fPIC -shared` | Every library is built with `-fPIC`, with or without the preset, and a shared one with `-shared` |
| `-fexceptions`, for C with threads | Not applied. It is for C code that `pthread_cancel` may unwind |
| `-fsanitize=undefined` | Preset, in `debug`, with more checks than the group has |
| `-fsanitize=address`, `-fsanitize=thread`, `-fsanitize=leak` | Not applied: each needs a build of its own, which is for profiles of their own |
| `-Wl,-rpath`, which the guide discourages | A binary has the directory of the shared library of its package as its run path, so that it runs from `build/`. CMake adds it, with or without the preset. A binary that is not linked to a shared library of the package has none |
| Debug information in a file of its own | Nothing to separate: `release` has no debug information |

### How the list was made

The list of the edition 2027 is every warning group of Clang 22.1.2, less the
table below. It is written out in `src/sacrist/editions.py`, one name per group,
and `-Weverything` is never given to the compiler: what that flag means changes
with each Clang, and the list of an edition does not.

- `diagtool tree --internal`, which comes with Clang, lists the 1148 groups
  that have a name, the diagnostics of each one, and which of those are on by
  default. The one group without a name is `-W` alone, an old spelling of
  `extra`.
- A group is in the list when at least one of its warnings is not left out.
  That is 1033 groups. `format=2` is one of them: to Clang it is a group that
  holds `format`, `format-nonliteral` and `format-security`.
- A group that is left out, but is inside a group of the list, is switched off
  after it, with its `no-` name. There are 16 of these.
  `variadic-macro-arguments-omitted` is in the list and inside one of the 16,
  `pre-c23-compat`, so it is switched on again, last.
- `diagtool show-enabled` confirmed, for a C++ and for a C source, that the
  list turns on the same diagnostics as `-Weverything`, less those of the
  groups left out.
- The list is too long for a command line that Ninja prints whenever a source
  does not compile. sacrist writes it to a response file in the generated
  project, and the compiler gets `@<file>`. The name of the file follows from
  what it holds, so that another list rebuilds the package. clangd reads
  response files too.
- ccache reads the response file and takes its flags as if they were on the
  command line. Tested with ccache 4.12.3: a file with the same name and
  another list is compiled again, and a second checkout, where the file has
  another path, gets its objects from the cache. A source that a change of
  `warnings`, of `deny` or of the list now refuses is refused: the object
  that an earlier build left in the cache is never the answer.

The sources that `sacrist new` writes are the same with each preset, and build
without a warning under the list from C++17 on, which `std::string_view` and
GoogleTest ask for.

### What is left out

What contradicts another warning or a supported standard is left out, and so
is what is not a warning at all. The last two rows are a decision of the
maintainer, about warnings that a package cannot always satisfy. These are 115
groups:

| Left out | Why |
| --- | --- |
| `c++98-compat`, `c++98-compat-pedantic`, `c++98-compat-bind-to-temporary-copy`, `c++98-compat-extra-semi`, `c++98-compat-local-type-template-args`, `c++98-compat-unnamed-type-template-args`, `c++98-c++11-compat-binary-literal`, `pre-c++14-compat`, `pre-c++17-compat`, `pre-c++17-compat-pedantic`, `pre-c++20-compat`, `pre-c++20-compat-pedantic`, `pre-c++23-compat`, `pre-c++26-compat` | They report the use of a feature that the standard of the package has, because an older standard lacks it. That contradicts `cxx`: in C++20, `c++98-compat` reports every `auto` and every `nullptr`. Clang has one warning that is on by default in `pre-c++26-compat`, about a pack indexing type in a standard before C++26, and it goes with the group |
| `c++14-compat`, `c++14-compat-pedantic`, `c++23-compat`, `c++98-c++11-c++14-c++17-compat`, `c++98-c++11-c++14-c++17-compat-pedantic`, `c++98-c++11-c++14-compat`, `c++98-c++11-c++14-compat-pedantic`, `c++98-c++11-compat`, `c++98-c++11-compat-pedantic`, `pre-c++14-compat-pedantic`, `pre-c++23-compat-pedantic`, `pre-c++26-compat-pedantic`, `pre-c++2c-compat`, `pre-c++2c-compat-pedantic` | They hold nothing but groups of the row above |
| `pre-c11-compat`, `pre-c23-compat`, `pre-c2y-compat`, `declaration-after-statement`, `pre-c11-compat-pedantic`, `pre-c2y-compat-pedantic` | The same for the `.c` sources, which are built as C17: `declaration-after-statement` reports what C has allowed since C99 |
| `c++-compat`, `c++-hidden-decl`, `c++-keyword`, `c++-unterminated-string-initialization`, `default-const-init-field`, `default-const-init-var`, `implicit-int-enum-cast`, `implicit-void-ptr-cast`, `jump-misses-init`, `tentative-definition-compat` | They report C that is not valid C++, such as a `void*` that becomes another pointer without a cast. A `.c` source is C. What `c++-compat` holds besides them stays in the list: `duplicate-decl-specifier`, `default-const-init-unsafe` and `implicit-enum-enum-cast` |
| `switch-default` | It asks for a `default` in every `switch`, and `covered-switch-default` refuses one in a `switch` that names every enumerator. The list keeps the second, with `switch-enum`: a new enumerator then breaks the build at each `switch` that has to handle it |
| `nullability-extension` | It reports every `_Nonnull` and `_Nullable` as an extension, under `pedantic`, and `nullability-completeness` asks for them |
| `padded`, `padded-bitfield` | They report the padding that the ABI puts in a struct, which is no mistake of the program. A struct of a `long` and a `char` has it in any order of its members |
| `experimental-lifetime-safety`, `experimental-lifetime-safety-permissive`, `experimental-lifetime-safety-strict`, `experimental-lifetime-safety-suggestions`, `experimental-lifetime-safety-intra-tu-suggestions`, `experimental-lifetime-safety-cross-tu-suggestions` | An edition has no experimental warnings. These also report nothing without `-Xclang -fexperimental-lifetime-safety` |
| `frame-larger-than`, `frame-larger-than=`, `large-by-value-copy` | They are settings, not warnings: each one takes a size, and `-Weverything` gives them none. The first two are an error without it, and the third stands for a limit of 64 bytes |
| `module-build`, `module-import`, `module-include-translation`, `module-lock`, `module-map`, `module-validation`, `pass`, `pass-analysis`, `pass-missed`, `remark-backend-plugin`, `round-trip-cc1-args`, `sanitize-address`, `search-path-usage`, `sloc-usage` | They hold remarks, not warnings. Clang does not know them as `-W` flags, and `-Weverything` does not turn them on |
| `abi`, `aggregate-return`, `at-protocol`, `auto-import`, `char-align`, `ctor-dtor-privacy`, `disabled-optimization`, `discard-qual`, `export-unnamed`, `format-y2k`, `future-compat`, `gnu-binary-literal`, `gnu-empty-initializer`, `gnu-offsetof-extensions`, `ignored-pragma-optimize`, `import`, `init-self`, `inline`, `invalid-pch`, `liblto`, `nested-externs`, `nonportable-cfstrings`, `old-style-definition`, `overflow`, `preferred-type-bitfield-width`, `redundant-decls`, `return-std-move`, `sign-promo`, `strict-aliasing`, `strict-aliasing=0`, `strict-aliasing=1`, `strict-aliasing=2`, `strict-overflow`, `strict-overflow=0`, `strict-overflow=1`, `strict-overflow=2`, `strict-overflow=3`, `strict-overflow=4`, `strict-overflow=5`, `synth`, `unused-argument`, `volatile-register-var` | They hold nothing: Clang accepts the names, most of them for GCC's sake, and does nothing |
| `weak-vtables` | It cannot be satisfied in header-only code, where a class with virtual functions has no source file to hold its key function |
| `thread-safety-negative` | It asks for a negative capability on every function that takes a lock, which reaches every caller of that function |

Either one can be switched on in a package, by its name in `warnings`.

Nothing else was judged. Some of what is in the list is hard to satisfy and
may have to be switched off in a package, with its `no-` name:
`unsafe-buffer-usage` suggests `std::span`, which a package in a standard
before C++20 does not have.

## Tests and benchmarks

- GoogleTest and Google Benchmark are ordinary `[dev-dependencies]`, written by
  [`sacrist new`](#a-new-package). Nothing is bundled with the tool.
- `[dev-dependencies]` has the keys of `[dependencies]`, and `for`, which limits
  a dev-dependency to `test` or `bench`. Without it, it is for both.
- The library and the binaries of the package are not linked to a
  dev-dependency, and `build` and `run` do not build it. Every command that
  builds locks all of them, and clones one that it does not need if the lockfile
  does not have its commit: the lockfile is then the same whatever command wrote
  it, and `--locked` has one meaning.
- Tests and benchmarks are linked to `[dependencies]` too. So a library that is
  in both tables is an error: it has one revision and one set of options, and
  the second entry could only differ in `targets`.
- All `src/**/*_test.cpp` form one binary per package, with access to the private
  headers. The tests in `tests/` only see `include/`. The other extensions of a
  source count too, and a source that a `[[bin]]` names is a binary and not a
  test.
- The tests in `tests/` follow the rules of `src/bin/` for what is one and for
  its name, with two differences: a source that ends in `_test` is like any
  other there, and one that a `[[bin]]` names is in no test, even in the
  directory of one. What is no test is ignored, such as data, headers and a
  directory without a `main.cpp`. Tests share a header by its relative path:
  `tests/` is not an include directory.
- A mistake in `tests/`, such as a name that two tests have or a test with a C++
  module, only makes `test` fail, and not with `--lib` alone, because a package
  may have had a `tests/` for something else before. Until it is corrected, the
  other commands act as if `tests/` had no test at all: clangd does not know any
  of them, and their binaries are deleted. The same goes for `bench/`.
- `sacrist test` builds the tests and what they need: the library, the
  `[dependencies]` and the dev-dependencies for `test`. It only builds the
  binaries for the tests in `tests/`, and `build` and `run` do not build the
  tests. A package without any is told so, and nothing is built. In a package
  with nothing but tests, `test` works, and `build` says that there is nothing to
  build.
- An integration test can run the binaries of its package: this is how a
  command-line tool is tested. If one of the tests to run is in `tests/`, `test`
  builds all the binaries too, in the same profile, and if one does not compile,
  no test runs. Nothing says which binaries a test runs, so none is left out.
- Each integration test has a macro for each binary, `SACRIST_BIN_EXE_<name>`,
  which is a string literal with its absolute path. In the name, each `-` is a
  `_`. It is a macro and not a variable of the environment, so that a test also
  works when it is started by hand or in a debugger, and so that a mistake in
  the name does not compile. The unit tests and the benchmarks have none.
- Two binaries with the same macro, such as `a-b` and `a_b`, are a mistake in
  `tests/` like those above: an error of `test`, in a package with an integration
  test. Without one, nobody needs the macros.
- The macros are flags of the compiler, `-D`, from `target_compile_options`.
  `target_compile_definitions` drops a definition with a `#`, which the path of a
  package may have. In a generated header, Clang would warn about a name with two
  `_` together, such as that of `a--b`. A `?` in the path is escaped, because
  `??/` is a backslash before C++17.
- The macros are the same after every command, because all of them know the
  binaries: clangd sees them, and no command compiles the tests again after
  another. CMake writes a `$` in `compile_commands.json` twice, in these flags as
  in the others with a path.
- The tests run in the root of the package, so that they find their data, and
  the relative path of a failure is right. A test may crash, so sacrist does not
  hand over to the binary as `run` does: it waits, reports the status or the
  signal, and ends with status 1, as it does when a build fails.
- `sacrist test <filter>` runs the tests with the filter in their names. That
  of GoogleTest has to match the whole name, so `Hello` becomes
  `--gtest_filter=*Hello*`. A filter with a `*`, a `?`, a `:` or a `-` is in the
  syntax of GoogleTest and is passed as it is. The name of a test has none of
  these, but for a typed test whose types are named by the user's own code. One
  that starts with `-` would look like an option, and is refused: it goes after
  `--`.
- Every binary that runs gets the filter, and nothing finds out first which ones
  have a test for it. GoogleTest 1.17 warns when none of its tests matches, and
  succeeds, so sacrist does too and adds nothing. A binary of another framework
  gets the same argument, which it may refuse.
- `--test` selects an integration test by its name, as `--bench` does a
  benchmark, and only those selected are built, with the binaries. An unknown
  name is an error that lists them, before anything is built. With several
  unknown names, the error has all of them.
- The unit tests have no name: `--lib` selects them. It adds up with `--test`.
  What is selected runs in the usual order, whatever that of the command line,
  and what is named twice runs once.
- `--lib` alone is for when the rest does not build: neither the binaries nor
  the tests in `tests/` are built, and a mistake in `tests/` is not an error, as
  in the commands other than `test`. In a package without unit tests, it says so
  and builds nothing. It builds all the dev-dependencies for `test`: nothing in
  the manifest says which of them are for the unit tests.
- Whatever follows `--` is passed to each binary untouched, after the filter. Of
  two `--gtest_filter`, GoogleTest takes the last one: that of the user.
- Binaries run one by one, without CTest, and all of them run even if one fails:
  the unit tests first, then those in `tests/` by name. If one of those to run
  does not compile, none runs.
- Each binary that fails is an error, which has its status or its signal. If
  there was more than one to run, a last error names those that failed, where
  "unit tests" stands for the binary of these. Nothing is said when all pass:
  each framework has a summary of its own.
- Benchmarks are always built in release, so `bench` takes no `--release`.
  `--bench` selects one, or several if it is repeated. An unknown name is an
  error that lists them, before anything is built. A package with none is not an
  error.
- The benchmarks follow the rules of `src/bin/` for what is one and for its
  name, and only see `include/`, as the tests in `tests/` do. They run in the
  root of the package, so that the path of a file of data does not depend on
  where `bench` is called from.
- A failure is an exit code that is not zero or a signal. sacrist names each
  benchmark that failed, and ends with status 1. One that does not compile fails
  the build, and then none runs.
- Ctrl-C reaches the tests or the benchmark that runs, and sacrist, which waits
  for it with no limit: a program may handle the signal to print what it has.
  sacrist then ends by the signal, and runs no other test or benchmark.
- Google Benchmark 1.9.5 needs an option. Its tests are on by default, and
  without GoogleTest beside them its configure step fails. `BUILD_TESTING` does
  not turn them off: `BENCHMARK_ENABLE_TESTING` does.
  Version 1.9.4 does not compile with Clang 22, which refuses the `__COUNTER__`
  in its header under the flags that the library sets for itself.

### One project for all

- The tests and the benchmarks are in the same generated project as the
  library and the binaries, as targets outside of `all`. `test` and `bench` only
  build theirs and what they need. So `build --release`, `test --release` and
  `bench` compile the library once, in any order, and none of them deletes what
  another one built.
- The tests have a directory of their own in that project, and so have the
  benchmarks: `tests/` and `bench/`, which `add_subdirectory` adds last. Each
  has the `find_package` of its dev-dependencies. A CMake package may call
  `add_compile_options`, `add_compile_definitions` or `include_directories`, or
  change `CMAKE_CXX_FLAGS`: in the directory of the library, that would change
  how the library is compiled, whatever the order, and only after a `test` or a
  `bench`. From its own directory, a dev-dependency still sees the targets of
  `[dependencies]`, and may need one.
- CMake remembers, in the cache of the build directory, where it found a
  package. A library may look for another one that it can do without, and would
  find a dev-dependency that is not for it. So whatever finds packages, in the
  project or in one of the two directories, starts by forgetting where the
  dev-dependencies were.
- clangd needs the tests and the benchmarks in the project after every command,
  and only the command for them builds their dev-dependencies. `test` and
  `bench` record, in `test.json` and `bench.json` in `build/<profile>/.cmake/`,
  the CMake packages that they were configured with and, for each dependency,
  what the manifest says of it and its commit. The other commands keep the tests
  or the benchmarks in the project while all of that is the same and the
  packages are there, and leave them out otherwise. So a dev-dependency that
  does not build, or that lacks a target, only makes the command for it fail.
- `build --timings` has a build directory of its own, without these records, and
  neither builds nor reports the tests and the benchmarks.

## Plugins

`sacrist X` runs the executable `sacrist-X`, looked up in `~/.sacrist/bin` and
then in `PATH`. Built-in commands win, arguments are passed through untouched,
`help` and `--list` work, and the `SACRIST` variable lets the plugin call sacrist
back.

- `sacrist metadata --format-version 1` describes the workspace, the packages,
  the resolved graph and the profiles. Within a version, the format only grows.
- `sacrist build --message-format=json` reports the binaries produced.
- `compile_commands.json` in the root points to the last profile built. clangd is
  the only supported editor integration.

### sacrist-fuzz

- It lives in a separate repository and is written in Python.
- `sacrist fuzz init` creates `fuzz/` as a workspace member, outside
  `default-members`, with its targets in `fuzz/fuzz_targets/*.cpp`.
- It ships recipes for FuzzTest, which has no `install()`, and for RE2, which
  does not install two headers that FuzzTest needs.
- FuzzTest's recipe adds its library directories one by one instead of using its
  root `CMakeLists.txt`, which always fetches ANTLR. Only the generator that
  turns `.g4` grammars into headers needs it, and that generator is left out. The
  recipe depends on FuzzTest's internal layout, so it is tied to a FuzzTest
  version.
- It defines the `fuzz` profile with `--config` and always calls `sacrist build`.
  The profile holds the flags of FuzzTest's fuzzing mode, for the whole graph,
  and keeps assertions on.
- `sacrist fuzz run <target> [Suite.Test]` runs the target with `--fuzz`.
- Commands: `init`, `add`, `list`, `build`, `run`.

### sacrist-tidy

`sacrist tidy` runs clang-tidy on the project. `[lints]` in the core stays
limited to compiler warnings. The commands and options are left for a
specification of their own.

Results are cached with [ctcache](https://github.com/matus-chochlik/ctcache),
which is not on PyPI and has to be installed from git, at a fixed commit.
Results with findings are cached too, and a hit repeats the output and the exit
code. This needs the following from the plugin:

- `CTCACHE_SAVE_OUTPUT`, to store the output and the exit code.
- `CTCACHE_HASH_INCLUDED_FILES`, so that a change in a comment such as `NOLINT`
  is noticed.
- `CTCACHE_DIR` with one directory per clang-tidy version, because the key does
  not include the version. The default is in `/tmp`.
- `CTCACHE_STRIP` and `CTCACHE_STRIP_SRC` with the workspace root, to share
  results between worktrees.
- Paths in the stored output that do not depend on the worktree. Otherwise a hit
  shows the paths of the worktree that filled the cache.

### sacrist-fmt

`sacrist fmt` runs clang-format on the project's sources. It is a plugin separate
from `sacrist-tidy` and needs no cache.

## Installation

sacrist and `sacrist-fuzz` are Python packages, installed with `uv tool install`
or `pipx install`, which also install [tomlkit](#adding-and-removing).
`sacrist install --git` builds a C++ package and copies its binaries to
`~/.sacrist/bin`. It refuses binaries linked to a `.so` in the cache.

## Plan

| Version | Scope | Done when |
| --- | --- | --- |
| Prototype | Hand-written CMake: abseil, re2, googletest and fuzztest in isolated builds, with a provider. Thrown away afterwards | A target in fuzzing mode finds a planted bug |
| 0.1 Base | Manifest, lib, bin, `debug`, `release`, `[lints]`, `new`, `build`, `run` | `sacrist new hello` and `sacrist run` work |
| 0.2 Dependencies | git, lockfile, cache, ccache, recipes, `targets` | A project with fmt and stb builds, and a second one reuses the cache. A second worktree gets ccache hits |
| 0.3 Tests | `[dev-dependencies]`, `provides`, `options`, `test`, `bench`, `build --timings` | The project created by `new` comes with a test and a benchmark that run |
| 0.4 Transitive | provider, `deps`, `system`, `add`, `remove` | spdlog uses the project's fmt and curl uses the system's OpenSSL |
| 0.5 Workspaces | members, `path`, `public`, `[override]`, `update`, `tree`, `sacrist.cmake` | A diamond conflict gives a readable error and the override resolves it |
| 0.6 Plugins | named profiles, `--config`, `metadata`, `--message-format`, lookup of `sacrist-X` | A twenty-line plugin builds with ASan |
| 0.7 Fuzz | `sacrist-fuzz` | A target finds a planted bug |
| 0.8 Migration | A small project, with two packages and a system dependency | It builds and tests with sacrist alone |
| 0.9 Lint and format | `sacrist-tidy`, `sacrist-fmt` | A second worktree repeats the clang-tidy findings from the cache, with its own paths |

## Out of scope

- A central package registry and semver resolution.
- Windows and GCC.
- C++20 modules and `import std`.
- Cross-compilation.
- Optional features that a dependent switches on in a sacrist package.
- A cache shared between machines.
- Generating documentation. Linting and formatting are plugins, not part of the
  core.

## Open questions

1. The minimum version of Ninja is untested. See
   [Toolchain check](#toolchain-check).
2. The exact specification of `sacrist.toml`.
3. Which project to migrate in 0.8.
4. Which version `sacrist install` belongs to.
5. ccache 4.11 is the minimum according to its release notes, but only 4.12.3
   was run. See [Toolchain check](#toolchain-check).
6. A crash of clang-tidy should not be cached, but with `CTCACHE_SAVE_OUTPUT`
   ctcache stores any result, crashes included.
