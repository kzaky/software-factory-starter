#!/usr/bin/env bash
# Part of the factory. See docs/FACTORY.md, "The fix-round cap".
#
# Counts how many "changes needed" verdicts the second review has posted on
# one pull request, and decides what happens next. Plain shell, gh and jq:
# no model runs here.
#
#   factory_fix_cap.sh decide <state.json>   Print the decision as JSON.
#                                            Reads no network. This is the
#                                            part the tests cover.
#   factory_fix_cap.sh run                   Read the pull request from
#                                            GitHub, decide, then label and
#                                            comment as decided.
#   factory_fix_cap.sh find-pr               Print the open pull request whose
#                                            newest commit is HEAD_SHA, or
#                                            nothing. Used when the review
#                                            workflow finishes.
#
# Settings come from the environment, never from the command line, so text
# written by a commenter is never read as shell:
#   MODE          verdict  a "Factory review" comment was just posted
#                 request  someone wrote @claude on the pull request
#   LIMIT         rounds allowed (vars.FACTORY_FIX_ROUNDS); default 2
#   ACTOR_LOGIN   who wrote the comment (request mode; shown in the log only)
#   ACTOR_TYPE    User or Bot (request mode)
#   COMMENT_BODY  the comment that started this run (request mode)
#   OWNER         the one person whose removal of the label lifts the cap; default kzaky
#   VERDICT_AUTHORS  comma list of logins whose "Factory review" comments count
#   SELF          the login this job comments as; default github-actions[bot]
#   PR, GH_REPO, GH_TOKEN   for "run" only
#   HEAD_SHA, GH_REPO, GH_TOKEN   for "find-pr" only
#   DRY_RUN       set to anything: "run" reads and decides but changes nothing
set -euo pipefail

LABEL="needs-human"
MARKER="<!-- factory-fix-cap"

# The whole decision, in jq. Input: {comments, events, labels}.
#   comments  issue comments on the pull request (id, user.login, body, created_at, html_url)
#   events    its timeline (event, label.name, actor.login, created_at)
#   labels    its current label names
read -r -d '' DECIDE_JQ <<'JQ' || true
# Text from a review, made safe to repeat in one line of a comment: no links
# or pictures, no mentions, no hidden comments, no HTML tags.
def clean($max):
  gsub("[\\r\\n\\t]+"; " ")
  | gsub("!\\[(?<t>[^\\]]*)\\]\\([^)]*\\)"; "\(.t)")
  | gsub("\\[(?<t>[^\\]]*)\\]\\([^)]*\\)"; "\(.t)")
  | gsub("<[a-zA-Z][a-zA-Z0-9+.-]*:[^>]*>"; "") | gsub("https?://\\S+"; "")
  | gsub("</?[a-zA-Z][^>]*>"; "")
  | gsub("\\]\\("; "] (") | gsub("\\]\\["; "] [") | gsub("!\\["; "[")
  | gsub("<!--"; "") | gsub("-->"; "") | gsub("@"; "(at)")
  | gsub("^\\s+|\\s+$"; "")
  | if length > $max then .[0:$max] + "..." else . end;

# The first line that starts with "Verdict", bold or not; null if there is none.
def verdict_line:
  [(.body // "") | split("\n")[] | sub("\\r$"; "") | select(test("^\\s*\\*{0,2}Verdict\\b"; "i"))] | first // null;

# "ready", "changes", or null when the comment is not a factory review.
# Strict on purpose, and the same rule as merge_review.py: the verdict line
# must be exactly READY FOR OWNER, after markdown emphasis and spaces are
# trimmed. Anything else is a round: CHANGES NEEDED, NOT SAFE, "READY FOR
# OWNER once ...", and a review with no verdict line that can be read.
# One exception: the comment merge_review.py posts when the review itself
# could not run ("> **The review did not run**: ..."). Nothing was reviewed,
# so it is not a round, and two broken runs cannot cap a pull request.
def verdict_kind:
  if ((.body // "") | test("\\A\\s*## Factory review") | not) then null
  else verdict_line as $line
    | if $line == null and ((.body // "") | split("\n") | any(.[]; test("^> \\*\\*The review did not run\\*\\*: ")))
      then null
      elif $line != null
         and ($line | test("^\\s*\\*{0,2}Verdict\\*{0,2}\\s*:\\s*\\*{0,2}\\s*READY FOR OWNER\\s*\\*{0,2}\\s*\\.?\\s*$"))
      then "ready" else "changes" end
  end;

def must_fix_items:
  (.body // "") | split("\n")
  | (map(test("^###\\s*Must fix"; "i")) | index(true)) as $start
  | if $start == null then []
    else .[$start + 1:]
      | (map(test("^##")) | index(true)) as $end
      | (if $end == null then . else .[0:$end] end)
      | map(select(test("^\\s*([0-9]+[.)]|[-*])\\s+\\S")) | sub("^\\s*([0-9]+[.)]|[-*])\\s+"; ""))
    end;

($authors | split(",") | map(gsub("^\\s+|\\s+$"; "")) | map(select(length > 0))) as $trusted
| ($limit_raw | if test("^[0-9]+$") and (tonumber >= 1) then tonumber else 2 end) as $limit
| [ .comments[]
    | select(.user.login as $l | $trusted | index($l))
    | . + {kind: verdict_kind}
    | select(.kind != null) ] as $verdicts
| ($verdicts | map(select(.kind == "changes"))) as $changes
| ($changes | length) as $rounds
# the owner taking the label off allows exactly one more round. It is counted
# from that moment: one "changes needed" review after his latest removal
# uses it up, however many rounds came before.
| ([ .events[] | select(.event == "unlabeled" and .label.name == $label and .actor.login == $owner) | .created_at ]
   | map(select(. != null)) | max // null) as $lifted_at
| (if $lifted_at == null then null
   else ($changes | map(select((.created_at // "") > $lifted_at)) | length) end) as $since_lift
| ((.labels // []) | index($label) != null) as $labelled
| ($rounds >= $limit and ($lifted_at == null or $since_lift >= 1)) as $over
| ($labelled or $over) as $capped
| ($verdicts | last // null) as $latest
| ($changes | last // null) as $last_changes
| (if $last_changes == null then null else
    ($last_changes | must_fix_items) as $items
    | ($last_changes | verdict_line) as $line
    | (if $line == null then "no verdict line could be read"
       else ($line | sub("^\\s*\\*{0,2}Verdict\\*{0,2}\\s*:?\\s*"; "") | clean(220)) end) as $v
    | "Verdict of the [latest review](\($last_changes.html_url // "")): \($v)\n"
      + (if ($items | length) == 0 then "Must fix: no numbered list was found. Read the latest review."
         else "Must fix: \($items | length) item\(if ($items | length) == 1 then "" else "s" end). First: \($items[0] | clean(220))" end)
  end) as $summary
# One "Needs a person" comment per review. The comment carries the review's
# id, so a second run for the same review posts nothing.
| (if $latest == null then "" else "\($marker) verdict=\($latest.id // "none") -->" end) as $stamp
| ($stamp != "" and any(.comments[]; .user.login == $self and ((.body // "") | contains($stamp)))) as $already
| ($body | test("\\A\\s*## Factory review") or contains($marker)) as $not_a_request
| {rounds: $rounds, limit: $limit, lifted: ($lifted_at != null), rounds_since_lift: $since_lift,
   labelled: $labelled, capped: $capped,
   latest_verdict: ($latest | if . == null then null else .kind end)}
+ (if $mode == "verdict" then
     if ($latest != null and $latest.kind == "changes" and $over) then
       {allow: false, add_label: ($labelled | not), comment:
         (if $already then null else
          ("\($stamp)\n## Needs a person\n"
           + "This pull request has had \($rounds) \"changes needed\" reviews. The limit is \($limit)\(if $lifted_at != null then ", and the one extra round the owner allowed is used" else "" end). No automatic fix starts from here.\n\n"
           + "Still failing:\n\n\($summary)\n\n"
           + "A person can still write `@claude` and what to fix, by hand. The owner can also remove the `\($label)` label to allow one more automatic round.")
          end)}
     else {allow: true, add_label: false, comment: null} end
   elif $mode == "request" then
     if ($capped | not) then
       {allow: true, add_label: false, comment:
         (if $rounds >= 1 and $actor_type != "Bot" and ($not_a_request | not)
          then "\($marker) -->\nFix rounds so far on this pull request: \($rounds) \"changes needed\" reviews. The limit is \($limit)\(if $lifted_at != null then ", plus the one extra round the owner allowed" else "" end)."
          else null end)}
     elif ($actor_type == "User" and ($not_a_request | not)) then
       {allow: true, add_label: false, comment:
         "\($marker) -->\nThis pull request has had \($rounds) \"changes needed\" reviews (limit \($limit)) and is past the cap. A person asked for this by hand, so it runs."}
     elif $not_a_request then
       # A review or one of this job's own comments that happens to mention
       # @claude. Not a fix request: start nothing, say nothing, label nothing.
       {allow: false, add_label: false, comment: null}
     else
       {allow: false, add_label: ($labelled | not), comment:
         "\($marker) -->\nNot started. This pull request has had \($rounds) \"changes needed\" reviews (limit \($limit)) and needs a person. A person can still ask by writing the `@claude` comment by hand. The owner can also remove the `\($label)` label to allow one more automatic round."}
     end
   else error("MODE must be verdict or request") end)
JQ

decide() {
  jq \
    --arg mode "${MODE:-}" \
    --arg limit_raw "${LIMIT:-2}" \
    --arg actor_login "${ACTOR_LOGIN:-}" \
    --arg actor_type "${ACTOR_TYPE:-}" \
    --arg body "${COMMENT_BODY:-}" \
    --arg owner "${OWNER:-kzaky}" \
    --arg self "${SELF:-github-actions[bot]}" \
    --arg authors "${VERDICT_AUTHORS:-claude[bot],github-actions[bot],kzaky}" \
    --arg label "$LABEL" \
    --arg marker "$MARKER" \
    "$DECIDE_JQ" "$1"
}

# Read the pull request into $1/state.json. Every step must work.
read_state() {
  gh api --paginate "repos/$GH_REPO/issues/$PR/comments?per_page=100" \
      --jq '.[] | {id, user: {login: .user.login, type: .user.type}, body, created_at, html_url}' > "$1/comments.raw" \
    && jq -s . "$1/comments.raw" > "$1/comments.json" \
    && gh api --paginate "repos/$GH_REPO/issues/$PR/timeline?per_page=100" \
      --jq '.[] | select(.event == "labeled" or .event == "unlabeled") | {event, label: {name: .label.name}, actor: {login: .actor.login}, created_at}' > "$1/events.raw" \
    && jq -s . "$1/events.raw" > "$1/events.json" \
    && gh api "repos/$GH_REPO/issues/$PR" --jq '[.labels[].name]' > "$1/labels.json" \
    && jq -n --slurpfile c "$1/comments.json" --slurpfile e "$1/events.json" --slurpfile l "$1/labels.json" \
      '{comments: $c[0], events: $e[0], labels: $l[0]}' > "$1/state.json" \
    && decide "$1/state.json" > "$1/decision.json"
}

allow_output() { if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "allow=$1" >> "$GITHUB_OUTPUT"; fi; }

run() {
  : "${PR:?PR is required}" "${GH_REPO:?GH_REPO is required}"
  [[ "$PR" =~ ^[0-9]+$ ]] || { echo "::error::Pull request must be a number."; exit 1; }
  local work failed=0; work=$(mktemp -d)

  if ! read_state "$work"; then
    # GitHub could not be read. A person who asked by hand is never stopped
    # by that: the fix runs and the log says why. A bot's request is refused.
    if [ "${MODE:-}" = request ] && [ "${ACTOR_TYPE:-}" = User ]; then
      echo "::warning::The fix-round cap could not read pull request #$PR. A person asked, so the fix is allowed without the check."
      allow_output true; return 0
    fi
    echo "::error::The fix-round cap could not read pull request #$PR."
    allow_output false; exit 1
  fi

  # The answer first, before any label or comment, so a failed note can
  # never change whether the fix starts.
  allow_output "$(jq -r .allow "$work/decision.json")"
  jq 'del(.comment)' "$work/decision.json"
  if [ -n "${DRY_RUN:-}" ]; then
    echo "DRY_RUN is set: nothing is labelled or posted. The comment would be:"
    jq -r '.comment // "(none)"' "$work/decision.json"
    return 0
  fi

  if [ "$(jq -r .add_label "$work/decision.json")" = true ]; then
    # Create the label the first time it is needed. A 422 means it exists.
    gh api "repos/$GH_REPO/labels" -f name="$LABEL" -f color="b60205" \
      -f description="Fix-round cap reached: a person decides what happens next" >/dev/null 2>&1 || true
    if gh api "repos/$GH_REPO/issues/$PR/labels" -f "labels[]=$LABEL" >/dev/null; then echo "Labelled #$PR $LABEL."
    else echo "::warning::Could not label #$PR $LABEL."; failed=1; fi
  fi
  if [ "$(jq -r '.comment != null' "$work/decision.json")" = true ]; then
    jq '{body: .comment}' "$work/decision.json" > "$work/comment.json"
    if gh api "repos/$GH_REPO/issues/$PR/comments" --input "$work/comment.json" >/dev/null; then echo "Commented on #$PR."
    else echo "::warning::Could not comment on #$PR."; failed=1; fi
  fi
  # Counting a review must be seen to fail. Answering a fix request must not:
  # the answer above already stands.
  if [ "$failed" = 1 ] && [ "${MODE:-}" = verdict ]; then exit 1; fi
}

# The open pull request in this repository whose newest commit is HEAD_SHA.
# The number comes from GitHub's own answer, never from text a person wrote.
find_pr() {
  : "${HEAD_SHA:?HEAD_SHA is required}" "${GH_REPO:?GH_REPO is required}"
  [[ "$HEAD_SHA" =~ ^[0-9a-f]{40}$ ]] || { echo "::error::Not a commit id."; exit 1; }
  gh api "repos/$GH_REPO/commits/$HEAD_SHA/pulls" \
    | jq -r --arg sha "$HEAD_SHA" --arg repo "$GH_REPO" \
      '[.[] | select(.state == "open" and .head.sha == $sha and .base.repo.full_name == $repo) | .number] | sort | first // empty'
}

case "${1:-}" in
  decide) [ $# -eq 2 ] || { echo "usage: $0 decide <state.json>" >&2; exit 2; }; decide "$2" ;;
  run) run ;;
  find-pr) find_pr ;;
  *) echo "usage: $0 decide <state.json> | run | find-pr" >&2; exit 2 ;;
esac
