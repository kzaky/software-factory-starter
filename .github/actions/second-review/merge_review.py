#!/usr/bin/env python3
"""Decide what the review's posting job posts, and which label it sets.

Part of the factory. See docs/FACTORY.md. Run by post_review.sh,
always from the default branch's copy, never from the pull request's.

- Usual run: the first reviewer (Claude) has a read-only token, so it hands
  its comment over as text. This checks it against the factory's rules for
  any comment an agent writes (.github/factory/allowlist.json: mentions,
  links, hidden text: all made plain or visible), posts it, and sets the
  label from its verdict line.
- A second reviewer was asked for: this adds the second reviewer's short
  verdict to the first review and makes ONE comment. If the two verdicts differ, or the second reviewer
  did not run, the comment says so first. One that is switched on but has no
  key says exactly that. One that was not asked for (switched off, or not a
  red pull request) is not mentioned at all.
- Only the handed-over text is the review. The reviewer cannot post, so any
  other "Factory review" comment posted while it ran (by a build or an
  @claude run) is never read as the review; it is replaced by a pointer.
- No review at all: a short comment says the review did not run.

The label is review:passed only when every reviewer that ran gave exactly
READY FOR OWNER. Anything else, or a verdict line that cannot be read, is
review:changes.

The second reviewer's words come from another model that read untrusted text.
They are cleaned before they go into the comment: no mentions, no links, no
HTML, no new headings.
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "factory"))
import factory_output  # noqa: E402  (.github/factory, from the same base-branch checkout)

VERDICTS = ("READY FOR OWNER", "CHANGES NEEDED", "NOT SAFE")
HEADING = "## Factory review"
MAX_FIRST_CHARS = 55_000  # a GitHub comment holds 65,536
# Second reviewer statuses that mean it was not asked for: say nothing about it.
NOT_ASKED = ("off", "skipped")


_VERDICT_LINE = re.compile(
    r"^\s*\*{0,2}Verdict\*{0,2}\s*:\s*\*{0,2}\s*(READY FOR OWNER|CHANGES NEEDED|NOT SAFE)\s*\*{0,2}\s*\.?\s*$"
)


def first_verdict(body):
    """The verdict a review states, or None.

    Strict on purpose. The first line that starts with "Verdict:" must hold
    exactly one of the three verdicts and nothing else. "NOT READY FOR OWNER"
    or "READY FOR OWNER once the must-fix is done" is not a verdict: it reads
    as None, and None never passes.
    """
    for line in (body or "").splitlines():
        if re.match(r"^\s*\*{0,2}Verdict\b", line, re.IGNORECASE):
            m = _VERDICT_LINE.match(line)
            return m.group(1) if m else None
    return None


def clean(text, limit):
    """Make another model's words safe to put in a comment, on one line."""
    text = re.sub(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]+", " ", str(text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("@", "(at)").replace("`", "'")
    text = text.replace("![", "[").replace("](", "] (").replace("://", "[:]//")
    text = text.lstrip("#>-*|+ ")
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def second_section(second):
    """The second reviewer's part of the comment."""
    name = clean(second.get("reviewer"), 80) or "not named"
    if second.get("status") != "ok":
        reason = clean(second.get("reason"), 200) or "it gave no answer"
        return "\n".join(
            [
                "### Second reviewer" + ("" if name == "not named" else ": " + name),
                "Did not run: %s. The review above is the only one." % reason,
            ]
        )
    lines = ["### Second reviewer: " + name, "**Its verdict**: " + second["verdict"]]
    summary = clean(second.get("summary"), 600)
    if summary:
        lines.append(summary)
    findings = second.get("findings") or []
    if findings:
        lines.append("")
    for i, f in enumerate(findings[:8], 1):
        label = "**Must fix**" if f.get("severity") == "must" else "Should fix"
        item = "%d. %s: %s" % (i, label, clean(f.get("what"), 400))
        where = clean(f.get("where"), 200)
        if where:
            item += " `%s`" % where
        scenario = clean(f.get("scenario"), 400)
        if scenario:
            item += " Scenario: %s" % scenario
        lines.append(item)
    sent = second.get("sent") if isinstance(second.get("sent"), dict) else {}
    lines += [
        "",
        "_This reviewer is a model from another vendor. It saw only the diff and the request. It could not open "
        "other files or run tests, so treat its findings as suspected until someone confirms them._",
    ]
    # What it did not see. File names come from the pull request, so they are cleaned too.
    withheld = [clean(x, 120) for x in (sent.get("withheld") or []) if isinstance(x, str)]
    if withheld:
        more = _count(sent.get("withheld_count")) - len(withheld)
        lines.append(
            "- Not sent to it (files that may hold secrets): %s%s"
            % (", ".join("`%s`" % w for w in withheld), " and %d more" % more if more > 0 else "")
        )
    blanked = sent.get("blanked") if isinstance(sent.get("blanked"), dict) else {}
    if blanked:
        lines.append(
            "- %d line(s) blanked because they looked like credentials: %s"
            % (
                _count(sent.get("blanked_lines")) or sum(_count(n) for n in blanked.values()),
                ", ".join("`%s` (%d)" % (clean(k, 120), _count(n)) for k, n in list(blanked.items())[:20]),
            )
        )
    if sent.get("cut_short"):
        lines.append("- The diff was too long and was cut short, so it did not see the end of it.")
    return "\n".join(lines)


def _count(n):
    try:
        return max(0, int(n))
    except (TypeError, ValueError):
        return 0


def screen(body):
    """(the review made safe to post, the rules it breaks as fixed sentences).

    Links to other sites and mentions of other people are made plain text
    (factory_output.neutralise); hidden text is made visible. The length is not
    checked here: a long review is cut short instead.
    """
    rules = factory_output.load_rules()
    text, problems, changed = factory_output.neutralise(body or "", rules, 10 ** 9)
    return factory_output.with_footnote(text, changed) if text.strip() else text, problems


TWIN_LINE = (
    "> **Same model as the builder.** This review may share the builder's blind spots. "
    "Set the repository variable FACTORY_REVIEW_MODEL to a different model."
)
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,99}$")
_REVIEWED_BY = re.compile(r"^\s*\*\*Reviewed by\*\*\s*:\s*(.*)$")
_TWIN_SAID = re.compile(r"^\s*>\s*\*\*Same model as the builder\.?\*\*")


def name_reviewer(body, review_model="", twin=False):
    """The review with its "Reviewed by" line written by this step (#269).

    The reviewer is not told which model built the change, so that knowing it
    cannot colour the verdict. A later review of the same pull request reads
    the earlier "Factory review" comment, so the builder's name is not written
    into the comment at all: it goes on this job's summary page (main, below).

    This step has no model. It writes the whole line from the workflow's own
    setting, "**Reviewed by**: <review model>", in place of whatever the
    reviewer put there, so a guess at the builder can never be posted and a
    reviewer cannot misname itself. With no setting handed over, the first
    thing on the reviewer's own line that looks like a model name is kept and
    the rest of that line is dropped.

    The one fact about the builder that stays in the comment is the fixed
    same-model line, when the workflow says reviewer and builder are the same
    model. That is a misconfiguration the owner has to see where he reads the
    verdict, and in that case the review is not independent anyway.
    """
    if not (body or "").strip():
        return body
    lines = [l for l in body.splitlines() if not _TWIN_SAID.match(l)]
    at = next((i for i, l in enumerate(lines) if _REVIEWED_BY.match(l)), None)
    name = review_model if _MODEL_NAME.match(review_model or "") else ""
    if at is None:
        # No such line: put one right under the verdict line, or under the heading.
        after = next((i for i, l in enumerate(lines) if _VERDICT_LINE.match(l)), None)
        if after is None:
            after = 0 if lines and lines[0].strip().lower().startswith(HEADING.lower()) else -1
        at = after + 1
        lines.insert(at, "")
    elif not name:
        said = re.split(r"[\s,;()]+", _REVIEWED_BY.match(lines[at]).group(1).strip())
        name = said[0] if said and _MODEL_NAME.match(said[0]) else ""
    lines[at] = "**Reviewed by**: %s" % (name or "model not stated")
    if twin:
        lines.insert(at + 1, TWIN_LINE)
    return "\n".join(lines) + "\n"


def summary_lines(review_model="", build_model="", twin=False):
    """What goes on the posting job's summary page: fixed words and checked model names."""
    review = review_model if _MODEL_NAME.match(review_model or "") else "not stated"
    build = build_model if _MODEL_NAME.match(build_model or "") else "not stated"
    lines = ["### Factory review: who reviewed, who built", "",
             "Reviewed by: %s. Built by: %s." % (review, build), "",
             "The builder is named here and not in the review comment, so that a later review of the same "
             "pull request, which reads that comment, is not told who built the change."]
    if twin:
        lines += ["", TWIN_LINE]
    return "\n".join(lines) + "\n"


def blocked_reason(problems):
    return (
        "the reviewer's comment broke a rule of the posting step (%s), so it was not posted; see the run log"
        % " ".join(problems).rstrip(".")
    )


def merge(first_body, second, review_model="", folded=False, blocked=None):
    """Returns (comment text, label)."""
    second = second if isinstance(second, dict) and second else {
        "status": "not_run",
        "reason": "its job failed before it could answer (see the run log)",
    }
    model = clean(review_model, 80) or "model not stated"
    body = (first_body or "").strip()
    v1 = first_verdict(body)
    ran = second.get("status") == "ok" and second.get("verdict") in VERDICTS
    if not ran and second.get("status") == "ok":
        second = {"status": "not_run", "reviewer": second.get("reviewer"), "reason": "it gave no clear verdict"}
    v2 = second.get("verdict") if ran else None
    name = clean(second.get("reviewer"), 80) or "second reviewer"

    notes = []
    if blocked:
        notes.append("> **The first review was not posted**: %s." % blocked_reason(blocked))
    elif not body:
        notes.append(
            "> **The first review did not finish.** %s wrote no verdict; see the run log." % model
            + (" Do not treat the second reviewer's short verdict as a full review." if ran else "")
        )
    elif v1 is None:
        notes.append(
            "> **%s** A verdict line must be exactly one of: %s." % (NOT_EXACT, ", ".join(VERDICTS))
        )
    if ran and v1 and v1 != v2:
        notes.insert(
            0,
            "> **The two reviewers disagree.** First reviewer (%s): %s. Second reviewer (%s): %s. "
            "Read both before you merge." % (model, v1, name, v2),
        )
    if second.get("status") == "no_key":
        notes.append(
            "> **The second reviewer is switched on but has no key**, so it did not review: add the secret "
            "FACTORY_SECOND_REVIEWER_KEY, or empty the variable FACTORY_SECOND_REVIEWER. This is one review, not two."
        )
    elif not ran and second.get("status") not in NOT_ASKED:
        notes.append(
            "> **The second reviewer did not run**: %s. This is one review, not two."
            % (clean(second.get("reason"), 200) or "it gave no answer")
        )

    if folded:
        notes.append(
            "> Another \"Factory review\" comment was posted while the review ran. The reviewer cannot post, so it "
            "was not the review. It has been replaced by a pointer. "
            "This comment and the label set with it are the ones that count."
        )

    # The first review, without its own heading; the heading goes back on top.
    rest = body
    if rest.lower().startswith(HEADING.lower()):
        rest = rest[len(HEADING):].lstrip("\n")
    if len(rest) > MAX_FIRST_CHARS:
        rest = factory_output.close_fences(rest[:MAX_FIRST_CHARS]) + "\n\n_(The first review was cut short here: it was too long for one comment.)_"

    # Name every model that reviewed.
    names = "**Reviewed by**: %s" % model + ("; second reviewer: %s" % name if ran else "")
    out_lines, named = [], False
    for line in rest.splitlines():
        if not named and re.match(r"^\s*\*\*Reviewed by\*\*\s*:", line):
            if ran:
                line = line.rstrip() + "; second reviewer: %s" % name
            named = True
        out_lines.append(line)
    rest = factory_output.close_fences("\n".join(out_lines))

    parts = [HEADING] + notes
    if not named:
        parts.append(names)
    if rest:
        parts += ["", rest]
    if second.get("status") not in NOT_ASKED:
        parts += ["", second_section(second)]

    passed = v1 == "READY FOR OWNER" and (not ran or v2 == "READY FOR OWNER")
    return "\n".join(parts) + "\n", "review:passed" if passed else "review:changes"


# The factory's own accounts: the Claude app that runs the review, and the
# workflow token. A comment from any other bot is not a factory review.
FACTORY_BOTS = ("claude[bot]", "github-actions[bot]")

NOT_EXACT = "The verdict line was not exactly READY FOR OWNER, so this is marked as changes needed."


def with_note(body):
    """The comment with the plain NOT_EXACT line right under its heading."""
    lines = (body or "").strip().splitlines()
    at = 1 if lines and lines[0].strip().lower().startswith(HEADING.lower()) else 0
    return "\n".join(lines[:at] + ["> **%s**" % NOT_EXACT] + lines[at:]) + "\n"


def label_for(body):
    return "review:passed" if first_verdict(body) == "READY FOR OWNER" else "review:changes"


def did_not_run(reason):
    return "%s\n> **The review did not run**: %s. Nothing has been checked on this version.\n" % (HEADING, reason)


def reviews_since(comments, started):
    """Review comments the factory's own reviewer posted during this run, oldest first."""
    found = []
    if not started:
        return found
    flat = []
    for page in comments if isinstance(comments, list) else []:
        flat += page if isinstance(page, list) else [page]
    for c in flat:
        if not isinstance(c, dict) or not isinstance(c.get("id"), int):
            continue
        body = c.get("body") or ""
        if (
            (c.get("user") or {}).get("type") == "Bot"
            and (c.get("user") or {}).get("login") in FACTORY_BOTS
            and str(c.get("created_at") or "") >= started
            and body.lstrip().lower().startswith(HEADING.lower())
            # Not the posting job's own comments.
            and "**The review did not run**" not in body
            and "\n### Second reviewer" not in body
        ):
            found.append(c)
    return sorted(found, key=lambda c: (c.get("created_at"), c["id"]))


def solo(first, blocked, review_result):
    """The comment and label when the first review is the only one."""
    if blocked:
        return did_not_run(blocked_reason(blocked)), ""
    if not first:
        if review_result == "success":
            reason = "the review step ended without writing a verdict (see the run log)"
        else:
            reason = (
                "the review job failed (see the run log; a common cause is a model name in FACTORY_REVIEW_MODEL "
                "that the Claude credential cannot use)"
            )
        return did_not_run(reason), ""
    body = first.strip()
    if not body.lower().startswith(HEADING.lower()):
        body = HEADING + "\n" + body
    if len(body) > MAX_FIRST_CHARS:
        body = factory_output.close_fences(body[:MAX_FIRST_CHARS]) + "\n\n_(The review was cut short here: it was too long for one comment.)_"
    if first_verdict(body) is None:
        body = with_note(body)
    return body.rstrip("\n") + "\n", label_for(body)


def decide(handoff, review_result, started, first_body, second, comments, review_model="", second_wanted=None,
           twin=False):
    """What the posting job does.

    Returns {"comment": text to post or "", "label": name or "", "fold": [comment ids],
    "amend": (comment id, new text) or None}.

    The label always comes from here, read strictly from the verdict line, so
    it never depends on the reviewer having set it.
    """
    posted = reviews_since(comments, started)
    if second_wanted is None:
        second_wanted = True
    if isinstance(second, dict) and second.get("status") in NOT_ASKED:
        # Switched off, or not a red pull request: the first review is the only one, by design.
        second_wanted = False
    # handoff is no longer read: the reviewer is always read-only and always
    # hands its text over. (The old path, which took a posted comment as the
    # review, is gone, so it cannot come back by accident.) Only the
    # handed-over text counts. A "Factory review" comment posted since the
    # review started came from someone else (a build or an @claude run) and
    # is never read as the review: no text means "did not run" and no label.
    # Such comments are folded.
    first = (first_body or "").strip()
    blocked = []
    if first:
        first, blocked = screen(first)
    if blocked:
        first = ""
    # The "Reviewed by" line and the twin line come from here, never from the reviewer.
    first = name_reviewer(first, review_model, twin).strip() if first else first
    if second_wanted:
        comment, label = merge(first, second, review_model, folded=bool(posted), blocked=blocked)
    else:
        comment, label = solo(first, blocked, review_result)
    return {"comment": comment, "label": label, "fold": [c["id"] for c in posted], "amend": None}


HEAD_MARKER = "<!-- factory-review head=%s -->"


def with_head_marker(comment, sha):
    """Add a hidden line naming the reviewed commit, so review_zone.py can tell
    which commit a review is about. Only a full 40-character commit id is
    written; anything else adds nothing (review_zone.py then reads it as red)."""
    if not comment or not re.fullmatch(r"[0-9a-f]{40}", sha or ""):
        return comment
    return comment.rstrip("\n") + "\n\n" + HEAD_MARKER % sha + "\n"


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--comments", required=True, help="JSON file: the pull request's comments (gh api --slurp)")
    p.add_argument("--out", required=True, help="where to write the comment to post (empty file = post nothing)")
    p.add_argument("--amend-out", required=True, help="where to write the new text of a comment to amend")
    args = p.parse_args(argv)
    env = os.environ
    try:
        with open(args.comments, encoding="utf-8", errors="replace") as f:
            comments = json.load(f)
    except (OSError, ValueError):
        comments = []
    try:
        second = json.loads(env.get("SECOND_JSON") or "{}")
    except ValueError:
        second = {}
    handoff = env.get("HANDOFF") == "true"
    wanted = env.get("SECOND_WANTED", "")
    if wanted in ("true", "false"):
        second_wanted = wanted == "true"
    else:
        # The review job did not get far enough to say. A second verdict that
        # came back means one was asked for.
        second_wanted = bool(second)
    plan = decide(
        handoff,
        env.get("REVIEW_RESULT", ""),
        env.get("STARTED", ""),
        env.get("FIRST_BODY", ""),
        second,
        comments,
        env.get("REVIEW_MODEL", ""),
        second_wanted,
        env.get("TWIN", "") == "true",
    )
    # The builder's name goes on this job's summary page, never into the comment.
    if env.get("GITHUB_STEP_SUMMARY") and plan["comment"]:
        try:
            with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(summary_lines(env.get("REVIEW_MODEL", ""), env.get("BUILD_MODEL", ""), env.get("TWIN", "") == "true"))
        except OSError:
            pass
    plan["comment"] = with_head_marker(plan["comment"], env.get("HEAD_SHA", ""))
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(plan["comment"])
    amend_id, amend_text = plan["amend"] or ("", "")
    with open(args.amend_out, "w", encoding="utf-8") as f:
        f.write(amend_text)
    # Four lines for the shell: post?, label, comment ids to fold, comment id to amend.
    print("yes" if plan["comment"] else "no")
    print(plan["label"])
    print(" ".join(str(i) for i in plan["fold"]))
    print(amend_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
