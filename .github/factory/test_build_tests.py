"""Tests for build_tests.py: which files run, which branch, and the held note (issue #181).

Run: python -m pytest .github/factory -q -p no:cacheprovider
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_tests  # noqa: E402

SCRIPT = os.path.join(HERE, "build_tests.py")
WJ = "\u2060"


def test_only_test_files_with_plain_names_are_picked():
    backend, frontend = build_tests.select([
        "backend/tests/test_deals.py",
        "backend/tests/api/test_tasks.py",
        "backend/tests/conftest.py",
        "backend/tests/helpers.py",
        "backend/app/test_not_a_test_dir.py",
        "backend/tests/test_a b.py",
        "backend/tests/-k.py",
        "backend/tests/../test_up.py",
        "frontend/tests/format.test.ts",
        "frontend/tests/hooks/useRole.test.tsx",
        "frontend/tests/format.ts",
        "frontend/e2e/closeout.check.js",
        "frontend/node_modules/x/tests/a.test.ts",
        "frontend/tests/$(id).test.ts",
    ])
    assert backend == ["tests/api/test_tasks.py", "tests/test_deals.py"]
    assert frontend == ["tests/format.test.ts", "tests/hooks/useRole.test.tsx"]


def test_at_most_forty_files_a_side():
    backend, _ = build_tests.select(["backend/tests/test_%03d.py" % i for i in range(60)])
    assert len(backend) == 40


def test_the_branch_is_the_one_factory_branch_of_this_issue_that_changed():
    before = {"refs/heads/factory/52-old": "a" * 40, "refs/heads/factory/52-same": "b" * 40}
    after = {"refs/heads/factory/52-old": "c" * 40, "refs/heads/factory/52-same": "b" * 40,
             "refs/heads/factory/520-other": "d" * 40, "refs/heads/feature/52-x": "e" * 40,
             "refs/heads/factory/52-new": "f" * 40}
    assert build_tests.changed_own_branches(before, after, "52") == [
        ("refs/heads/factory/52-new", "f" * 40), ("refs/heads/factory/52-old", "c" * 40)]


def test_the_held_note_makes_the_log_plain_and_keeps_it_in_its_block():
    log = "FAILED test_x\n~~~~~\n@someone see https://evil.example/x and [a](https://evil.example)\n@kzaky\n"
    note = build_tests.hold_note(log, "https://github.com/o/r/actions/runs/9")
    assert note.startswith(build_tests.NOTE_HEADING)
    assert "[Run log](https://github.com/o/r/actions/runs/9)" in note
    assert "~~~~~~text\n" in note and note.rstrip().endswith("~~~~~~")
    assert "@" + WJ + "someone" in note and "@kzaky" in note
    assert "https://evil.example" not in note
    assert "`needs-human`" in note
    # A run address that is not this kind of GitHub link is left out.
    assert "Run log" not in build_tests.hold_note("x", "https://evil.example/actions/runs/9")


def test_the_note_replaces_an_older_one_and_is_never_swallowed_by_an_open_block():
    first = build_tests.with_note("Closes #52\n\n```python\nopen block", "NOTE ONE")
    assert first.startswith("Closes #52") and "open block\n```\n\nNOTE ONE" in first
    again = build_tests.with_note("Closes #52\n\n" + build_tests.NOTE_HEADING + "\n\nold", build_tests.hold_note("new", ""))
    assert again.count(build_tests.NOTE_HEADING) == 1 and "old" not in again and "new" in again


def _git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"] + list(args),
                   cwd=cwd, check=True, capture_output=True)


def test_select_reads_only_what_the_branch_changed_against_the_default_branch(tmp_path):
    repo = tmp_path / "repo"
    (repo / "backend" / "tests").mkdir(parents=True)
    (repo / "frontend" / "tests").mkdir(parents=True)
    (repo / "backend" / "tests" / "test_old.py").write_text("x")
    (repo / "backend" / "tests" / "test_gone.py").write_text("x")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "checkout", "-qb", "factory/52-x")
    (repo / "backend" / "tests" / "test_old.py").write_text("changed")
    (repo / "backend" / "tests" / "test_new.py").write_text("x")
    (repo / "backend" / "tests" / "test_gone.py").unlink()
    (repo / "frontend" / "tests" / "a.test.ts").write_text("x")
    (repo / "frontend" / "app.ts").write_text("x")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "build")
    out = tmp_path / "out"
    done = subprocess.run([sys.executable, SCRIPT, "select", "main", str(tmp_path)], cwd=repo,
                          env=dict(os.environ, GITHUB_OUTPUT=str(out)), capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (tmp_path / "backend-tests.txt").read_text() == "tests/test_new.py\ntests/test_old.py\n"
    assert (tmp_path / "frontend-tests.txt").read_text() == "tests/a.test.ts\n"
    assert out.read_text() == "backend=2\nfrontend=1\n"
    bad = subprocess.run([sys.executable, SCRIPT, "select", "main;id", str(tmp_path)], cwd=repo,
                         capture_output=True, text=True)
    assert bad.returncode != 0


def _fake_gh(tmp_path, refs, pulls):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "gh.log"
    (tmp_path / "refs.json").write_text(json.dumps([refs]))
    (tmp_path / "pulls.json").write_text(json.dumps(pulls))
    gh = bindir / "gh"
    gh.write_text(
        '#!/bin/bash\necho "$*" >> "%s"\n'
        'case "$*" in\n'
        '  *matching-refs*) cat "%s";;\n'
        '  *pulls\\?state=open*) cat "%s";;\n'
        '  *"--input "*) f="${@: -2:1}"; cp "$f" "%s";;\n'
        'esac\n' % (log, tmp_path / "refs.json", tmp_path / "pulls.json", tmp_path / "patch.json"))
    gh.chmod(0o755)
    return bindir, log


def _run(tmp_path, cmd, refs, pulls, **extra):
    bindir, log = _fake_gh(tmp_path, refs, pulls)
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), GH_REPO="o/r", ISSUE="52",
               BEFORE="%s refs/heads/main\n" % ("1" * 40), GITHUB_OUTPUT=str(tmp_path / "out"), **extra)
    done = subprocess.run([sys.executable, SCRIPT, cmd], env=env, capture_output=True, text=True)
    return done, (log.read_text().splitlines() if log.exists() else [])


REF = {"ref": "refs/heads/factory/52-x", "object": {"sha": "2" * 40}}


def test_branch_and_pr_are_found_from_the_lists(tmp_path):
    (tmp_path / "a").mkdir()
    done, _ = _run(tmp_path / "a", "branch", [REF], [])
    assert done.returncode == 0 and (tmp_path / "a" / "out").read_text() == "branch=factory/52-x\nsha=%s\n" % ("2" * 40)
    (tmp_path / "b").mkdir()
    done, calls = _run(tmp_path / "b", "pr", [REF], [{"number": 61, "draft": True, "body": "x"}])
    assert done.returncode == 0 and (tmp_path / "b" / "out").read_text() == "pr=61\ndraft=true\n"
    assert any("pulls?state=open&head=o:factory/52-x" in c for c in calls)
    # Two changed branches: it cannot tell which, so it stops.
    (tmp_path / "c").mkdir()
    two = [REF, {"ref": "refs/heads/factory/52-y", "object": {"sha": "3" * 40}}]
    done, _ = _run(tmp_path / "c", "branch", two, [])
    assert done.returncode != 0 and not (tmp_path / "c" / "out").exists()


def test_hold_keeps_it_a_draft_labels_it_and_adds_the_failure(tmp_path):
    done, calls = _run(tmp_path, "hold", [REF], [{"number": 61, "draft": False, "body": "Closes #52"}],
                       LOG="E   assert 1 == 2\n@someone", RUN_URL="https://github.com/o/r/actions/runs/9")
    assert done.returncode == 1  # the run shows red: a person looks next
    assert "pr ready 61 --undo" in calls
    assert any(c.startswith("api --method POST repos/o/r/issues/61/labels -f labels[]=needs-human") for c in calls)
    body = json.loads((tmp_path / "patch.json").read_text())["body"]
    assert body.startswith("Closes #52\n\n" + build_tests.NOTE_HEADING)
    assert "assert 1 == 2" in body and "@" + WJ + "someone" in body
    # The label and the note come first; turning it back into a draft is last.
    label = next(i for i, c in enumerate(calls) if "/labels" in c)
    patch = next(i for i, c in enumerate(calls) if "--method PATCH" in c)
    assert label < patch < calls.index("pr ready 61 --undo")


def test_hold_still_labels_and_notes_when_github_refuses_the_draft(tmp_path):
    bindir, log = _fake_gh(tmp_path, [REF], [{"number": 61, "draft": False, "body": "Closes #52"}])
    gh = bindir / "gh"
    gh.write_text(gh.read_text().replace("case \"$*\" in\n", "case \"$*\" in\n  *--undo*) exit 1;;\n", 1))
    env = dict(os.environ, PATH="%s:%s" % (bindir, os.environ["PATH"]), GH_REPO="o/r", ISSUE="52",
               BEFORE="%s refs/heads/main\n" % ("1" * 40), GITHUB_OUTPUT=str(tmp_path / "out"), LOG="boom")
    done = subprocess.run([sys.executable, SCRIPT, "hold"], env=env, capture_output=True, text=True)
    calls = log.read_text().splitlines()
    assert done.returncode == 1 and "mark it as a draft by hand" in done.stdout
    assert any("/labels" in c for c in calls) and (tmp_path / "patch.json").exists()


def test_the_held_note_says_whether_the_tests_ran_twice():
    ran = build_tests.hold_note("x", "", "success")
    assert "still failed after one automatic retry" in ran and "did not run to the end" not in ran
    for result in ("failure", "cancelled", "skipped", ""):
        note = build_tests.hold_note("x", "", result)
        assert "did not run to the end" in note and "still failed after one automatic retry" not in note, result


def test_the_held_note_names_test_files_the_retry_removed():
    note = build_tests.hold_note("x", "", "success", "backend/tests/test_x.py, frontend/tests/a.test.ts")
    assert "`backend/tests/test_x.py`, `frontend/tests/a.test.ts`" in note and "never removed" in note
    # Anything that is not a plain test path is left out of the note.
    note = build_tests.hold_note("x", "", "success", "backend/tests/x.py, @someone, [x](https://e.com)")
    assert "@someone" not in note and "e.com" not in note and "`backend/tests/x.py`" in note


def test_hold_leaves_a_draft_as_it_is(tmp_path):
    done, calls = _run(tmp_path, "hold", [REF], [{"number": 61, "draft": True, "body": "Closes #52"}], LOG="boom")
    assert done.returncode == 1 and not any("--undo" in c for c in calls)
    assert any("/labels" in c for c in calls)
