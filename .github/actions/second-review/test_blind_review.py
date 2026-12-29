"""The reviewer is not told which model built the change (issue #269, slice 2).

Run: python -m pytest .github/actions/second-review/test_blind_review.py -q -p no:cacheprovider

A reviewer that knows the builder is its own kind tends to go easier on it.
So the reviewer's prompt names only the reviewing model. And because a later
review of the same pull request reads the earlier "Factory review" comment,
the builder's name is not in that comment either: the posting job, which has
no model, writes the "Reviewed by" line from the workflow's own setting and
puts the builder's name on its summary page.
"""
import importlib.util
import os
import pathlib
import subprocess

import pytest
import yaml

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent.parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "factory-review.yml"
SKILL = ROOT / ".claude" / "skills" / "factory-review" / "SKILL.md"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mr = _load("merge_review")

FIRST = "## Factory review\n**Verdict**: READY FOR OWNER\n**Reviewed by**: claude-fable-5-2\n**Risk zone**: Red\n\n### Notes\nFine.\n"


def run_setup(tmp_path, **env):
    out = tmp_path / "out"
    base = {k: v for k, v in os.environ.items() if k not in ("REVIEW", "BUILD", "SECOND_ON", "SECOND_RESULT", "SECOND_ATTEMPTED")}
    done = subprocess.run(["bash", str(HERE / "review_setup.sh")], env=dict(base, GITHUB_OUTPUT=str(out), **env),
                          capture_output=True, text=True, cwd=tmp_path)
    return done, dict(l.split("=", 1) for l in out.read_text().splitlines())


# ---- what the reviewer is told ----------------------------------------------------

@pytest.mark.parametrize("env", [
    {},
    {"BUILD": "some-build-model-9"},
    {"REVIEW": "some-review-model-3", "BUILD": "some-build-model-9"},
    {"REVIEW": "same-model-1", "BUILD": "same-model-1"},
    {"BUILD": "some-build-model-9", "SECOND_ATTEMPTED": "true"},
])
def test_the_reviewers_note_never_names_the_builder(tmp_path, env):
    done, v = run_setup(tmp_path, **env)
    assert done.returncode == 0
    note = v["note"]
    assert note.startswith("Reviewing model: %s. HAND-OFF MODE: " % v["review"])
    assert "uild model" not in note and "built by" not in note and "TWIN" not in note
    assert "Same model as the builder" not in note
    if v["build"] != v["review"]:
        assert v["build"] not in note
    # The posting job still gets both facts.
    assert v["build"] == env.get("BUILD", "claude-opus-5-5")
    assert v["twin"] == ("true" if v["build"] == v["review"] else "false")


def test_a_twin_is_still_warned_about_on_the_run(tmp_path):
    done, v = run_setup(tmp_path, REVIEW="same-model-1", BUILD="same-model-1")
    assert v["twin"] == "true" and "::warning::The review model is the same as the build model" in done.stdout


def test_only_the_posting_job_receives_the_build_model():
    wf = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = wf["jobs"]
    carries = lambda text: "outputs.build" in text or "outputs.twin" in text or "BUILD_MODEL" in text
    # The review job computes them (the "models" step) and hands them on as job outputs...
    assert jobs["review"]["outputs"]["build"] == "${{ steps.models.outputs.build }}"
    assert jobs["review"]["outputs"]["twin"] == "${{ steps.models.outputs.twin }}"
    # ...but no step inside it reads them: only the note goes to the reviewer.
    for step in jobs["review"]["steps"]:
        text = yaml.safe_dump(step)
        assert not carries(text), step.get("name")
        assert "FACTORY_MODEL" not in text or step.get("id") == "models", step.get("name")
    # The posting job is the one reader.
    readers = [name for name, job in jobs.items() if name != "review" and carries(yaml.safe_dump(job))]
    assert readers == ["post"]
    env = next(s for s in jobs["post"]["steps"] if "BUILD_MODEL" in (s.get("env") or {}))["env"]
    assert env["BUILD_MODEL"] == "${{ needs.review.outputs.build }}" and env["TWIN"] == "${{ needs.review.outputs.twin }}"
    # And the posting job runs no model.
    assert not any("factory-agent" in str(s.get("uses", "")) or "claude" in str(s.get("uses", "")).lower() for s in jobs["post"]["steps"])


def test_the_review_skill_asks_for_the_reviewers_own_name_only():
    text = SKILL.read_text(encoding="utf-8")
    assert "   **Reviewed by**: <reviewing model>\n" in text
    assert "(built by <build model>)" not in text and "Build model: ..." not in text and "TWIN WARNING" not in text
    assert "Do not name, guess or look up the model that built the change" in text


# ---- what the posting job writes ---------------------------------------------------

def test_the_posting_step_writes_the_reviewed_by_line_and_never_the_builder():
    out = mr.name_reviewer(FIRST, "claude-fable-5-2")
    assert out == FIRST                                   # the honest case: nothing changes
    assert mr.first_verdict(out) == "READY FOR OWNER"


@pytest.mark.parametrize("wrote", [
    "claude-fable-5-2 (built by claude-opus-5-5)",
    "claude-fable-5-2, built by claude-opus-5-5",
    "claude-fable-5-2 (built by Claude (Opus))",
    "some-other-model-entirely",
    "I think this was built by claude-opus-5-5",
    "",
])
def test_whatever_the_reviewer_wrote_on_that_line_is_replaced_whole(wrote):
    body = FIRST.replace("**Reviewed by**: claude-fable-5-2\n", "**Reviewed by**: %s\n" % wrote)
    out = mr.name_reviewer(body, "claude-fable-5-2")
    assert out == FIRST
    assert "built by" not in out and "opus" not in out.lower() and ")" not in out.splitlines()[2]


@pytest.mark.parametrize("wrote,kept", [
    ("claude-fable-5-2 (built by claude-opus-5-5)", "claude-fable-5-2"),
    ("claude-fable-5-2, built by X", "claude-fable-5-2"),
    ("(built by X)", "model not stated"),
    ("", "model not stated"),
])
def test_with_no_setting_handed_over_only_the_reviewers_own_name_is_kept(wrote, kept):
    body = FIRST.replace("**Reviewed by**: claude-fable-5-2\n", "**Reviewed by**: %s\n" % wrote)
    for bad in ("", "$(id)", "x --flag"):
        out = mr.name_reviewer(body, bad)
        assert out.splitlines()[2] == "**Reviewed by**: " + kept
        assert "built by" not in out


def test_the_twin_line_comes_only_from_the_posting_step():
    out = mr.name_reviewer(FIRST, "claude-opus-5-5", twin=True)
    assert out.splitlines()[3] == mr.TWIN_LINE
    own = FIRST.replace("**Risk zone**", "> **Same model as the builder.** I decided this myself.\n**Risk zone**")
    assert "Same model as the builder" not in mr.name_reviewer(own, "claude-fable-5-2", twin=False)
    twice = mr.name_reviewer(own, "claude-opus-5-5", twin=True)
    assert twice.count("Same model as the builder") == 1 and "I decided this myself" not in twice


@pytest.mark.parametrize("body,line", [
    ("## Factory review\n**Verdict**: CHANGES NEEDED\n### Must fix before merge\n1. x\n", 2),   # under the verdict line
    ("## Factory review\nNo verdict line here.\n", 1),                                           # under the heading
    ("Just text.\n", 0),                                                                         # no heading at all
])
def test_a_review_with_no_reviewed_by_line_gets_one(body, line):
    out = mr.name_reviewer(body, "claude-fable-5-2")
    assert out.splitlines()[line] == "**Reviewed by**: claude-fable-5-2"
    assert mr.first_verdict(out) == mr.first_verdict(body)


def test_an_empty_review_stays_empty():
    assert mr.name_reviewer("", "a", True) == "" and not mr.name_reviewer("  \n", "a").strip()


def _decide(first, second, **kw):
    return mr.decide(True, "success", "2026-01-01T00:00:00Z", first, second, [], "claude-fable-5-2", **kw)


SECOND = {"status": "ok", "reviewer": "openai test-model", "verdict": "READY FOR OWNER", "summary": "ok", "findings": []}
GUESS = FIRST.replace("claude-fable-5-2\n", "claude-fable-5-2 (built by claude-opus-5-5)\n")


@pytest.mark.parametrize("first", [FIRST, GUESS])
def test_the_posted_comment_never_names_the_builder_with_one_reviewer_or_two(first):
    one = _decide(first, {"status": "off"}, second_wanted=False)
    two = _decide(first, SECOND, second_wanted=True)
    for plan in (one, two):
        assert "built by" not in plan["comment"] and "opus" not in plan["comment"]
        assert plan["label"] == "review:passed"
    assert "**Reviewed by**: claude-fable-5-2\n" in one["comment"]
    # The shape the scorecard reads for a two-vendor review.
    assert "**Reviewed by**: claude-fable-5-2; second reviewer: openai test-model\n" in two["comment"]


def test_a_second_round_review_finds_no_builder_in_the_earlier_comment():
    # Round 1 says CHANGES NEEDED and is posted. Round 2's reviewer is told to read that comment.
    round1 = _decide(GUESS.replace("READY FOR OWNER", "CHANGES NEEDED"), {"status": "off"}, second_wanted=False)["comment"]
    assert mr.first_verdict(round1) == "CHANGES NEEDED"
    assert "claude-opus-5-5" not in round1 and "built by" not in round1
    # The same holds with the build model handed to the posting step, as the workflow does.
    assert "BUILD_MODEL" not in mr.decide.__code__.co_varnames and "build_model" not in mr.decide.__code__.co_varnames


def test_a_twin_review_says_so_in_the_posted_comment_and_can_still_pass_or_fail_on_its_verdict():
    plan = _decide(FIRST, {"status": "off"}, second_wanted=False, twin=True)
    lines = plan["comment"].splitlines()
    assert lines[2] == "**Reviewed by**: claude-fable-5-2" and lines[3] == mr.TWIN_LINE
    assert plan["label"] == "review:passed"
    changes = FIRST.replace("READY FOR OWNER", "CHANGES NEEDED")
    assert _decide(changes, {"status": "off"}, second_wanted=False, twin=True)["label"] == "review:changes"


def test_a_review_that_did_not_run_gets_no_reviewed_by_line():
    plan = _decide("", {"status": "off"}, second_wanted=False, twin=True)
    assert "The review did not run" in plan["comment"] and "Reviewed by" not in plan["comment"] and plan["label"] == ""


# ---- where the builder's name does go ----------------------------------------------

def test_the_builder_is_named_on_the_posting_jobs_summary_page():
    text = mr.summary_lines("claude-fable-5-2", "claude-opus-5-5")
    assert "Reviewed by: claude-fable-5-2. Built by: claude-opus-5-5." in text and "Same model" not in text
    assert mr.TWIN_LINE in mr.summary_lines("m-1", "m-1", twin=True)
    for bad in ("$(id)", "x --flag", "a\nb", ""):
        assert "Built by: not stated." in mr.summary_lines("claude-fable-5-2", bad)


def _main(tmp_path, first, **env):
    (tmp_path / "c.json").write_text("[[]]")
    summary = tmp_path / "summary.md"
    base = {k: v for k, v in os.environ.items() if k not in ("FIRST_BODY", "BUILD_MODEL", "TWIN", "REVIEW_MODEL", "SECOND_JSON")}
    base.update(FIRST_BODY=first, REVIEW_MODEL="claude-fable-5-2", SECOND_WANTED="false", REVIEW_RESULT="success",
                STARTED="2026-01-01T00:00:00Z", HANDOFF="true", HEAD_SHA="a" * 40, GITHUB_STEP_SUMMARY=str(summary), **env)
    done = subprocess.run(["python3", str(HERE / "merge_review.py"), "--comments", str(tmp_path / "c.json"),
                           "--out", str(tmp_path / "o.md"), "--amend-out", str(tmp_path / "a.md")],
                          env=base, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return (tmp_path / "o.md").read_text(), summary.read_text() if summary.exists() else ""


def test_end_to_end_the_comment_has_no_builder_and_the_summary_has_it(tmp_path):
    comment, summary = _main(tmp_path, GUESS, BUILD_MODEL="claude-opus-5-5", TWIN="false")
    assert "**Reviewed by**: claude-fable-5-2\n" in comment
    assert "claude-opus-5-5" not in comment and "built by" not in comment
    assert "Reviewed by: claude-fable-5-2. Built by: claude-opus-5-5." in summary


def test_end_to_end_nothing_posted_means_nothing_on_the_summary(tmp_path):
    # A review that did not run still posts its "did not run" comment; the summary then names the models too.
    comment, summary = _main(tmp_path, "", BUILD_MODEL="claude-opus-5-5", TWIN="true")
    assert "The review did not run" in comment and "claude-opus-5-5" not in comment
    assert "Built by: claude-opus-5-5." in summary and mr.TWIN_LINE in summary
