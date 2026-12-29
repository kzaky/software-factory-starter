# Project facts

> Start with `AGENTS.md` (imported below). It is the entry point for every agent. This file holds the project's own facts. The name is historical: every agent reads it.

@AGENTS.md

## The app

A made-up repair-job list for a bike shop. It exists so the factory has something to plan, build, review and check.

| Part | Where | What |
|---|---|---|
| Backend | `backend/app/jobs.py` | A job list in memory: add a job, move it to its next stage, list the jobs the shop still holds |
| Backend tests | `backend/tests/` | `python -m pytest backend/tests -q` |
| Frontend | `frontend/` | Two small TypeScript modules. `npx tsc --noEmit` in `frontend/` is the whole build |

There is no database, no login, no network call and no hosting.

## Commands

```bash
pip install -r backend/requirements.txt
python -m pytest .github backend -q -p no:cacheprovider   # the factory's tests and the app's
node .claude/hooks/guard.check.mjs                        # the guard's own checks
bash .github/scripts/test_factory_fix_cap.sh              # the fix-round cap
node --test .github/scripts/live_check.test.mjs .github/scripts/live_check_report.test.mjs
(cd frontend && npm ci && npx tsc --noEmit)
```

## What not to build

Nothing here is off limits. In a real project, this is where the list of things the team decided against goes, so the planning step can check a request against it.
