#!/usr/bin/env bash
# Offline test for factory_fix_cap.sh: the counting and the decision, run
# against made-up pull requests, and the "run" and "find-pr" commands against
# a stand-in for gh. No network. Run: bash .github/scripts/test_factory_fix_cap.sh
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
pass=0; fail=0

READY=$'## Factory review\n**Verdict**: READY FOR OWNER\n**Risk zone**: Green'
CHANGES=$'## Factory review (second pass)\n**Verdict**: CHANGES NEEDED (one small fix, item 1)\n**Risk zone**: Red\n(Red only) **A. Merge and deploy**: NOT SAFE.\n\n### Must fix before merge\n1. The total is wrong when @claude `$(touch /tmp/pwned)` is empty <!-- hidden --> [click me](https://evil.test/x) ![pic](https://evil.test/p.png) <https://evil.test/a> https://evil.test/bare <img src=x onerror=1> <details><summary>s</summary></details> <b>bold</b> `a.py:3`\n2. No test for the empty case\n### Should fix\n1. Rename it\n'
NOT_SAFE=$'## Factory review\n**Verdict**: NOT SAFE\n### Must fix before merge\n- Leaks a token\n'

# state <labels-json> <events-json> <login:body>...   writes $work/state.json
# Comment n is posted on 2026-01-<n> at 00:00 and has id n00.
state() {
  local labels=$1 events=$2; shift 2
  local comments='[]' i=0 pair
  for pair in "$@"; do
    i=$((i + 1))
    comments=$(jq --arg login "${pair%%:*}" --arg body "${pair#*:}" --argjson n "$i" \
      '. + [{id: ($n * 100), user: {login: $login, type: (if ($login | endswith("[bot]")) then "Bot" else "User" end)},
             body: $body, created_at: "2026-01-\(if $n < 10 then "0" else "" end)\($n)T00:00:00Z",
             html_url: "https://example.test/c\($n)"}]' <<<"$comments")
  done
  jq -n --argjson c "$comments" --argjson e "$events" --argjson l "$labels" \
    '{comments: $c, events: $e, labels: $l}' > "$work/state.json"
}

# check <name> <jq filter that must be true>   (decision is in $work/out.json)
check() {
  if jq -e "$2" "$work/out.json" >/dev/null 2>&1; then pass=$((pass + 1))
  else fail=$((fail + 1)); echo "FAIL: $1"; echo "  expected: $2"; jq -c . "$work/out.json" | cut -c1-700; fi
}
ok() { if "${@:2}"; then pass=$((pass + 1)); else fail=$((fail + 1)); echo "FAIL: $1"; fi; }
decide() { bash ./factory_fix_cap.sh decide "$work/state.json" > "$work/out.json"; }
verdict() { MODE=verdict LIMIT="${LIMIT-2}" decide; }
request() { MODE=request LIMIT="${LIMIT-2}" ACTOR_LOGIN="$1" ACTOR_TYPE="$2" COMMENT_BODY="${3-@claude fix the must-fix items}" decide; }
# removed <who> <day>: that login took needs-human off at noon on 2026-01-<day>
removed() { echo "{\"event\":\"unlabeled\",\"label\":{\"name\":\"needs-human\"},\"actor\":{\"login\":\"$1\"},\"created_at\":\"2026-01-0$2T12:00:00Z\"}"; }

NO='[]'
C="claude[bot]:$CHANGES"; R="claude[bot]:$READY"

# --- Counting -------------------------------------------------------------
state '[]' "$NO";                                                         verdict
check "0 verdicts: 0 rounds, nothing happens" '.rounds == 0 and .allow and (.add_label | not) and .comment == null and .latest_verdict == null'

state '[]' "$NO" "$R";                                                    verdict
check "a ready verdict is not a round" '.rounds == 0 and .latest_verdict == "ready" and (.add_label | not)'

state '[]' "$NO" "$C";                                                    verdict
check "1 changes verdict: 1 round, under the cap" '.rounds == 1 and (.capped | not) and (.add_label | not) and .comment == null'

state '[]' "$NO" "$C" "$R" "claude[bot]:$NOT_SAFE";                       verdict
check "2 rounds (NOT SAFE counts): label and summary" '.rounds == 2 and .capped and .add_label and (.allow | not) and (.comment | contains("## Needs a person"))'
check "summary names the count and the first must-fix item" '.comment | contains("Must fix: 1 item. First: Leaks a token")'

state '["needs-human"]' "$NO" "$C" "claude[bot]:$NOT_SAFE" "$C";          verdict
check "3 rounds: still capped, summary from the latest verdict" '.rounds == 3 and .capped and (.comment | contains("Must fix: 2 items. First: The total is wrong"))'
check "untrusted text is defused: no mention, no hidden comment" '(.comment | contains("@claude `$(touch") | not) and (.comment | contains("(at)claude")) and (.comment | contains("<!-- hidden") | not)'
check "links and pictures are stripped from the summary" '(.comment | split("Still failing:")[1] | split("A person can still")[0]) as $s | ($s | contains("evil.test") | not) and ($s | contains("click me")) and ($s | contains("![") | not) and ($s | test("\\]\\(https://example\\.test/c3\\)")) and ([$s | scan("\\]\\(")] | length) == 1'
check "raw HTML tags are stripped from the summary" '(.comment | split("Still failing:")[1]) as $s | ($s | test("<\\s*/?[a-zA-Z]") | not) and ($s | contains("bold")) and ($s | contains("onerror") | not)'
check "the summary is two lines" '(.comment | split("Still failing:\n\n")[1] | split("\n\n")[0] | split("\n") | length) == 2'

state '[]' "$NO" "$C" "$C" "$R";                                          verdict
check "at the cap but the newest verdict is ready: no new summary" '.rounds == 2 and .capped and (.add_label | not) and .comment == null'

state '[]' "$NO" "robin:$CHANGES" "someone[bot]:$CHANGES" "kzaky:$CHANGES"; verdict
check "only the factory reviewer and the owner count as reviewers" '.rounds == 1'

state '[]' "$NO" "kzaky:I read this:
## Factory review
**Verdict**: CHANGES NEEDED";                                             verdict
check "a review quoted inside another comment is not a round" '.rounds == 0'

state '[]' "$NO" "$C" "$C";                                               LIMIT=3 verdict
check "FACTORY_FIX_ROUNDS=3: 2 rounds is under the cap" '.limit == 3 and (.capped | not)'
LIMIT="" verdict;    check "empty limit falls back to 2" '.limit == 2 and .capped'
LIMIT="0" verdict;   check "limit 0 falls back to 2" '.limit == 2'
LIMIT='2; rm -rf /' verdict; check "a limit that is not a number falls back to 2" '.limit == 2'

# --- Reading the verdict line: strict, never "ready" by accident -----------
round() { state '[]' "$NO" "claude[bot]:## Factory review
$1"; verdict; check "is a round: $1" '.rounds == 1 and .latest_verdict == "changes"'; }
ready() { state '[]' "$NO" "claude[bot]:## Factory review
$1"; verdict; check "is ready: $1" '.rounds == 0 and .latest_verdict == "ready"'; }
round '**Verdict:** CHANGES NEEDED'
round 'Verdict: NOT SAFE'
round '**Verdict**: READY FOR OWNER once the must-fix items are done'
round '**Verdict**: NOT READY FOR OWNER'
round '**Verdict**: READY FOR OWNER (CI not visible)'
round '**Verdict**: ready for owner'
round '**Verdict** READY FOR OWNER'
round 'no verdict line at all'
round 'What changed since: the verdict moved.
Risk zone: Red'
ready '**Verdict**: READY FOR OWNER'
ready '**Verdict:** READY FOR OWNER'
ready 'Verdict: READY FOR OWNER.'
ready '**Verdict**: **READY FOR OWNER**  '
ready 'What changed since: one fix.
**Verdict**: READY FOR OWNER'
state '[]' "$NO" "claude[bot]:## Factory review
**Verdict**: CHANGES NEEDED
Verdict: READY FOR OWNER";                                               verdict
check "only the first verdict line counts" '.rounds == 1'
state '[]' "$NO" "claude[bot]:## Factory review
nothing readable" "claude[bot]:## Factory review
still nothing";                                                           verdict
check "two reviews with no verdict line reach the cap, and the summary says so" '.capped and .add_label and (.comment | contains("no verdict line could be read"))'

# --- A review that could not run is not a round ------------------------------
# The exact comment merge_review.py posts (did_not_run), with its reason.
DID_NOT_RUN=$'## Factory review\n> **The review did not run**: the review step ended without posting a verdict (see the run log). Nothing has been checked on this version.\n'
state '[]' "$NO" "github-actions[bot]:$DID_NOT_RUN" "github-actions[bot]:$DID_NOT_RUN" "github-actions[bot]:$DID_NOT_RUN"; verdict
check "three reviews that did not run: 0 rounds, no cap" '.rounds == 0 and (.capped | not) and (.add_label | not) and .comment == null and .latest_verdict == null'
state '[]' "$NO" "$C" "github-actions[bot]:$DID_NOT_RUN";                 verdict
check "a real round, then a review that did not run: still 1 round" '.rounds == 1 and (.capped | not) and .latest_verdict == "changes"'
state '[]' "$NO" "$C" "$C" "github-actions[bot]:$DID_NOT_RUN";            verdict
check "at the cap, a review that did not run changes nothing" '.rounds == 2 and .capped'
state '[]' "$NO" "claude[bot]:## Factory review
The review did not run, I think." "claude[bot]:## Factory review
**The review did not run**: no quote mark";                               verdict
check "only the exact sentence is excused; other reviews with no verdict are rounds" '.rounds == 2 and .capped'
state '[]' "$NO" "claude[bot]:## Factory review
> **The review did not run**: x. Nothing has been checked on this version.
**Verdict**: CHANGES NEEDED";                                             verdict
check "the sentence next to a real verdict line does not hide the verdict" '.rounds == 1'

# --- The "CI failed" note is not a round (issue #180) ---------------------
# The review workflow posts it instead of a review when Tests or Frontend
# Type Check failed. Nothing was reviewed, so it must never count.
CI_FAILED="Not reviewed: CI failed on $(printf 'a%.0s' {1..40}). Fix CI first."
state '[]' "$NO" "github-actions[bot]:$CI_FAILED" "github-actions[bot]:$CI_FAILED" "github-actions[bot]:$CI_FAILED"; verdict
check "three CI-failed notes: 0 rounds, no cap" '.rounds == 0 and (.capped | not) and (.add_label | not) and .comment == null and .latest_verdict == null'
state '[]' "$NO" "$C" "$C" "github-actions[bot]:$CI_FAILED";              request kzaky User
check "a CI-failed note after the cap changes nothing" '.rounds == 2 and .capped'

# --- Same rule as merge_review.py, checked against its own code ------------
# The label comes from merge_review.py. The cap must read every verdict line
# the same way, and must excuse the exact comment its did_not_run() writes.
mr() { python3 -c "import sys; sys.path.insert(0, '../actions/second-review'); import merge_review as m; $1"; }
if [ -f ../actions/second-review/merge_review.py ]; then
  REAL_DID_NOT_RUN=$(mr "print(m.did_not_run('the review job failed (see the run log)'), end='')")
  state '[]' "$NO" "github-actions[bot]:$REAL_DID_NOT_RUN" "github-actions[bot]:$REAL_DID_NOT_RUN"; verdict
  check "merge_review.did_not_run() output is not a round" '.rounds == 0 and .latest_verdict == null'
  for line in '**Verdict**: READY FOR OWNER' 'Verdict: READY FOR OWNER' '**Verdict:** READY FOR OWNER' \
              '**Verdict**: **READY FOR OWNER**' '**Verdict**: READY FOR OWNER.' '  **Verdict**:   READY FOR OWNER  ' \
              '**Verdict**: NOT READY FOR OWNER' '**Verdict**: READY FOR OWNER once fixed' '**Verdict**: ready for owner' \
              '**Verdict**: CHANGES NEEDED' '**Verdict**: NOT SAFE' '**Verdict** - READY FOR OWNER' 'VERDICT: READY FOR OWNER'; do
    body=$'## Factory review\n'"$line"$'\n**Risk zone**: Green'
    want=$(BODY="$body" mr "import os; print('ready' if m.label_for(os.environ['BODY']) == 'review:passed' else 'changes')")
    state '[]' "$NO" "claude[bot]:$body"; verdict
    check "same verdict as merge_review.py for: $line" ".latest_verdict == \"$want\""
  done
fi

# --- Lifting the cap: The owner's removal gives exactly one more round --------
state '[]' "[$(removed kzaky 2)]" "$C" "$C";                              verdict
check "The owner removed the label after 2 rounds: not capped" '.lifted and .rounds_since_lift == 0 and (.capped | not) and (.add_label | not)'
state '[]' "[$(removed kzaky 2)]" "$C" "$C" "$C";                         verdict
check "one more round after his removal: capped again, labelled again" '.rounds == 3 and .rounds_since_lift == 1 and .capped and .add_label and (.comment | contains("one extra round the owner allowed is used"))'
state '[]' "[$(removed kzaky 5)]" "$C" "$C" "$C" "$C" "$C"
verdict;                           check "5 rounds, then the owner removes the label: not capped" '.rounds == 5 and (.capped | not) and (.add_label | not)'
request "claude[bot]" Bot;         check "5 rounds, then the owner removes the label: a bot request passes and the label stays off" '.allow and (.add_label | not) and .comment == null'
state '[]' "[$(removed kzaky 5)]" "$C" "$C" "$C" "$C" "$C" "$C"
request "claude[bot]" Bot;         check "and after the one extra round: refused again" '(.allow | not) and .add_label'
state '[]' "[$(removed kzaky 2), $(removed kzaky 3)]" "$C" "$C" "$C";     verdict
check "a second removal after the extra round gives one more" '.rounds == 3 and .rounds_since_lift == 0 and (.capped | not)'
state '[]' "[$(removed 'claude[bot]' 2), $(removed robin 2), {\"event\":\"unlabeled\",\"label\":{\"name\":\"review:changes\"},\"actor\":{\"login\":\"kzaky\"},\"created_at\":\"2026-01-02T12:00:00Z\"}]" "$C" "$C"; verdict
check "a removal by a bot or another person, or of another label, lifts nothing" '(.lifted | not) and .capped'
state '[]' "[$(removed kzaky 1)]" "$C" "$C";                              verdict
check "a removal before the limit was reached does not lower the limit" '.rounds == 2 and .capped'
state '[]' "[$(removed kzaky 1)]" "$C";                                   verdict
check "nor does it cap early" '.rounds == 1 and (.capped | not)'

# --- One "Needs a person" comment per review -------------------------------
state '[]' "$NO" "$C" "$C";                                               verdict
check "the comment is stamped with the review it is about" '.comment | startswith("<!-- factory-fix-cap verdict=200 -->")'
state '["needs-human"]' "$NO" "$C" "$C" "github-actions[bot]:<!-- factory-fix-cap verdict=200 -->
## Needs a person";                                                       verdict
check "a second run for the same review posts nothing and labels nothing" '.capped and .comment == null and (.add_label | not)'
state '[]' "$NO" "$C" "$C" "robin:<!-- factory-fix-cap verdict=200 -->";   verdict
check "someone else pasting the stamp does not silence it" '.comment != null'
state '["needs-human"]' "$NO" "$C" "$C" "github-actions[bot]:<!-- factory-fix-cap verdict=200 -->" "$C"; verdict
check "a new review past the cap gets its own comment" '.comment | startswith("<!-- factory-fix-cap verdict=400 -->")'

# --- Fix requests (@claude) -----------------------------------------------
state '[]' "$NO";                                                         request kzaky User
check "0 rounds, the owner: runs, no note" '.allow and .comment == null'
state '[]' "$NO" "$C";                                                    request kzaky User
check "1 round, the owner: runs, with a one-line count" '.allow and (.comment | contains("1 \"changes needed\" reviews. The limit is 2")) and (.comment | split("\n") | length) == 2'
request robin User;                 check "1 round, another person: runs as today" '.allow'
request "claude[bot]" Bot;         check "1 round, a bot: passed on as today, no note" '.allow and .comment == null'

state '["needs-human"]' "$NO" "$C" "$C"
request kzaky User;                check "capped, the owner by hand: runs, note says how many rounds" '.allow and (.comment | contains("has had 2")) and (.comment | split("\n") | length) == 2 and (.add_label | not)'
request "claude[bot]" Bot;         check "capped, a bot: refused with a comment" '(.allow | not) and (.comment | contains("Not started"))'
request "github-actions[bot]" Bot; check "capped, the workflow bot: refused" '(.allow | not)'
request kzaky Bot;                 check "capped, the owner's name on a bot account: refused" '(.allow | not)'
request robin User;                 check "capped, another person by hand: runs too, with the note" '.allow and (.comment | contains("has had 2"))'
request "claude[bot]" Bot "$CHANGES"; check "capped, the review comment itself mentions @claude: no fix, no reply" '(.allow | not) and .comment == null'

state '[]' "$NO" "$C" "$C"
request "claude[bot]" Bot;         check "over the count with the label missing: still refused, label put back" '(.allow | not) and .add_label'
request kzaky User;                check "over the count with the label missing: a person still runs" '.allow'
request kzaky User "$CHANGES";     check "capped, a review comment posted by hand that mentions @claude: not a fix request" '(.allow | not) and .comment == null'

state '[]' "$NO" "$C" "$C" "$R"
request "claude[bot]" Bot "$READY
Comment @claude fix to change it."
check "a READY review that mentions @claude never adds needs-human" '(.add_label | not) and .comment == null and (.allow | not)'
request "github-actions[bot]" Bot "<!-- factory-fix-cap -->
write @claude by hand"
check "nor does one of this job's own comments" '(.add_label | not) and .comment == null'

state '["needs-human"]' "$NO"
request "claude[bot]" Bot;         check "label put on by hand with 0 rounds: bots are refused" '(.allow | not) and (.add_label | not)'

request kzaky User '@claude $(touch /tmp/pwned) `id` "; exit 1'
check "a comment body full of shell is only ever data" '.allow'
[ ! -e /tmp/pwned ] || { echo "FAIL: a comment body was run as shell"; fail=$((fail + 1)); }

if MODE=nonsense bash ./factory_fix_cap.sh decide "$work/state.json" >/dev/null 2>&1; then
  echo "FAIL: an unknown MODE must fail"; fail=$((fail + 1)); else pass=$((pass + 1)); fi

# --- "run" and "find-pr", with a stand-in for gh ---------------------------
# The stand-in serves the made-up pull request, records what is posted, and
# fails on request: GH_FAIL=read (every read fails) or GH_FAIL=post.
mkdir -p "$work/bin"
cat > "$work/bin/gh" <<'GH'
#!/usr/bin/env bash
set -euo pipefail
[ "$1" = api ] || exit 9
shift
path=""; filter="."; post=0
while [ $# -gt 0 ]; do
  case "$1" in
    --paginate) ;;
    --jq) filter=$2; shift ;;
    --input) post=1; cp "$2" "$GH_LOG/posted.$(basename "$2")"; shift ;;
    -f) post=1; echo "$path $2" >> "$GH_LOG/fields"; shift ;;
    *) path=$1 ;;
  esac
  shift
done
if [ "$post" = 1 ]; then [ "${GH_FAIL:-}" != post ] || exit 1; exit 0; fi
[ "${GH_FAIL:-}" != read ] || exit 1
case "$path" in
  */comments\?*) jq "$filter" <<<"$(jq '.comments' "$GH_STATE")" ;;
  */timeline\?*) jq "$filter" <<<"$(jq '.events | map(select(.event == "labeled" or .event == "unlabeled"))' "$GH_STATE")" ;;
  */commits/*/pulls) cat "$GH_PULLS" ;;
  */issues/*) jq "$filter" <<<"$(jq '{labels: [.labels[] | {name: .}]}' "$GH_STATE")" ;;
  *) exit 9 ;;
esac
GH
chmod +x "$work/bin/gh"
# run_as <mode> <login> <type>: runs "run" against $work/state.json. Sets $rc; outputs in $work/output.
run_as() {
  rm -rf "$work/log"; mkdir -p "$work/log"; : > "$work/output"
  set +e
  PATH="$work/bin:$PATH" GH_STATE="$work/state.json" GH_LOG="$work/log" GITHUB_OUTPUT="$work/output" \
    GH_REPO=o/r PR=7 MODE=$1 LIMIT=2 ACTOR_LOGIN=$2 ACTOR_TYPE=$3 COMMENT_BODY="@claude fix it" \
    bash ./factory_fix_cap.sh run > "$work/run.log" 2>&1
  rc=$?
  set -e
}
allowed() { grep -qx "allow=$1" "$work/output"; }

state '["needs-human"]' "$NO" "$C" "$C"
run_as request kzaky User
ok "run: a person past the cap is allowed and gets the note" test "$rc" = 0
ok "run: allow=true is written" allowed true
ok "run: the note was posted" grep -q "past the cap" "$work/log/posted.comment.json"

GH_FAIL=post run_as request kzaky User
ok "run: a note that cannot be posted does not stop a person's fix" test "$rc" = 0
ok "run: allow=true was still written" allowed true
ok "run: the log says the note failed" grep -q "Could not comment" "$work/run.log"

GH_FAIL=read run_as request kzaky User
ok "run: GitHub cannot be read, a person asked: allowed, and logged" test "$rc" = 0
ok "run: allow=true on a failed read for a person" allowed true
ok "run: the log says the check was skipped" grep -q "allowed without the check" "$work/run.log"

GH_FAIL=read run_as request "claude[bot]" Bot
ok "run: GitHub cannot be read, a bot asked: refused" test "$rc" != 0
ok "run: allow=false on a failed read for a bot" allowed false

run_as request "claude[bot]" Bot
ok "run: a bot past the cap is refused" allowed false
ok "run: and told why" grep -q "Not started" "$work/log/posted.comment.json"

state '[]' "$NO" "$C" "$C"
run_as verdict "" ""
ok "run: at the limit the label is added" grep -q "issues/7/labels labels\[\]=needs-human" "$work/log/fields"
ok "run: and the summary is posted" grep -q "Needs a person" "$work/log/posted.comment.json"
GH_FAIL=post run_as verdict "" ""
ok "run: counting a review fails loudly when it cannot label or comment" test "$rc" != 0

SHA=0123456789abcdef0123456789abcdef01234567
find_pr() {
  PATH="$work/bin:$PATH" GH_PULLS="$work/pulls.json" GH_STATE="$work/state.json" GH_LOG="$work/log" GH_REPO=o/r HEAD_SHA=$1 \
    bash ./factory_fix_cap.sh find-pr 2>/dev/null
}
jq -n --arg sha "$SHA" '[
  {number: 31, state: "closed", head: {sha: $sha}, base: {repo: {full_name: "o/r"}}},
  {number: 32, state: "open", head: {sha: "ffff"}, base: {repo: {full_name: "o/r"}}},
  {number: 33, state: "open", head: {sha: $sha}, base: {repo: {full_name: "someone/fork"}}},
  {number: 34, state: "open", head: {sha: $sha}, base: {repo: {full_name: "o/r"}}}]' > "$work/pulls.json"
ok "find-pr: the open pull request in this repository at that commit" test "$(find_pr "$SHA")" = 34
echo '[]' > "$work/pulls.json"
ok "find-pr: none gives nothing" test -z "$(find_pr "$SHA")"
ok "find-pr: text that is not a commit id is refused" bash -c "! PATH='$work/bin:$PATH' GH_REPO=o/r HEAD_SHA='main; id' bash ./factory_fix_cap.sh find-pr >/dev/null 2>&1"

echo "factory_fix_cap: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
