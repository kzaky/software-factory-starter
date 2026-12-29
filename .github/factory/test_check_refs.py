"""Tests for the check that a build pushed only to its own branch.

Run: python -m pytest .github/factory -q -p no:cacheprovider
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import check_refs as cr  # noqa: E402

A, B, C = "a" * 40, "b" * 40, "c" * 40
BEFORE = {"refs/heads/main": A, "refs/heads/factory/52-old": A, "refs/tags/v1": A, "refs/heads/feature": A}
STARTED = "2026-12-22T10:00:00Z"
OPENED = "2026-12-21T08:00:00Z"


def nobody(ref):
    return False


def test_own_branch_new_or_moved_is_fine():
    after = dict(BEFORE, **{"refs/heads/factory/52-phone-number": B, "refs/heads/factory/52-old": C})
    assert cr.judge(BEFORE, after, "52", nobody) == ([], [])


def test_any_other_branch_or_tag_fails():
    for ref in ("refs/heads/main", "refs/heads/feature", "refs/heads/claudex", "refs/tags/v2", "refs/tags/v1",
                "refs/tags/factory/52-x", "refs/tags/claude/x"):
        after = dict(BEFORE, **{ref: B})
        assert cr.judge(BEFORE, after, "52", nobody) == ([ref], []), ref


def test_another_factory_build_at_the_same_time_is_not_this_runs_concern():
    """Build #50 runs while build #51 creates factory/51-x and an older factory branch moves."""
    before = dict(BEFORE, **{"refs/heads/factory/40-old": A})
    after = dict(before, **{"refs/heads/factory/51-x": B, "refs/heads/factory/40-old": C, "refs/heads/factory/50-z": B})
    assert cr.judge(before, after, "50", nobody, (), lambda m: m == "51") == ([], [])
    # A new factory branch for an issue that is not being built fails.
    assert cr.judge(before, after, "50", nobody, (), lambda m: False)[0] == ["refs/heads/factory/51-x"]


def test_a_claude_fix_on_an_open_pull_request_is_not_this_runs_concern():
    """An "@claude" fix pushes to the branch of an open pull request (here a person's branch) during the build."""
    after = dict(BEFORE, **{"refs/heads/feature": B})
    assert cr.judge(BEFORE, after, "52", nobody, {"feature"}) == ([], [])
    # The same push to a branch with no open pull request still fails.
    assert cr.judge(BEFORE, after, "52", nobody, {"other"}) == (["refs/heads/feature"], [])
    # main never counts, even if a pull request were opened from it.
    assert cr.judge(BEFORE, dict(BEFORE, **{"refs/heads/main": B}), "52", nobody, {"main"})[0] == ["refs/heads/main"]


def test_a_branch_the_build_created_and_opened_a_pull_request_from_still_fails():
    """The build cannot launder a new branch by opening a pull request from it."""
    after = dict(BEFORE, **{"refs/heads/sneaky": B})
    assert cr.judge(BEFORE, after, "52", nobody, {"sneaky"}) == (["refs/heads/sneaky"], [])
    # The same new branch pushed by a person is let through with a warning.
    assert cr.judge(BEFORE, after, "52", lambda ref: True, {"sneaky"}) == ([], ["refs/heads/sneaky"])


def test_a_deleted_branch_fails():
    after = dict(BEFORE)
    del after["refs/heads/feature"]
    assert cr.judge(BEFORE, after, "52", nobody)[0] == ["refs/heads/feature"]


def test_someone_elses_push_is_let_through_but_never_a_tag():
    after = dict(BEFORE, **{"refs/heads/feature": B, "refs/tags/v1": B})
    bad, through = cr.judge(BEFORE, after, "52", lambda ref: True)
    assert bad == ["refs/tags/v1"] and through == ["refs/heads/feature"]


def test_who_pushed():
    def e(login, at="2026-12-22T10:05:00Z"):
        return {"timestamp": at, "actor": {"login": login}}
    assert cr.pushers_since([e("kzaky"), e("claude[bot]", "2026-12-21T09:00:00Z")], STARTED) == {"kzaky"}
    assert cr.by_someone_else({"kzaky"}) is True
    assert cr.by_someone_else({"kzaky", "claude[bot]"}) is False   # the factory pushed too: not let through
    assert cr.by_someone_else({"github-actions[bot]"}) is False
    assert cr.by_someone_else(set()) is False                       # nobody found: cannot tell, so it fails
    assert cr.pushers_since(None, STARTED) is None
    assert cr.pushers_since([{"timestamp": "2026-12-22T10:05:00Z", "actor": None}], STARTED) is None


def test_parse_ignores_junk():
    assert cr.parse("%s refs/heads/main\nnot a line\nzz refs/heads/x\n" % A) == {"refs/heads/main": A}


def run_check(tmp_path, after_lines, activity, before=None, issue="52", pulls=(), timeline=(), closed=()):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (tmp_path / "heads.json").write_text(json.dumps([[{"ref": r, "object": {"sha": s}} for s, r in
                                                      (l.split() for l in after_lines) if r.startswith("refs/heads/")]]))
    (tmp_path / "tags.json").write_text(json.dumps([[{"ref": r, "object": {"sha": s}} for s, r in
                                                     (l.split() for l in after_lines) if r.startswith("refs/tags/")]]))
    (tmp_path / "activity.json").write_text(json.dumps(activity))
    (tmp_path / "timeline.json").write_text(json.dumps([list(timeline)]))
    (tmp_path / "pulls.json").write_text(json.dumps([[{"head": {"ref": b, "repo": {"full_name": "o/r"}},
                                                        "created_at": OPENED} for b in pulls]]))
    # closed: (branch, closed_at, merged_at[, created_at])
    (tmp_path / "closed.json").write_text(json.dumps([
        {"head": {"ref": c[0], "repo": {"full_name": "o/r"}}, "state": "closed", "closed_at": c[1], "merged_at": c[2],
         "created_at": c[3] if len(c) > 3 else OPENED} for c in closed]))
    fake = bindir / "gh"
    fake.write_text(
        "#!/usr/bin/env bash\n"
        'case "$*" in *matching-refs/heads*) cat "$D/heads.json";; *matching-refs/tags*) cat "$D/tags.json";;'
        ' *activity*) cat "$D/activity.json";; *pulls?state=closed*) cat "$D/closed.json";; *pulls*) cat "$D/pulls.json";; *issues/62/timeline*) cat "$D/timeline.json";; *timeline*) echo \'[[]]\';; *issues/51*) echo \'["building"]\';; *issues/60*) echo \'["in-review"]\';; *issues/*) echo \'[]\';; *) exit 1;; esac\n'
    )
    fake.chmod(0o755)
    out = tmp_path / "out.txt"
    if out.exists():
        out.unlink()
    env = {"PATH": str(bindir) + os.pathsep + os.environ["PATH"], "D": str(tmp_path), "GH_REPO": "o/r",
           "GH_TOKEN": "x", "ISSUE": issue, "STARTED": STARTED, "GITHUB_OUTPUT": str(out),
           "BEFORE": "\n".join("%s %s" % (s, r) for r, s in (BEFORE if before is None else before).items())}
    done = subprocess.run([sys.executable, os.path.join(HERE, "check_refs.py"), "check"], env=env,
                          capture_output=True, text=True)
    return done, out.read_text() if out.exists() else ""


def lines(refs):
    return ["%s %s" % (s, r) for r, s in refs.items()]


def test_check_passes_when_only_the_own_branch_moved(tmp_path):
    done, out = run_check(tmp_path, lines(dict(BEFORE, **{"refs/heads/factory/52-x": B})), [])
    assert done.returncode == 0, done.stdout + done.stderr
    assert out == "bad=\n"


def test_check_fails_and_names_the_ref(tmp_path):
    activity = [{"timestamp": "2026-12-22T10:05:00Z", "actor": {"login": "claude[bot]"}}]
    done, out = run_check(tmp_path, lines(dict(BEFORE, **{"refs/heads/feature": B})), activity)
    assert done.returncode == 1 and out == "bad=refs/heads/feature\n"
    assert "::error::The build changed refs/heads/feature" in done.stdout


def test_check_lets_a_persons_push_through_with_a_warning(tmp_path):
    activity = [{"timestamp": "2026-12-22T10:05:00Z", "actor": {"login": "kzaky"}}]
    done, out = run_check(tmp_path, lines(dict(BEFORE, **{"refs/heads/feature": B})), activity)
    assert done.returncode == 0 and "::warning::refs/heads/feature changed during the build, pushed by kzaky" in done.stdout


def test_check_fails_when_it_cannot_tell(tmp_path):
    done, out = run_check(tmp_path, lines(dict(BEFORE, **{"refs/heads/feature": B})), {"message": "Not Found"})
    assert done.returncode == 1
    done, out = run_check(tmp_path, lines(BEFORE), [], before={})
    assert done.returncode == 1 and "no list of branches" in done.stdout


def test_a_strange_ref_name_is_not_repeated(tmp_path):
    done, out = run_check(tmp_path, lines(dict(BEFORE, **{"refs/heads/$(id)": B})), [])
    assert done.returncode == 1 and "$(id)" not in out and "a-ref-with-an-unusual-name" in out


def test_check_end_to_end_overlap_and_claude_fix(tmp_path):
    """#50 builds while #51 pushes its branch and an @claude fix pushes a person's open pull request."""
    after = dict(BEFORE, **{"refs/heads/factory/50-x": B, "refs/heads/factory/51-y": B, "refs/heads/feature": C})
    claude = [{"timestamp": "2026-12-22T10:05:00Z", "actor": {"login": "claude[bot]"}}]
    done, out = run_check(tmp_path, lines(after), claude, issue="50", pulls=["feature", "factory/51-y"])
    assert done.returncode == 0, done.stdout + done.stderr
    assert out == "bad=\n"
    # Without the open pull request, the push to feature by the Claude app fails the run.
    done, out = run_check(tmp_path, lines(after), claude, issue="50", pulls=["factory/51-y"])
    assert done.returncode == 1 and out == "bad=refs/heads/feature\n"


def test_two_overlapping_builds_never_blame_each_other(tmp_path):
    """#52 starts, #60 starts later and finishes first (now in-review, PR open). #52's check must pass."""
    after = dict(BEFORE, **{"refs/heads/factory/52-x": B, "refs/heads/factory/60-new": B})
    done, out = run_check(tmp_path, lines(after), [], issue="52", pulls=["factory/60-new"])
    assert done.returncode == 0, done.stdout + done.stderr
    assert out == "bad=\n"
    # Same without the open pull request listed: the label is enough.
    done, out = run_check(tmp_path, lines(after), [], issue="52")
    assert done.returncode == 0 and out == "bad=\n"
    # A new factory branch for an issue that is neither building nor in review still fails.
    after = dict(BEFORE, **{"refs/heads/factory/61-new": B})
    done, out = run_check(tmp_path, lines(after), [], issue="52")
    assert done.returncode == 1 and out == "bad=refs/heads/factory/61-new\n"
    # An existing branch of the in-review issue moving (an @claude fix) is fine.
    before = dict(BEFORE, **{"refs/heads/factory/60-old": A})
    done, out = run_check(tmp_path, lines(dict(before, **{"refs/heads/factory/60-old": C})), [], before=before)
    assert done.returncode == 0, done.stdout


def test_an_at_claude_branch_pushed_during_the_build_is_not_this_runs_concern():
    """An "@claude" request on an issue pushes a new claude/... branch while a build runs."""
    after = dict(BEFORE, **{"refs/heads/claude/issue-60-20261222": B, "refs/heads/claude/old": C})
    assert cr.judge(BEFORE, after, "52", nobody) == ([], [])
    before = dict(BEFORE, **{"refs/heads/claude/old": A})
    after = dict(BEFORE)  # deleted after its pull request was merged
    assert cr.judge(before, after, "52", nobody) == ([], [])



def ev(kind, when, name="building"):
    return {"event": kind, "created_at": when, "label": {"name": name}}


def test_building_during():
    s = STARTED
    assert cr.building_during([[ev("labeled", "2026-12-22T10:01:00Z"), ev("unlabeled", "2026-12-22T10:20:00Z")]], s)
    assert cr.building_during([[ev("labeled", "2026-12-22T09:00:00Z")]], s)                 # on when this build started
    assert cr.building_during([[ev("labeled", "2026-12-22T09:00:00Z"), ev("unlabeled", "2026-12-22T10:30:00Z")]], s)
    assert not cr.building_during([[ev("labeled", "2026-12-22T08:00:00Z"), ev("unlabeled", "2026-12-22T09:00:00Z")]], s)
    assert not cr.building_during([[ev("labeled", "2026-12-22T10:05:00Z", "ready")]], s)
    assert not cr.building_during(None, s) and not cr.building_during([[{"event": "commented"}, "junk"]], s)


def test_a_build_that_started_later_and_failed_first_is_not_blamed(tmp_path):
    """#62's build started after #52's, pushed factory/62-x, then failed: building came off, no PR, no in-review.
    #52's check must still pass, because #62 was building during #52's build."""
    after = dict(BEFORE, **{"refs/heads/factory/52-x": B, "refs/heads/factory/62-x": B})
    timeline = [ev("labeled", "2026-12-22T10:05:00Z"), ev("unlabeled", "2026-12-22T10:25:00Z")]
    done, out = run_check(tmp_path, lines(after), [], issue="52", timeline=timeline)
    assert done.returncode == 0, done.stdout + done.stderr
    assert out == "bad=\n"
    # If #62 was never building in that time, its new branch is still flagged.
    done, out = run_check(tmp_path, lines(after), [], issue="52",
                          timeline=[ev("labeled", "2026-12-22T08:00:00Z"), ev("unlabeled", "2026-12-22T09:00:00Z")])
    assert done.returncode == 1 and out == "bad=refs/heads/factory/62-x\n"


def test_a_pull_request_merged_during_the_build_does_not_blame_it(tmp_path):
    """An @claude fix pushes chore/x while #52 builds, and the owner merges that pull request before the build ends."""
    before = dict(BEFORE, **{"refs/heads/chore/x": A})
    after = dict(before, **{"refs/heads/chore/x": C})
    claude = [{"timestamp": "2026-12-22T10:05:00Z", "actor": {"login": "claude[bot]"}}]
    merged = "2026-12-22T10:20:00Z"
    done, out = run_check(tmp_path, lines(after), claude, before=before, closed=[("chore/x", merged, merged)])
    assert done.returncode == 0, done.stdout + done.stderr
    assert out == "bad=\n"
    # Merged before the build started: it was not open then, so the push is still flagged.
    old = "2026-12-21T09:00:00Z"
    done, out = run_check(tmp_path, lines(after), claude, before=before, closed=[("chore/x", old, old)])
    assert done.returncode == 1 and out == "bad=refs/heads/chore/x\n"


def test_a_pull_request_closed_without_merge_during_the_build_does_not_excuse_its_branch(tmp_path):
    """Three ways a build could hide a push behind a pull request that is not open any more."""
    claude = [{"timestamp": "2026-12-22T10:05:00Z", "actor": {"login": "claude[bot]"}}]
    shut = "2026-12-22T10:20:00Z"
    before = dict(BEFORE, **{"refs/heads/chore/x": A})
    # Delete: the build deletes chore/x; GitHub closes its open pull request without a merge.
    done, out = run_check(tmp_path, lines(BEFORE), claude, before=before, closed=[("chore/x", shut, None)])
    assert done.returncode == 1 and out == "bad=refs/heads/chore/x\n"
    # Push, then close: the build pushes chore/x, then runs gh pr close.
    after = dict(before, **{"refs/heads/chore/x": C})
    done, out = run_check(tmp_path, lines(after), claude, before=before, closed=[("chore/x", shut, None)])
    assert done.returncode == 1 and out == "bad=refs/heads/chore/x\n"
    # Open, then close: an old branch with no pull request gets one during the build, merged or not.
    for merged in (None, shut):
        done, out = run_check(tmp_path, lines(after), claude, before=before,
                              closed=[("chore/x", shut, merged, "2026-12-22T10:10:00Z")])
        assert done.returncode == 1 and out == "bad=refs/heads/chore/x\n", merged
    # Likewise a pull request opened during the build and still open.
    done, out = run_check(tmp_path, lines(after), claude, before=before)
    assert done.returncode == 1


def test_pr_branches():
    def pr(ref, closed=None, merged=None, created="2026-12-21T00:00:00Z", repo="o/r"):
        return {"head": {"ref": ref, "repo": {"full_name": repo}}, "closed_at": closed, "merged_at": merged,
                "created_at": created}
    pages = [[pr("open"), pr("merged-during", STARTED, STARTED),
              pr("merged-before", "2026-12-21T00:00:00Z", "2026-12-21T00:00:00Z"),
              pr("closed-during", STARTED), pr("opened-during", created="2026-12-22T10:01:00Z"),
              pr("no-created", created=None), pr("fork", repo="x/r"), "junk"]]
    assert cr.pr_branches(pages, "o/r", STARTED) == {"open", "merged-during"}
    assert cr.pr_branches(None, "o/r", STARTED) == set()
