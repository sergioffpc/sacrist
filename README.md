# sacrist

sacrist is a command-line tool that brings the Cargo experience to C++ projects:
a manifest, commands to build, test and benchmark, and git dependencies, without
writing CMake by hand.

sacrist compiles nothing itself. It fetches the dependencies, generates a CMake
project and has CMake build it, with Ninja and Clang.

**Status:** design phase. There is no code yet.

The design and the release plan are in [docs/design.md](docs/design.md).

## Development

Enable the git hooks once per clone:

```sh
git config core.hooksPath .githooks
```

They require [Conventional Commits](https://www.conventionalcommits.org)
messages and git flow: work happens in `feature/*`, `release/*` and `hotfix/*`,
and `main` and `develop` only receive merge commits (`git merge --no-ff`). The
devcontainer enables them by itself.
