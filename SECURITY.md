# Security policy

## Supported versions

Only the latest release of sacrist gets security fixes. While the version is
`0.X.Y`, a fix comes in the next release and is not brought to older ones.

## Reporting a vulnerability

Do not open a public issue for a vulnerability. Report it in private, on
GitHub: <https://github.com/sergioffpc/sacrist/security/advisories/new>. The
same form is in the **Security** tab of the repository, under
**Report a vulnerability**.

Say what the problem is, how to reproduce it, and which version or commit you
used. The aim is to answer within 14 days. Once a fix is released, the report
is published as a security advisory, and it credits you unless you ask
otherwise.

## What counts

sacrist runs compilers, CMake and git on the user's machine, and builds code
that the manifest of a project names. A project's own code and its
dependencies are trusted by whoever builds them. A vulnerability is a way to
make sacrist do what the manifest and the command line did not ask for: write
or delete outside the project and its own directories, run a program the user
did not name, or weaken the flags it says it applies.
