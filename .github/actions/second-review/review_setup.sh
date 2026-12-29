#!/usr/bin/env bash
# Part of the factory. See docs/FACTORY.md.
# Run by factory-review.yml before the review, from the default branch's copy and
# before the pull request's code is checked out. It:
#   1. picks the review model, so the reviewer is not the builder's twin;
#   2. warns on the run when the review model and the build model are the same,
#      and hands "build" and "twin" to the posting job. The reviewer itself is
#      NOT told which model built the change (#269): a reviewer that knows the
#      builder is its own family tends to go easier on it. The posting job, which
#      has no model, puts the builder's name on its summary page (not in the
#      comment: a later review reads that) and the twin line in the comment;
#   3. tells the reviewer to hand its comment over as a file. The review job
#      has a read-only token, so the posting job always posts; when a second
#      reviewer was asked for, that job merges both verdicts into one comment.
# Inputs (environment): REVIEW, BUILD, SECOND_ON, SECOND_RESULT, SECOND_ATTEMPTED.
# Outputs: ready, started, review, build, twin, handoff (always true), second,
# note. "note" goes into the reviewer's prompt: fixed text plus the review
# model's name, which passed the check below. It never holds the build model.
set -euo pipefail

FABLE="claude-fable-5-2"
OPUS="claude-opus-5-5"
OUT_DIR="factory-review-out"

build="${BUILD:-$OPUS}"
review="${REVIEW:-}"
if [ -z "$review" ]; then
  # No review model named: use the most capable one, unless the build already does.
  if [ "$build" = "$FABLE" ]; then review="$OPUS"; else review="$FABLE"; fi
fi

# Model names go onto a command line and into the prompt, so they must look
# like model names and nothing else.
ok='^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,99}$'
for m in "$build" "$review"; do
  if ! [[ "$m" =~ $ok ]]; then
    echo "::error::A factory model variable holds something that is not a model name. Check FACTORY_MODEL and FACTORY_REVIEW_MODEL."
    exit 1
  fi
done

note="Reviewing model: $review."
twin=false
if [ "$review" = "$build" ]; then
  twin=true
  echo "::warning::The review model is the same as the build model ($review). Set FACTORY_REVIEW_MODEL to a different model."
fi

# A second reviewer was asked for on this pull request, or its job broke
# before it could say.
second=false
if [ "${SECOND_ATTEMPTED:-}" = "true" ]; then
  second=true
elif [ -n "${SECOND_ON:-}" ] && [ "${SECOND_RESULT:-}" != "success" ] && [ "${SECOND_RESULT:-}" != "skipped" ]; then
  second=true
fi
# Hand-off, always: the review job's token is read-only.
handoff=true
note="$note HAND-OFF MODE: your token is read-only. Do NOT post your comment and do NOT set labels. Write your complete comment to the file $OUT_DIR/first-review.md with the Write tool, confirm it with cat, then stop. The workflow checks it, posts it and sets the label from its verdict line."
if [ "$second" = true ]; then
  note="$note A second reviewer from another vendor is also reviewing this pull request; the workflow adds its verdict under yours."
fi

{
  echo "ready=true"
  echo "started=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "review=$review"
  echo "build=$build"
  echo "twin=$twin"
  echo "handoff=$handoff"
  echo "second=$second"
  echo "note=$note"
} >> "${GITHUB_OUTPUT:-/dev/stdout}"
echo "Review model: $review. Build model: $build. Same model: $twin. Second reviewer: $second."
