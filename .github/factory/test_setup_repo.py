"""scripts/setup_repo.sh: the labels and the branch rule it writes match what the
factory reads. The script is run against a stand-in `gh` that records its calls."""
import json
import os
import re
import stat
import subprocess

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(ROOT, "scripts", "setup_repo.sh")

FAKE_GH = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$GH_LOG"
case "$*" in
  *branches/*/protection*) cat > "$GH_PAYLOAD" ;;
  "repo view"*) echo "someone/their-repo" ;;
esac
"""


def run(tmp_path, *args):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    log, payload = tmp_path / "gh.log", tmp_path / "payload.json"
    log.write_text("")
    env = {"PATH": f"{bin_dir}:{os.environ['PATH']}", "GH_LOG": str(log), "GH_PAYLOAD": str(payload)}
    r = subprocess.run(["bash", SCRIPT, *args], env=env, capture_output=True, text=True)
    return r, log.read_text().splitlines(), (json.loads(payload.read_text()) if payload.exists() else None)


def readme_labels():
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        text = f.read()
    table = text.split("| Label | Meaning |", 1)[1].split("\n## ", 1)[0]
    names = set()
    for row in table.splitlines():
        if row.startswith("| `"):
            names.update(re.findall(r"`([^`]+)`", row.split("|")[1]))
    return names


def test_it_creates_the_labels_the_readme_lists_and_the_stub_label(tmp_path):
    r, calls, _ = run(tmp_path, "--repo", "someone/their-repo")
    assert r.returncode == 0, r.stderr
    created = {c.split()[2] for c in calls if c.startswith("label create ")}
    assert created == readme_labels() | {"stub:changes"}
    assert all("--force" in c and "--repo someone/their-repo" in c for c in calls if c.startswith("label create "))


def test_the_branch_rule_requires_the_four_checks_the_workflows_report(tmp_path):
    r, calls, rule = run(tmp_path, "--repo", "someone/their-repo")
    assert r.returncode == 0, r.stderr
    assert any("-X PUT repos/someone/their-repo/branches/main/protection" in c for c in calls)
    required = set(rule["required_status_checks"]["contexts"])
    assert required == {"Tests", "Frontend Type Check", "Sensitive files approved", "Factory review verdict"}
    # Three are job names. The fourth is written onto the commit by the review workflow.
    job_names = set()
    wf_dir = os.path.join(ROOT, ".github", "workflows")
    review = ""
    for name in os.listdir(wf_dir):
        with open(os.path.join(wf_dir, name), encoding="utf-8") as f:
            text = f.read()
        if name == "factory-review.yml":
            review = text
        for job in (yaml.safe_load(text).get("jobs") or {}).values():
            job_names.add(job.get("name"))
    assert required - {"Factory review verdict"} <= job_names
    assert "Factory review verdict" in review
    reviews = rule["required_pull_request_reviews"]
    assert reviews["require_code_owner_reviews"] is True and reviews["required_approving_review_count"] == 0
    assert rule["allow_force_pushes"] is False and rule["allow_deletions"] is False
    assert rule["enforce_admins"] is False


def test_a_dry_run_changes_nothing_and_the_stub_is_opt_in(tmp_path):
    r, calls, rule = run(tmp_path, "--repo", "someone/their-repo", "--dry-run", "--stub")
    assert r.returncode == 0, r.stderr
    assert calls == [] and rule is None
    assert "would run: gh label create needs-spec" in r.stdout
    assert "Factory review verdict" in r.stdout and "FACTORY_AGENT" in r.stdout

    r, calls, _ = run(tmp_path, "--repo", "someone/their-repo")
    assert not any(c.startswith("variable set") for c in calls)
    r, calls, rule = run(tmp_path, "--repo", "someone/their-repo", "--stub", "--enforce-admins", "--no-branch-rule")
    assert "variable set FACTORY_AGENT --repo someone/their-repo --body review=stub" in calls
    assert not any("protection" in c for c in calls)


def test_it_never_sets_a_secret_and_refuses_an_unknown_option(tmp_path):
    r, calls, _ = run(tmp_path, "--repo", "someone/their-repo", "--stub")
    assert not any(c.startswith("secret") for c in calls)
    r, calls, _ = run(tmp_path, "--repo", "someone/their-repo", "--delete-everything")
    assert r.returncode == 2 and calls == []
