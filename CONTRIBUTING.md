# Contributing

This is a starter I keep up on evenings and weekends. Issues and pull requests are welcome, and replies can take a few days.

## Before you open a pull request

Run the same checks the README lists. None of them needs a model key or an account.

```bash
pip install -r backend/requirements.txt
python -m pytest .github backend -q -p no:cacheprovider
node .claude/hooks/guard.check.mjs
bash .github/scripts/test_factory_fix_cap.sh
node --test .github/scripts/live_check.test.mjs .github/scripts/live_check_report.test.mjs
(cd frontend && npm ci && npx tsc --noEmit)
```

## Ground rules

- **Work on a branch.** If you use Claude Code in this repository, the local guard refuses commits and pushes while `main` is checked out. Run `git checkout -b <name>` first.
- **One change per pull request**, with a test that fails without it. Most of this repository is tests, and that is on purpose.
- **Changes under `.github/`, `.claude/` and `factory/` get the closest read.** They decide what an agent may do. Say in the pull request what the change allows that was refused before, and what it refuses that was allowed.
- **Pin outside actions to a full commit hash**, with the version in a comment. A test fails on a version tag.
- **Tell me what you checked and what you did not.** A short true description beats a long confident one.

## What to expect on a pull request here

- **Tests** and **Frontend Type Check** run on every pull request.
- **Factory review verdict** needs a reviewer, and this repository has no model credential. On a pull request from a fork it will not pass. That is the factory failing closed, and I read those pull requests myself.
- **Sensitive files approved** does not start on public pull requests under GitHub's default policy. The README explains why.

## Good first contributions

- A gap from the README's "Known gaps" list.
- A sentence in `docs/` that still reads oddly after the names were replaced.
- A report of where the setup steps lost you, with the step and the error.

## Security

Do not open a public issue for a security problem. See [SECURITY.md](SECURITY.md).
