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

- Linux on x86-64 and arm64. macOS is untested.
- Clang 22 only. A `CC` or a `CXX` that points to another compiler is an error.
- libstdc++ by default, and libc++ for a package with the
  [strict preset](#strict-preset). `stdlib` chooses either one, and that of the
  root applies to the whole graph.
- lld as the linker, Ninja as the generator, CMake 3.25 or later.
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
| CMake | 3.25 or later | `cmake` in `PATH` |
| Ninja | 1.11 or later | `ninja` in `PATH` |
| ccache, optional | 4.11 or later | `ccache` in `PATH` |

- The check runs before `build` and `run` generate anything. Commands that do
  not build, such as `new`, do not need the tools.
- The version of each tool is read from the output of its `--version`. A
  compiler whose output does not say `clang version` is not Clang.
- Clang is asked for the linker, with `-print-prog-name=ld.lld`, because that is
  how `-fuse-ld=lld` finds it.
- CMake's own test of the compiler links with lld too. Otherwise the system's
  `ld` would be a fifth tool, needed only at configure time.
- `CC` and `CXX` each name a single program, without arguments. A relative path
  is relative to the directory sacrist is started in.
- The C compiler is only looked for when the package has a `.c` source or `CC`
  is set. A wrong `CC` is an error even when nothing is compiled as C.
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
- libc++ is checked for a package with the strict preset that has C++ to
  compile with it. Clang has to compile and link a program that includes
  `<version>`, which takes the headers, `libc++` and `libc++abi`. Without the
  preset nothing is checked, even with `stdlib = "libc++"`: what is missing is
  left for the compiler to report. The error of the check quotes the first
  mistake of the compiler, and names the packages of Ubuntu 26.04.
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

**CMake 3.25** is the oldest version that the prototypes ran on.

**Ninja 1.11** is the newest Ninja that CMake 3.25 has a special case for
(`RequiredNinjaVersionFor...` in `Source/cmGlobalNinjaGenerator.h`): from there
on, CMake 3.25 generates the same build for every Ninja. CMake itself accepts
Ninja from 1.3. Nothing older than Ninja 1.13.2 was tested.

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
├── bench/
├── cmake/                 # recipes: <dependency>.cmake
└── build/                 # generated, not in git
```

- In `tests/`, `bench/` and `src/bin/`, each file is a binary, and so is each
  directory with a `main.cpp`.
- Sources are `.cpp`, `.cc`, `.cxx` and `.c`. A `.cppm` is an error.
- A public header outside `include/<package>/` is a warning. A hyphen in the
  package name becomes `_` in the directory.
- Two sacrist packages in the graph with the same header path are an error.
- Internal targets carry the package and the kind in their name, as in
  `net.test.roundtrip`.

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

[profile.asan]
inherits = "dev"
cxxflags = ["-fsanitize=address", "-fno-omit-frame-pointer"]
ldflags = ["-fsanitize=address"]

[profile.dev.package."*"]
opt-level = 2

[lints]
preset = "strict"
warnings = ["no-padded"]
deny = true

[override]
fmt = { git = "https://github.com/fmtlib/fmt", tag = "11.0.2" }
```

A `[[bin]]` table with `name` and `path` declares binaries outside the
convention. The core ignores `[package.metadata]`, which belongs to plugins.

A mistake in the manifest is an error before CMake runs:

- Invalid TOML is reported with the file, the line and the column.
- Every other mistake is reported in one run, each with the file, the table
  and the key, what was found and what is accepted.
- An unknown table or key is an error that suggests the closest valid name.
  `[package.metadata]` is the exception: nothing in it is ever an error.
- A table that is planned for a later version, such as `[dependencies]`, is
  an error that says it is not supported yet.
- A package name has only letters, digits, `-` and `_`, and starts with a
  letter. `sacrist new` applies the same rule.

## Dependencies

### Sources and versions

- The sources are `git` (with `tag`, `rev` or `branch`), `path` and `system`.
- There is no semver. The lockfile keeps the exact commit, and only the root's
  lockfile counts.
- `sacrist update [name]` resolves again what the manifest says. A tag that has
  moved is only accepted when the name is given explicitly.
- `sacrist update --list` shows the latest tags, without choosing one.
- `--locked` fails if the lockfile needs to change.
- A sacrist package inside a workspace fetched from git is found by name.
  Packages of the same repository come from the same commit.
- A `path` that leaves the repository of a package fetched from git is an error.

### One configuration

Each dependency has a single revision, a single set of options and a single
recipe in the whole graph.

- The name is the identity, including the names in `provides`. Commits are what
  is compared, so https against ssh is not a conflict.
- The same third-party library under two names is an error.
- The options of all packages are merged. The same option with different values
  is an error.
- Conflicts are resolved with `[override]` in the root.
- If two options with different names exclude each other, it is the library's
  configure step that fails. sacrist adds to the error who asked for each option.

### Linking

- By default, `<name>::<name>` is linked. `targets` replaces that rule.
- Dependencies are private. `public = true` propagates the headers to whoever
  depends on the package.
- Third-party libraries are built static, unless their options say otherwise,
  and their headers are `SYSTEM` headers.

### Transitive dependencies

A third-party library has no `sacrist.toml`, so whoever consumes it declares its
dependencies in `deps`. `provides` maps the names used in `find_package` and
`FetchContent` to the package.

Every configure step runs with a sacrist dependency provider:

- A declared request uses the copy already built, even if the project gives
  `find_package` other places to search.
- An undeclared `FetchContent` or `find_package(... REQUIRED)` is an error, with
  the line to add.
- An undeclared optional `find_package` counts as not found. CMake ignores a
  false `<name>_FOUND` from a provider and searches the machine, so the provider
  writes a config file that says "not found" in
  `CMAKE_FIND_PACKAGE_REDIRECTS_DIR`, and removes it before the next request.
- `Threads` is always allowed and does not have to be declared. It is part of the
  toolchain, and without it GoogleTest builds without thread support, with only a
  CMake warning, while its headers still claim to have it. Every other CMake
  module, such as `OpenSSL`, has to be declared.
- Git submodules are cloned with the package.

A `FetchContent` answered with an installed copy only gets the names that the
installation exports: `GTest::gtest_main`, but not `gtest_main`.

The provider does not see `ExternalProject`, `file(DOWNLOAD)`, `find_library`,
`pkg-config`, `FetchContent_Populate` called directly,
`FETCHCONTENT_SOURCE_DIR_<NAME>` or a `find_package` before the first `project()`.
Those cases need a recipe.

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
3. With neither, it is an error that asks for a recipe.

sacrist generates a CMake project around the recipe:

- Its name is not the package's, because `project(<name>)` would replace
  `<name>_SOURCE_DIR`, which the recipe uses.
- It calls `find_package` for each of the library's `deps` before it includes the
  recipe, and the `<name>-config.cmake` it writes calls `find_dependency` for the
  same ones. Both use the CMake name of the package, as given in `provides`.
- It gives the recipe a function that lists the targets defined so far. A recipe
  whose targets already have a prefix, such as `fuzztest_domain`, uses it to set
  their `EXPORT_NAME`. sacrist does not guess prefixes.

A recipe may write `<name>-config.cmake` itself, for example for libraries
without CMake. Auxiliary files go in `cmake/<name>/`.

The root's recipe wins. Without one, the recipe of the packages that declare the
dependency is used, and recipes that differ are an error. Workspace members have
no recipes of their own, except `fuzz/`; in any other member, a recipe is a
warning.

### Cache

- `~/.sacrist/git/` holds the clones and `~/.sacrist/build/<name>-<hash>/` the
  builds. `SACRIST_HOME` changes the location.
- The key covers the commit, recipe, options, profile, standard, Clang version
  and target, standard library and its version, and the keys of the dependencies.
- Each entry has a lock, and is only valid once its final marker is written.
- Entries contain absolute paths and cannot be moved.
- `sacrist cache` shows the space used and `sacrist cache --prune 30d` deletes
  what is unused. `sacrist clean` only cleans the project's `build/`.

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
  profile. A profile has flags of its own, so `dev` and `release` never get
  each other's objects.
- It does not cover the isolated builds of third-party libraries, which
  `~/.sacrist/build` already shares.
- It keeps its data in the user's own ccache directory, with the user's
  configuration and size limit. `sacrist cache` does not touch it.
- Sharing between worktrees covers what is inside the workspace root. A `path`
  dependency outside it is cached too, but without guaranteed hits in another
  worktree.
- Installing ccache does not change the binaries: the objects are identical with
  and without it, and no path in them depends on the worktree.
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
in the `dev` profile, `<build>` is `build/dev/.cmake/build` and `<up>` is
`../../../..`. With these values, an object is byte for byte the same in two
checkouts, with and without ccache as the launcher.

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

- `dev` and `release` are built in. Others are declared in the root and selected
  with `--profile`. `--config` defines or changes a profile on the command line.
- A profile applies to the whole graph. Only `opt-level` can differ per
  dependency.
- CMake puts the flags of its build type after `CMAKE_CXX_FLAGS`, so the `-O3` and
  `-DNDEBUG` of `Release` would undo an `opt-level` or a `-UNDEBUG` given there.
  sacrist sets the flags of the build type itself, instead of using the defaults.
- The compiler comes from the profile, then `CC` and `CXX`, then the system,
  which means `clang` and `clang++` in `PATH`. `CXXFLAGS` and `LDFLAGS` from the
  environment are ignored, with a warning: sacrist removes them from the
  environment that CMake runs in.
- `[lints]` applies only to the project's sacrist packages. Without a
  `preset`, `warnings` is the whole list, `all` and `extra` by default, and a
  warning is not an error. See [Strict preset](#strict-preset).

### `sacrist.cmake`

Each package may have one. It is included once the package's targets exist, in
its own scope, and gets their names in variables such as `SACRIST_LIB`. It is for
generated sources, defines, flags and build steps of its own package. It does not
fetch dependencies or change global flags. It also runs when the package is used
as a dependency.

## Strict preset

`preset = "strict"` in `[lints]` turns on a fixed list of compiler warnings, as
errors, and changes [how the C++ code is built](#how-a-strict-package-is-built).
It brings a package as close to the guarantees of Rust as Clang allows.
`sacrist new` writes it, so a new package is strict from its first build.

- The list belongs to an edition, which `edition` in `[package]` names, as in
  Rust. The first edition is `"2027"`, and a package without `edition` gets the
  first one: a new edition changes nothing for a package that exists.
  `sacrist new` writes the newest.
- The list of an edition is fixed. It does not depend on the installed
  compiler, and it has no experimental warnings. A warning that only a newer
  Clang has comes with a new edition.
- `deny` is true by default with a preset, and can be set to false.
- `warnings` adds to the list: a name switches one more warning on, and a name
  that starts with `no-` switches one off. The compiler gets the names of the
  manifest after those of the preset, and the later one wins. `everything`
  and `no-everything` are refused beside a preset: they would replace the
  fixed list by whatever the installed compiler has, or switch it all off.
- A package without `[lints]`, or without `preset`, is built as before: `all`
  and `extra`, not as errors.
- An unknown preset or edition is an error that lists the ones there are.
- The preset is for the sacrist packages of the project. The warnings are for
  their `.c` sources too, where those that are about C++ never fire.

### How a strict package is built

| Rust | A strict package | To opt out, in `[package]` |
| --- | --- | --- |
| `Mutex` guards its data | libc++, whose mutexes the thread-safety warnings know | `stdlib = "libstdc++"` |
| Errors are values: `Result` | `-fno-exceptions`: a function returns `std::expected` | `exceptions = true` |
| Only `Any` knows its type at run time | `-fno-rtti` | `rtti = true` |

- The preset only changes the defaults of the three keys: what the manifest
  sets always wins, with the preset and without it.
- `exceptions = true` is for code that wraps a library that throws: it catches
  every exception and returns `std::expected`. It is for the whole package.
  Opting in per target is left for when a package needs it.
- The two flags are for C++ alone. A `.c` source does not get them.
- `throw`, `try` and `typeid` do not compile, nor does a `dynamic_cast` that
  has to look at the object. One to a base class does: the compiler knows the
  answer.
- With libc++, the compiler gets `_LIBCPP_ENABLE_THREAD_SAFETY_ANNOTATIONS`.
  Only the frozen headers of libc++ for C++98, which a build has to ask for,
  read it: in the others the annotations are always on.

### What it approximates

| Rust guarantee | Clang warnings |
| --- | --- |
| No implicit lossy conversions | `conversion`, `sign-conversion`, `implicit-int-conversion`, `shorten-64-to-32`, `implicit-float-conversion`, `implicit-int-float-conversion`, `float-conversion`, `double-promotion`, `float-equal`, `old-style-cast`, `cast-qual`, `cast-align` |
| Exhaustive `match` | `switch-enum`, `covered-switch-default`, `implicit-fallthrough` |
| No use of uninitialized or dangling values | `uninitialized`, `sometimes-uninitialized`, `conditional-uninitialized`, `uninitialized-const-reference`, `dangling`, `dangling-gsl`, `dangling-capture`, `return-stack-address`, `null-dereference` |
| `Option` instead of a null pointer | `nullability`, `nullability-completeness`, `nullable-to-nonnull-conversion` |
| Bounds-checked access | `unsafe-buffer-usage`, `unsafe-buffer-usage-in-libc-call`, `unsafe-buffer-usage-in-format-attr-call`, `unsafe-buffer-usage-in-unique-ptr-array-access`, `array-bounds-pointer-arithmetic`, `vla`, `alloca` |
| Data-race freedom | `thread-safety`, `thread-safety-beta` |
| `#[must_use]`, no shadowing surprises, no dead code | `unused-result`, `unused`, `shadow-all`, `unreachable-code-aggressive` |
| No mutable global state at start-up or exit | `global-constructors`, `exit-time-destructors` |
| Checked format strings | `format=2`, `missing-format-attribute` |
| Functions that declare their effects | `function-effects`, `function-effect-redeclarations` |

The list holds much more than this table: everything else that Clang can
warn about, such as `missing-prototypes`, `comma` and `extra-semi`.

### What Clang cannot check

The preset is an approximation, and these are the limits of it:

- **There is no borrow checker.** Nothing follows who owns an object, how long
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
  for a guard. Nothing like `Send` and `Sync` says
  which types may cross threads.
- **A null pointer is only checked where the code is annotated**, with
  `_Nonnull` and `_Nullable`.
- **Uninitialized values** are found by an analysis of one function at a time:
  a value that another function was meant to set is not followed.
- **Bounds:** `unsafe-buffer-usage` refuses arithmetic and indexing on raw
  pointers, which pushes the code to containers and `std::span`. It does not
  make their `operator[]` checked: that is for the hardening of the standard
  library.
- **Exceptions of the standard library** still happen where it would throw, as
  in `std::vector::at`. A package without exceptions cannot catch them, and
  the program ends.
- **Integer overflow** is not checked at all.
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

The package that `sacrist new` writes builds without a warning under the list
in every standard that `cxx` accepts.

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
  `sacrist new`. Nothing is bundled with the tool.
- `for` limits a dev-dependency to `test` or `bench`.
- All `src/**/*_test.cpp` form one binary per package, with access to the private
  headers. The tests in `tests/` only see `include/`.
- `sacrist test <filter>` becomes `--gtest_filter`. `--test` selects a binary.
  Whatever follows `--` is passed through untouched.
- Binaries run one by one, without CTest, and all of them run even if one fails.
- Benchmarks are always built in release.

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
or `pipx install`. `sacrist install --git` builds a C++ package and copies its
binaries to `~/.sacrist/bin`. It refuses binaries linked to a `.so` in the cache.

## Plan

| Version | Scope | Done when |
| --- | --- | --- |
| Prototype | Hand-written CMake: abseil, re2, googletest and fuzztest in isolated builds, with a provider. Thrown away afterwards | A target in fuzzing mode finds a planted bug |
| 0.1 Base | Manifest, lib, bin, `dev`, `release`, `[lints]`, `new`, `build`, `run` | `sacrist new hello` and `sacrist run` work |
| 0.2 Dependencies | git, lockfile, cache, ccache, recipes, `targets` | A project with fmt and stb builds, and a second one reuses the cache. A second worktree gets ccache hits |
| 0.3 Tests | `[dev-dependencies]`, `test`, `bench` | The project created by `new` comes with a test and a benchmark that run |
| 0.4 Transitive | provider, `deps`, `provides`, `options`, `system`, `add`, `remove` | spdlog uses the project's fmt and curl uses the system's OpenSSL |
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
2. The exact specification of `sacrist.toml` and `sacrist.lock`.
3. Which project to migrate in 0.8.
4. Which version `sacrist install` belongs to.
5. ccache 4.11 is the minimum according to its release notes, but only 4.12.3
   was run. See [Toolchain check](#toolchain-check).
6. arm64 has not been tested.
7. A crash of clang-tidy should not be cached, but with `CTCACHE_SAVE_OUTPUT`
   ctcache stores any result, crashes included.
