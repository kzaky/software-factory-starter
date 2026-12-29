"""Tests for ci_changes.py: a code change must always run every check."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import ci_changes as c  # noqa: E402


def test_docs_only_true():
    assert c.docs_only(["docs/FACTORY.md"], 1, 1)
    assert c.docs_only(["docs/a/b.png", "README.md", "CHANGELOG.md"], 3, 3)


def test_code_change_runs_everything():
    assert not c.docs_only(["backend/app/main.py"], 1, 1)
    assert not c.docs_only(["docs/FACTORY.md", "backend/app/main.py"], 2, 2)
    assert not c.docs_only(["frontend/package.json"], 1, 1)


def test_workflows_and_scripts_are_never_docs():
    assert not c.docs_only([".github/workflows/pr-check.yml"], 1, 1)
    assert not c.docs_only([".github/pull_request_template.md"], 1, 1)
    assert not c.docs_only([".github/scripts/ci_changes.py"], 1, 1)


def test_markdown_outside_the_root_is_code():
    for p in [".claude/skills/x/SKILL.md", "factory/notes.md", "backend/README.md",
              "CLAUDE.md/../backend/x.py", "frontend/docs.md"]:
        assert not c.docs_only([p], 1, 1), p


def test_runbooks_and_scripts_under_docs_are_code():
    # docs/runbooks/ holds scripts run against production; a script is code
    # wherever it lives, so its tests must never be skipped.
    for p in ["docs/runbooks/restore-drill-verify.sh", "docs/runbooks/README.md",
              "docs/runbooks/notes.txt", "docs/tool.sh", "docs/a/fix.py",
              "docs/helper.js", "docs/run.mjs", "docs/x.ts", "docs/setup.ps1",
              "docs/Makefile", "docs/config.yml", "docs/data.json", "docs/drill.bash"]:
        assert not c.docs_only([p], 1, 1), p
    assert not c.docs_only(["docs/RESTORE_RUNBOOK.md", "docs/runbooks/x.sh"], 2, 2)
    # Plain reading material elsewhere under docs/ is still docs.
    assert c.docs_only(["docs/RESTORE_RUNBOOK.md", "docs/img/A.PNG", "docs/n.txt"], 3, 3)


def test_rename_from_code_into_docs_is_code():
    # One renamed file, two names listed: the old name is code.
    assert not c.docs_only(["docs/moved.md", "backend/app/old.py"], 1, 1)


def test_rename_within_docs_is_docs():
    assert c.docs_only(["docs/new.md", "docs/old.md"], 1, 1)


def test_fails_closed_when_unsure():
    assert not c.docs_only([], 0, 0)
    assert not c.docs_only(["", "  "], 1, 1)
    assert not c.docs_only(["docs/a.md"], 3, 1)       # list shorter than the real count
    assert not c.docs_only(["docs/a.md"], 1, 2)       # counts disagree
    assert not c.docs_only(["docs/a.md"], "many", 1)  # unreadable count
    assert not c.docs_only(["docs/a.md"], 1, None)    # no entry count given
    assert not c.docs_only(["docs/a.md"], None, 1)
    assert not c.docs_only(["docs/../backend/x.py"], 1, 1)
    assert not c.docs_only(["/docs/a.md"], 1, 1)
    assert not c.docs_only(["docsx/a.md"], 1, 1)


def test_renames_cannot_hide_a_cut_off_list():
    # 1500 docs renames list 3000 names. A list cut at the API cap would match
    # its own count, so the cap itself is refused.
    names = [f"docs/n{i}.md" for i in range(1500)] + [f"docs/o{i}.md" for i in range(1500)]
    assert not c.docs_only(names, 3000, 3000)
    assert not c.docs_only(names, 3001, 3000)
    assert c.docs_only(names[:4], 2, 2)


def run_cli(stdin, expected, count):
    env = dict(os.environ)
    env.pop("EXPECTED", None)
    env.pop("COUNT", None)
    if expected is not None:
        env["EXPECTED"] = str(expected)
    if count is not None:
        env["COUNT"] = str(count)
    out = subprocess.run([sys.executable, os.path.join(HERE, "ci_changes.py")],
                         input=stdin, capture_output=True, text=True, env=env, check=True)
    return out.stdout.strip()


def test_cli_output():
    assert run_cli("docs/a.md\n", 1, 1) == "docs_only=true"
    assert run_cli("backend/x.py\n", 1, 1) == "docs_only=false"
    assert run_cli("", 0, 0) == "docs_only=false"
    assert run_cli("docs/a.md\n", 1, None) == "docs_only=false"
