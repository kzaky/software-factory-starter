"""Work already under way is never planned or started twice, and builds wait
their turn on the shared Claude token (docs/FACTORY.md, "The queue" and
"Steps 3 and 4").

Run: python -m pytest .github/factory -q -p no:cacheprovider

Each test runs the workflow's own script against a fake `gh` that answers
from fixed data and logs what it was asked to do.
"""
import glob
import json
import os
import subprocess

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WF = os.path.join(ROOT, ".github", "workflows")


def load(name):
    with open(os.path.join(WF, name)) as f:
        return yaml.safe_load(f)


def step_named(workflow, job, name):
    return next(s for s in load(workflow)["jobs"][job]["steps"] if s.get("name") == name)


def fake_gh(tmp_path, script):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    gh = bindir / "gh"
    gh.write_text("#!/bin/bash\n" + script)
    gh.chmod(0o755)
    # GitHub's Ubuntu machines have timeout; a stand-in keeps the tests
    # running elsewhere (it drops the limit and runs the command).
    shim = bindir / "timeout"
    shim.write_text('#!/bin/bash\nshift\nexec "$@"\n')
    shim.chmod(0o755)
    return str(bindir)


def run(tmp_path, bindir, code, **env):
    full = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), GH_REPO="o/r",
                GITHUB_OUTPUT=str(tmp_path / "out"), **env)
    # As GitHub runs a step: bash -e -o pipefail, stopping at the first failing command.
    return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", code], env=full,
                          capture_output=True, text=True, cwd=tmp_path)


def labels(*names):
    return [{"name": n} for n in names]


# The queue -------------------------------------------------------------------

def _queue(tmp_path, flight, queued, pr_numbers, limit="3", red_limit="3"):
    (tmp_path / "flight.json").write_text(json.dumps(flight))
    (tmp_path / "queued.json").write_text(json.dumps(queued))
    log = tmp_path / "gh.log"
    bindir = fake_gh(tmp_path, f"""
echo "$*" >> {log}
case "$*" in
  *"--label from-queue"*) cat {tmp_path / 'flight.json'} ;;
  *"--label queue"*) cat {tmp_path / 'queued.json'} ;;
  "pr list"*) echo '{json.dumps(pr_numbers)}' ;;
esac
""")
    code = step_named("factory-queue.yml", "next", "Fill free slots from the queue")["run"]
    code = code.replace("${{ github.event.repository.default_branch }}", "main")
    done = run(tmp_path, bindir, code, LIMIT=limit, RED_LIMIT=red_limit)
    calls = log.read_text().splitlines() if log.exists() else []
    started = [c.split()[2] for c in calls if c.startswith("issue edit")]
    return done, started


def test_the_queue_skips_items_already_under_way(tmp_path):
    queued = [
        {"number": 81, "labels": labels("risk:green", "queue", "from-queue")},
        {"number": 83, "labels": labels("risk:green", "queue")},  # has an open factory/83- PR
        {"number": 90, "labels": labels("risk:green", "queue", "building")},
        {"number": 91, "labels": labels("risk:green", "queue", "in-review")},
        {"number": 92, "labels": labels("risk:green", "queue", "needs-spec")},
        {"number": 93, "labels": labels("risk:green", "queue", "held")},
        {"number": 99, "labels": labels("risk:green", "queue")},
    ]
    done, started = _queue(tmp_path, [], queued, ["83"])
    assert done.returncode == 0, done.stderr
    assert started == ["99"], done.stdout


def test_a_red_item_whose_waiting_label_was_removed_still_counts_as_waiting(tmp_path):
    flight = [
        {"number": 10, "labels": labels("risk:red", "from-queue")},  # idle: waiting for go
        {"number": 11, "labels": labels("risk:red", "from-queue", "waiting-on-owner")},
        {"number": 12, "labels": labels("risk:red", "from-queue", "building")},  # active
    ]
    queued = [{"number": 50, "labels": labels("risk:green", "queue")}]
    done, started = _queue(tmp_path, flight, queued, [])
    assert "In flight: 1 of 3. Red items waiting for go: 2 of 3." in done.stdout, done.stdout
    assert started == ["50"]


# The plan step ---------------------------------------------------------------

def _plan_gate(tmp_path, issue_labels, pr=""):
    bindir = fake_gh(tmp_path, f"""
case "$*" in
  "issue view"*) echo "{issue_labels}" ;;
  "pr list"*) echo "{pr}" ;;
esac
""")
    step = next(s for s in load("factory-plan.yml")["jobs"]["plan"]["steps"] if s.get("id") == "cred")
    done = run(tmp_path, bindir, step["run"], K="key", T="", ISSUE="52")
    out = (tmp_path / "out").read_text() if (tmp_path / "out").exists() else ""
    return done, "ok=true" in out


def test_the_plan_step_does_not_plan_work_already_under_way(tmp_path):
    for i, (issue_labels, pr, ok) in enumerate([
        ("risk:red from-queue needs-spec", "", True),
        ("risk:red from-queue in-review", "", False),
        ("risk:red building", "", False),
        ("risk:red needs-spec", "256", False),
    ]):
        sub = tmp_path / str(i)
        sub.mkdir()
        done, planned = _plan_gate(sub, issue_labels, pr)
        assert done.returncode == 0, done.stderr
        assert planned is ok, (issue_labels, pr, done.stdout)


# Waiting for a build slot ------------------------------------------------------

FAKE_RUNS_API = r"""
import json, sys
args = sys.argv[1:]
d = sys.argv[0].rsplit("/", 1)[0]
with open(d + "/calls.log", "a") as f:
    f.write(" ".join(args) + "\n")
flag = d + "/failed-once"
import os
if os.path.exists(d + "/fail-first") and not os.path.exists(flag):
    open(flag, "w").close()
    sys.stderr.write("HTTP 502\n")
    sys.exit(1)
runs = json.load(open(d + "/runs.json"))
by_id = {str(r["databaseId"]): r for r in runs}
path = [a for a in args if a.startswith("repos/")][0]
if "/workflows/" in path:
    for r in runs:
        print(r["databaseId"], r["status"], r["createdAt"])
else:
    rid = path.rsplit("/", 1)[1]
    later = d + "/later.json"
    if os.path.exists(later):
        by_id.update({str(r["databaseId"]): r for r in json.load(open(later))})
    key = "created_at" if ".created_at" in args else "status"
    print(by_id[rid]["createdAt"] if key == "created_at" else by_id[rid]["status"])
"""


def _turn(tmp_path, runs, fail_first=False, max_="2", me="500", limit="30", later=None):
    bindir = fake_gh(tmp_path, 'exec python3 "$(dirname "$0")/fake_api.py" "$@"\n')
    with open(os.path.join(bindir, "fake_api.py"), "w") as f:
        f.write(FAKE_RUNS_API)
    with open(os.path.join(bindir, "runs.json"), "w") as f:
        json.dump(runs, f)
    if later is not None:
        with open(os.path.join(bindir, "later.json"), "w") as f:
            json.dump(later, f)
    if fail_first:
        open(os.path.join(bindir, "fail-first"), "w").close()
    code = step_named("factory-build.yml", "turn", "Wait until fewer than the limit of older builds are running")["run"]
    done = run(tmp_path, bindir, code, MAX=max_, ME=me, WAIT_SECONDS="0", WAIT_LIMIT_SECONDS=limit)
    calls = open(os.path.join(bindir, "calls.log")).read().splitlines() if os.path.exists(
        os.path.join(bindir, "calls.log")) else []
    return done, calls


def _r(i, created, status="in_progress"):
    return {"databaseId": i, "createdAt": created, "status": status}


def test_a_build_starts_when_fewer_than_the_limit_of_older_builds_run(tmp_path):
    runs = [_r(500, "2026-12-28T10:00:00Z"), _r(400, "2026-12-28T09:59:00Z"),
            _r(600, "2026-12-28T10:01:00Z"), _r(300, "2026-12-28T09:58:00Z", "completed")]
    done, _ = _turn(tmp_path, runs)
    assert done.returncode == 0 and "1 older build(s) running, limit 2: starting." in done.stdout, done.stdout


def test_a_queued_older_build_and_a_same_second_older_run_both_count(tmp_path):
    runs = [_r(500, "2026-12-28T10:00:00Z"), _r(400, "2026-12-28T09:59:00Z", "queued"),
            _r(499, "2026-12-28T10:00:00Z"), _r(501, "2026-12-28T10:00:00Z")]
    done, _ = _turn(tmp_path, runs, limit="2")  # never frees up: a round or two is enough
    # 400 (queued) and 499 (same second, lower id) are older; 501 is not.
    assert "2 older builds running, limit 2: waiting (round 1)." in done.stdout, done.stdout
    assert "starting anyway" in done.stdout and done.returncode == 0


def test_a_github_error_while_waiting_never_drops_the_build(tmp_path):
    done, _ = _turn(tmp_path, [_r(500, "2026-12-28T10:00:00Z")], fail_first=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Could not ask GitHub which builds are running: trying again (round 1). GitHub said: HTTP 502" in done.stdout
    assert "0 older build(s) running, limit 2: starting." in done.stdout


def test_ten_waiting_builds_stay_well_inside_githubs_request_allowance(tmp_path):
    # Ten older builds still running. The list is taken once; each round then asks about
    # only as many builds as the limit, so a round costs MAX requests, every 3 minutes.
    runs = [_r(500, "2026-12-28T10:00:00Z")] + [_r(400 + n, "2026-12-28T09:%02d:00Z" % n) for n in range(10)]
    done, calls = _turn(tmp_path, runs, limit="2")
    listing = [c for c in calls if "/workflows/" in c]
    status = [c for c in calls if c.endswith("--jq .status")]
    rounds = done.stdout.count("waiting (round")
    assert rounds >= 1 and len(listing) == 1 and len(status) == 2 * rounds, (rounds, calls)
    step = step_named("factory-build.yml", "turn", "Wait until fewer than the limit of older builds are running")
    assert 'wait_s="${WAIT_SECONDS:-180}"' in step["run"]
    # 80 minutes of rounds every 3 minutes, 2 requests each, plus the listing: about 60 an hour.
    assert "gh run list" not in step["run"]


def test_a_finished_build_frees_its_slot_and_is_not_asked_about_again(tmp_path):
    runs = [_r(500, "2026-12-28T10:00:00Z"), _r(400, "2026-12-28T09:59:00Z"), _r(401, "2026-12-28T09:59:30Z")]
    done, calls = _turn(tmp_path, runs, later=[_r(400, "2026-12-28T09:59:00Z", "completed")])
    assert "1 older build(s) running, limit 2: starting." in done.stdout, done.stdout


def test_a_build_newer_than_this_one_is_never_counted(tmp_path):
    runs = [_r(500, "2026-12-28T10:00:00Z"), _r(600, "2026-12-28T10:05:00Z"), _r(700, "2026-12-28T10:06:00Z")]
    done, calls = _turn(tmp_path, runs)
    assert "0 older build(s) running" in done.stdout and not [c for c in calls if c.endswith("--jq .status")]


def test_a_bad_parallel_setting_falls_back_instead_of_failing_the_build(tmp_path):
    done, _ = _turn(tmp_path, [_r(500, "2026-12-28T10:00:00Z")], max_="0")
    assert done.returncode == 0 and "using 2" in done.stdout, done.stdout


def test_the_build_waits_its_turn_and_checks_out_todays_main():
    jobs = load("factory-build.yml")["jobs"]
    assert jobs["build"]["needs"] == ["start", "turn"]
    assert jobs["turn"]["permissions"] == {"actions": "read", "contents": "read"}
    # The branch check compares with a list taken after the wait, not before it.
    names = [s.get("name") for s in jobs["turn"]["steps"]]
    assert names.index("List every branch and tag before the build") > names.index(
        "Wait until fewer than the limit of older builds are running")
    assert "refs" not in jobs["start"]["outputs"]
    assert jobs["check-refs"]["steps"][-1]["env"]["BEFORE"] == "${{ needs.turn.outputs.refs }}"
    # And the time it counts pushes and open pull requests from is taken then too.
    assert jobs["check-refs"]["steps"][-1]["env"]["STARTED"] == "${{ needs.turn.outputs.started }}"
    assert jobs["turn"]["outputs"]["started"] == "${{ steps.refs.outputs.started }}"
    assert "started" not in jobs["start"]["outputs"]
    checkout = next(s for s in jobs["build"]["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "${{ github.event.repository.default_branch }}"


def _gate(tmp_path, newest):
    bindir = fake_gh(tmp_path, 'case "$*" in *timeline*) echo 7; echo %s;; *) echo "building held risk:red";; esac\n' % newest)
    step = load("factory-build.yml")["jobs"]["build"]["steps"][0]
    done = run(tmp_path, bindir, step["run"], ISSUE="52", MARK="42")
    out = (tmp_path / "out").read_text() if (tmp_path / "out").exists() else ""
    return done, out


def test_a_build_put_on_hold_while_it_waited_does_not_start(tmp_path):
    done, out = _gate(tmp_path, "42")
    assert done.returncode == 1 and "stopped=held" in out and "superseded" not in out, done.stdout


def test_an_old_rerun_on_a_held_issue_still_leaves_the_newer_build_alone(tmp_path):
    done, out = _gate(tmp_path, "57")
    assert done.returncode == 1 and "superseded=true" in out and "stopped=held" not in out


def test_the_issue_is_told_it_was_put_on_hold_not_that_nothing_was_written(tmp_path):
    bindir = fake_gh(tmp_path, 'echo "$*" >> %s\n' % (tmp_path / "gh.log"))
    env = dict(BUILD_STOPPED="held", REFS_RESULT="success", FACTORY_BODY="", FACTORY_ACTIONS="", GITHUB_RUN_ID="9")
    done = run(tmp_path, bindir, "python3 %s --step build --issue 52 --dry-run" %
               os.path.join(ROOT, ".github", "factory", "factory_output.py"), **env)
    said = done.stdout + done.stderr
    assert "put on hold" in said and "wrote no output" not in said, said
    wf = load("factory-build.yml")["jobs"]
    assert wf["build"]["outputs"]["stopped"] == "${{ steps.gate.outputs.stopped }}"
    apply_env = next(s for s in wf["apply"]["steps"] if "factory_output.py" in str(s.get("run", "")))["env"]
    assert apply_env["BUILD_STOPPED"] == "${{ needs.build.outputs.stopped }}"


def test_the_plan_step_plans_anyway_when_github_cannot_answer(tmp_path):
    bindir = fake_gh(tmp_path, 'echo "HTTP 502" >&2; exit 1\n')
    step = next(s for s in load("factory-plan.yml")["jobs"]["plan"]["steps"] if s.get("id") == "cred")
    done = run(tmp_path, bindir, step["run"], K="key", T="", ISSUE="52", RETRY_SECONDS="0")
    assert done.returncode == 0 and "ok=true" in (tmp_path / "out").read_text(), done.stdout


def _snapshot(tmp_path, fails):
    """Runs the wait job's branch-list step with check_refs.py failing `fails` times first."""
    count = tmp_path / "count"
    count.write_text("0")
    (tmp_path / ".github" / "factory").mkdir(parents=True)
    (tmp_path / ".github" / "factory" / "check_refs.py").write_text(
        "import sys\nn = int(open(%r).read()) + 1\nopen(%r, 'w').write(str(n))\n"
        "sys.exit(1) if n <= %d else print('abc refs/heads/main')\n" % (str(count), str(count), fails))
    step = step_named("factory-build.yml", "turn", "List every branch and tag before the build")
    done = run(tmp_path, fake_gh(tmp_path, ""), step["run"], RETRY_SECONDS="0")
    out = (tmp_path / "out").read_text() if (tmp_path / "out").exists() else ""
    return done, out


def test_one_github_error_after_the_wait_does_not_lose_the_build(tmp_path):
    done, out = _snapshot(tmp_path, 2)
    assert done.returncode == 0 and "abc refs/heads/main" in out and "started=20" in out, done.stdout


def test_a_build_that_never_started_says_so_on_the_issue(tmp_path):
    bindir = fake_gh(tmp_path, "")
    env = dict(TURN_RESULT="failure", REFS_RESULT="skipped", FACTORY_BODY="", FACTORY_ACTIONS="", GITHUB_RUN_ID="9")
    done = run(tmp_path, bindir, "python3 %s --step build --issue 52 --dry-run" %
               os.path.join(ROOT, ".github", "factory", "factory_output.py"), **env)
    said = done.stdout + done.stderr
    assert "did not start" in said and "branches the build pushed to" not in said, said
    apply = load("factory-build.yml")["jobs"]["apply"]
    assert "turn" in apply["needs"]
    step = next(s for s in apply["steps"] if "factory_output.py" in str(s.get("run", "")))
    assert step["env"]["TURN_RESULT"] == "${{ needs.turn.result }}"


def test_a_build_whose_issue_was_closed_while_it_waited_does_not_start(tmp_path):
    bindir = fake_gh(tmp_path, 'case "$*" in *timeline*) echo 42;; *) echo "building risk:red state:CLOSED";; esac\n')
    step = load("factory-build.yml")["jobs"]["build"]["steps"][0]
    done = run(tmp_path, bindir, step["run"], ISSUE="52", MARK="42")
    assert done.returncode == 1 and "stopped=closed" in (tmp_path / "out").read_text(), done.stdout
    env = dict(BUILD_STOPPED="closed", REFS_RESULT="success", FACTORY_BODY="", FACTORY_ACTIONS="", GITHUB_RUN_ID="9")
    said = run(tmp_path, fake_gh(tmp_path / "x", "") if (tmp_path / "x").mkdir() is None else None,
               "python3 %s --step build --issue 52 --dry-run" %
               os.path.join(ROOT, ".github", "factory", "factory_output.py"), **env)
    assert "was closed while the build waited" in said.stdout + said.stderr


def test_a_refused_plan_says_why_on_the_issue(tmp_path):
    done, planned = _plan_gate(tmp_path, "risk:red needs-spec", "256")
    assert not planned and "refused=pr256" in (tmp_path / "out").read_text()
    job = load("factory-plan.yml")["jobs"]["refused"]
    assert job["permissions"] == {"contents": "read", "issues": "write"} and "steps" in job
    assert load("factory-plan.yml")["jobs"]["plan"]["outputs"]["refused"] == "${{ steps.cred.outputs.refused }}"
    log = tmp_path / "said.log"
    bindir = fake_gh(tmp_path / "y" if (tmp_path / "y").mkdir() is None else None, 'echo "$*" >> %s\n' % log)
    for why, expect in (("building", "labelled `building`"), ("pr256", "open pull request, #256")):
        done = run(tmp_path, bindir, job["steps"][0]["run"], ISSUE="52", WHY=why)
        assert done.returncode == 0, done.stderr
        assert expect in log.read_text() and "--remove-label needs-spec" in log.read_text()
    assert run(tmp_path, bindir, job["steps"][0]["run"], ISSUE="52", WHY="pr1;rm").returncode != 0


def test_a_whole_build_re_run_is_refused_so_it_cannot_skip_the_line():
    start = load("factory-build.yml")["jobs"]["start"]
    first = start["steps"][0]
    assert first["if"] == "github.run_attempt != '1'" and "exit 1" in first["run"] and "ready" in first["run"]


def test_building_taken_off_a_waiting_build_gets_the_right_note(tmp_path):
    bindir = fake_gh(tmp_path, 'echo "risk:red"\n')
    step = load("factory-build.yml")["jobs"]["build"]["steps"][0]
    done = run(tmp_path, bindir, step["run"], ISSUE="52", MARK="42")
    assert done.returncode == 1 and "stopped=unlabelled" in (tmp_path / "out").read_text()
    env = dict(BUILD_STOPPED="unlabelled", REFS_RESULT="success", FACTORY_BODY="", FACTORY_ACTIONS="", GITHUB_RUN_ID="9")
    (tmp_path / "z").mkdir()
    said = run(tmp_path, fake_gh(tmp_path / "z", ""), "python3 %s --step build --issue 52 --dry-run" %
               os.path.join(ROOT, ".github", "factory", "factory_output.py"), **env)
    out = said.stdout + said.stderr
    assert "taken off while the build waited" in out.replace("\n", " ") and "wrote no output" not in out, out


def _own(tmp_path, newest):
    bindir = fake_gh(tmp_path, 'echo 7; echo %s\n' % newest)
    step = next(s for s in load("factory-build.yml")["jobs"]["apply"]["steps"] if s.get("id") == "own")
    done = run(tmp_path, bindir, step["run"], ISSUE="52", MARK="42", RETRY_SECONDS="0")
    return done, (tmp_path / "out").read_text() if (tmp_path / "out").exists() else ""


def test_a_cancelled_old_build_leaves_the_newer_builds_labels_alone(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    done, out = _own(tmp_path / "a", "57")
    assert done.returncode == 0 and "newer=true" in out
    done, out = _own(tmp_path / "b", "42")
    assert done.returncode == 0 and "newer" not in out
    apply = next(s for s in load("factory-build.yml")["jobs"]["apply"]["steps"] if "factory_output.py" in str(s.get("run")))
    assert apply["if"] == "steps.own.outputs.newer != 'true'"


def test_one_github_error_when_the_turn_comes_does_not_lose_the_build(tmp_path):
    flag = tmp_path / "failed"
    bindir = fake_gh(tmp_path, 'if [ ! -e %s ]; then touch %s; echo "HTTP 502" >&2; exit 1; fi\n'
                               'case "$*" in *timeline*) echo 42;; *) echo "building risk:red state:OPEN";; esac\n'
                     % (flag, flag))
    step = load("factory-build.yml")["jobs"]["build"]["steps"][0]
    done = run(tmp_path, bindir, step["run"], ISSUE="52", MARK="42", RETRY_SECONDS="0")
    assert done.returncode == 0, done.stdout + done.stderr


def test_github_silent_three_times_when_the_turn_comes_says_so(tmp_path):
    bindir = fake_gh(tmp_path, 'echo "HTTP 502" >&2; exit 1\n')
    step = load("factory-build.yml")["jobs"]["build"]["steps"][0]
    done = run(tmp_path, bindir, step["run"], ISSUE="52", MARK="42", RETRY_SECONDS="0")
    assert done.returncode == 1 and "stopped=github" in (tmp_path / "out").read_text()
    env = dict(BUILD_STOPPED="github", REFS_RESULT="success", FACTORY_BODY="", FACTORY_ACTIONS="", GITHUB_RUN_ID="9")
    (tmp_path / "z").mkdir()
    said = run(tmp_path, fake_gh(tmp_path / "z", ""), "python3 %s --step build --issue 52 --dry-run" %
               os.path.join(ROOT, ".github", "factory", "factory_output.py"), **env)
    assert "did not answer" in said.stdout + said.stderr


# Permissions -------------------------------------------------------------------

def test_every_job_that_lists_pull_requests_may_read_them():
    for path in sorted(glob.glob(os.path.join(WF, "*.yml"))):
        with open(path) as f:
            wf = yaml.safe_load(f)
        for name, job in wf.get("jobs", {}).items():
            code = "\n".join(str(s.get("run", "")) for s in job.get("steps", []))
            if "gh pr list" in code or "gh pr view" in code:
                perms = job.get("permissions", wf.get("permissions"))
                assert isinstance(perms, dict) and perms.get("pull-requests") in ("read", "write"), (path, name)
