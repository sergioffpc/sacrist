# sacrist

A command-line build tool and package manager for C++ projects. The design and
the release plan are in `docs/design.md`.

## Conventions

- Write all documentation and code comments in English.
- Python code follows the
  [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html):
  80 columns, imports of modules and not of names (`import pathlib`,
  `from sacrist import errors`), and docstrings with `Args:`, `Returns:` and
  `Raises:`. `uv run ruff check` and `uv run ruff format --check` enforce what
  they can.
- Use Conventional Commits for commit messages.
- Follow git flow: branch `feature/*` from `develop` and merge it back into
  `develop` with a merge commit. `main` only receives releases.
- Versions follow [Semantic Versioning](https://semver.org). The version is in
  `pyproject.toml`.
- Record every change that a user can notice in `CHANGELOG.md`, under
  `Unreleased`, in the same branch as the change.
- Releases follow the steps in the README, under "Releases".

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues, through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
