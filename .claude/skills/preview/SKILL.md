---
name: preview
description: Check the current change locally before shipping. Use when asked to "show me", "preview", "let me see it", or after making a change.
---

The made-up app has no server and no screens to open, so a preview is its tests and its type check.

1. `python -m pytest backend/tests -q -p no:cacheprovider`
2. `(cd frontend && npm ci && npx tsc --noEmit)`
3. Say in plain words what changed and what the tests showed. If something failed, explain the failure before fixing it.

In a real project, this is where the steps to start the app with fake data go. Never use real customer data for a preview.
