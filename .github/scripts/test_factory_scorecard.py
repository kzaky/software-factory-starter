"""Tests for the pure calculations in factory_scorecard.py. No network.

Run: python -m pytest .github/scripts/test_factory_scorecard.py -q -p no:cacheprovider
"""
import importlib.util
import json
import pathlib
import pytest
import subprocess
import sys
from datetime import datetime, timedelta, timezone

_spec = importlib.util.spec_from_file_location(
    "factory_scorecard", pathlib.Path(__file__).with_name("factory_scorecard.py"))
sc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sc)

NOW = datetime(2026, 3, 30, 12, 0, tzinfo=timezone.utc)
READY = "## Factory review\n**Verdict**: READY FOR OWNER\n"
CHANGES = "## Factory review (second pass)\n**Verdict**: CHANGES NEEDED (item 1)\n"


def ts(day, hour=0, minute=0):
    return f"2026-03-{day:02d}T{hour:02d}:{minute:02d}:00Z"


# ── medians and times ──

def test_median_of_nothing_is_none():
    assert sc.median([]) is None
    assert sc.median([None, None]) is None


def test_median_of_one():
    assert sc.median([7]) == 7


def test_median_of_an_even_count_is_the_middle_two_averaged():
    assert sc.median([10, 2, 4, 8]) == 6
    assert sc.median([1, 2]) == 1.5


def test_median_of_an_odd_count_and_dropped_blanks():
    assert sc.median([9, None, 1, 5]) == 5


def test_missing_or_broken_timestamps_give_none_not_a_crash():
    assert sc.parse_ts(None) is None
    assert sc.parse_ts("") is None
    assert sc.parse_ts("yesterday") is None
    assert sc.parse_ts(12345) is None
    assert sc.seconds_between(None, ts(1)) is None
    assert sc.seconds_between(ts(1), None) is None
    assert sc.seconds_between(ts(2), ts(1)) is None  # end before start
    assert sc.seconds_between(ts(1), ts(1, 0, 5)) == 300
    assert sc.in_window(None, NOW, NOW) is False


def test_durations_read_in_plain_units():
    assert sc.fmt_duration(None) == "no data"
    assert sc.fmt_duration(45) == "45 sec"
    assert sc.fmt_duration(13 * 60) == "13 min"
    assert sc.fmt_duration(5 * 3600) == "5.0 h"
    assert sc.fmt_duration(3 * 86400) == "3.0 days"
    assert sc.fmt_median([]) == "no data (n=0)"
    assert sc.fmt_median([None, 600]) == "10 min (n=1)"
    assert sc.fmt_count([]) == "no data"
    assert sc.fmt_count([1, 1, 0]) == "1"
    assert sc.fmt_count([0, 1]) == "0.5"
    assert sc.pct(0, 0) == "no data"
    assert sc.pct(1, 3) == "33%"


# ── reading comments and pull requests ──

def test_verdicts():
    assert sc.verdict_kind(READY) == "ready"
    assert sc.verdict_kind(CHANGES) == "changes"
    assert sc.verdict_kind("## Factory review\n**Verdict**: NOT SAFE") == "changes"
    assert sc.verdict_kind("## Factory review\nno verdict line") is None
    assert sc.verdict_kind("I read this:\n" + READY) is None  # a quote, not a verdict
    assert sc.verdict_kind(None) is None


def test_plan_comments():
    assert sc.is_plan("## Plan\n**What will change**")
    assert not sc.is_plan("The ## Plan is above")
    assert not sc.is_plan("## Planning notes")
    assert not sc.is_plan(None)


def test_only_the_factorys_own_plan_counts():
    data = fixture()
    data["comments"].insert(0, {"number": 4, "author": "robin", "body": "## Plan\nmine", "created_at": ts(27, 1)})
    w = sc.compute(data, NOW, 7)
    assert len(w["request_to_plan"]) == 2          # issue 4 still has no plan
    data["comments"].append({"number": 4, "author": "github-actions[bot]", "body": "## Plan\nx", "created_at": ts(27, 2)})
    assert len(sc.compute(data, NOW, 7)["request_to_plan"]) == 3


def test_linked_issues():
    assert sc.linked_issues({"body": "Closes #12\nfixes #7 and Resolves: #9", "head_ref": "x"}) == [7, 9, 12]
    assert sc.linked_issues({"body": None, "head_ref": "factory/64-job-health"}) == [64]
    assert sc.linked_issues({"body": "see #3", "head_ref": None}) == []


def test_reverts_by_pull_request_and_by_commit():
    pr = {"number": 5, "merged_at": ts(20), "merge_commit_sha": "abc123"}
    by_pr = [pr, {"number": 6, "title": 'Revert "x"', "body": "Reverts o/r#5", "merged_at": ts(22)}]
    assert sc.reverted_at(pr, by_pr, []) == sc.parse_ts(ts(22))
    unmerged = [pr, {"number": 6, "title": 'Revert "x"', "body": "Reverts o/r#5", "merged_at": None}]
    assert sc.reverted_at(pr, unmerged, []) is None
    other = [pr, {"number": 6, "title": 'Revert "x"', "body": "Reverts o/r#55", "merged_at": ts(22)}]
    assert sc.reverted_at(pr, other, []) is None
    commits = [{"message": "Revert\n\nThis reverts commit abc123.", "date": ts(21)}]
    assert sc.reverted_at(pr, [pr], commits) == sc.parse_ts(ts(21))
    assert sc.reverted_at({"number": 9, "merged_at": None}, by_pr, commits) is None


# ── the whole scorecard on a small made-up repository ──

def fixture():
    def issue(n, author, day, labels=(), title="t", is_pr=False, kind="User"):
        return {"number": n, "is_pr": is_pr, "title": title, "author": author, "author_type": kind,
                "labels": list(labels), "created_at": ts(day), "updated_at": ts(day), "closed_at": None}

    def c(n, author, body, day, hour=0, minute=0):
        return {"number": n, "author": author, "body": body, "created_at": ts(day, hour, minute)}

    return {
        "issues": [
            issue(1, "robin", 25, ["request"]),
            issue(2, "kzaky", 26, ["queue"]),
            issue(3, "kzaky", 10, ["bug"]),               # only in the 28-day window
            issue(4, "robin", 27, ["request"]),            # no plan yet
            issue(5, "github-actions[bot]", 27, title="Factory scorecard", kind="Bot"),
            issue(6, "dependabot[bot]", 27, kind="Bot"),  # a bot's issue is not a request
            issue(10, "kzaky", 26, is_pr=True),           # a pull request is not a request
        ],
        "pulls": [
            {"number": 10, "title": "a", "body": "Closes #1", "head_ref": "factory/1-a", "author": "claude",
             "created_at": ts(25, 2), "merged_at": ts(25, 3), "merge_commit_sha": "s10"},
            {"number": 11, "title": "b", "body": "Closes #2", "head_ref": "factory/2-b", "author": "claude",
             "created_at": ts(26, 1), "merged_at": ts(26, 5), "merge_commit_sha": "s11"},
            {"number": 12, "title": "c", "body": "Closes #3", "head_ref": "fix/c", "author": "kzaky",
             "created_at": ts(10, 6), "merged_at": ts(11, 6), "merge_commit_sha": "s12"},
            {"number": 13, "title": "d", "body": "no issue", "head_ref": "chore/d", "author": "kzaky",
             "created_at": ts(27), "merged_at": None, "merge_commit_sha": None},
            {"number": 14, "title": 'Revert "c"', "body": "Reverts o/r#12", "head_ref": "revert-12",
             "author": "kzaky", "created_at": ts(12), "merged_at": ts(12, 1), "merge_commit_sha": "s14"},
        ],
        "comments": [
            c(1, "claude[bot]", "## Plan\n...", 25, 0, 10),          # 10 min after the request
            c(2, "claude[bot]", "## Plan\n...", 26, 0, 30),          # 30 min
            c(3, "claude[bot]", "## Plan\n...", 10, 5),              # 5 h
            c(10, "claude[bot]", READY, 25, 2, 10),                  # held
            c(11, "claude[bot]", READY, 26, 1, 10),                  # then changes needed
            c(11, "kzaky", "@claude fix item 1", 26, 2),
            c(11, "kzaky", "thanks", 26, 2, 30),
            c(11, "claude[bot]", CHANGES, 26, 3),
            c(11, "robin", READY, 26, 4),                             # not a reviewer: ignored
            c(12, "claude[bot]", READY, 10, 7),                      # reverted later
            c(13, "claude[bot]", READY, 27, 1),                      # a commit came after
        ],
        "review_comments": [{"number": 11, "author": "kzaky", "body": "this line", "created_at": ts(26, 2)}],
        "pr_commits": {
            10: [{"date": ts(25, 1), "is_merge": False}, {"date": ts(25, 2, 30), "is_merge": True}],
            13: [{"date": ts(27, 2), "is_merge": False}],
        },
        "main_commits": [],
        "live_label_exists": False,
        "runs": [
            {"workflow": "Factory: second review", "status": "completed", "conclusion": "success",
             "created_at": ts(26), "run_started_at": ts(26), "updated_at": ts(26, 0, 6)},
            {"workflow": "Factory: second review", "status": "completed", "conclusion": "skipped",
             "created_at": ts(26), "run_started_at": ts(26), "updated_at": ts(26)},
            {"workflow": "Factory: second review", "status": "in_progress", "conclusion": None,
             "created_at": ts(27), "run_started_at": ts(27), "updated_at": None},
            {"workflow": "Factory: plan a request", "status": "completed", "conclusion": "failure",
             "created_at": ts(5), "run_started_at": None, "updated_at": ts(5, 0, 4)},
        ],
    }


def test_week():
    w = sc.compute(fixture(), NOW, 7)
    assert w["filed"] == {"robin": {"request or bug": 2}, "kzaky": {"queue item": 1}}
    assert sorted(w["request_to_plan"]) == [600, 1800]
    assert w["issues_in_window"] == 3
    assert sorted(w["plan_to_pr"]) == [30 * 60, 110 * 60]
    assert w["prs_opened"] == 3 and w["prs_merged"] == 2
    assert sorted(w["pr_to_merge"]) == [3600, 4 * 3600]
    assert w["merge_to_live"] is None                     # nobody has posted "Live and verified"
    assert w["first_look"] == (1, 2)                      # 10 held; 11 did not; 13 is still open
    assert w["rounds_to_ready"] == {"0": 2, "1": 0, "2+": 0, "never": 0} and w["reviewed_merged"] == 2
    assert sorted(w["touches"]) == [0, 3] and sorted(w["fix_requests"]) == [0, 1]
    assert w["reverts"] == (0, 2)
    assert w["live_check_failed"] is None
    assert w["runs"] == {"Factory: second review": {"ran": 2, "skipped": 1, "seconds": 360.0}}


def test_month_sees_the_older_work_and_the_revert():
    m = sc.compute(fixture(), NOW, 28)
    assert m["filed"]["kzaky"] == {"queue item": 1, "request or bug": 1}
    assert sorted(m["request_to_plan"]) == [600, 1800, 5 * 3600]
    assert m["prs_merged"] == 4
    assert m["first_look"] == (2, 3)                      # 14 was merged with no review at all
    assert m["reverts"] == (1, 4)
    assert m["runs"]["Factory: plan a request"] == {"ran": 1, "skipped": 0, "seconds": 0.0}


# What .github/scripts/live_check_report.mjs posts after a good deploy.
LIVE_OK = "<!-- live-check:abc1234:5 -->\n### Live and verified\n\nPull request #5 is deployed."


def test_live_numbers_appear_once_they_exist():
    data = fixture()
    data["comments"].append({"number": 1, "author": "github-actions[bot]",
                             "body": LIVE_OK, "created_at": ts(25, 3, 12)})
    data["live_label_exists"] = True
    data["issues"][1]["labels"].append("live-check-failed")
    w = sc.compute(data, NOW, 7)
    assert w["merge_to_live"] == [12 * 60]
    assert w["live_check_failed"] == 1


def test_talking_about_the_live_check_is_not_a_live_check():
    data = fixture()
    week = sc.render(sc.compute(data, NOW, 7), sc.compute(data, NOW, 28), NOW)
    # Last week's scorecard, posted as a comment, names the phrase. So does a person.
    data["comments"].append({"number": 5, "author": "github-actions[bot]", "body": week, "created_at": ts(25, 4)})
    data["comments"].append({"number": 1, "author": "kzaky",
                             "body": 'when will "Live and verified" exist?', "created_at": ts(25, 4)})
    assert sc.compute(data, NOW, 7)["merge_to_live"] is None
    assert not sc.is_live_comment({"author": "github-actions[bot]", "body": None})


def test_only_the_live_checks_own_comment_counts():
    bot = "github-actions[bot]"
    assert sc.is_live_comment({"author": bot, "body": LIVE_OK})
    # The same text from anyone else is not the check.
    assert not sc.is_live_comment({"author": "kzaky", "body": LIVE_OK})
    assert not sc.is_live_comment({"author": "claude[bot]", "body": LIVE_OK})
    # No hidden marker, or the marker not at the start: not the check.
    assert not sc.is_live_comment({"author": bot, "body": "### Live and verified\nhealth ok"})
    assert not sc.is_live_comment({"author": bot, "body": "see\n" + LIVE_OK})
    # The old loose shapes no longer count.
    assert not sc.is_live_comment({"author": bot, "body": "**Live and verified**: health ok"})
    assert not sc.is_live_comment({"author": bot, "body": "<!-- live-check:a:5 -->\n## Live and verified"})
    # A failed check carries the marker but another heading.
    failed = "<!-- live-check:abc1234:5 -->\n### Live check failed\n\nLive and verified it is not."
    assert not sc.is_live_comment({"author": bot, "body": failed})
    deploy_failed = "<!-- live-check:abc1234:5 -->\n### Not live: the deploy failed"
    assert not sc.is_live_comment({"author": bot, "body": deploy_failed})


def test_a_read_that_hits_the_page_limit_says_so(monkeypatch):
    monkeypatch.setattr(sc, "get", lambda url, token, params=None: ([1, 2], "next-page"))
    notes = []
    assert list(sc.pages("/x", "t", limit=3, notes=notes, what="comments")) == [1, 2] * 3
    assert len(notes) == 1 and "more comments" in notes[0]
    monkeypatch.setattr(sc, "get", lambda url, token, params=None: ([1], None))
    notes = []
    assert list(sc.pages("/x", "t", notes=notes)) == [1] and notes == []


def test_an_empty_repository_still_makes_a_scorecard():
    empty = {"issues": [], "pulls": [], "comments": []}
    w, m = sc.compute(empty, NOW, 7), sc.compute(empty, NOW, 28)
    text = sc.render(w, m, NOW)
    assert "no data (n=0)" in text and "0 of 0 (no data)" in text
    assert text.count("not measured yet") >= 4


def test_the_scorecard_explains_every_number_and_names_no_titles():
    data = fixture()
    data["issues"][0]["title"] = "SECRET CLIENT NAME"
    data["comments"][0]["body"] = "## Plan\nSECRET CLIENT NAME"
    text = sc.render(sc.compute(data, NOW, 7), sc.compute(data, NOW, 28), NOW, notes=["a note"])
    assert "SECRET" not in text
    assert text.count("How it is computed:") == 12
    assert "| `robin` | 2 (2 request or bug) | 2 (2 request or bug) |" in text
    assert "| Request to plan | 20 min (n=2) | 30 min (n=3) |" in text
    assert "1 of 2 (50%)" in text and "2 of 3 (67%)" in text
    assert "Note: a note" in text
    assert chr(0x2014) not in text  # house style: no em dashes
    assert "@" not in text          # nothing in the issue can call Claude or anyone else


# ── first look, said honestly ──

def _pr(n, opened, merged):
    return {"number": n, "title": "t", "body": "", "head_ref": "b", "author": "claude",
            "created_at": opened, "merged_at": merged, "merge_commit_sha": f"s{n}"}


def _v(n, body, day, hour):
    return {"number": n, "author": "claude[bot]", "body": body, "created_at": ts(day, hour)}


def test_first_look_counts_only_first_verdicts_on_merged_pull_requests():
    data = {
        "issues": [],
        "pulls": [
            _pr(1, ts(24), ts(24, 9)),    # READY first, nothing after: held
            _pr(2, ts(24), ts(24, 9)),    # READY first, then a fix commit before the merge: did not hold
            _pr(3, ts(24), ts(24, 9)),    # READY first, then only a merge of main: held
            _pr(4, ts(24), ts(24, 9)),    # CHANGES, then READY: not a first-look READY at all
            _pr(5, ts(24), ts(24, 9)),    # CHANGES, CHANGES, CHANGES, then READY
            _pr(6, ts(24), ts(24, 9)),    # merged on a CHANGES verdict
            _pr(7, ts(29, 11), None),     # READY minutes ago and still open: not counted yet
            _pr(8, ts(24), ts(24, 9)),    # READY first; a commit dated after the merge is not a fix before it
        ],
        "comments": [
            _v(1, READY, 24, 1),
            _v(2, READY, 24, 1), _v(2, READY, 24, 3),
            _v(3, READY, 24, 1),
            _v(4, CHANGES, 24, 1), _v(4, READY, 24, 2),
            _v(5, CHANGES, 24, 1), _v(5, CHANGES, 24, 2), _v(5, CHANGES, 24, 3), _v(5, READY, 24, 4),
            _v(6, CHANGES, 24, 1),
            _v(7, READY, 29, 11),
            _v(8, READY, 24, 1), _v(8, CHANGES, 24, 10),   # a review after the merge is ignored
        ],
        "pr_commits": {
            1: [{"date": ts(24, 0, 30), "is_merge": False}],
            2: [{"date": ts(24, 2), "is_merge": False}],
            3: [{"date": ts(24, 2), "is_merge": True}],
            4: [{"date": ts(24, 1, 30), "is_merge": False}],
            8: [{"date": ts(24, 12), "is_merge": False}],
        },
    }
    w = sc.compute(data, NOW, 7)
    assert w["first_look"] == (3, 4)              # 1, 3 and 8 held; 2 did not; 4, 5, 6, 7 are not in it
    assert w["rounds_to_ready"] == {"0": 4, "1": 1, "2+": 1, "never": 1}
    assert w["reviewed_merged"] == 7
    text = sc.render(w, sc.compute(data, NOW, 28), NOW)
    assert "| First review said READY, and no fix was needed before the merge | 3 of 4 (75%) |" in text
    assert "| Ready after 2 or more rounds | 1 | 1 |" in text
    assert "only pull requests merged in the period are counted" in text


# ── the issue and the weekly comment ──

BOT = {"login": "github-actions[bot]"}
MARK = "<!-- factory-scorecard-issue -->\nnumbers"


def test_live_check_failed_counts_issues_and_pull_requests():
    data = fixture()
    data["live_label_exists"] = True
    data["issues"][1]["labels"].append("live-check-failed")
    data["issues"][-1]["labels"].append("live-check-failed")   # issue 10 is a pull request
    assert sc.compute(data, NOW, 7)["live_check_failed"] == 2


class _Err(sc.urllib.error.HTTPError):
    def __init__(self, code, headers=None):
        super().__init__("u", code, "x", headers or {}, None)


def _flaky(monkeypatch, errors):
    calls, sleeps = [], []

    class Resp:
        headers = {}
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, *a): return b"[1]"
    def fake_open(req, timeout=0):
        calls.append(1)
        if errors and len(calls) <= len(errors):
            raise errors[len(calls) - 1]
        return Resp()
    monkeypatch.setattr(sc.urllib.request, "urlopen", fake_open)
    monkeypatch.setattr(sc.time, "sleep", sleeps.append)
    monkeypatch.setitem(sc.WAIT_BUDGET, "left", 120)
    return calls, sleeps


def test_a_rate_limit_is_retried_with_backoff(monkeypatch):
    calls, sleeps = _flaky(monkeypatch, [_Err(429), _Err(403, {"X-RateLimit-Remaining": "0"})])
    assert sc.get("/x", "t")[0] == [1]
    assert len(calls) == 3
    assert sleeps == [sc.BACKOFF_SECONDS, sc.BACKOFF_SECONDS * 2]


def test_retry_after_is_honoured_but_capped(monkeypatch):
    _, sleeps = _flaky(monkeypatch, [_Err(429, {"Retry-After": "30"}), _Err(429, {"Retry-After": "99999"})])
    monkeypatch.setitem(sc.WAIT_BUDGET, "left", 1000)
    sc.get("/x", "t")
    assert sleeps == [30, sc.MAX_WAIT_SECONDS]


def test_the_whole_run_shares_one_waiting_budget(monkeypatch):
    calls, sleeps = _flaky(monkeypatch, [_Err(429, {"Retry-After": "100"})])
    sc.get("/x", "t")  # waits 100, leaves 20
    assert sleeps == [100] and sc.WAIT_BUDGET["left"] == 20
    monkeypatch.setattr(sc.urllib.request, "urlopen", lambda r, timeout=0: (_ for _ in ()).throw(_Err(429, {"Retry-After": "30"})))
    with pytest.raises(sc.urllib.error.HTTPError):
        sc.get("/x", "t")
    assert sleeps == [100]  # 30 > 20 left: no wait, raised at once


def test_a_plain_forbidden_or_a_missing_page_is_not_retried(monkeypatch):
    for code in (403, 404):
        calls, sleeps = _flaky(monkeypatch, [_Err(code)])
        with pytest.raises(sc.urllib.error.HTTPError):
            sc.get("/x", "t")
        assert len(calls) == 1 and sleeps == []


def test_it_gives_up_after_the_last_retry(monkeypatch):
    calls, _ = _flaky(monkeypatch, [_Err(429)] * 10)
    with pytest.raises(sc.urllib.error.HTTPError):
        sc.get("/x", "t")
    assert len(calls) == sc.RETRIES + 1


def test_the_workflow_is_pinned_and_keeps_the_token_to_two_steps():
    text = pathlib.Path(__file__).parent.joinpath("..", "workflows", "factory-scorecard.yml").read_text()
    assert "ref: ${{ github.event.repository.default_branch }}" in text
    assert "persist-credentials: false" in text
    head, steps = text.split("    steps:", 1)
    assert "GH_TOKEN" not in head
    assert steps.count("GH_TOKEN: ${{ github.token }}") == 2


def test_only_the_bots_own_marked_issue_is_ever_picked():
    theirs = {"number": 3, "state": "open", "title": "Factory scorecard", "body": MARK, "user": {"login": "robin"}}
    unmarked = {"number": 4, "state": "open", "title": "Factory scorecard", "body": "numbers", "user": BOT}
    a_pr = {"number": 5, "state": "open", "body": MARK, "user": BOT, "pull_request": {}}
    assert sc.pick_issue([theirs, unmarked, a_pr]) is None
    closed = {"number": 6, "state": "closed", "body": MARK, "user": BOT}
    assert sc.pick_issue([theirs, closed])["number"] == 6      # closed: the workflow reopens it
    opened = {"number": 9, "state": "open", "body": MARK, "user": BOT}
    assert sc.pick_issue([closed, opened, theirs])["number"] == 9  # an open one wins
    assert sc.pick_issue([]) is None
    assert sc.pick_issue([{"number": 1, "state": "open", "body": None, "user": None}]) is None


def test_one_comment_a_week_is_updated_in_place():
    this = {"id": 11, "user": BOT, "body": "<!-- factory-scorecard-week 2026-W14 -->\n## Factory scorecard"}
    last = {"id": 10, "user": BOT, "body": "<!-- factory-scorecard-week 2026-W13 -->\n## Factory scorecard"}
    faked = {"id": 12, "user": {"login": "robin"}, "body": this["body"]}
    quoted = {"id": 13, "user": BOT, "body": "see <!-- factory-scorecard-week 2026-W14 -->"}
    assert sc.pick_comment([last, faked, quoted, this], "2026-W14")["id"] == 11
    assert sc.pick_comment([last, faked, quoted], "2026-W14") is None   # a new week: a new comment
    assert sc.pick_comment([], "2026-W14") is None


def test_the_helpers_the_workflow_calls():
    script = str(pathlib.Path(__file__).with_name("factory_scorecard.py"))

    def run(args, payload):
        return subprocess.run([sys.executable, script] + args, input=json.dumps(payload),
                              capture_output=True, text=True)
    issues = [{"number": 6, "state": "closed", "body": MARK, "user": BOT}]
    assert run(["pick-issue"], issues).stdout.strip() == "6 closed"
    assert run(["pick-issue"], []).stdout == ""
    comments = [{"id": 11, "user": BOT, "body": "<!-- factory-scorecard-week 2026-W14 -->\nx"}]
    assert run(["pick-comment", "2026-W14"], comments).stdout.strip() == "11"
    assert run(["pick-comment", "2026-W15"], comments).stdout == ""
    assert run(["pick-comment", "$(id)"], comments).returncode != 0


# ── text from GitHub in a table ──

def test_a_workflow_name_cannot_break_the_table_or_call_anyone():
    nasty = "Factory | x\n| [a](http://evil) `c` @claude <b> ![i](u)"
    cell = sc.md_cell(nasty)
    assert "\n" not in cell and "@" not in cell
    assert not any(ch in cell.replace("\\|", "").replace("\\[", "").replace("\\]", "").replace("\\`", "")
                   .replace("\\<", "").replace("\\>", "").replace("\\!", "") for ch in "|[]`<>!")
    assert sc.md_cell("Factory: second review") == "Factory: second review"
    assert sc.md_login("kzaky") == "kzaky" and sc.md_login("x`|\n@y") == "xy"
    data = fixture()
    data["runs"][0]["workflow"] = nasty
    text = sc.render(sc.compute(data, NOW, 7), sc.compute(data, NOW, 28), NOW)
    row = [line for line in text.splitlines() if line.startswith("| Factory \\| x")]
    assert len(row) == 1 and row[0].replace("\\|", "").count("|") == 6   # still five cells


# ── reading GitHub (with a fake) ──

def test_an_old_pull_request_merged_this_week_is_still_read(monkeypatch):
    old = {"number": 1, "title": "t", "body": "", "head": {"ref": "b"}, "user": {"login": "kzaky"},
           "created_at": "2025-06-01T00:00:00Z", "updated_at": ts(28), "merged_at": ts(28),
           "merge_commit_sha": "s1"}
    stale = dict(old, number=2, updated_at="2025-06-02T00:00:00Z", merged_at="2025-06-02T00:00:00Z")
    seen = {}

    def fake_get(url, token, params=None):
        if url.endswith("/pulls"):
            seen["pulls"] = params
            return [old, stale], None
        if "/labels/" in url:
            return {}, None
        if url.endswith("/actions/workflows"):
            return {"workflows": []}, None
        if url.endswith("/actions/runs"):
            return {"workflow_runs": []}, None
        return [], None
    monkeypatch.setattr(sc, "get", fake_get)
    data, notes = sc.fetch("o/r", "t", NOW)
    assert seen["pulls"]["sort"] == "updated" and seen["pulls"]["direction"] == "desc"
    assert [p["number"] for p in data["pulls"]] == [1]            # read; the stale one ends the walk
    assert sc.compute(data, NOW, 7)["prs_merged"] == 1
    assert notes == []


# ── Actions minutes this month ──

def _job(start, seconds, conclusion="success", labels=("ubuntu-latest",), workflow="PR Check", **extra):
    a = datetime.fromisoformat(start.replace("Z", "+00:00"))
    end = (a + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ") if seconds is not None else None
    return dict({"workflow": workflow, "conclusion": conclusion, "started_at": start,
                 "completed_at": end, "labels": list(labels)}, **extra)


def _empty_scorecard(actions):
    empty = {"issues": [], "pulls": [], "comments": []}
    return sc.render(sc.compute(empty, NOW, 7), sc.compute(empty, NOW, 28), NOW, actions=actions)


def test_each_job_is_billed_in_whole_minutes_rounded_up():
    assert sc.billed_minutes(_job(ts(10), 1)) == 1
    assert sc.billed_minutes(_job(ts(10), 60)) == 1
    assert sc.billed_minutes(_job(ts(10), 61)) == 2
    assert sc.billed_minutes(_job(ts(10), 443)) == 8


def test_jobs_that_did_not_run_on_github_bill_nothing():
    assert sc.billed_minutes(_job(ts(10), 300, conclusion="skipped")) == 0
    assert sc.billed_minutes(_job(ts(10), None)) == 0                      # still running
    assert sc.billed_minutes(_job(ts(10), 300, labels=("self-hosted", "linux"))) == 0
    assert sc.billed_minutes({"conclusion": "success"}) == 0               # never started


def test_a_job_that_never_got_a_runner_bills_nothing():
    # What GitHub shows for a job it refused for lack of budget (seen on 2026-12-22):
    # start and end a few seconds apart, failure, and an empty runner name.
    assert sc.billed_minutes(_job(ts(22), 7, conclusion="failure", runner="")) == 0
    assert sc.billed_minutes(_job(ts(22), 7, conclusion="failure", runner=None)) == 0
    assert sc.billed_minutes(_job(ts(22), 7, runner="GitHub Actions 12")) == 1


def test_the_month_counts_only_this_months_jobs_and_prices_past_the_included_minutes():
    jobs = [_job(ts(2), 59 * 60, workflow="Deploy", run=i) for i in range(60)] + [  # 60 x 59 min = 3,540
        _job(ts(29), 90),                                        # 2 min, PR Check
        _job("2026-02-28T23:00:00Z", 3000),                     # last month: not counted
        _job(ts(15), 600, labels=("macos-latest",)),             # other runner: noted, not counted
    ]
    a = sc.actions_month(jobs, NOW)
    assert a["month"] == "2026-03"
    assert a["billed"] == 3542
    assert a["by_workflow"] == {"Deploy": 3540, "PR Check": 2}
    assert a["cost"] == round(542 * 0.006, 2)
    assert a["other_runners"] == 1
    assert a["projected"] == round(3542 * 31 / 29.5)            # 29.5 days into a 31-day month
    assert a["projected_cost"] == round((a["projected"] - 3000) * 0.006, 2)


def test_a_quiet_month_costs_nothing():
    a = sc.actions_month([_job(ts(3), 120)], NOW)
    assert a["billed"] == 2 and a["cost"] == 0 and a["projected_cost"] == 0


def test_no_projection_in_the_first_days_of_a_month():
    early = datetime(2026, 3, 1, 13, 0, tzinfo=timezone.utc)
    a = sc.actions_month([_job("2026-03-01T10:00:00Z", 600)], early)
    assert a["billed"] == 10 and a["projected"] is None and a["projected_cost"] is None
    assert "| At this month's pace, by month end | too early in the month to say | |" in _empty_scorecard(a)


def test_jobs_a_partial_re_run_lists_again_count_once():
    # "Re-run failed jobs": the jobs not re-run are listed again under attempt 2,
    # with new ids but the same name and times (seen on this repository's runs).
    first = _job(ts(3), 120, id=1, run=9, name="Frontend Type Check")
    again = dict(first, id=2)
    rerun = _job(ts(3, 1), 300, id=3, run=9, name="Tests")
    assert sc.actions_month([first, again, rerun], NOW)["billed"] == 2 + 5
    other_run = dict(first, id=4, run=10)                         # same name and time, other run: counts
    assert sc.actions_month([first, other_run], NOW)["billed"] == 4


def test_the_minutes_table_is_explained_and_safe():
    text = _empty_scorecard(sc.actions_month([_job(ts(3), 120, workflow="Evil | @someone\nname")], NOW))
    assert "### Actions minutes this month (2026-03)" in text
    assert "| Billed so far | 2 of 3,000 included | $0.00 |" in text
    assert text.count("How it is computed:") == 13
    assert "@" not in text and chr(0x2014) not in text
    assert "| no runs | 0 |" in _empty_scorecard(sc.actions_month([], NOW))


def test_an_estimated_month_says_about_everywhere():
    a = sc.actions_month([_job(ts(3), 120, run=i) for i in range(100)], NOW, runs_read=100, runs_total=400)
    assert a["billed"] == 200 and a["estimated"] == 800
    assert a["projected"] == round(800 * 31 / 29.5)
    text = _empty_scorecard(a)
    assert "| Billed so far, newest 100 of 400 runs | 200 | |" in text
    assert "about 800 of 3,000 included" in text
    assert f"| At this month's pace, by month end | about {a['projected']:,} | about $" in text


# ── reading the month's runs from GitHub ──

def _run(i, path=".github/workflows/pr-check.yml", status="completed", conclusion="success"):
    return {"id": i, "name": "PR Check", "status": status, "conclusion": conclusion, "path": path,
            "created_at": f"2026-03-05T{i % 24:02d}:{i // 24:02d}:00Z"}


def _jobs(run_id):
    return [{"id": run_id, "name": "Tests", "conclusion": "success", "started_at": ts(5, run_id % 24),
             "completed_at": ts(5, run_id % 24, 2), "labels": ["ubuntu-latest"], "runner_name": "GitHub Actions 1"}]


def _github(monkeypatch, runs, rate=None, fail=()):
    """A fake GitHub: `runs` all on the 5th. `rate(n)` gives the requests left after n
    job reads; job reads of the runs in `fail` time out."""
    state = {"asked": [], "spans": []}

    def fake_get(url, token, params=None):
        if url.endswith("/actions/workflows"):
            return {"workflows": []}, None
        if "/labels/" in url:
            return {}, None
        if url.endswith("/actions/runs"):
            if params["per_page"] == 1:
                return {"total_count": len(runs)}, None
            state["spans"].append(params["created"])
            return {"workflow_runs": runs if params["created"].startswith("2026-03-05") else []}, None
        if "/actions/runs/" in url:
            run_id = int(url.rsplit("/", 2)[-2])
            if run_id in fail:
                raise TimeoutError("timed out")
            state["asked"].append(run_id)
            if rate is not None:
                sc.RATE["remaining"] = rate(len(state["asked"]))
            return {"jobs": _jobs(run_id)}, None
        return [], None
    monkeypatch.setattr(sc, "get", fake_get)
    monkeypatch.setitem(sc.RATE, "remaining", None)
    return state


def test_the_month_reads_jobs_of_every_finished_run_including_re_runs(monkeypatch):
    runs = [_run(1), _run(2, conclusion="skipped"), _run(3, status="in_progress", conclusion=None),
            _run(4, path="dynamic/dependabot/dependabot-updates")]
    gh = _github(monkeypatch, runs)
    got = sc.actions_jobs("o/r", "t", NOW)
    assert gh["asked"] == [1]                    # skipped, still going and Dependabot runs are not read
    assert (got["runs_read"], got["runs_total"], got["notes"]) == (1, 1, [])
    assert [j["workflow"] for j in got["jobs"]] == ["PR Check"]
    # one day at a time, so GitHub's 1000-run search limit applies per day, not per month
    assert gh["spans"][0] == "2026-03-01T00:00:00Z..2026-03-01T23:59:59Z"
    assert gh["spans"][-1] == "2026-03-30T00:00:00Z..2026-03-30T23:59:59Z" and len(gh["spans"]) == 30


def test_a_window_with_more_than_1000_runs_is_split_until_each_part_fits(monkeypatch):
    # 1,500 runs on the 5th: 1,200 in the morning, 300 in the afternoon.
    day5 = datetime(2026, 3, 5, tzinfo=timezone.utc)
    created = [day5 + timedelta(hours=11 * i / 1200) for i in range(1200)] + \
              [day5 + timedelta(hours=13 + 10 * i / 300) for i in range(300)]

    def count(span):
        lo, hi = (datetime.fromisoformat(x.replace("Z", "+00:00")) for x in span.split(".."))
        return sum(lo <= c <= hi for c in created)
    listed = []

    def fake_get(url, token, params=None):
        if params["per_page"] == 1:
            return {"total_count": count(params["created"])}, None
        listed.append(params["created"])
        return {"workflow_runs": []}, None
    monkeypatch.setattr(sc, "get", fake_get)
    monkeypatch.setitem(sc.RATE, "remaining", None)
    got = sc.actions_jobs("o/r", "t", NOW)
    assert "2026-03-05T00:00:00Z..2026-03-05T23:59:59Z" not in listed   # too big: split
    assert all(count(span) <= 1000 for span in listed)
    assert sum(count(span) for span in listed) == 1500                  # every run read once
    assert got["notes"] == []


def test_job_reads_stop_at_the_reserve_and_the_month_is_estimated(monkeypatch):
    monkeypatch.setattr(sc, "MIN_SAMPLE_RUNS", 1)
    gh = _github(monkeypatch, [_run(i) for i in range(1, 11)], rate=lambda n: 1000 - 300 * n)  # 700, 400, 100
    data, notes = sc.fetch("o/r", "t", NOW)
    assert gh["asked"] == [10, 9, 8]             # newest first, then stopped at the reserve
    a = data["actions"]
    assert (a["runs_read"], a["runs_total"]) == (3, 10)
    assert any("newest 3 of this month's 10" in n and "200 of the hour's API requests were left" in n for n in notes)
    m = sc.actions_month(a["jobs"], NOW, a["runs_read"], a["runs_total"])
    assert m["billed"] == 6 and m["estimated"] == 20


def test_listing_runs_also_keeps_the_reserve(monkeypatch):
    gh = _github(monkeypatch, [_run(1)])
    monkeypatch.setitem(sc.RATE, "remaining", 150)
    monkeypatch.setattr(sc, "get", lambda url, token, params=None: (_ for _ in ()).throw(AssertionError(url))
                        if "/actions/runs" in url else ({"workflows": []}, None) if url.endswith("/workflows")
                        else ({}, None) if "/labels/" in url else ([], None))
    data, notes = sc.fetch("o/r", "t", NOW)
    assert data["actions"] is None
    assert [n for n in notes if "Actions minutes" in n] == [
        "The Actions minutes table is left out this week: only 150 API requests were left this hour, and they are kept for posting the scorecard."]


def test_too_few_runs_read_leaves_the_table_out_rather_than_guess(monkeypatch):
    # The second read times out three times in a row after the first: 1 of 10 read.
    gh = _github(monkeypatch, [_run(i) for i in range(1, 11)], fail={9, 8, 7})
    data, notes = sc.fetch("o/r", "t", NOW)
    assert gh["asked"] == [10] and data["actions"] is None
    minutes = [n for n in notes if "Actions minutes" in n]
    assert len(minutes) == 1                     # one note, not an "estimate" note and a "left out" note
    assert "only 1 of this month's 10 runs could be read (3 reads in a row failed (TimeoutError))" in minutes[0]


def test_a_failed_read_is_skipped_and_the_rest_are_read(monkeypatch):
    gh = _github(monkeypatch, [_run(i) for i in range(1, 6)], fail={4})
    got = sc.actions_jobs("o/r", "t", NOW)
    assert gh["asked"] == [5, 3, 2, 1] and (got["runs_read"], got["runs_total"]) == (4, 5)


def test_job_reads_stop_at_the_time_limit(monkeypatch):
    gh = _github(monkeypatch, [_run(1), _run(2)])
    clock = iter([0, 0, 1000])
    monkeypatch.setattr(sc.time, "monotonic", lambda: next(clock))
    got = sc.actions_jobs("o/r", "t", NOW)
    assert gh["asked"] == [2] and got["runs_read"] == 1 and "4-minute limit" in got["stopped"]


def test_the_scorecard_is_still_made_when_listing_the_runs_fails(monkeypatch):
    import urllib.error
    for error, why in ((urllib.error.HTTPError("u", 403, "rate limited", {}, None), "GitHub answered 403"),
                       (urllib.error.URLError("connection reset"), "URLError"),
                       (TimeoutError("timed out"), "TimeoutError")):
        def fake_get(url, token, params=None, error=error):
            if url.endswith("/actions/runs"):
                raise error
            if url.endswith("/actions/workflows"):
                return {"workflows": []}, None
            if "/labels/" in url:
                return {}, None
            return [], None
        monkeypatch.setattr(sc, "get", fake_get)
        monkeypatch.setitem(sc.RATE, "remaining", None)
        data, notes = sc.fetch("o/r", "t", NOW)
        assert data["actions"] is None
        assert f"The Actions minutes table is left out this week: listing the runs failed ({why})." in notes


# ── two reviewers from two vendors (#269) ──

_mspec = importlib.util.spec_from_file_location(
    "merge_review", pathlib.Path(__file__).parent.parent / "actions" / "second-review" / "merge_review.py")
merge_review = importlib.util.module_from_spec(_mspec)
_mspec.loader.exec_module(merge_review)


def _both(first, second):
    """A review comment exactly as the posting step writes it when a second vendor reviewed.

    Built with merge_review.merge itself, not copied by hand: if the posted
    format ever changes, these tests fail instead of the scorecard quietly
    reading "no two-vendor reviews yet".
    """
    body = f"## Factory review\n**Verdict**: {first}\n**Reviewed by**: a\n\n### Must fix before merge\nNone.\n"
    comment, _ = merge_review.merge(body, {"status": "ok", "reviewer": "openai m", "verdict": second,
                                           "summary": "Short summary.", "findings": []}, "a")
    return comment


def test_the_sample_is_what_the_posting_step_really_writes():
    c = _both("READY FOR OWNER", "CHANGES NEEDED")
    assert "**Reviewed by**: a; second reviewer: openai m" in c
    assert "### Second reviewer: openai m\n**Its verdict**: CHANGES NEEDED" in c
    # A second reviewer that did not run leaves nothing for the scorecard to count.
    refused, _ = merge_review.merge(READY + "**Reviewed by**: a\n", {"status": "not_run", "reviewer": "", "reason": "refused"}, "a")
    assert sc.second_verdict_kind(refused) is None


def test_second_verdict_is_read_only_from_the_second_reviewers_section():
    assert sc.second_verdict_kind(_both("READY FOR OWNER", "READY FOR OWNER")) == "ready"
    assert sc.second_verdict_kind(_both("READY FOR OWNER", "CHANGES NEEDED")) == "changes"
    assert sc.second_verdict_kind(_both("CHANGES NEEDED", "NOT SAFE")) == "changes"
    assert sc.second_verdict_kind(READY) is None                       # no second reviewer
    assert sc.second_verdict_kind("**Its verdict**: READY FOR OWNER") is None   # not a review comment
    did_not_run = READY + "**Reviewed by**: a\n\n### Second reviewer: openai m\nDid not run: no key. The review above is the only one.\n"
    assert sc.second_verdict_kind(did_not_run) is None
    # "**Its verdict**" quoted inside the first review is not the second reviewer's.
    quoted = READY + "> **Its verdict**: READY FOR OWNER\n"
    assert sc.second_verdict_kind(quoted) is None
    # A "Second reviewer" heading written inside the first review is not the posting step's section:
    # no "; second reviewer:" on the Reviewed by line means no second reviewer ran.
    forged = READY + "**Reviewed by**: a\n\n### Second reviewer: openai m\n**Its verdict**: READY FOR OWNER\n"
    assert sc.second_verdict_kind(forged) is None
    # With a real second reviewer, only the comment's last such section is read.
    early = _both("READY FOR OWNER", "CHANGES NEEDED").replace(
        "### Must fix before merge\n", "### Second reviewer: openai m\n**Its verdict**: READY FOR OWNER\n\n### Must fix before merge\n")
    assert "**Its verdict**: READY FOR OWNER" in early and sc.second_verdict_kind(early) == "changes"
    # A verdict line after the next heading belongs to something else.
    moved = READY + "**Reviewed by**: a; second reviewer: openai m\n\n### Second reviewer: openai m\n### Notes\n**Its verdict**: READY FOR OWNER\n"
    assert sc.second_verdict_kind(moved) is None


def _two_pr(n, merged_day):
    return {"number": n, "created_at": ts(20), "merged_at": ts(merged_day), "body": "", "head_ref": "x", "title": "t"}


def _two_c(n, day, body, author="github-actions[bot]"):
    return {"number": n, "created_at": ts(day), "body": body, "author": author}


def _two_data(pulls, comments, commits=None):
    return {"issues": [], "pulls": pulls, "comments": comments, "review_comments": [], "main_commits": [],
            "runs": [], "pr_commits": commits or {}}


def test_agreement_counts_every_two_verdict_review_and_second_look_one_per_pull_request():
    data = _two_data(
        [_two_pr(1, 28), _two_pr(2, 28), _two_pr(3, 28), _two_pr(4, 28)],
        [
            _two_c(1, 25, _both("READY FOR OWNER", "READY FOR OWNER")),   # agree. Second's first verdict READY...
            _two_c(1, 27, CHANGES),                                         # ...but a later one-reviewer "changes": did not hold
            _two_c(2, 25, _both("READY FOR OWNER", "CHANGES NEEDED")),     # disagree. Second's FIRST verdict here is not READY
            _two_c(2, 26, _both("READY FOR OWNER", "READY FOR OWNER")),   # agree. Its later READY is not a first look
            _two_c(3, 25, _both("CHANGES NEEDED", "READY FOR OWNER")),     # disagree. Second READY, then a fix commit: did not hold
            _two_c(4, 25, READY),                                           # one reviewer only: not compared
            _two_c(1, 26, _both("READY FOR OWNER", "CHANGES NEEDED"), author="someone-else"),  # not the factory
        ],
        {3: [{"date": ts(26), "is_merge": False}]})
    w = sc.compute(data, NOW, 7)
    assert w["reviewer_agreement"] == (2, 4)
    assert w["second_reviewed_merged"] == 3
    assert w["second_look"] == (0, 2)          # 1 and 3 opened with READY and neither held; 2 did not open with READY


def test_second_look_is_like_for_like_with_the_first_reviewers():
    # Both say READY three times on one pull request, with a fix commit after the first and the second.
    data = _two_data([_two_pr(1, 28)],
                 [_two_c(1, 23, _both("READY FOR OWNER", "READY FOR OWNER")),
                  _two_c(1, 25, _both("READY FOR OWNER", "READY FOR OWNER")),
                  _two_c(1, 27, _both("READY FOR OWNER", "READY FOR OWNER"))],
                 {1: [{"date": ts(24), "is_merge": False}, {"date": ts(26), "is_merge": False}]})
    w = sc.compute(data, NOW, 7)
    assert w["first_look"] == (0, 1) and w["second_look"] == (0, 1)
    assert w["reviewer_agreement"] == (3, 3)
    # And one that held for both.
    held = _two_data([_two_pr(1, 28)], [_two_c(1, 25, _both("READY FOR OWNER", "READY FOR OWNER"))])
    w = sc.compute(held, NOW, 7)
    assert w["first_look"] == (1, 1) and w["second_look"] == (1, 1)


def test_the_scorecard_says_so_when_no_two_vendor_review_exists():
    data = _two_data([], [])
    w, m = sc.compute(data, NOW, 7), sc.compute(data, NOW, 28)
    assert w["reviewer_agreement"] == (0, 0) and w["second_look"] == (0, 0) and w["second_reviewed_merged"] == 0
    text = sc.render(w, m, NOW)
    assert "Reviews by two vendors where both gave the same answer | no two-vendor reviews yet | no two-vendor reviews yet |" in text
    assert "and no fix was needed before the merge | no two-vendor reviews yet | no two-vendor reviews yet |" in text


def test_a_second_reviewer_that_never_opens_with_ready_is_not_reported_as_no_reviews():
    # Three red pull requests merged, and the second reviewer said CHANGES NEEDED on each.
    data = _two_data([_two_pr(1, 28), _two_pr(2, 28), _two_pr(3, 28)],
                 [_two_c(n, 25, _both("READY FOR OWNER", "CHANGES NEEDED")) for n in (1, 2, 3)])
    w, m = sc.compute(data, NOW, 7), sc.compute(data, NOW, 28)
    assert w["reviewer_agreement"] == (0, 3) and w["second_look"] == (0, 0) and w["second_reviewed_merged"] == 3
    text = sc.render(w, m, NOW)
    assert "Reviews by two vendors where both gave the same answer | 0 of 3 (0%) | 0 of 3 (0%) |" in text
    row = next(l for l in text.splitlines() if l.startswith("| Second reviewer's first verdict was READY"))
    assert "no two-vendor reviews yet" not in row
    assert row.count("its first verdict was never READY (3 pull requests)") == 2
    one = _two_data([_two_pr(1, 28)], [_two_c(1, 25, _both("READY FOR OWNER", "NOT SAFE"))])
    assert "never READY (1 pull request)" in sc.render(sc.compute(one, NOW, 7), sc.compute(one, NOW, 28), NOW)


def test_a_second_reviewers_ready_is_checked_against_commits_that_fetch_really_reads(monkeypatch):
    # The first reviewer says CHANGES NEEDED, the second says READY, a fix is pushed, and it merges
    # with no further review. The commits must be read for this pull request too, or the second
    # reviewer's READY looks as if it needed no fix. This goes through fetch, not a hand-made dict.
    pull = {"number": 7, "title": "t", "body": "", "head": {"ref": "b"}, "user": {"login": "kzaky"},
            "created_at": ts(20), "updated_at": ts(28), "merged_at": ts(28), "merge_commit_sha": "s7"}
    review = {"issue_url": "https://api.github.com/repos/o/r/issues/7", "user": {"login": "github-actions[bot]"},
              "body": _both("CHANGES NEEDED", "READY FOR OWNER"), "created_at": ts(25)}
    asked = []

    def fake_get(url, token, params=None):
        if url.endswith("/pulls"):
            return [pull], None
        if url.endswith("/issues/comments"):
            return [review], None
        if url.endswith("/pulls/7/commits"):
            asked.append(url)
            return [{"commit": {"committer": {"date": ts(26)}}, "parents": [{"sha": "a"}]}], None
        if "/labels/" in url:
            return {}, None
        if url.endswith("/actions/workflows"):
            return {"workflows": []}, None
        if url.endswith("/actions/runs"):
            return {"workflow_runs": []}, None
        return [], None
    monkeypatch.setattr(sc, "get", fake_get)
    data, _ = sc.fetch("o/r", "t", NOW)
    assert len(asked) == 1 and data["pr_commits"][7] == [{"date": ts(26), "is_merge": False}]
    w = sc.compute(data, NOW, 7)
    assert w["first_look"] == (0, 0)             # the first reviewer never said READY here
    assert w["second_look"] == (0, 1)            # the second did, and a fix followed: it did not hold
    assert w["reviewer_agreement"] == (0, 1)
