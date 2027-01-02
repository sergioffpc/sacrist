# Contributing to sacrist

Thank you for helping. sacrist is under the [MIT License](LICENSE): by
contributing, you agree that your contribution is under the same license.

## Reporting a bug or asking for a feature

Open an issue on GitHub. For a bug, give the command you ran, what you
expected, what happened, and the versions of sacrist and Clang. A
vulnerability is reported in private: see [SECURITY.md](SECURITY.md).

## Changing the code

1. Work inside the devcontainer in `.devcontainer/`, which has the toolchain
   that the tests need.
2. Branch `feature/<name>` from `develop`.
3. Write the test first. Each feature has its own file in `tests/`.
4. Run the checks below, which the pull request runs too.
5. Commit with [Conventional Commits](https://www.conventionalcommits.org):
   the changelog is written from the messages.
6. Open a pull request into `develop`, as in [Pull requests](#pull-requests).

## Development

The devcontainer has every tool. Run the tests, the type checker and the linter
with uv, which creates the virtual environment on first use:

```sh
uv run pytest -n auto
uv run mypy
uv run ruff check
uv run ruff format --check
uv run python tools/check_style.py
```

The tests are end-to-end: they run the `sacrist` command line on packages
created in temporary directories, and build them with the real toolchain. That
takes about a second for each test, so `-n auto` runs as many at a time as the
machine has cores. Leave it out to run a single file or to debug a test.

`tests/test_generated_files.py` is different:
[Hypothesis](https://hypothesis.readthedocs.io) generates manifests and
lockfiles for it, valid and damaged ones, and most of the tools are stand-ins.
With the same version of Python, the files are the same in each run. To try many
more, and new ones each time, which takes some minutes:

```sh
uv run pytest tests/test_generated_files.py -n auto --hypothesis-profile=long
```

CI does that once a week, in the "Generated files" workflow. When a test fails,
its output has the smallest input that fails, after "Failing test case":

1. Add that input to the test, above its `def`, with every argument but `parent`
   as the output has it: `@hypothesis.example(text="...")`, and also
   `command="build"` or `long=Long(...)` in the tests that take them. The test
   now fails each time, in any profile, and the example stays there once the
   mistake is fixed.
2. If the output no longer has the input, generate the same files again, on the
   same commit, with the same seed and the same version of Python:

   ```sh
   uv run --isolated --python 3.14 pytest tests/test_generated_files.py \
     -n auto --hypothesis-profile=long --hypothesis-seed=<number>
   ```

   The log of the workflow has the seed in its command, and the version in the
   first lines that pytest prints, after "platform linux".

A new key of the manifest or of the lockfile needs a strategy for its values in
`tests/strategies.py`. A test fails until it has one, and says where it goes.

In the devcontainer, `sacrist` is in `PATH` and runs the code of the checkout
that the container was created with, from any directory: a change to the code
takes effect at once. In another worktree, `uv run sacrist` runs the code of
that worktree. Outside the devcontainer, `uv tool install --editable .` gives
the same command. Run it again, inside the devcontainer or outside it, when the
`dependencies` in `pyproject.toml` change: until then, the command ends with a
`ModuleNotFoundError`.

Enable the git hooks once per clone:

```sh
git config core.hooksPath .githooks
```

Each commit has to pass the last three commands above, which takes about a
second, and CI runs them again. The hooks look at what is committed, and not at
changes that are left out of the commit.

They also require [Conventional Commits](https://www.conventionalcommits.org)
messages and git flow: work happens in `feature/*`, `release/*` and `hotfix/*`,
and `main` and `develop` only receive merge commits. The devcontainer enables
them by itself.

## Pull requests

`main` and `develop` only change through pull requests. A ruleset on GitHub
refuses a direct push to them, their deletion and a rewrite of their history,
and only allows merge commits.

1. Push the branch and open a pull request against `develop`.
2. Have it reviewed, and resolve every review thread: GitHub does not merge a
   pull request with an open one.
3. Merge it with a merge commit, on GitHub or with `gh pr merge <number> --merge`.
   Give the pull request a Conventional Commits title: GitHub uses it, followed
   by the number of the pull request, as the message of the merge commit.

## Conventions

- Python code follows the
  [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html).
  ruff checks most of what a tool can check, with the rules in `pyproject.toml`,
  and `tools/check_style.py` has those that ruff lacks: only modules are
  imported, a comprehension has one `for`, no line ends with a backslash, there
  is no `staticmethod`, and a docstring with sections names what is raised.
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

## Releases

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
