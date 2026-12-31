# Contributing to sacrist

Thank you for helping. This page says where things are; the README has the
details, under [Development](README.md#development).

## Reporting a bug or asking for a feature

Open an issue on GitHub. For a bug, give the command you ran, what you
expected, what happened, and the versions of sacrist and Clang. A
vulnerability is reported in private: see [SECURITY.md](SECURITY.md).

## Changing the code

1. Work inside the devcontainer in `.devcontainer/`, which has the toolchain
   that the tests need.
2. Turn on the git hooks, as the README says under
   [Development](README.md#development).
3. Branch `feature/<name>` from `develop`.
4. Write the test first. Tests are end-to-end: they run the `sacrist` command
   line on packages in temporary directories, with the real toolchain. Each
   feature has its own file in `tests/`.
5. Run the checks, which the pull request runs too:

   ```sh
   uv run pytest
   uv run mypy
   uv run ruff check
   uv run ruff format --check
   ```

6. Commit with [Conventional Commits](https://www.conventionalcommits.org):
   the changelog is written from the messages.
7. Open a pull request into `develop`, with a Conventional Commits title. See
   [Pull requests](README.md#pull-requests).

The coding conventions are under [Conventions](README.md#conventions): the
Google style guides for Python and C++, with `#pragma once` in headers.

## License

sacrist is under the [MIT License](LICENSE). By contributing, you agree that
your contribution is under the same license.
