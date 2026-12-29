#!/usr/bin/env bash
# Fails a factory build's pull request that changes a sensitive file without
# the owner having started that build himself. See docs/FACTORY.md and issue #114.
#
# Why this exists: the edit guard (.claude/hooks/guard.mjs) stops a build that
# behaves. A build can still write a file through the shell. This check looks
# only at what the pull request changed and at who said "go", so it does not
# depend on the build behaving.
#
# Needs: GH_TOKEN, GH_REPO, PR (number).
# For tests, set OFFLINE=1 with HEAD_REF, AUTHOR_TYPE, BODY, FILES_FROM, APPROVED.
set -euo pipefail

OWNER="kzaky"

# Never changed by a factory build, whoever started it.
NEVER='^(\.github/|\.claude/|factory/|CLAUDE\.md$|AGENTS\.md$|backend/scripts/bootstrap_db\.py$|backend/tests/test_no_automated_client_send\.py$|(.*/)?Dockerfile(\.[A-Za-z0-9_-]+)?$|(.*/)?docker-compose[^/]*\.ya?ml$|(.*/)?docker-entrypoint[^/]*$|(.*/)?Makefile$|(.*/)?\.env(\.[^/]*)?$)'
NEVER_EXCEPT='(^|/)\.env\.example$'
# Changed only by a build the owner started.
SENSITIVE='^(backend/alembic/|backend/app/services/(integrations|migration|automation)/|backend/app/services/scheduler|backend/app/core/|backend/app/models/|(.*/)?requirements[^/]*\.txt$|(.*/)?package(-lock)?\.json$)'

if [ "${OFFLINE:-}" = 1 ]; then
  files=$(cat "$FILES_FROM"); count=$(grep -c . <<<"$files" || true); expected=$count
else
  meta=$(gh api "repos/$GH_REPO/pulls/$PR")
  HEAD_REF=$(jq -r '.head.ref' <<<"$meta")
  AUTHOR_TYPE=$(jq -r '.user.type' <<<"$meta")
  BODY=$(jq -r '.body // ""' <<<"$meta")
  expected=$(jq -r '.changed_files' <<<"$meta")
  files=$(gh api "repos/$GH_REPO/pulls/$PR/files" --paginate --jq '.[] | .filename, (.previous_filename // empty)')
  count=$(gh api "repos/$GH_REPO/pulls/$PR/files" --paginate --jq '.[].filename' | grep -c . || true)
fi

# A factory build: its branch is factory/…, or the pull request was opened by
# a bot. The branch name alone is not trusted, because the build chooses it.
shopt -s nocasematch
if [[ "$HEAD_REF" == factory/* || "$AUTHOR_TYPE" == "Bot" ]]; then factory=yes; else factory=no; fi
shopt -u nocasematch
if [ "$factory" = no ]; then
  echo "Not a factory build (branch $HEAD_REF, opened by a person). Red-zone files in it need the owner's approval as code owner. Nothing to check."
  exit 0
fi

if [ "$count" != "$expected" ]; then
  echo "::error::GitHub listed $count of this pull request's $expected changed files, so the check cannot see them all. It must be looked at by hand."
  exit 1
fi

never=$(grep -E "$NEVER" <<<"$files" | grep -Ev "$NEVER_EXCEPT" || true)
sensitive=$(grep -E "$SENSITIVE" <<<"$files" || true)

if [ -n "$never" ]; then
  echo "::error::A factory build changed files that no build may change (deploy pipeline, guardrails and build instructions, Dockerfiles and start-up, the no-client-send test, secret files):"
  echo "$never"
  echo "The owner makes these changes himself."
  exit 1
fi
if [ -z "$sensitive" ]; then echo "No sensitive file changed."; exit 0; fi

echo "Sensitive files changed:"; echo "$sensitive"

# Which request this build belongs to: the number in the branch name, else the
# "Closes #n" line of the description.
issue=""
if [[ "$HEAD_REF" =~ ^[Ff]actory/([0-9]+) ]]; then issue="${BASH_REMATCH[1]}"
elif [[ "$BODY" =~ [Cc]loses[[:space:]]+\#([0-9]+) ]]; then issue="${BASH_REMATCH[1]}"; fi
if [ -z "$issue" ]; then
  echo "::error::Cannot tell which request this build belongs to (no number in the branch name '$HEAD_REF' and no \"Closes #n\"), so the owner's go-ahead cannot be confirmed."
  exit 1
fi

if [ "${OFFLINE:-}" = 1 ]; then approved="$APPROVED"
else
  comments=$(gh api "repos/$GH_REPO/issues/$issue/comments" --paginate | jq -s 'add // []')
  # The go-ahead must come after the latest plan, so an old "go" does not
  # cover a plan that was rewritten since.
  plan_at=$(jq -r '[.[] | select(.body | test("^\\s*##\\s+(Updated\\s+)?[Pp]lan")) | .created_at] | max // ""' <<<"$comments")
  go=$(jq --arg o "$OWNER" --arg p "$plan_at" '[.[]
      | select(.user.login == $o and .created_at == .updated_at and .created_at > $p)
      | .body | ascii_downcase | gsub("^\\s+|\\s+$"; "")
      | select(. == "go" or . == "go." or . == "go!" or . == "yes go" or . == "ok go" or . == "okay go")] | length' <<<"$comments")
  ready=$(gh api "repos/$GH_REPO/issues/$issue/timeline" --paginate | jq -s --arg o "$OWNER" --arg p "$plan_at" \
    '[(add // [])[] | select(.event == "labeled" and .label.name == "ready" and .actor.login == $o and .created_at > $p)] | length')
  if [ $(( go + ready )) -gt 0 ]; then approved=yes; else approved=no; fi
fi

if [ "$approved" = yes ]; then
  echo "The owner started this build himself (his \"go\" or his ready label on #$issue, after the latest plan). Allowed."
  exit 0
fi
echo "::error::This build changed sensitive files, but there is no go-ahead from the owner on #$issue after its latest plan: no unedited \"go\" comment from him and no ready label added by him. It must not be merged as it is. If the owner did approve it (for example he started the build by hand from the Actions tab), he can comment \"go\" on #$issue and re-run this check."
exit 1
