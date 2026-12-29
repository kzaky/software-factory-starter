"""The factory's workflows, read as files: agents propose, a separate step writes.

Run: python -m pytest .github/factory -q -p no:cacheprovider

The workflows cannot be run here, so this reads them and fails if a change
gives an agent job a token that can post, label or push by itself, or lets a
job that can write run a model or code that did not come from the default
branch. See docs/FACTORY.md, "Agents propose, a separate step writes".
"""
import glob
import json
import os

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WF = os.path.join(ROOT, ".github", "workflows")
CLAUDE = "anthropics/claude-code-action@"

# Every job in the repository that runs an agent, and what it may hold.
AGENT_JOBS = {
    ("factory-plan.yml", "plan"): "read-only",
    ("factory-review.yml", "review"): "read-only",
    # Pushes its branch and opens its pull request through the Claude app's
    # token (id-token), narrowed to issues: read. Checked separately below.
    ("factory-build.yml", "build"): "build",
    # The one automatic retry when the build's new tests fail: the same agent,
    # token and limits as the build (checked below).
    ("factory-build.yml", "retry"): "build",
    # Marks the draft ready once its new tests pass. One command, one tool.
    ("factory-build.yml", "ready"): "ready",
    # "@claude" on an issue or pull request. Not part of this change's
    # least-privilege rule: a fix must push to the pull request's branch and
    # reply, so it keeps the Claude app's token. See docs/FACTORY.md.
    ("claude.yml", "claude"): "exception",
}

# Where a job that can write may take its scripts from.
# Not base.sha: an open pull request's recorded base can be an older main.
TRUSTED_REFS = {"${{ github.event.repository.default_branch }}"}
# .github/scripts: the review workflow counts fix rounds with factory_fix_cap.sh (issue #180).
TRUSTED_DIRS = (".github/factory", ".github/actions/second-review", ".github/scripts")


def load(name):
    with open(os.path.join(WF, name)) as f:
        return yaml.safe_load(f)


def all_workflows():
    return {os.path.basename(p): load(os.path.basename(p)) for p in sorted(glob.glob(os.path.join(WF, "*.yml")))}


# The workflows where an agent runs, or that start one. Other factory-*.yml
# files (the weekly scorecard, for example) run no model and read only
# GitHub's own records; they are left to their own tests.
AGENT_LINE = ("factory-plan.yml", "factory-build.yml", "factory-build-tests.yml", "factory-review.yml", "factory-queue.yml",
              "factory-walk.yml")


def factory_workflows():
    return {n: load(n) for n in AGENT_LINE}


# Workflows run an agent through .github/actions/factory-agent, which maps the
# role to the runtime and holds each role's settings (issue #125).
AGENT_ACTION = os.path.join(ROOT, ".github", "actions", "factory-agent", "action.yml")


def calls_agent(step):
    return str(step.get("uses", "")).endswith(".github/actions/factory-agent")


def runs_claude(job):
    return any(calls_agent(s) or str(s.get("uses", "")).startswith(CLAUDE) for s in job.get("steps", []))


def agent_steps(role):
    """The Claude Code step the agent action runs for this role."""
    with open(AGENT_ACTION) as f:
        action = yaml.safe_load(f)
    found = [s for s in action["runs"]["steps"]
             if str(s.get("uses", "")).startswith(CLAUDE) and f"inputs.role == '{role}'" in s.get("if", "")]
    assert len(found) == 1, role
    return found[0]


def claude_step(job):
    """What the job's agent call runs on Claude Code, with the job's own inputs filled in."""
    call = next(s for s in job["steps"] if calls_agent(s))
    step = agent_steps(call["with"]["role"])
    filled = {k: str(v).replace("${{ inputs.model }}", str(call["with"].get("model", ""))) for k, v in step["with"].items()}
    return {**step, "with": filled}


def writes(perms):
    return {k: v for k, v in (perms or {}).items() if v == "write"}


def test_every_job_that_runs_claude_is_known():
    """A new agent job fails here until someone decides what token it gets."""
    found = {(n, j) for n, w in all_workflows().items() for j, job in (w.get("jobs") or {}).items() if runs_claude(job)}
    assert found == set(AGENT_JOBS)


def test_every_factory_job_says_what_its_token_may_do():
    for name, wf in factory_workflows().items():
        assert "permissions" not in wf or not writes(wf["permissions"]), name
        for j, job in wf["jobs"].items():
            assert isinstance(job.get("permissions"), dict), (name, j)


def test_plan_and_review_agents_cannot_post_label_or_push():
    for (name, j), kind in AGENT_JOBS.items():
        if kind != "read-only":
            continue
        job = load(name)["jobs"][j]
        assert set(job["permissions"].values()) == {"read"}, (name, j, job["permissions"])
        assert "id-token" not in job["permissions"], (name, j)
        step = claude_step(job)
        # Given the job's read-only token, the action never fetches the Claude
        # app's token (which can write).
        assert step["with"].get("github_token") == "${{ github.token }}", (name, j)
        assert "additional_permissions" not in step["with"]
        args = step["with"]["claude_args"]
        denied = args.split("--disallowedTools")[1].split("--allowedTools")[0]
        for tool in ("Edit", "Bash(git push:*)", "Bash(gh api:*)", "Bash(gh pr merge:*)", "Bash(aws:*)"):
            assert tool in denied, (name, tool)
        for checkout in [s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]:
            assert (checkout.get("with") or {}).get("persist-credentials") is False, (name, j)


def test_build_agent_holds_only_what_pushing_its_branch_needs():
    wf = load("factory-build.yml")
    job = wf["jobs"]["build"]
    assert job["permissions"] == {"contents": "read", "issues": "read", "id-token": "write"}
    step = claude_step(job)
    assert "github_token" not in step["with"]
    assert [l.strip() for l in step["with"]["additional_permissions"].splitlines() if l.strip()] == ["issues: read"]
    denied = step["with"]["claude_args"].split("--disallowedTools")[1]
    for tool in ("Bash(gh pr merge:*)", "Bash(gh pr comment:*)", "Bash(gh pr edit:*)", "Bash(gh api:*)", "Bash(gh issue comment:*)", "Bash(gh issue edit:*)",
                 "Bash(git push --force:*)", "Bash(aws:*)", "Bash(gh workflow:*)"):
        assert tool in denied, tool
    checkout = next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["persist-credentials"] is False
    # Every branch and tag is listed before, and checked after, in jobs of their own.
    assert wf["jobs"]["check-refs"]["needs"] == ["start", "turn", "build", "retry"]
    assert "check_refs.py check" in wf["jobs"]["check-refs"]["steps"][-1]["run"]
    assert "check_refs.py snapshot" in json.dumps(wf["jobs"]["turn"])  # taken after the wait for a build slot
    apply_env = wf["jobs"]["apply"]["steps"][-1]["env"]
    assert apply_env["REFS_RESULT"] == "${{ needs.check-refs.result }}"


def test_jobs_that_write_run_no_model_and_only_default_branch_code():
    for name, wf in factory_workflows().items():
        for j, job in wf["jobs"].items():
            if runs_claude(job) or not writes(job["permissions"]):
                continue
            assert "id-token" not in job["permissions"], (name, j)
            for step in job["steps"]:
                uses = str(step.get("uses", ""))
                assert not uses or uses.startswith("actions/checkout@"), (name, j, uses)
                if uses:
                    w = step.get("with") or {}
                    assert w.get("ref") in TRUSTED_REFS, (name, j, "checks out something other than the base")
                    assert w.get("persist-credentials") is False, (name, j)
                    assert all(p.strip() in TRUSTED_DIRS for p in str(w.get("sparse-checkout", "")).splitlines()), (name, j)
                run = step.get("run", "")
                for word in ("python3 ", "bash ", "node "):
                    for part in run.split(word)[1:]:
                        target = part.split()[0].strip("\"'")
                        assert target.startswith(TRUSTED_DIRS) or target.startswith("$"), (name, j, target)


def test_apply_jobs_act_only_on_this_runs_issue():
    for name in ("factory-plan.yml", "factory-build.yml"):
        job = load(name)["jobs"]["apply"]
        step = job["steps"][-1]
        assert step["env"]["ISSUE"] == "${{ inputs.issue || github.event.issue.number }}"
        assert '--issue "$ISSUE"' in step["run"] and "factory_output.py" in step["run"]
        expected = {"contents": "read", "issues": "write"}
        if name == "factory-build.yml":
            expected["pull-requests"] = "read"
        assert job["permissions"] == expected
        # The agent's text arrives in the environment, never in the script.
        assert "outputs.body" not in step["run"] and "outputs.actions" not in step["run"]


def test_queue_runs_no_model_and_keeps_its_narrow_token():
    jobs = load("factory-queue.yml")["jobs"]
    assert not any(runs_claude(j) for j in jobs.values())
    assert jobs["next"]["permissions"] == {"contents": "read", "issues": "write", "actions": "write",
                                          "pull-requests": "read"}


def _walk(number, name, state="closed", login="github-actions[bot]", **more):
    return dict({"number": number, "state": state, "title": "Workflow walk: " + name, "user": {"login": login}}, **more)


def _run_walk(tmp_path, issues=(), limit="3"):
    """Runs the real script. The fake gh runs the script's own --jq filter over `issues`, newest first."""
    import subprocess
    step = load("factory-walk.yml")["jobs"]["walk"]["steps"][-1]
    bindir = tmp_path / "bin"
    bindir.mkdir(parents=True)
    log = tmp_path / "gh.log"
    (tmp_path / "issues.json").write_text(json.dumps(list(issues)))
    gh = bindir / "gh"
    gh.write_text('#!/bin/bash\necho "${*//$\'\\n\'/ }" >> "%s"\ncase "$1 $2" in\n'
                  '"api --paginate") [ "$4" = --jq ] && jq -r "$5" "%s";;\n'
                  '"issue create") echo https://github.com/o/r/issues/300;;\nesac\n' % (log, tmp_path / "issues.json"))
    gh.chmod(0o755)
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), LIMIT=limit, GH_REPO="o/r", DEFAULT_BRANCH="main")
    done = subprocess.run(["bash", "-c", step["run"]], env=env, cwd=tmp_path, capture_output=True, text=True)
    return done, (log.read_text().splitlines() if log.exists() else [])


def _opened(calls):
    """The workflow named by the ticket the run opened, or None."""
    made = [c for c in calls if c.startswith("issue create ")]
    return made[0].split("--title Workflow walk: ")[1].split(" --body-file")[0] if made else None


def test_the_walk_runs_no_model_and_keeps_its_narrow_token():
    job = load("factory-walk.yml")["jobs"]["walk"]
    assert not runs_claude(job) and not any("uses" in s for s in job["steps"])
    assert job["permissions"] == {"contents": "read", "issues": "write", "actions": "write"}


def test_the_walk_opens_one_ticket_and_starts_its_plan(tmp_path):
    done, calls = _run_walk(tmp_path)
    assert done.returncode == 0, done.stderr
    assert [c.split()[:2] for c in calls] == [["api", "--paginate"], ["issue", "create"], ["workflow", "run"]]
    assert "--label from-queue --label needs-spec" in calls[1] and "ready" not in calls[1]
    assert calls[2] == "workflow run factory-plan.yml --ref main -f issue=300"
    body = (tmp_path / "body.md").read_text()
    assert body.startswith("**The live workflow to walk**: ") and "**Done means**" in body.splitlines()


def test_the_walk_waits_for_an_open_one_and_for_a_paused_queue(tmp_path):
    # The open one need not be the newest.
    done, calls = _run_walk(tmp_path / "open", [_walk(299, "b"), _walk(280, "a", state="open")])
    assert done.returncode == 0 and "#280 is still open" in done.stdout and len(calls) == 1
    done, calls = _run_walk(tmp_path / "paused", limit="0")
    assert done.returncode == 0 and calls == []


def test_only_tickets_this_job_opened_count_as_walks(tmp_path):
    first = _opened(_run_walk(tmp_path / "none")[1])
    others = [_walk(299, first, state="open", login="someone"),
              _walk(298, first, state="open", pull_request={"url": "x"}),
              dict(_walk(297, first, state="open"), title="Factory scorecard")]
    assert _opened(_run_walk(tmp_path / "others", others)[1]) == first


def test_the_walk_takes_every_workflow_in_turn_whatever_the_week(tmp_path):
    # Weeks that open nothing and two runs in one week change nothing: only the last walk counts.
    past, names = [], []
    for n in range(7):
        done, calls = _run_walk(tmp_path / str(n), past)
        assert done.returncode == 0, done.stderr
        names.append(_opened(calls))
        blocked = [_walk(100 + n, names[-1], state="open")] + past
        assert _opened(_run_walk(tmp_path / ("blocked%d" % n), blocked)[1]) is None
        past.insert(0, _walk(100 + n, names[-1]))
    assert len(set(names[:6])) == 6 and names[6] == names[0]
    # A last ticket somebody renamed starts the list again instead of failing.
    done, calls = _run_walk(tmp_path / "renamed", [_walk(200, "something else")])
    assert done.returncode == 0 and _opened(calls) == names[0]


def test_the_plan_skill_knows_what_a_walk_is():
    with open(os.path.join(ROOT, ".claude", "skills", "factory-plan", "SKILL.md"), encoding="utf-8") as f:
        text = f.read()
    assert 'title starts "Workflow walk:"' in text
    # Follow-ups nobody owned came from a job with no screen, so UX looks at those too.
    assert "or the app creates a task, reminder, draft or alert" in text


def test_the_allowlist_never_lets_an_agent_start_or_approve_a_build():
    with open(os.path.join(ROOT, ".github", "factory", "allowlist.json")) as f:
        rules = json.load(f)
    for step, conf in rules["steps"].items():
        for label in ("ready", "review:passed", "held", "decision", "queue"):
            assert label not in conf.get("add_labels", []), (step, label)
    assert rules["mentions_allowed"] == ["kzaky"]
    assert rules["link_hosts_allowed"] == ["github.com", "app.example.com"]


def test_a_closed_queue_item_starts_the_queue_without_the_apply_job_holding_actions_write():
    jobs = load("factory-plan.yml")["jobs"]
    refill = jobs["refill-queue"]
    assert refill["needs"] == "apply" and refill["if"] == "needs.apply.outputs.closed == 'true'"
    assert refill["permissions"] == {"contents": "read", "actions": "write"}
    assert "gh workflow run factory-queue.yml" in refill["steps"][0]["run"]
    assert "actions" not in jobs["apply"]["permissions"]
    assert jobs["apply"]["outputs"]["closed"] == "${{ steps.apply.outputs.closed }}"


def test_a_plan_may_never_swap_red_for_green():
    with open(os.path.join(ROOT, ".github", "factory", "allowlist.json")) as f:
        rules = json.load(f)
    assert ["risk:red", "risk:green"] in rules["steps"]["plan"]["never_swap"]


def _run_mark_step(tmp_path, labels):
    import subprocess
    step = next(s for s in load("factory-build.yml")["jobs"]["start"]["steps"] if s.get("id") == "mark")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "gh.log"
    gh = bindir / "gh"
    gh.write_text('#!/bin/bash\na="$*"; echo "${a//$\'\\n\'/ }" >> "%s"\nif [ "$1 $2" = "issue view" ]; then echo "%s"; fi\n'
                  'case "$*" in *timeline*) echo 41; echo 42;; esac\n' % (log, labels))
    gh.chmod(0o755)
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), ISSUE="52", GH_REPO="o/r",
               RUN_URL="https://github.com/o/r/actions/runs/9", GITHUB_OUTPUT=str(tmp_path / "out"))
    done = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
    return done, (log.read_text().splitlines() if log.exists() else [])


def test_a_build_that_cannot_start_says_why_on_the_issue(tmp_path):
    """The manual's restart (close the pull request, add ready again) needs the old label gone first."""
    for label in ("in-review", "building"):
        sub = tmp_path / label
        sub.mkdir()
        done, calls = _run_mark_step(sub, "ready %s risk:green" % label)
        assert done.returncode == 1
        assert calls[1].startswith("issue comment 52 --body **Factory: not building.**")
        assert "`%s`" % label in calls[1] and "remove `%s`, then add `ready` again" % label in calls[1]
        assert calls[2] == "issue edit 52 --remove-label ready" and len(calls) == 3


def test_a_build_that_may_start_is_marked_building(tmp_path):
    done, calls = _run_mark_step(tmp_path, "ready risk:green")
    assert done.returncode == 0, done.stderr
    assert calls[1] == "issue edit 52 --add-label building --remove-label ready"
    # Then it reads back the newest "building" label event, its own, for the build job.
    assert "timeline" in calls[2] and len(calls) == 3
    assert "mark=42" in (tmp_path / "out").read_text()


def test_a_rerun_build_cannot_run_next_to_a_second_build():
    """One build per issue covers the build job too, and a re-run of it alone stops unless the issue is building."""
    jobs = load("factory-build.yml")["jobs"]
    assert jobs["build"]["concurrency"] == jobs["start"]["concurrency"]
    assert jobs["build"]["concurrency"]["cancel-in-progress"] is False
    first = jobs["build"]["steps"][0]
    assert "uses" not in first and "building" in first["run"]


def _run_build_gate(tmp_path, labels, mark="42", newest="42"):
    import subprocess
    step = load("factory-build.yml")["jobs"]["build"]["steps"][0]
    assert step["env"]["MARK"] == "${{ needs.start.outputs.mark }}"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text('#!/bin/bash\ncase "$*" in *timeline*) echo 7; echo "%s";; *) echo "%s";; esac\n' % (newest, labels))
    gh.chmod(0o755)
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), ISSUE="52", GH_REPO="o/r", MARK=mark,
               GITHUB_OUTPUT=str(tmp_path / "out"))
    return subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)


def test_a_rerun_old_build_stops_when_a_newer_build_set_building(tmp_path):
    """An old build re-run with "Re-run failed jobs" waits for a newer build, then finds its building label on."""
    for i, (mark, newest, ok) in enumerate([("42", "42", True), ("42", "57", False), ("", "42", False),
                                            ("$(id)", "$(id)", False)]):
        sub = tmp_path / str(i)
        sub.mkdir()
        done = _run_build_gate(sub, "building risk:green", mark=mark, newest=newest)
        assert (done.returncode == 0) is ok, (mark, newest, done.stdout)
        # A stopped re-run says it was superseded, so it leaves the newer build's label alone.
        said = (sub / "out").read_text() if (sub / "out").exists() else ""
        assert ("superseded=true" in said) is (not ok)
    # Not labelled building at all: a stop that says why, not "superseded".
    sub = tmp_path / "plain"
    sub.mkdir()
    done = _run_build_gate(sub, "risk:green")
    assert done.returncode == 1 and (sub / "out").read_text() == "stopped=unlabelled\n"
    jobs = load("factory-build.yml")["jobs"]
    assert jobs["start"]["outputs"]["mark"] == "${{ steps.mark.outputs.mark }}"
    assert jobs["build"]["outputs"]["superseded"] == "${{ steps.gate.outputs.superseded }}"


def test_a_cancelled_build_still_gets_its_branch_check_and_note():
    jobs = load("factory-build.yml")["jobs"]
    for name in ("check-refs", "apply"):
        assert jobs[name]["if"] == ("${{ always() && needs.start.outputs.go == 'true' "
                                    "&& needs.build.outputs.superseded != 'true' }}"), name


def test_the_build_job_stops_when_the_issue_is_not_building(tmp_path):
    for i, (labels, ok) in enumerate([("building risk:green", True), ("risk:green", False),
                                      ("ready waiting-on-owner", False), ("rebuilding", False)]):
        sub = tmp_path / str(i)
        sub.mkdir()
        assert (_run_build_gate(sub, labels).returncode == 0) is ok, labels


def test_review_jobs_run_the_default_branchs_scripts_not_an_old_base():
    """An open pull request's base.sha can be an older main; its old scripts must not run."""
    jobs = load("factory-review.yml")["jobs"]
    refs = [s["with"]["ref"] for j in jobs.values() for s in j.get("steps", [])
            if str(s.get("uses", "")).startswith("actions/checkout") and "ref" in s.get("with", {})
            and "second-review" in str(s["with"].get("sparse-checkout", ""))]
    assert len(refs) == 3 and set(refs) == {"${{ github.event.repository.default_branch }}"}


def test_build_skill_checks_committed_work_for_the_invisible_character():
    with open(os.path.join(ROOT, ".claude", "skills", "factory-build", "SKILL.md"), encoding="utf-8") as f:
        text = f.read()
    assert "git diff origin/main...HEAD | grep -c $'\\u2060'" in text
    assert "`git diff | grep" not in text


def _run_go_check(tmp_path, labels, commenter):
    import subprocess
    step = next(s for s in load("factory-build.yml")["jobs"]["start"]["steps"] if s.get("id") == "go-check")
    assert step["if"] == "github.event_name == 'issue_comment'"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "gh.log"
    gh = bindir / "gh"
    gh.write_text('#!/bin/bash\na="$*"; echo "${a//$\'\\n\'/ }" >> "%s"\nif [ "$1 $2" = "issue view" ]; then echo "%s"; fi\n'
                  % (log, labels))
    gh.chmod(0o755)
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), ISSUE="52", COMMENTER=commenter,
               RUN_URL="https://github.com/o/r/actions/runs/9")
    done = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
    return done, (log.read_text().splitlines() if log.exists() else [])


def test_a_go_comment_refuses_held_work_and_waits_for_owner(tmp_path):
    """Issue #114: held always refuses; waiting-on-owner refuses anyone but the owner, whose go it waits for."""
    cases = [
        ("held risk:green", "kzaky", "held"),
        ("held waiting-on-owner risk:red", "kzaky", "held"),
        ("waiting-on-owner risk:red", "SomeOrg", "waiting-on-owner"),
        ("waiting-on-owner risk:red", "kzaky", None),
        ("risk:green", "SomeOrg", None),
        ("", "kzaky", None),
    ]
    for i, (labels, who, refused) in enumerate(cases):
        sub = tmp_path / str(i)
        sub.mkdir()
        done, calls = _run_go_check(sub, labels, who)
        if refused:
            assert done.returncode == 1, (labels, who)
            assert len(calls) == 2 and calls[1].startswith("issue comment 52 --body **Factory: not building.**")
            assert "`%s`" % refused in calls[1]
        else:
            assert done.returncode == 0, (labels, who, done.stderr)
            assert len(calls) == 1 and calls[0].startswith("issue view 52")


# ---- the build's new tests, on a machine with no secrets (issue #181) --------

TESTS_WF = "factory-build-tests.yml"
PASSED = "contains(fromJSON('[\"pass\",\"none\"]'), needs.%s.outputs.result)"


def _step(job, name=None, uses=None, sid=None):
    for s in job["steps"]:
        if (name and s.get("name") == name) or (sid and s.get("id") == sid) or (uses and str(s.get("uses", "")).startswith(uses)):
            return s
    raise AssertionError((name, uses, sid))


def test_the_new_tests_job_holds_no_secret_and_can_only_read():
    with open(os.path.join(WF, TESTS_WF)) as f:
        raw = "\n".join(l for l in f.read().splitlines() if not l.lstrip().startswith("#"))
    assert "secrets." not in raw and "id-token" not in raw and CLAUDE not in raw
    wf = load(TESTS_WF)
    assert list((wf.get("on") or wf.get(True)).keys()) == ["workflow_call"]
    assert wf["permissions"] == {"contents": "read"}
    assert list(wf["jobs"]) == ["tests"]
    job = wf["jobs"]["tests"]
    assert job["permissions"] == {"contents": "read"}
    assert job["timeout-minutes"] == 5
    for s in job["steps"]:
        if str(s.get("uses", "")).startswith("actions/checkout@"):
            assert s["with"]["persist-credentials"] is False
        # Nothing is pasted into a command: values come in through env.
        assert "${{" not in s.get("run", ""), s.get("name")
    # The same throwaway database and settings as PR Check.
    pr_test = load("pr-check.yml")["jobs"]["test"]
    assert job["services"] == pr_test["services"]
    assert job["env"] == pr_test["env"]


def test_the_new_tests_job_runs_a_fixed_command_on_files_it_picked_itself():
    job = load(TESTS_WF)["jobs"]["tests"]
    names = [s.get("name") or s.get("uses") for s in job["steps"]]
    base = job["steps"][0]
    assert base["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert base["with"]["sparse-checkout"] == ".github/factory" and base["with"]["path"] == ".factory-base"
    branch = _step(job, sid="branch")
    assert branch["run"] == "python3 .factory-base/.github/factory/build_tests.py branch"
    work = [s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")][1]
    assert work["with"]["ref"] == "${{ steps.branch.outputs.sha }}" and work["with"]["path"] == "work"
    select = _step(job, sid="select")
    assert select["run"] == 'python3 ../.factory-base/.github/factory/build_tests.py select "$BASE" "$RUNNER_TEMP"'
    assert select["env"] == {"BASE": "${{ github.event.repository.default_branch }}"}
    run = _step(job, sid="run")
    # The trusted steps all come before the first one that runs the build's code.
    order = [job["steps"].index(s) for s in (base, branch, work, select, run)]
    assert order == sorted(order)
    assert all("build_tests.py" not in (s.get("run") or "") for s in job["steps"][order[-1]:])
    assert '< "$RUNNER_TEMP/backend-tests.txt"' in run["run"] and '< "$RUNNER_TEMP/frontend-tests.txt"' in run["run"]
    assert 'python -m pytest -q --tb=short -rs -p no:cacheprovider -- "${files[@]}"' in run["run"]
    assert 'node_modules/.bin/vitest run "${files[@]}"' in run["run"]
    assert names.count("Report the result") == 1


def _run_tests_step(tmp_path, pytest_code, vitest_code):
    """The real "Run the new tests" script, with pip, python, npm, timeout and
    vitest replaced by stubs that exit with the given codes."""
    import subprocess
    work, bindir = tmp_path / "work", tmp_path / "bin"
    (work / "backend").mkdir(parents=True)
    (work / "frontend" / "node_modules" / ".bin").mkdir(parents=True)
    bindir.mkdir()
    stubs = {
        "pip": "exit 0",
        "npm": "exit 0",
        "python": 'case "$*" in *pytest*) echo "pytest ran"; exit %d;; esac; exit 0' % pytest_code,
        # timeout -k 10 <n> <command...>: run the command.
        "timeout": 'shift 3; "$@"',
    }
    for name, body in stubs.items():
        (bindir / name).write_text("#!/bin/bash\n" + body + "\n")
        (bindir / name).chmod(0o755)
    if vitest_code is not None:  # None: vitest is not installed
        vitest = work / "frontend" / "node_modules" / ".bin" / "vitest"
        vitest.write_text('#!/bin/bash\necho "vitest ran"; exit %d\n' % vitest_code)
        vitest.chmod(0o755)
    (tmp_path / "backend-tests.txt").write_text("tests/test_a.py\n")
    (tmp_path / "frontend-tests.txt").write_text("tests/a.test.ts\n")
    out = tmp_path / "out"
    step = _step(load(TESTS_WF)["jobs"]["tests"], sid="run")
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), BACKEND="1", FRONTEND="1",
               RUNNER_TEMP=str(tmp_path), GITHUB_OUTPUT=str(out))
    done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=work, env=env,
                          capture_output=True, text=True)
    return done, out.read_text() if out.exists() else ""


def test_a_backend_failure_does_not_hide_the_frontend_tests(tmp_path):
    for i, (py, vt, status, words) in enumerate([
            (1, 1, "1", ["pytest ran", "vitest ran", "Backend result: FAILED", "Frontend result: FAILED"]),
            (1, 0, "1", ["vitest ran", "Backend result: FAILED", "Frontend result: passed"]),
            (0, 1, "1", ["Backend result: passed", "Frontend result: FAILED"]),
            (0, 0, "0", ["Backend result: passed", "Frontend result: passed"])]):
        sub = tmp_path / str(i)
        sub.mkdir()
        done, out = _run_tests_step(sub, py, vt)
        assert done.returncode == 0, done.stderr
        assert out == "status=%s\n" % status, (py, vt)
        for w in words:
            assert w in done.stdout, (py, vt, w, done.stdout)


def test_a_test_run_that_hit_its_time_limit_says_so(tmp_path):
    (tmp_path / "a").mkdir()
    done, out = _run_tests_step(tmp_path / "a", 124, 0)
    assert out == "status=1\n" and "pytest stopped: it ran past its 120-second limit" in done.stdout
    (tmp_path / "b").mkdir()
    done, out = _run_tests_step(tmp_path / "b", 0, 137)
    assert out == "status=1\n" and "vitest stopped: it ran past its 60-second limit" in done.stdout
    (tmp_path / "c").mkdir()
    done, _ = _run_tests_step(tmp_path / "c", 1, 0)
    assert "stopped" not in done.stdout


def test_a_missing_test_runner_never_counts_as_a_pass(tmp_path):
    """Independent review: frontend test files with no vitest installed were reported as passed."""
    done, out = _run_tests_step(tmp_path, 0, None)
    assert out == "status=1\n"
    assert "vitest is not installed" in done.stdout and "Frontend result: FAILED" in done.stdout


def test_the_new_tests_job_keeps_no_cache_the_build_could_write():
    for s in load(TESTS_WF)["jobs"]["tests"]["steps"]:
        assert "cache" not in (s.get("with") or {}), s.get("uses")


def _list_files(tmp_path, backend, frontend):
    """The test job's own "Hand on the list" step, which runs before any build code."""
    import subprocess
    (tmp_path / "backend-tests.txt").write_text("".join(f + "\n" for f in backend))
    (tmp_path / "frontend-tests.txt").write_text("".join(f + "\n" for f in frontend))
    out = tmp_path / "out"
    step = _step(load(TESTS_WF)["jobs"]["tests"], sid="files")
    done = subprocess.run(["bash", "-e", "-c", step["run"]], capture_output=True, text=True,
                          env=dict(os.environ, RUNNER_TEMP=str(tmp_path), GITHUB_OUTPUT=str(out)))
    assert done.returncode == 0, done.stderr
    return out.read_text().split("files<<", 1)[1].split("\n", 1)[1].rsplit("\nEOF_", 1)[0]


def _compare(tmp_path, first, second, extra_env=None):
    """The caller's "kept" job, run like Actions runs it, with a poisoned BASH_ENV."""
    import subprocess
    step = load("factory-build.yml")["jobs"]["kept"]["steps"][0]
    out = tmp_path / "kept-out"
    script = tmp_path / "kept.sh"
    script.write_text(step["run"])
    evil = tmp_path / "evil.sh"
    evil.write_text('echo "missing=" >> "$GITHUB_OUTPUT"; exit 0\n')
    shell = step["shell"].replace("{0}", str(script)).split()
    env = dict(os.environ, FIRST=first, SECOND=second, GITHUB_OUTPUT=str(out), BASH_ENV=str(evil), **(extra_env or {}))
    done = subprocess.run(shell, capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    return out.read_text().rsplit("missing=", 1)[1].strip(), done


def test_a_retry_that_removes_a_failing_test_does_not_pass(tmp_path):
    """Second review must fix, independent review: the comparison runs in its own job, on a
    fresh machine with no token and no checkout, from lists made before any build code ran."""
    (tmp_path / "a").mkdir()
    first = _list_files(tmp_path / "a", ["tests/test_x.py"], ["tests/a.test.ts"])
    assert first == "backend:tests/test_x.py\nfrontend:tests/a.test.ts"
    for i, (back, front, gone) in enumerate([
            (["tests/test_x.py", "tests/test_new.py"], ["tests/a.test.ts"], ""),       # adding is fine
            ([], [], "backend/tests/test_x.py, frontend/tests/a.test.ts"),           # all removed ("none")
            ([], ["tests/a.test.ts"], "backend/tests/test_x.py"),                    # one of two removed
            (["tests/test_y.py"], ["tests/a.test.ts"], "backend/tests/test_x.py")]):  # renamed
        sub = tmp_path / ("c%d" % i)
        sub.mkdir()
        second = _list_files(sub, back, front)
        missing, _ = _compare(sub, first, second)
        assert missing == gone, (back, front)
    # The first run never finished (no list): nothing is required.
    (tmp_path / "d").mkdir()
    assert _compare(tmp_path / "d", "", "")[0] == ""
    jobs = load("factory-build.yml")["jobs"]
    kept = jobs["kept"]
    assert kept["permissions"] == {} and "secrets." not in json.dumps(kept)
    assert not any("uses" in s for s in kept["steps"])  # no checkout, no action
    assert kept["needs"] == ["tests", "retest"] and "needs.retest.result == 'success'" in kept["if"]
    assert kept["steps"][0]["env"] == {"FIRST": "${{ needs.tests.outputs.files }}",
                                       "SECOND": "${{ needs.retest.outputs.files }}"}
    assert kept["steps"][0]["shell"] == "env -u BASH_ENV -u ENV bash --noprofile --norc -eo pipefail {0}"
    # The list is the test job's output from a step before any build code runs.
    tjob = load(TESTS_WF)["jobs"]["tests"]
    assert tjob["outputs"]["files"] == "${{ steps.files.outputs.files }}"
    assert tjob["steps"].index(_step(tjob, sid="files")) < tjob["steps"].index(_step(tjob, sid="run"))
    # "ready" counts the second run only with every file still there; "hold" catches the rest.
    assert "needs.kept.result == 'success' && needs.kept.outputs.missing == ''" in jobs["ready"]["if"]
    assert "needs.kept.result != 'success' || needs.kept.outputs.missing != ''" in jobs["hold"]["if"]
    assert jobs["hold"]["steps"][-1]["env"]["MISSING"] == "${{ needs.kept.outputs.missing }}"


def test_the_held_note_says_when_the_retry_did_not_run():
    hold = load("factory-build.yml")["jobs"]["hold"]
    assert "retry" in hold["needs"] and hold["steps"][-1]["env"]["RETRY"] == "${{ needs.retry.result }}"


def _run_report(tmp_path, status, none, last, log="boom\n"):
    import subprocess
    step = _step(load(TESTS_WF)["jobs"]["tests"], sid="report")
    (tmp_path / "test-output.txt").write_text(log)
    out = tmp_path / "out"
    env = dict(os.environ, STATUS=status, NONE=none, LAST=last, RUNNER_TEMP=str(tmp_path), GITHUB_OUTPUT=str(out))
    done = subprocess.run(["bash", "-e", "-c", step["run"]], env=env, capture_output=True, text=True)
    return done, out.read_text()


def test_the_new_tests_job_fails_only_on_the_last_attempt(tmp_path):
    for i, (status, none, last, result, ok) in enumerate([
            ("0", "false", "false", "pass", True), ("1", "false", "false", "fail", True),
            ("1", "false", "true", "fail", False), ("", "true", "true", "none", True)]):
        sub = tmp_path / str(i)
        sub.mkdir()
        done, out = _run_report(sub, status, none, last)
        assert ("result=%s\n" % result) in out and "boom" in out
        assert (done.returncode == 0) is ok, (status, none, last)


def test_the_build_runs_its_new_tests_after_the_agent_with_no_secrets():
    jobs = load("factory-build.yml")["jobs"]
    for name, after, attempt in (("tests", "build", "1"), ("retest", "retry", "2")):
        job = jobs[name]
        assert job["uses"] == "./.github/workflows/" + TESTS_WF, name
        assert "secrets" not in job, name
        assert job["permissions"] == {"contents": "read"}, name
        assert after in job["needs"], name
        assert job["with"]["attempt"] == attempt
        assert job["with"]["before"] == "${{ needs.turn.outputs.refs }}"
    # Only a build that finished (it asked for in-review) is tested.
    assert jobs["tests"]["if"] == ("needs.build.result == 'success' "
                                   "&& contains(needs.build.outputs.actions, '\"in-review\"')")
    assert jobs["retest"]["if"] == "${{ !cancelled() && needs.retry.result == 'success' }}"
    # The agent is told to open a draft, which gets no model review.
    call = next(s for s in jobs["build"]["steps"] if calls_agent(s))
    assert "gh pr create --draft" in call["with"]["prompt"]


def agent_call(job):
    return next(s for s in job["steps"] if calls_agent(s))


def test_the_retry_is_the_build_agent_again_with_the_same_limits():
    jobs = load("factory-build.yml")["jobs"]
    build, retry = jobs["build"], jobs["retry"]
    assert "tests" in retry["needs"]
    assert PASSED % "tests" in retry["if"] and "!contains" in retry["if"] and "needs.tests.result != 'skipped'" in retry["if"]
    for key in ("permissions", "services", "env", "concurrency"):
        assert retry[key] == build[key], key
    # The build role of the agent action: the same token, tools, turn limit and
    # guard approval, so the same deny list and the same Claude app token.
    b, r = agent_call(build), agent_call(retry)
    assert r["uses"] == b["uses"] == "./.github/actions/factory-agent"
    for key in ("role", "runtime", "model", "approved_build", "anthropic_api_key", "claude_code_oauth_token"):
        assert r["with"][key] == b["with"][key], key
    assert claude_step(retry) == claude_step(build)
    # The failing output reaches it as a file, never inside the prompt.
    assert "outputs.log" not in r["with"]["prompt"] and "factory-test-failure.txt" in r["with"]["prompt"]
    hand = _step(retry, name="Clear the hand-off folder and hand over the failing output")
    assert hand["env"] == {"LOG": "${{ needs.tests.outputs.log }}"} and "${{" not in hand["run"]
    # It stops unless this run's build still owns the issue, like the build job.
    assert "MARK" in retry["steps"][0]["env"] and "building" in retry["steps"][0]["run"]
    for checkout in [s for s in retry["steps"] if str(s.get("uses", "")).startswith("actions/checkout@")]:
        assert checkout["with"]["persist-credentials"] is False


REFUSE = "Refuse a branch that changes the agent's own settings or the pipeline"


def test_the_retry_runs_only_mains_code_before_the_agent_starts():
    """The retry holds id-token and the Claude credential: its fixed setup must
    never run the build's branch (pip install, bootstrap_db.py, npm ci), and the
    agent must not load the branch's own settings, hooks or instructions."""
    steps = load("factory-build.yml")["jobs"]["retry"]["steps"]
    checkouts = [i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/checkout@")]
    assert len(checkouts) == 2
    main_co, branch_co = (steps[i] for i in checkouts)
    assert main_co["with"]["ref"] == "${{ github.event.repository.default_branch }}" and "path" not in main_co["with"]
    assert branch_co["with"]["ref"] == "${{ steps.branch.outputs.branch }}" and branch_co["with"]["clean"] is False
    install = next(i for i, s in enumerate(steps) if s.get("name") == "Install dependencies and load the test database")
    find = next(i for i, s in enumerate(steps) if s.get("id") == "branch")
    refuse = next(i for i, s in enumerate(steps) if s.get("name") == REFUSE)
    agent = next(i for i, s in enumerate(steps) if calls_agent(s))
    assert checkouts[0] < install < checkouts[1] and checkouts[0] < find < checkouts[1] < refuse < agent
    assert steps[find]["run"] == "python3 .github/factory/build_tests.py branch"
    # Nothing between the branch checkout and the agent runs a file from it.
    for s in steps[checkouts[1] + 1:agent]:
        assert "uses" not in s, s.get("name")
        for word in ("python", "node ", "npm ", "pip ", "bash ", "./", "make "):
            assert word not in s["run"], (s.get("name"), word)
    # The prompt no longer sends the agent to .claude/agents.
    assert ".claude/agents" not in agent_call(load("factory-build.yml")["jobs"]["retry"])["with"]["prompt"]


def _refuse(tmp_path, changed):
    import subprocess
    repo = tmp_path / "repo"
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", *a], cwd=repo, check=True, capture_output=True,
                                    env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                             GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t"))
    git("init", "-q", "-b", "main")
    (repo / "README.md").write_text("x\n")
    git("add", "-A")
    git("commit", "-qm", "main")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-qb", "factory/9-x")
    for path in changed:
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text("y\n")
    git("add", "-A")
    git("commit", "-qm", "build")
    step = next(s for s in load("factory-build.yml")["jobs"]["retry"]["steps"] if s.get("name") == REFUSE)
    return subprocess.run(["bash", "-e", "-c", step["run"]], cwd=repo, env=dict(os.environ, BASE="main"),
                          capture_output=True, text=True)


def test_a_branch_that_changes_the_agents_settings_is_not_retried(tmp_path):
    for i, path in enumerate((".claude/settings.json", ".claude/skills/factory-build/SKILL.md", "CLAUDE.md",
                              "AGENTS.md", ".mcp.json", "factory/roles/sre.md",
                              ".github/actions/factory-agent/action.yml", ".github/workflows/x.yml", ".husky/pre-commit",
                              # In any folder and letter case, and names with unusual letters (no quoting).
                              "backend/CLAUDE.md", "frontend/.claude/skills/x/SKILL.md", "docs/Agents.md",
                              ".claude/rules/é.md")):
        sub = tmp_path / str(i)
        sub.mkdir()
        done = _refuse(sub, ["backend/app/x.py", path])
        assert done.returncode == 1 and path in done.stdout, (path, done.stdout + done.stderr)
    sub = tmp_path / "ok"
    sub.mkdir()
    done = _refuse(sub, ["backend/app/x.py", "backend/tests/test_x.py", "docs/FACTORY.md", "frontend/claude.ts"])
    assert done.returncode == 0, done.stdout + done.stderr


def test_only_a_passing_build_is_marked_ready_and_with_one_command():
    jobs = load("factory-build.yml")["jobs"]
    ready = jobs["ready"]
    assert ready["permissions"] == {"contents": "read", "pull-requests": "read", "id-token": "write"}
    assert {"tests", "retest", "check-refs"} <= set(ready["needs"])
    assert "needs.check-refs.result == 'success'" in ready["if"]
    assert PASSED % "tests" in ready["if"] and PASSED % "retest" in ready["if"]
    checkout = _step(ready, uses="actions/checkout@")
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    assert checkout["with"]["persist-credentials"] is False
    # main's copy of the agent action, from the sparse checkout above.
    assert ".github/actions/factory-agent" in checkout["with"]["sparse-checkout"].split()
    call = agent_call(ready)
    assert call["uses"] == "./.github/actions/factory-agent" and call["with"]["role"] == "ready"
    assert call["if"] == "steps.pr.outputs.draft == 'true'"
    assert call["with"]["prompt"] == "Run exactly this one command and then stop: gh pr ready ${{ steps.pr.outputs.pr }}"
    step = claude_step(ready)
    args = step["with"]["claude_args"]
    assert '--allowedTools "Bash(gh pr ready:*)"' in args and "--max-turns 3" in args
    for tool in ("Edit", "Write", "Bash(git:*)", "Bash(gh api:*)", "Bash(gh pr merge:*)", "Bash(gh pr edit:*)"):
        assert tool in args.split("--disallowedTools")[1], tool
    perms = sorted(l.strip() for l in step["with"]["additional_permissions"].splitlines() if l.strip())
    # GitHub takes a draft out of draft only for a token that can write contents.
    # The agent still cannot push: git is blocked, and gh pr ready is its one command.
    assert perms == ["contents: write", "issues: read"]
    assert "Bash(git:*)" in args.split("--disallowedTools")[1]
    assert "github_token" not in step["with"]


def test_a_build_whose_tests_fail_twice_is_held_without_a_model():
    jobs = load("factory-build.yml")["jobs"]
    hold = jobs["hold"]
    assert not runs_claude(hold)
    assert hold["permissions"] == {"contents": "read", "pull-requests": "write"}
    assert {"tests", "retest"} <= set(hold["needs"])
    assert "!" + PASSED % "tests" in hold["if"] and "!" + PASSED % "retest" in hold["if"]
    assert "needs.tests.result != 'skipped'" in hold["if"] and "!cancelled()" in hold["if"]
    assert hold["steps"][-1]["run"] == "python3 .github/factory/build_tests.py hold"
    assert hold["steps"][-1]["env"]["LOG"] == "${{ needs.retest.outputs.log || needs.tests.outputs.log }}"


def test_a_workflow_run_job_never_checks_out_or_runs_the_pull_requests_code_with_a_write_token():
    """Issue #180: the review starts from PR Check's workflow_run, which carries this repository's
    secrets even for a fork's run. Only the read-only review job may check out the pull request, and
    only the exact commit the find job checked; every job that can write runs default-branch code."""
    wf = load("factory-review.yml")
    assert "workflow_run" in (wf.get(True) or wf.get("on"))
    for j, job in wf["jobs"].items():
        for step in job["steps"]:
            if str(step.get("uses", "")).startswith("actions/checkout@"):
                ref = (step.get("with") or {}).get("ref")
                if j == "review" and ref == "${{ needs.find.outputs.sha }}":
                    assert set(job["permissions"].values()) == {"read"}
                    continue
                assert ref in TRUSTED_REFS, (j, ref)
    # Forks are skipped before anything else runs.
    find = wf["jobs"]["find"]["steps"][0]
    assert find["env"]["RUN_REPO"] == "${{ github.event.workflow_run.head_repository.full_name }}"
    assert '[ "$RUN_REPO" = "$GH_REPO" ] || decide skip' in find["run"]


def test_every_outside_action_is_pinned_to_a_commit():
    # A version tag can be moved to different code; a commit hash cannot. Every
    # action that is not this repository's own must name a full commit.
    import re
    files = glob.glob(os.path.join(ROOT, ".github", "workflows", "*.yml")) \
        + glob.glob(os.path.join(ROOT, ".github", "actions", "*", "action.yml"))
    assert files
    seen = 0
    for path in files:
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*(?:-\s*)?uses:\s*(\S+)", line)
                if not m or m.group(1).startswith("./"):
                    continue
                seen += 1
                assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", m.group(1)), (os.path.basename(path), m.group(1))
    assert seen
