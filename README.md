# sacrist

sacrist is a command-line build tool and package manager for C++ projects: a
manifest, commands to build, test and benchmark, and git dependencies, without
writing CMake by hand.

sacrist compiles nothing itself. It fetches the dependencies, generates a CMake
project and has CMake build it, with Ninja and Clang.

**Status:** early development. `sacrist new`, `sacrist build` and `sacrist run`
work for a package with a single binary, in the `dev` and `release` profiles.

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
sacrist build --release   # builds the binary in build/release/
sacrist run --release     # builds in release, then runs the binary
```

`build` and `run` work from the package root and from any directory below it.
`run` returns the exit code of the program.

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
