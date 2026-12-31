# sacrist

A command-line tool that brings the Cargo experience to C++ projects. The design
and the release plan are in `docs/design.md`.

## Conventions

- Write all documentation and code comments in English.
- Use Conventional Commits for commit messages.
- Follow git flow: branch `feature/*` from `develop` and merge it back into
  `develop` with a merge commit. `main` only receives releases.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues, through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
