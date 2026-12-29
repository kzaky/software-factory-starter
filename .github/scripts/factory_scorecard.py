#!/usr/bin/env python3
"""The factory's weekly scorecard. See docs/factory-metrics.md.

Reads GitHub only (issues, pull requests, comments, commits, workflow runs)
and prints a scorecard in Markdown for the last 7 and the last 28 days.
It changes nothing: every request is a GET. Standard library only.

    GH_TOKEN=... GH_REPO=owner/name python .github/scripts/factory_scorecard.py > scorecard.md

Two small helpers for the workflow read JSON on standard input, with no network:
"pick-issue" (which issue is the scorecard's) and "pick-comment <week>" (which
comment is this week's).

No client data goes in: counts, times, and the GitHub usernames of the
people who filed requests. No titles, no comment text.

The calculations (everything above "Reading GitHub") are pure functions and
are tested in test_factory_scorecard.py.
"""
import http.client
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

OWNER = os.environ.get("FACTORY_OWNER", "kzaky")
VERDICT_AUTHORS = {"claude[bot]", "github-actions[bot]", OWNER}
SCORECARD_TITLE = "Factory scorecard"
# The scorecard issue and each week's comment carry a hidden marker, and only
# ones the workflow's own bot wrote are ever reused or rewritten.
SCORECARD_BOT = "github-actions[bot]"
ISSUE_MARKER = "<!-- factory-scorecard-issue -->"
WEEK_MARKER = "<!-- factory-scorecard-week {week} -->"
# The live check's comment, as .github/scripts/live_check_report.mjs writes it:
# it opens with a hidden "<!-- live-check:SHA:PR -->" marker, has the exact
# heading "### Live and verified", and is posted by the workflow's own bot.
# A failed check uses the same marker with another heading, so it never counts.
LIVE_CHECK_MARKER = "<!-- live-check:"
LIVE_HEADING = "### Live and verified"
LIVE_AUTHOR = "github-actions[bot]"
LIVE_FAILED_LABEL = "live-check-failed"
# Who writes the factory's "## Plan" comments. A person's comment that happens
# to start the same way is not the plan.
PLAN_AUTHORS = {"github-actions[bot]", "claude[bot]"}
WINDOWS = (7, 28)
# How far back comments and issues are read, so a plan written before the
# window still counts for a pull request opened inside it.
LOOKBACK_DAYS = 90
REVERT_DAYS = 14
FACTORY_WORKFLOW = re.compile(r"^\.github/workflows/(factory-[^/]+|claude)\.ya?ml$")
# GitHub Actions billing, for the "Actions minutes this month" table. GitHub Pro
# includes 3,000 Linux minutes a month for private repositories, shared by every
# private repository on the account, and charges $0.006 a minute past that
# (January 2026 price). Change these if the plan or the price changes.
INCLUDED_MINUTES = 3000
PRICE_PER_MINUTE = 0.006
# Upper limit on the runs whose jobs are read for that table. Each run is one
# request, and the workflow's token may make 1000 an hour, which the rest of
# the scorecard also uses (about 150). Past the limit the newest runs are read
# and the month is estimated from them.
MAX_BILLED_RUNS = 500
# Job reads also stop while this many API requests are left in the hour, so
# the posting step (same token) and the other workflows still have room, and
# after this many seconds, well inside the job's 10-minute limit.
RESERVE_REQUESTS = 200
JOB_READ_SECONDS = 240
# What one request can fail with: refused (HTTPError), the network or a
# timeout (both OSError), or a reply cut off part-way.
READ_ERRORS = (OSError, http.client.HTTPException, ValueError)
# A failed job read is skipped; this many failures in a row end the reading.
MAX_READ_FAILURES = 3
# Fewer runs read than this, and than half the month's, is too small a sample
# to scale up from: the table is left out instead.
MIN_SAMPLE_RUNS = 100
# Before this many days of the month have passed, no month-end projection.
MIN_PROJECTION_DAYS = 3


# ───────────────────────── Pure calculations ─────────────────────────

def parse_ts(value):
    """GitHub timestamp to an aware datetime. None or junk gives None."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def median(values):
    """Median of the numbers given; None for an empty list. None entries are dropped."""
    nums = sorted(v for v in values if v is not None)
    if not nums:
        return None
    mid = len(nums) // 2
    if len(nums) % 2:
        return nums[mid]
    return (nums[mid - 1] + nums[mid]) / 2


def seconds_between(start, end):
    """Seconds from start to end, or None if either is missing or end is first."""
    a, b = parse_ts(start), parse_ts(end)
    if a is None or b is None or b < a:
        return None
    return (b - a).total_seconds()


def fmt_duration(seconds):
    if seconds is None:
        return "no data"
    if seconds < 90:
        return f"{round(seconds)} sec"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} min"
    if seconds < 48 * 3600:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 86400:.1f} days"


def fmt_median(durations):
    """'12 min (n=5)' or 'no data (n=0)'."""
    vals = [d for d in durations if d is not None]
    return f"{fmt_duration(median(vals))} (n={len(vals)})"


def in_window(value, start, end):
    ts = parse_ts(value)
    return ts is not None and start <= ts < end


def verdict_kind(body):
    """'ready', 'changes', or None when the comment is not a review verdict.

    A comment that starts with "## Factory review" and has a "**Verdict**"
    line. A verdict that starts with READY is "ready"; anything else is
    "changes". (The fix-round cap is stricter on purpose: there a READY with
    conditions counts as a round. Here it would hide what the reviewer said.)
    """
    if not body or not re.match(r"\s*## Factory review", body):
        return None
    for line in body.splitlines():
        m = re.match(r"\s*\*\*Verdict\*\*\s*:?\s*(.*)", line)
        if m:
            return "ready" if re.match(r"\**\s*READY", m.group(1), re.I) else "changes"
    return None


def second_verdict_kind(body):
    """'ready' or 'changes' for the second reviewer's verdict in a review comment.

    None when no second reviewer from another vendor gave a verdict in it (it
    is off, the pull request was not red, or it did not run). The posting step
    writes both marks: "; second reviewer: <name>" on the "Reviewed by" line,
    and, as the comment's LAST section, a "### Second reviewer: <name>"
    heading followed by "**Its verdict**: <verdict>" (merge_review.py). Only
    that last section is read, so a heading of the same name inside the first
    review's own text is never taken for the second reviewer's answer.
    """
    if verdict_kind(body) is None:
        return None
    lines = body.splitlines()
    if not any(re.match(r"\s*\*\*Reviewed by\*\*\s*:.*; second reviewer: ", l) for l in lines):
        return None
    starts = [i for i, l in enumerate(lines) if re.match(r"### Second reviewer: \S", l)]
    if not starts:
        return None
    for line in lines[starts[-1] + 1:]:
        m = re.match(r"\*\*Its verdict\*\*: (.*)", line)
        if m:
            return "ready" if m.group(1).strip() == "READY FOR OWNER" else "changes"
        if re.match(r"\s*#{1,6} ", line):
            return None
    return None


def is_live_comment(comment):
    """True only for the live check's own "Live and verified" comment.

    It must come from the workflow's bot, start with the hidden live-check
    marker, and carry the exact heading on a line of its own. A person or the
    scorecard naming the phrase does not count, nor does "Live check failed".
    """
    body = comment.get("body") or ""
    if comment.get("author") != LIVE_AUTHOR:
        return False
    if not body.lstrip().startswith(LIVE_CHECK_MARKER):
        return False
    return any(line.strip() == LIVE_HEADING for line in body.splitlines())


def is_plan(body):
    return bool(body) and re.match(r"\s*## Plan\b", body) is not None


def linked_issues(pr):
    """Issue numbers a pull request says it closes, plus the one in a factory/<n>- branch."""
    found = [int(n) for n in re.findall(
        r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d+)", pr.get("body") or "", re.I)]
    m = re.match(r"factory/(\d+)-", pr.get("head_ref") or "")
    if m:
        found.append(int(m.group(1)))
    return sorted(set(found))


def reverted_at(pr, pulls, main_commits):
    """When a merged pull request was reverted, or None.

    A revert is a later pull request titled "Revert ..." whose text names
    this one ("Reverts owner/repo#12" or "#12"), or a commit on main that
    says "This reverts commit <this merge>".
    """
    merged = parse_ts(pr.get("merged_at"))
    if merged is None:
        return None
    times = []
    for other in pulls:
        if other["number"] == pr["number"] or not (other.get("title") or "").lower().startswith("revert"):
            continue
        if re.search(rf"#{pr['number']}\b", other.get("body") or ""):
            ts = parse_ts(other.get("merged_at"))
            if ts and ts >= merged:
                times.append(ts)
    sha = pr.get("merge_commit_sha")
    if sha:
        for c in main_commits:
            if f"This reverts commit {sha}" in (c.get("message") or ""):
                ts = parse_ts(c.get("date"))
                if ts and ts >= merged:
                    times.append(ts)
    return min(times) if times else None


def kind_of_issue(issue):
    labels = set(issue.get("labels") or [])
    if labels & {"request", "bug"}:
        return "request or bug"
    if labels & {"queue", "from-queue"}:
        return "queue item"
    if "decision" in labels:
        return "decision"
    return "other"


def compute(data, now, days):
    """Every number on the scorecard for the window that ends at `now`."""
    start = now - timedelta(days=days)
    issues = [i for i in data["issues"] if not i.get("is_pr")]
    pulls = data["pulls"]
    by_number = {}
    for c in sorted(data["comments"], key=lambda c: c.get("created_at") or ""):
        by_number.setdefault(c["number"], []).append(c)

    def plans(n):
        return [c for c in by_number.get(n, [])
                if c.get("author") in PLAN_AUTHORS and is_plan(c.get("body"))]

    out = {"days": days}

    # 1. Requests filed, by person.
    filed = {}
    for i in issues:
        if not in_window(i.get("created_at"), start, now):
            continue
        if i.get("title") == SCORECARD_TITLE or i.get("author_type") == "Bot":
            continue
        person = filed.setdefault(i.get("author") or "unknown", {})
        kind = kind_of_issue(i)
        person[kind] = person.get(kind, 0) + 1
    out["filed"] = filed

    # 2. Request to plan.
    req_plan, asked = [], 0
    for i in issues:
        if not in_window(i.get("created_at"), start, now):
            continue
        if i.get("title") == SCORECARD_TITLE or i.get("author_type") == "Bot":
            continue
        asked += 1
        p = plans(i["number"])
        if p:
            req_plan.append(seconds_between(i.get("created_at"), p[0].get("created_at")))
    out["request_to_plan"] = req_plan
    out["issues_in_window"] = asked

    # 3. Plan to pull request.
    plan_pr = []
    opened = [p for p in pulls if in_window(p.get("created_at"), start, now)]
    for pr in opened:
        best = None
        for n in linked_issues(pr):
            for c in plans(n):
                gap = seconds_between(c.get("created_at"), pr.get("created_at"))
                if gap is not None and (best is None or gap < best):
                    best = gap
        if best is not None:
            plan_pr.append(best)
    out["plan_to_pr"] = plan_pr
    out["prs_opened"] = len(opened)

    # 4. Pull request to merge.
    merged = [p for p in pulls if in_window(p.get("merged_at"), start, now)]
    out["pr_to_merge"] = [seconds_between(p.get("created_at"), p.get("merged_at")) for p in merged]
    out["prs_merged"] = len(merged)

    # 5. Merge to "Live and verified".
    marker_seen = any(is_live_comment(c) for c in data["comments"])
    live = []
    for pr in merged:
        best = None
        for n in linked_issues(pr) + [pr["number"]]:
            for c in by_number.get(n, []):
                if is_live_comment(c):
                    gap = seconds_between(pr.get("merged_at"), c.get("created_at"))
                    if gap is not None and (best is None or gap < best):
                        best = gap
        if best is not None:
            live.append(best)
    out["merge_to_live"] = live if marker_seen else None

    # 6. First look. Merged pull requests only: an open one is not settled yet.
    first_ready, held, reviewed = 0, 0, 0
    rounds = {"0": 0, "1": 0, "2+": 0, "never": 0}
    for pr in merged:
        merged_at = parse_ts(pr["merged_at"])
        verdicts = []
        for c in by_number.get(pr["number"], []):
            kind = verdict_kind(c.get("body")) if c.get("author") in VERDICT_AUTHORS else None
            at = parse_ts(c.get("created_at"))
            if kind and at and at <= merged_at:
                verdicts.append((at, kind))
        if not verdicts:
            continue
        reviewed += 1
        kinds = [k for _, k in verdicts]
        before_ready = kinds.index("ready") if "ready" in kinds else None
        rounds["never" if before_ready is None else str(before_ready) if before_ready < 2 else "2+"] += 1
        if kinds[0] != "ready":
            continue
        first_ready += 1
        at = verdicts[0][0]
        later_changes = "changes" in kinds[1:]
        later_commit = any(
            not c.get("is_merge") and parse_ts(c.get("date")) and at < parse_ts(c["date"]) <= merged_at
            for c in data.get("pr_commits", {}).get(pr["number"], []))
        if not (later_changes or later_commit):
            held += 1
    out["first_look"] = (held, first_ready)

    # 6b. Two reviewers from two vendors (#269).
    # Agreement: every review comment on a merged pull request that carries both
    # verdicts is one comparison. Second look: scored exactly like the first
    # reviewer's first look above, once per pull request, on the second
    # reviewer's FIRST verdict there, so the two numbers can be read side by side.
    agreed, compared, second_ready, second_held, second_prs = 0, 0, 0, 0, 0
    for pr in merged:
        merged_at = parse_ts(pr["merged_at"])
        seen = []  # every factory review on it: (when, first verdict, second verdict or None)
        for c in by_number.get(pr["number"], []):
            if c.get("author") not in VERDICT_AUTHORS:
                continue
            at = parse_ts(c.get("created_at"))
            first = verdict_kind(c.get("body"))
            if first and at and at <= merged_at:
                seen.append((at, first, second_verdict_kind(c.get("body"))))
        seen.sort(key=lambda v: v[0])
        both = [v for v in seen if v[2] is not None]
        compared += len(both)
        agreed += sum(1 for _, first, second in both if first == second)
        if not both:
            continue
        second_prs += 1
        at, _, second = both[0]
        if second != "ready":
            continue
        second_ready += 1
        # Any later review that was not ready counts, with or without a second reviewer in it.
        later_changes = any(f == "changes" or s == "changes" for a, f, s in seen if a > at)
        later_commit = any(
            not c.get("is_merge") and parse_ts(c.get("date")) and at < parse_ts(c["date"]) <= merged_at
            for c in data.get("pr_commits", {}).get(pr["number"], []))
        second_held += not (later_changes or later_commit)
    out["reviewer_agreement"] = (agreed, compared)
    out["second_look"] = (second_held, second_ready)
    out["second_reviewed_merged"] = second_prs
    out["rounds_to_ready"] = rounds
    out["reviewed_merged"] = reviewed

    # 7. The owner's touches per merged pull request.
    touches, fixes = [], []
    for pr in merged:
        mine = [c for c in by_number.get(pr["number"], []) if c.get("author") == OWNER]
        mine += [c for c in data.get("review_comments", [])
                 if c["number"] == pr["number"] and c.get("author") == OWNER]
        touches.append(len(mine))
        fixes.append(sum(1 for c in mine if "@claude" in (c.get("body") or "")))
    out["touches"] = touches
    out["fix_requests"] = fixes

    # 8. Reverts within 14 days of the merge.
    reverts = 0
    for pr in merged:
        when = reverted_at(pr, pulls, data.get("main_commits", []))
        if when and when - parse_ts(pr["merged_at"]) <= timedelta(days=REVERT_DAYS):
            reverts += 1
    out["reverts"] = (reverts, len(merged))

    # 9. live-check-failed.
    if data.get("live_label_exists"):
        out["live_check_failed"] = sum(
            1 for i in data["issues"]
            if LIVE_FAILED_LABEL in (i.get("labels") or []) and in_window(i.get("updated_at"), start, now))
    else:
        out["live_check_failed"] = None

    # 10. Runs and minutes per factory workflow.
    runs = {}
    for r in data.get("runs", []):
        if not in_window(r.get("created_at"), start, now):
            continue
        w = runs.setdefault(r.get("workflow") or "unknown", {"ran": 0, "skipped": 0, "seconds": 0.0})
        if r.get("conclusion") == "skipped":
            w["skipped"] += 1
            continue
        w["ran"] += 1
        if r.get("status") == "completed":
            w["seconds"] += seconds_between(r.get("run_started_at"), r.get("updated_at")) or 0
    out["runs"] = runs
    return out


def fmt_count(values):
    """Median of small whole numbers, without a trailing '.0'."""
    return "no data" if not values else f"{median(values):g}"


def md_cell(text):
    """Text from GitHub made safe for one table cell: no new row, no link, no mention, no markup."""
    out = re.sub(r"\s+", " ", str(text)).replace("\\", "\\\\").replace("@", "(at)")
    return re.sub(r"([|`*_\[\]<>!#~])", r"\\\1", out).strip()


def md_login(text):
    """A GitHub username for showing in code marks: only the characters a login can have."""
    return re.sub(r"[^A-Za-z0-9\-\[\]]", "", str(text)) or "unknown"


def pick_issue(issues):
    """The scorecard issue to write to, or None if one must be made.

    Only an issue the workflow's bot opened, with the hidden marker in its
    text, is ever chosen. A person's issue with the same title is never
    touched. An open one wins over a closed one; then the oldest.
    """
    mine = [i for i in issues
            if "pull_request" not in i
            and ((i.get("user") or {}).get("login") == SCORECARD_BOT)
            and ISSUE_MARKER in (i.get("body") or "")]
    mine.sort(key=lambda i: (i.get("state") != "open", i.get("number") or 0))
    return mine[0] if mine else None


def pick_comment(comments, week):
    """This week's scorecard comment to update in place, or None to post a new one."""
    marker = WEEK_MARKER.format(week=week)
    for c in comments:
        if (c.get("user") or {}).get("login") == SCORECARD_BOT and (c.get("body") or "").lstrip().startswith(marker):
            return c
    return None


def pct(part, whole):
    return "no data" if not whole else f"{round(100 * part / whole)}%"


def billed_minutes(job):
    """The whole minutes GitHub bills for one job.

    GitHub rounds each job up to the next whole minute. A job that never started
    or has not finished, a skipped job, a job that never got a runner and a job
    on a self-hosted runner bill nothing here.
    """
    if job.get("conclusion") == "skipped" or "self-hosted" in (job.get("labels") or []):
        return 0
    if "runner" in job and not job["runner"]:
        return 0  # never got a runner, as when GitHub refuses jobs for lack of budget
    seconds = seconds_between(job.get("started_at"), job.get("completed_at"))
    if not seconds:
        return 0
    return math.ceil(seconds / 60)


def is_linux_hosted(job):
    """False for GitHub's Windows and macOS runners, which bill at higher rates."""
    return not any(str(l).lower().startswith(("windows", "macos")) for l in job.get("labels") or [])


def actions_month(jobs, now, runs_read=None, runs_total=None):
    """Billed Actions minutes since the first of this month (UTC), and what they cost.

    `jobs` holds the jobs of this month's runs, re-runs included, each with its
    run's workflow name. A job counts in the month it started. When only
    `runs_read` of `runs_total` runs were read, the month's total is estimated
    by scaling up, and that estimate is what the projection and cost use.
    """
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = (start + timedelta(days=32)).replace(day=1)
    by_workflow, other, seen = {}, 0, set()
    for job in jobs:
        # After "Re-run failed jobs", GitHub lists the jobs that were not re-run
        # again under the new attempt, with new ids but the same name and times.
        key = (job.get("run"), job.get("name"), job.get("started_at")) if job.get("started_at") else job.get("id")
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        started = parse_ts(job.get("started_at"))
        if started is None or started < start:
            continue
        mins = billed_minutes(job)
        if not mins:
            continue
        if not is_linux_hosted(job):
            other += 1
            continue
        name = job.get("workflow") or "unknown"
        by_workflow[name] = by_workflow.get(name, 0) + mins
    billed = sum(by_workflow.values())
    estimated = None
    if runs_read and runs_total and runs_read < runs_total:
        estimated = round(billed * runs_total / runs_read)
    basis = billed if estimated is None else estimated
    elapsed = max((now - start).total_seconds(), 3600)
    projected = None
    if (now - start) >= timedelta(days=MIN_PROJECTION_DAYS):
        projected = round(basis * (nxt - start).total_seconds() / elapsed)

    def cost(m):
        return round(max(0, m - INCLUDED_MINUTES) * PRICE_PER_MINUTE, 2)
    return {"month": f"{start:%Y-%m}", "billed": billed, "by_workflow": by_workflow,
            "estimated": estimated, "runs_read": runs_read, "runs_total": runs_total,
            "projected": projected, "cost": cost(basis),
            "projected_cost": None if projected is None else cost(projected),
            "other_runners": other}


def render(week, month, now, notes=(), actions=None):
    """The scorecard as Markdown. `week` and `month` come from compute()."""
    both = (week, month)
    head = "| | Last 7 days | Last 28 days |\n|---|---|---|\n"

    def row(label, fn):
        return f"| {label} | {fn(week)} | {fn(month)} |\n"

    def how(text):
        return f"\nHow it is computed: {text}\n\n"

    md = [f"## Factory scorecard: week ending {now:%Y-%m-%d}\n\n",
          f"Made {now:%Y-%m-%d %H:%M} UTC from GitHub data only. "
          "Each number has a line under it saying how it was computed. "
          "What the numbers mean: `docs/factory-metrics.md`.\n\n"]

    md.append("### Requests filed, by person\n\n" + head)
    people = sorted(set(week["filed"]) | set(month["filed"]))

    def filed_cell(m, person):
        kinds = m["filed"].get(person, {})
        total = sum(kinds.values())
        if not total:
            return "0"
        return f"{total} (" + ", ".join(f"{n} {k}" for k, n in sorted(kinds.items())) + ")"
    for person in people:
        md.append(f"| `{md_login(person)}` | {filed_cell(week, person)} | {filed_cell(month, person)} |\n")
    if not people:
        md.append("| nobody | 0 | 0 |\n")
    md.append(how("issues opened in the period, counted by the GitHub user who opened them. "
                  "The kind comes from the issue's labels today (`request` or `bug`; `queue` or `from-queue`; `decision`; anything else is \"other\"). "
                  "Pull requests and this scorecard's own issue are left out."))

    md.append("### How long each step takes (median)\n\n" + head)
    md.append(row("Request to plan", lambda m: fmt_median(m["request_to_plan"])))
    md.append(how("for issues opened in the period: from the issue being opened to the first \"## Plan\" comment on it written by the factory (`github-actions[bot]` or `claude[bot]`). "
                  f"n is how many of those issues have a plan ({week['issues_in_window']} issues were opened in the last 7 days, {month['issues_in_window']} in the last 28)."))
    md.append(head + row("Plan to pull request", lambda m: fmt_median(m["plan_to_pr"])))
    md.append(how("for pull requests opened in the period that name an issue (\"Closes #n\" in the description, or a `factory/n-...` branch): "
                  "from the latest factory \"## Plan\" comment on that issue before the pull request, to the pull request being opened. This includes the wait for \"go\"."))
    md.append(head + row("Pull request to merge", lambda m: fmt_median(m["pr_to_merge"])))
    md.append(how("for pull requests merged in the period: from opened to merged."))
    md.append(head + row("Merge to \"Live and verified\"",
                         lambda m: "not measured yet" if m["merge_to_live"] is None else fmt_median(m["merge_to_live"])))
    md.append(how("for pull requests merged in the period: from the merge to the first \"Live and verified\" comment from the live check, on the pull request or an issue it closes. "
                  "It says \"not measured yet\" until the first such comment exists (factory upgrade 1)."))

    md.append("### First-look accuracy\n\n" + head)
    md.append(row("First review said READY, and no fix was needed before the merge",
                  lambda m: f"{m['first_look'][0]} of {m['first_look'][1]} ({pct(*m['first_look'])})"))
    md.append(how("only pull requests merged in the period are counted, so open ones and verdicts still settling are left out. "
                  "Of those whose first review verdict was READY FOR OWNER: how many were merged with no commit added after that verdict and no later \"changes needed\" review. "
                  "A commit that only merges another branch in (such as main) is not counted as a fix."))
    md.append(head)
    for key, label in (("0", "Ready at the first review"), ("1", "Ready after 1 round of changes"),
                       ("2+", "Ready after 2 or more rounds"), ("never", "Merged with no ready verdict")):
        md.append(row(label, lambda m, key=key: str(m["rounds_to_ready"][key])))
    md.append(how("the same merged pull requests, by how many \"changes needed\" reviews came before the first READY "
                  f"({week['reviewed_merged']} reviewed and merged in the last 7 days, {month['reviewed_merged']} in the last 28). "
                  "Merged pull requests with no review comment at all are not in this table."))

    def agreement(m):
        got, n = m["reviewer_agreement"]
        return "no two-vendor reviews yet" if not n else f"{got} of {n} ({pct(got, n)})"

    def second_look(m):
        held, ready = m["second_look"]
        prs = m["second_reviewed_merged"]
        if not prs:
            return "no two-vendor reviews yet"
        if not ready:
            # Not "no reviews": it reviewed, and its first verdict was never READY.
            return f"its first verdict was never READY ({prs} pull request{'s' if prs != 1 else ''})"
        return f"{held} of {ready} ({pct(held, ready)})"
    md.append(head)
    md.append(row("Reviews by two vendors where both gave the same answer", agreement))
    md.append(row("Second reviewer's first verdict was READY, and no fix was needed before the merge", second_look))
    md.append(how("only pull requests merged in the period that have a review comment carrying both verdicts: the first review's, and a second reviewer's from another vendor "
                  "(red pull requests, when the repository variable `FACTORY_SECOND_REVIEWER` is set). "
                  "The first line counts every such comment: the same answer means both said READY FOR OWNER or neither did. "
                  "A second reviewer that always agrees adds nothing, and one that never does is noise. "
                  "The second line is counted like first-look accuracy above, so the two can be compared: once per pull request, on the second reviewer's first verdict there; "
                  "a fix is a later commit that is not a merge, or a later review that is not ready. "
                  f"({week['second_reviewed_merged']} such pull requests merged in the last 7 days, {month['second_reviewed_merged']} in the last 28.)"))

    md.append("### the owner's touches per pull request\n\n" + head)
    md.append(row("Comments by the owner, median per merged pull request",
                  lambda m: f"{fmt_count(m['touches'])} (n={len(m['touches'])}, total {sum(m['touches'])})"))
    md.append(row("Of those, fix requests to Claude, median",
                  lambda m: f"{fmt_count(m['fix_requests'])} (total {sum(m['fix_requests'])})"))
    md.append(how("for pull requests merged in the period: comments on the pull request written under the owner's login, including comments on a line of code. "
                  "A fix request is one of those that calls Claude by its at-name. Approvals and the merge itself are not counted. "
                  "Sessions that run under his login count as him, so this is an upper limit on his own typing."))

    md.append("### Reverts and failed live checks\n\n" + head)
    md.append(row("Merged pull requests reverted within 14 days",
                  lambda m: f"{m['reverts'][0]} of {m['reverts'][1]} ({pct(*m['reverts'])})"))
    md.append(how("for pull requests merged in the period: a revert is a later merged pull request titled \"Revert ...\" that names it, or a commit on main that says it reverts its merge. "
                  "A pull request merged less than 14 days ago can still be reverted, so recent numbers can rise."))
    md.append(head + row("`live-check-failed`",
                         lambda m: "not measured yet" if m["live_check_failed"] is None else str(m["live_check_failed"])))
    md.append(how("issues and pull requests that carry the `live-check-failed` label (the live check labels the issue a pull request closes, or the pull request itself when it closes none) and changed in the period. "
                  "It says \"not measured yet\" while that label does not exist in the repository (factory upgrade 1)."))

    md.append("### Runs and minutes per factory step\n\n")
    md.append("| Workflow | Runs, 7 days | Minutes, 7 days | Runs, 28 days | Minutes, 28 days |\n|---|---|---|---|---|\n")
    for name in sorted(set(week["runs"]) | set(month["runs"])):
        cells = []
        for m in both:
            w = m["runs"].get(name, {"ran": 0, "skipped": 0, "seconds": 0})
            cells += [f"{w['ran']} (+{w['skipped']} skipped)", str(round(w["seconds"] / 60))]
        md.append(f"| {md_cell(name)} | " + " | ".join(cells) + " |\n")
    if not (week["runs"] or month["runs"]):
        md.append("| no runs | 0 | 0 | 0 | 0 |\n")
    md.append(how("workflow runs started in the period, for `claude.yml` and every `factory-*.yml`. "
                  "A run counts when at least one job started; \"skipped\" runs woke up, saw nothing to do and stopped. "
                  "Minutes are clock time from the run starting to its last update, summed over finished runs. That is close to, but not the same as, billed minutes, and a re-run counts once. "
                  "Turns are not reported: they exist only inside each run's log text, which cannot be read reliably."))

    if actions is not None:
        a = actions
        md.append(f"### Actions minutes this month ({a['month']})\n\n")
        md.append("| | Minutes | Cost past the included minutes |\n|---|---|---|\n")
        if a.get("estimated") is None:
            md.append(f"| Billed so far | {a['billed']:,} of {INCLUDED_MINUTES:,} included | ${a['cost']:.2f} |\n")
        else:
            md.append(f"| Billed so far, newest {a['runs_read']:,} of {a['runs_total']:,} runs | {a['billed']:,} | |\n")
            md.append(f"| Billed so far, all runs (estimated) | about {a['estimated']:,} of {INCLUDED_MINUTES:,} included | about ${a['cost']:.2f} |\n")
        about = "" if a.get("estimated") is None else "about "
        if a["projected"] is None:
            md.append(f"| At this month's pace, by month end | too early in the month to say | |\n")
        else:
            md.append(f"| At this month's pace, by month end | {about}{a['projected']:,} | {about}${a['projected_cost']:.2f} |\n")
        md.append("\n| Workflow | Minutes this month |\n|---|---|\n")
        for name, mins in sorted(a["by_workflow"].items(), key=lambda kv: (-kv[1], kv[0])):
            md.append(f"| {md_cell(name)} | {mins:,} |\n")
        if not a["by_workflow"]:
            md.append("| no runs | 0 |\n")
        md.append(how("every job of every workflow in this repository that started since the first of the month (UTC), re-runs included. "
                      "Each job is rounded up to a whole minute, as GitHub bills it; skipped jobs and self-hosted runners count nothing. "
                      f"Cost is ${PRICE_PER_MINUTE} a minute past {INCLUDED_MINUTES:,}. "
                      "The included minutes are shared by all of the account's private repositories, so other repositories can use some of them; GitHub's billing page has the account total. "
                      f"\"At this month's pace\" stretches the minutes so far over the whole month; it is left blank for the first {MIN_PROJECTION_DAYS} days. "
                      "Runs still going are counted the next week. "
                      f"Jobs are read newest run first, for at most {MAX_BILLED_RUNS} runs, {JOB_READ_SECONDS // 60} minutes, or until {RESERVE_REQUESTS} of the hour's API requests are left; "
                      "when that stops the reading early, the total is scaled up by the number of runs and marked \"about\", and the workflow table covers only the runs read. "
                      "Dependabot's own runs are left out, since GitHub does not bill them. "
                      "Runs are found by the day they were created, so an older run re-run this month is not counted."))
        if a["other_runners"]:
            md.append(f"Note: {a['other_runners']} jobs ran on Windows or macOS runners, which bill at higher rates and are not in this table.\n\n")

    for note in notes:
        md.append(f"Note: {note}\n\n")
    return "".join(md).rstrip() + "\n"


# ───────────────────────── Reading GitHub ─────────────────────────

API = "https://api.github.com"


RATE = {"remaining": None}
RETRIES = 3          # extra tries after a rate-limit answer
BACKOFF_SECONDS = 5  # first wait; doubles each try
MAX_WAIT_SECONDS = 120
# One waiting budget for the whole run, so retries cannot use up the job's
# time limit. When it is spent, a rate-limit answer is raised at once.
WAIT_BUDGET = {"left": 120}


def _rate_limit_wait(err, attempt):
    """Seconds to wait before retrying a 403/429 rate-limit answer, or None if it is not one."""
    h = err.headers
    retry_after = h.get("Retry-After") if h else None
    remaining = h.get("X-RateLimit-Remaining") if h else None
    if err.code == 403 and not (retry_after or remaining == "0"):
        return None  # a plain "forbidden", not a rate limit
    wait = BACKOFF_SECONDS * 2 ** attempt
    if retry_after and retry_after.isdigit():
        wait = max(wait, int(retry_after))
    elif remaining == "0":
        reset = h.get("X-RateLimit-Reset")
        if reset and reset.isdigit():
            wait = max(wait, int(reset) - int(time.time()) + 1)
    return min(wait, MAX_WAIT_SECONDS)


def get(path, token, params=None):
    """One GET, retried with backoff on a 403/429 rate limit. Returns (json, next_url)."""
    for attempt in range(RETRIES + 1):
        try:
            return _get_once(path, token, params)
        except urllib.error.HTTPError as e:
            wait = _rate_limit_wait(e, attempt) if e.code in (403, 429) else None
            if wait is None or attempt == RETRIES or wait > WAIT_BUDGET["left"]:
                raise
            WAIT_BUDGET["left"] -= wait
            time.sleep(wait)


def _get_once(path, token, params=None):
    """One GET. Returns (json, next_url). Notes the hourly requests left in RATE."""
    url = path if path.startswith("http") else f"{API}{path}"
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "factory-scorecard",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        left = resp.headers.get("X-RateLimit-Remaining")
        RATE["remaining"] = int(left) if left and left.isdigit() else None
        nxt = None
        for part in (resp.headers.get("Link") or "").split(","):
            if 'rel="next"' in part:
                nxt = part[part.index("<") + 1:part.index(">")]
        return json.load(resp), nxt


def pages(path, token, params=None, key=None, stop=None, limit=100, notes=None, what="items"):
    """Every item across pages. `stop(item)` true ends the walk early.

    If there are more than `limit` pages, the walk stops and says so in `notes`,
    so a short read is never silent.
    """
    url, first = path, params
    for _ in range(limit):
        body, url = get(url, token, first)
        first = None
        for item in (body[key] if key else body):
            if stop and stop(item):
                return
            yield item
        if not url:
            return
    if notes is not None:
        notes.append(f"There were more {what} than this job reads ({limit} pages). The oldest were left out, so numbers that use them may be off.")


def number_from(url):
    return int(url.rstrip("/").rsplit("/", 1)[1])


def fetch(repo, token, now):
    since = (now - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff = now - timedelta(days=LOOKBACK_DAYS)
    notes = []
    data = {}
    data["issues"] = [{
        "number": i["number"], "is_pr": "pull_request" in i, "title": i.get("title"),
        "author": (i.get("user") or {}).get("login"), "author_type": (i.get("user") or {}).get("type"),
        "labels": [l["name"] for l in i.get("labels", [])],
        "created_at": i.get("created_at"), "updated_at": i.get("updated_at"), "closed_at": i.get("closed_at"),
    } for i in pages(f"/repos/{repo}/issues", token, {"state": "all", "since": since, "sort": "created", "direction": "desc", "per_page": 100},
        notes=notes, what="issues")]
    data["pulls"] = [{
        "number": p["number"], "title": p.get("title"), "body": p.get("body"),
        "head_ref": (p.get("head") or {}).get("ref"), "author": (p.get("user") or {}).get("login"),
        "created_at": p.get("created_at"), "merged_at": p.get("merged_at"),
        "merge_commit_sha": p.get("merge_commit_sha"),
    # Newest change first, not newest opened first: a pull request opened long
    # ago and merged this week changed this week, so it is still read.
    } for p in pages(f"/repos/{repo}/pulls", token,
                     {"state": "all", "sort": "updated", "direction": "desc", "per_page": 100},
                     stop=lambda p: (parse_ts(p.get("updated_at")) or now) < cutoff,
                     notes=notes, what="pull requests")]

    def comment(c, url_key):
        return {"number": number_from(c[url_key]), "author": (c.get("user") or {}).get("login"),
                "body": c.get("body"), "created_at": c.get("created_at")}
    data["comments"] = [comment(c, "issue_url") for c in pages(
        f"/repos/{repo}/issues/comments", token,
        {"since": since, "sort": "created", "direction": "desc", "per_page": 100}, notes=notes, what="comments")]
    data["review_comments"] = [comment(c, "pull_request_url") for c in pages(
        f"/repos/{repo}/pulls/comments", token,
        {"since": since, "sort": "created", "direction": "desc", "per_page": 100}, notes=notes, what="code comments")]

    # Commits, only for merged pull requests that have a "ready" verdict: the
    # first reviewer's, or a second reviewer's (#269). Both first-look numbers
    # ask "was there a fix after that READY?", so both need the commits. Without
    # the second half, a second reviewer's READY on a pull request the first
    # reviewer never passed would always look as if it needed no fix.
    start = now - timedelta(days=max(WINDOWS))
    ready = {c["number"] for c in data["comments"]
             if c["author"] in VERDICT_AUTHORS
             and (verdict_kind(c["body"]) == "ready" or second_verdict_kind(c["body"]) == "ready")}
    wanted = sorted(p["number"] for p in data["pulls"]
                    if p["number"] in ready and in_window(p.get("merged_at"), start, now))
    data["pr_commits"] = {n: [{
        "date": ((c.get("commit") or {}).get("committer") or {}).get("date"),
        "is_merge": len(c.get("parents") or []) > 1,
    } for c in pages(f"/repos/{repo}/pulls/{n}/commits", token, {"per_page": 100})]
        for n in wanted}

    main_since = (now - timedelta(days=max(WINDOWS) + REVERT_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    data["main_commits"] = [{
        "sha": c["sha"], "message": (c.get("commit") or {}).get("message"),
        "date": ((c.get("commit") or {}).get("committer") or {}).get("date"),
    } for c in pages(f"/repos/{repo}/commits", token, {"since": main_since, "per_page": 100},
                     notes=notes, what="commits on main")]

    try:
        get(f"/repos/{repo}/labels/{LIVE_FAILED_LABEL}", token)
        data["live_label_exists"] = True
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        data["live_label_exists"] = False

    # Runs, one week at a time: GitHub returns at most 1000 runs per search.
    data["runs"] = []
    workflows, _ = get(f"/repos/{repo}/actions/workflows", token, {"per_page": 100})
    for wf in workflows["workflows"]:
        if not FACTORY_WORKFLOW.match(wf.get("path") or ""):
            continue
        seen = set()
        for week in range(max(WINDOWS) // 7):
            hi = now - timedelta(days=7 * week)
            lo = hi - timedelta(days=7)
            span = f"{lo:%Y-%m-%dT%H:%M:%SZ}..{hi:%Y-%m-%dT%H:%M:%SZ}"
            body, _ = get(f"/repos/{repo}/actions/workflows/{wf['id']}/runs", token,
                          {"created": span, "per_page": 1})
            if body.get("total_count", 0) > 1000:
                notes.append(f"{md_cell(wf['name'])} had more than 1000 runs in one week; only the newest 1000 of that week are counted.")
            for r in pages(f"/repos/{repo}/actions/workflows/{wf['id']}/runs", token,
                           {"created": span, "per_page": 100}, key="workflow_runs", limit=10):
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                data["runs"].append({
                    "workflow": wf["name"], "status": r.get("status"), "conclusion": r.get("conclusion"),
                    "created_at": r.get("created_at"), "run_started_at": r.get("run_started_at"),
                    "updated_at": r.get("updated_at"),
                })
    # Fail soft: if GitHub refuses these reads (the hourly request allowance),
    # the rest of the scorecard is still posted, with a note.
    try:
        a = actions_jobs(repo, token, now)
        data["actions"] = a
        notes += a["notes"]
        if a["runs_read"] < a["runs_total"]:
            notes.append(f"Jobs were read for the newest {a['runs_read']} of this month's {a['runs_total']} finished runs "
                         f"(stopped because {a['stopped']}), so the month's Actions minutes are an estimate.")
    except MinutesUnavailable as e:
        data["actions"] = None
        notes.append(f"The Actions minutes table is left out this week: {e}.")
    except READ_ERRORS as e:
        data["actions"] = None
        why = f"GitHub answered {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__
        notes.append(f"The Actions minutes table is left out this week: listing the runs failed ({why}).")
    return data, notes


class MinutesUnavailable(Exception):
    """This week the month's Actions minutes cannot be given honestly."""


def reserve_reached():
    left = RATE["remaining"]
    return left is not None and left <= RESERVE_REQUESTS


def actions_jobs(repo, token, now):
    """The jobs of this month's finished runs, re-runs included, for actions_month().

    Returns {"jobs", "runs_read", "runs_total", "stopped"}: runs_read is less
    than runs_total when the reading stopped early, and "stopped" says why.
    Raises MinutesUnavailable when the reserve of API requests is reached while
    listing runs, or when too few runs were read to estimate from.
    """
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    # GitHub returns at most 1000 runs for one search, so read a day at a time and
    # split any window that holds more than that in half until each part fits.
    runs, seen, notes = [], set(), []

    def list_runs(lo, hi):
        if reserve_reached():
            raise MinutesUnavailable(f"only {RATE['remaining']} API requests were left this hour, and they are kept for posting the scorecard")
        span = f"{lo:%Y-%m-%dT%H:%M:%SZ}..{hi - timedelta(seconds=1):%Y-%m-%dT%H:%M:%SZ}"
        body, _ = get(f"/repos/{repo}/actions/runs", token, {"created": span, "per_page": 1})
        if body.get("total_count", 0) > 1000:
            if hi - lo > timedelta(minutes=10):
                mid = lo + (hi - lo) / 2
                list_runs(lo, mid)
                list_runs(mid, hi)
                return
            notes.append(f"More than 1000 workflow runs between {lo:%Y-%m-%d %H:%M} and {hi:%H:%M} UTC; only the newest 1000 of them are in the minutes.")
        for r in pages(f"/repos/{repo}/actions/runs", token, {"created": span, "per_page": 100},
                       key="workflow_runs", limit=10):
            if r["id"] in seen or r.get("conclusion") == "skipped":  # a skipped run ran nothing
                continue
            if r.get("status") != "completed":  # still going: counted next week
                continue
            if (r.get("path") or "").startswith("dynamic/dependabot"):  # not billed by GitHub
                continue
            seen.add(r["id"])
            runs.append(r)

    day = start
    while day <= now:
        list_runs(day, day + timedelta(days=1))
        day += timedelta(days=1)
    total = len(runs)
    runs.sort(key=lambda r: r.get("created_at") or "", reverse=True)  # newest first
    jobs, n_read, failures, stopped = [], 0, 0, None
    deadline = time.monotonic() + JOB_READ_SECONDS
    for r in runs[:MAX_BILLED_RUNS]:
        if reserve_reached():
            stopped = f"{RESERVE_REQUESTS} of the hour's API requests were left"
            break
        if time.monotonic() > deadline:
            stopped = f"the {JOB_READ_SECONDS // 60}-minute limit was reached"
            break
        try:
            got = list(pages(f"/repos/{repo}/actions/runs/{r['id']}/jobs", token,
                             {"filter": "all", "per_page": 100}, key="jobs", limit=5))
        except READ_ERRORS as e:
            failures += 1
            if failures >= MAX_READ_FAILURES:
                stopped = f"{failures} reads in a row failed ({type(e).__name__})"
                break
            continue  # skip this run; the month is estimated from the rest
        failures = 0
        jobs += [{"id": j.get("id"), "run": r["id"], "name": j.get("name"), "workflow": r.get("name"),
                  "conclusion": j.get("conclusion"), "started_at": j.get("started_at"),
                  "completed_at": j.get("completed_at"), "labels": j.get("labels") or [],
                  "runner": j.get("runner_name")} for j in got]
        n_read += 1
    if n_read < total and stopped is None:
        stopped = f"at most {MAX_BILLED_RUNS} runs are read"
    if n_read < total and n_read < MIN_SAMPLE_RUNS and n_read < total / 2:
        raise MinutesUnavailable(f"only {n_read} of this month's {total} runs could be read ({stopped}), too few to estimate from")
    return {"jobs": jobs, "runs_read": n_read, "runs_total": total, "stopped": stopped, "notes": notes}


def main():
    # Two helpers for the workflow. They read JSON on standard input and use no network.
    if sys.argv[1:2] == ["pick-issue"]:
        issue = pick_issue(json.load(sys.stdin))
        if issue:
            print(int(issue["number"]), "open" if issue.get("state") == "open" else "closed")
        return
    if sys.argv[1:2] == ["pick-comment"]:
        if len(sys.argv) != 3 or not re.fullmatch(r"\d{4}-W\d{2}", sys.argv[2]):
            sys.exit("usage: factory_scorecard.py pick-comment 2026-W01 < comments.json")
        found = pick_comment(json.load(sys.stdin), sys.argv[2])
        if found:
            print(int(found["id"]))
        return
    repo = os.environ.get("GH_REPO") or os.environ.get("GITHUB_REPOSITORY")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        sys.exit("Set GH_REPO (owner/name) and GH_TOKEN.")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    data, notes = fetch(repo, token, now)
    week, month = (compute(data, now, d) for d in WINDOWS)
    a = data.get("actions")
    actions = actions_month(a["jobs"], now, a["runs_read"], a["runs_total"]) if a else None
    sys.stdout.write(render(week, month, now, notes, actions=actions))


if __name__ == "__main__":
    main()
