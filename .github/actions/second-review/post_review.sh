#!/usr/bin/env bash
# Part of the factory. See docs/FACTORY.md.
# Run by the "Post the review" job of factory-review.yml, after the review,
# from the default branch's copy. That job never checks out the pull request.
# It makes sure every reviewed version ends with exactly one "Factory review"
# comment and a label that matches it:
#   - usual run: the reviewer (read-only) handed its comment over; check it,
#     post it and set the label from its verdict line;
#   - second reviewer asked for: merge both verdicts into ONE comment;
#   - no handed-over text: say "the review did not run", and set no pass.
#   Any other "Factory review" comment posted while the review ran is never
#   the review: it is replaced by a pointer.
# Inputs (environment): PR, GH_TOKEN, GH_REPO, REVIEW_RESULT, STARTED, FIRST_BODY,
# SECOND_JSON, SECOND_WANTED, REVIEW_MODEL, BUILD_MODEL, TWIN, HEAD_SHA (written into the comment
# as a hidden line, read by review_zone.py). HANDOFF is accepted and ignored.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tmp="${RUNNER_TEMP:-/tmp}"
out="$tmp/factory-review-comment.md"
comments="$tmp/factory-review-comments.json"

[[ "${PR:-}" =~ ^[0-9]+$ ]] || { echo "::error::Pull request number must be a number."; exit 1; }

gh api "repos/$GH_REPO/issues/$PR/comments?per_page=100" --paginate --slurp > "$comments" 2>/dev/null || echo "[]" > "$comments"

amend_out="$tmp/factory-review-amend.md"
{ read -r post; read -r label; read -r fold; read -r amend; } < <(python3 "$here/merge_review.py" --comments "$comments" --out "$out" --amend-out "$amend_out")

case "${post:-}" in yes|no) ;; *) echo "::error::The merge step gave no answer."; exit 1 ;; esac

if [ "$post" = "yes" ]; then
  gh pr comment "$PR" --body-file "$out"
fi

# A copy of the first review posted by mistake becomes a pointer to the merged comment.
for id in $fold; do
  [[ "$id" =~ ^[0-9]+$ ]] || continue
  gh api --method PATCH "repos/$GH_REPO/issues/comments/$id" --silent \
    -f "body=_This comment was posted while the review ran, but not by the review step, so it is not the review. The \"Factory review\" comment below is the one that counts._" || true
done

# The reviewer's own comment had a verdict line that is not exact: add one
# plain line to it that says why the label is "changes needed".
if [[ "${amend:-}" =~ ^[0-9]+$ ]]; then
  gh api --method PATCH "repos/$GH_REPO/issues/comments/$amend" --silent -F "body=@$amend_out" || true
fi

# Labels through the REST API: it needs no more than the job's own token.
case "$label" in
  review:passed) other="review:changes" ;;
  review:changes) other="review:passed" ;;
  "") other="review:passed"; label="" ;;
  *) echo "::error::Unexpected label from the merge step."; exit 1 ;;
esac
if [ -n "$label" ]; then
  gh api --method POST "repos/$GH_REPO/issues/$PR/labels" -f "labels[]=$label" --silent
fi
gh api --method DELETE "repos/$GH_REPO/issues/$PR/labels/$other" --silent 2>/dev/null || true
echo "Comment posted: $post. Label: ${label:-none}. Copies folded: ${fold:-none}."
