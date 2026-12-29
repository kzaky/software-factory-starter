#!/usr/bin/env bash
# Sets up a GitHub repository to run the factory: the labels, and the branch rule
# on main with its four required checks. Safe to run again: labels are updated in
# place and the branch rule is written whole each time.
#
#   bash scripts/setup_repo.sh --dry-run            # print what it would do
#   bash scripts/setup_repo.sh                      # the repository of this clone
#   bash scripts/setup_repo.sh --repo owner/name
#   bash scripts/setup_repo.sh --stub               # also turn on the stub reviewer
#
# It needs the GitHub CLI (gh), signed in as someone who administers the
# repository. It never sets a secret and never touches code. What it cannot do
# for you (install the Claude app, add a model credential, change the Actions
# policy) it prints at the end.
set -euo pipefail

REPO=""
DRY_RUN=0
STUB=0
BRANCH_RULE=1
ENFORCE_ADMINS=false
BRANCH="main"

usage() { sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="${2:?--repo needs owner/name}"; shift 2 ;;
    --branch) BRANCH="${2:?--branch needs a name}"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --stub) STUB=1; shift ;;
    --no-branch-rule) BRANCH_RULE=0; shift ;;
    --enforce-admins) ENFORCE_ADMINS=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

# The labels the workflows read and write. name|colour|description.
# The README's label table lists the same names; a test keeps the two equal.
LABELS='needs-spec|d4c5f9|Filed, waiting for the plan
needs-answer|fbca04|The plan asked a question, waiting for the requester
ready|0e8a16|Plan agreed, waiting for a build slot
building|1d76db|Being built
in-review|5319e7|Pull request open
risk:green|0e8a16|May merge without the owner once the review passes
risk:red|b60205|Needs the owner to approve that exact commit
review:passed|0e8a16|The review said ready
review:changes|d93f0b|The review said changes needed
needs-human|b60205|Fix-round cap reached. Nothing automatic starts until the owner steps in
decision|fbca04|A question only a person can answer
waiting-on-requester|fef2c0|Waiting on the person who asked
waiting-on-owner|fef2c0|Waiting on the owner
held|e99695|Finished work that must not merge until a decision is answered
live-check-failed|b60205|The deploy or the check after it failed
queue|c5def5|A backlog item waiting in line
from-queue|c5def5|A backlog item the queue started
stub:changes|ededed|Stub reviewer only: ask it for CHANGES NEEDED'

# The checks a pull request must pass before it can merge.
REQUIRED_CHECKS='Tests
Frontend Type Check
Sensitive files approved
Factory review verdict'

if [ "$DRY_RUN" -eq 0 ] && ! command -v gh >/dev/null 2>&1; then
  echo "This needs the GitHub CLI. Install it from https://cli.github.com and run: gh auth login" >&2
  exit 1
fi

if [ -z "$REPO" ]; then
  if [ "$DRY_RUN" -eq 1 ] && ! command -v gh >/dev/null 2>&1; then
    REPO="owner/name"
  else
    REPO="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
  fi
fi

run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '  would run:'
    for arg in "$@"; do
      case "$arg" in *" "*) printf ' "%s"' "$arg" ;; *) printf ' %s' "$arg" ;; esac
    done
    printf '\n'
  else
    "$@"
  fi
}

echo "Repository: $REPO"
[ "$DRY_RUN" -eq 1 ] && echo "Dry run: nothing will change."

echo
echo "1. Labels"
count=0
while IFS='|' read -r name colour description; do
  [ -n "$name" ] || continue
  run gh label create "$name" --repo "$REPO" --color "$colour" --description "$description" --force
  count=$((count + 1))
done <<EOF
$LABELS
EOF
echo "   $count labels."

echo
if [ "$BRANCH_RULE" -eq 1 ]; then
  echo "2. Branch rule on $BRANCH"
  contexts=""
  while IFS= read -r check; do
    [ -n "$check" ] || continue
    contexts="$contexts${contexts:+, }\"$check\""
  done <<EOF
$REQUIRED_CHECKS
EOF
  # Code-owner review with no minimum count: a file with an owner in CODEOWNERS
  # (red) needs that owner's approval; a file with none (green) needs no approval.
  payload=$(cat <<EOF
{
  "required_status_checks": { "strict": false, "contexts": [$contexts] },
  "enforce_admins": $ENFORCE_ADMINS,
  "required_pull_request_reviews": {
    "require_code_owner_reviews": true,
    "required_approving_review_count": 0,
    "dismiss_stale_reviews": true
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
EOF
)
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "  would write this rule to repos/$REPO/branches/$BRANCH/protection:"
    printf '%s\n' "$payload" | sed 's/^/    /'
  else
    printf '%s' "$payload" | gh api -X PUT "repos/$REPO/branches/$BRANCH/protection" --input - >/dev/null
  fi
  echo "   Pull requests only, four required checks, code-owner review, no force push."
  if [ "$ENFORCE_ADMINS" = false ]; then
    echo "   Administrators can still merge past this rule. Run again with --enforce-admins to bind them too."
  fi
else
  echo "2. Branch rule: skipped (--no-branch-rule)"
fi

echo
if [ "$STUB" -eq 1 ]; then
  echo "3. Stub reviewer"
  run gh variable set FACTORY_AGENT --repo "$REPO" --body "review=stub"
  echo "   The stub reads no code and passes every change. Use it to learn the wiring."
  echo "   Remove it before merges matter: gh variable delete FACTORY_AGENT --repo $REPO"
else
  echo "3. Stub reviewer: not set. Run with --stub to watch the gates with no model."
fi

cat <<EOF

Left for you, because a script should not do them:

  a. Install the Claude GitHub app on $REPO: https://github.com/apps/claude
  b. Add a model credential as a repository secret (skip this if you only use the stub):
       gh secret set CLAUDE_CODE_OAUTH_TOKEN --repo $REPO
     or
       gh secret set ANTHROPIC_API_KEY --repo $REPO
  c. Put your own login in .github/CODEOWNERS and the allowlist:
       python3 scripts/make_it_yours.py --owner <login> --repo $REPO --host <app.your-site.example>
  d. On a public repository, allow the pull_request_target event in
     Settings > Actions > General, or "Sensitive files approved" fails at startup:
       https://gh.io/securely-using-pull_request_target#default-policy-for-pull_request_target
  e. When you want the timed workflows and the live check:
       gh variable set FACTORY_SCHEDULES --repo $REPO --body on
       gh variable set FACTORY_LIVE_CHECK --repo $REPO --body on

The README's "Settings" table lists every other variable and its default.
EOF
