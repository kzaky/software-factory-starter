---
name: start
description: Start a new change (fix, tweak, or feature) safely — syncs with the live code, creates a branch, and agrees on a plain-language plan before touching anything. Use when the requester (or anyone) says what they want to change.
---

The person asking may not be a developer. Speak plainly, no jargon without a one-line explanation.

1. Check the working tree with `git status`. If there are unsaved changes from earlier work, say what they are and ask whether to finish/ship that first — never discard them.
2. `git switch main && git pull` so we start from what is live.
3. Create a branch named after the change, e.g. `git switch -c change/bigger-pipeline-cards` (lowercase, dashes, `change/` prefix).
4. Look at the relevant code, then reply with a short plan:
   - **What will change** (in user-visible terms — which page, what it will look like/do)
   - **Files involved**
   - **Risk level**: 🟢 visual/text only · 🟡 changes behaviour or saves data · 🔴 touches a high-risk area (see "Green and red zones" in AGENTS.md). For 🔴, stop and recommend involving the owner before writing code.
5. Wait for a "go" before editing. Keep each change small — one idea per branch.

Request: $ARGUMENTS
