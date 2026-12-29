"""Tests for risk_zone.py: renames, deletes and patterns are judged like CODEOWNERS."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import risk_zone as rz  # noqa: E402


def test_name_status_lists_both_names_of_a_rename_and_deletes():
    text = ("M\tfrontend/components/ui/Tooltip.tsx\n"
            "R087\tbackend/tests/test_oldbook_pull_only.py\tbackend/tests/test_pull_only.py\n"
            "C100\tdocs/a.md\tdocs/b.md\n"
            "D\tbackend/app/services/task_queries.py\n"
            "A\tdocs/new.md\n")
    assert rz.names_from_name_status(text) == [
        "frontend/components/ui/Tooltip.tsx",
        "backend/tests/test_oldbook_pull_only.py", "backend/tests/test_pull_only.py",
        "docs/a.md", "docs/b.md",
        "backend/app/services/task_queries.py",
        "docs/new.md",
    ]


def test_unreadable_lines_are_refused():
    assert rz.names_from_name_status("R100\tonly-one-name\n") is None
    assert rz.names_from_name_status("?\tx\n") is None
    assert rz.names_from_name_status("M\t\n") is None


def test_a_rename_out_of_a_red_name_is_red():
    # The new name is green on its own; the old one is a red-topic test.
    assert rz.zone(["backend/tests/test_pull_only.py"]) == ("green", [])
    assert rz.zone(["backend/tests/test_oldbook_pull_only.py", "backend/tests/test_pull_only.py"])[0] == "red"


def test_deleting_a_red_file_is_red():
    assert rz.zone(["backend/app/services/task_queries.py"])[0] == "red"


def test_patterns_follow_codeowners():
    assert rz.zone(["frontend/components/modals/ProjectDetailModal.tsx", "docs/ARCHITECTURE.md",
                    "README.md", "frontend/app/dashboard/projects/page.tsx",
                    "frontend/tests/dates.test.ts", "backend/tests/test_studio_time.py"]) == ("green", [])
    for red in ("frontend/app/layout.tsx", "frontend/components/ui/A11yEnhancer.tsx",
                "frontend/components/auth/RoleGuard.tsx", "docs/runbooks/x.sh", "docs/FACTORY.md",
                "frontend/CLAUDE.md", "backend/tests/test_new_oldbook_case.py", "new/thing.py",
                "frontend/app/globals.css"):
        assert rz.zone(["docs/ok.md", red]) == ("red", [red]), red


def test_nothing_changed_is_red():
    assert rz.zone([])[0] == "red"


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com"))


def _run(repo, base, head):
    out = subprocess.run([sys.executable, os.path.join(HERE, "risk_zone.py"), base, head],
                         cwd=repo, capture_output=True, text=True)
    return out.returncode, out.stdout.split()


def test_cli_on_a_real_repository(tmp_path):
    repo = tmp_path / "r"
    (repo / "backend" / "tests").mkdir(parents=True)
    (repo / "docs").mkdir()
    body = "def test_x():\n" + "".join(f"    assert {i} == {i}\n" for i in range(40))
    (repo / "backend" / "tests" / "test_oldbook_pull_only.py").write_text(body)
    (repo / "docs" / "a.md").write_text("hello\n")
    (repo / ".github").mkdir()
    (repo / ".github" / "CODEOWNERS").write_text(open(CODEOWNERS, encoding="utf-8").read())
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")

    _git(repo, "checkout", "-q", "-b", "docs")
    (repo / "docs" / "a.md").write_text("hello there\n")
    _git(repo, "commit", "-q", "-am", "docs")
    assert _run(repo, "main", "docs") == (0, ["green"])

    _git(repo, "checkout", "-q", "-b", "rename", "main")
    _git(repo, "mv", "backend/tests/test_oldbook_pull_only.py", "backend/tests/test_pull_only.py")
    _git(repo, "commit", "-q", "-m", "rename")
    code, out = _run(repo, "main", "rename")
    assert code == 1 and out == ["red", "backend/tests/test_oldbook_pull_only.py"]

    _git(repo, "checkout", "-q", "-b", "delete", "main")
    _git(repo, "rm", "-q", "backend/tests/test_oldbook_pull_only.py")
    _git(repo, "commit", "-q", "-m", "delete")
    assert _run(repo, "main", "delete")[0] == 1

    assert _run(repo, "main", "main")[1] == ["red", "(no", "changed", "files", "could", "be", "read)"]
    assert _run(repo, "main", "no-such-branch")[0] == 1


CODEOWNERS = os.path.join(HERE, "..", "..", "CODEOWNERS")


def _repo_with(tmp_path, codeowners):
    repo = tmp_path / "r"
    (repo / "frontend" / "components" / "ui").mkdir(parents=True)
    (repo / "frontend" / "components" / "ui" / "Tooltip.tsx").write_text("'use client'\n")
    if codeowners is not None:
        (repo / ".github").mkdir()
        (repo / ".github" / "CODEOWNERS").write_text(codeowners)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


def test_rules_come_from_the_base_not_the_branch(tmp_path):
    """Fifth review of #197, must fix 3: main makes Tooltip.tsx red after a
    branch was started; the branch, checked against main, is red."""
    rules = open(CODEOWNERS, encoding="utf-8").read()
    repo = _repo_with(tmp_path, rules)
    _git(repo, "checkout", "-q", "-b", "old-branch")
    (repo / "frontend" / "components" / "ui" / "Tooltip.tsx").write_text("'use client'\n// copy\n")
    _git(repo, "commit", "-q", "-am", "edit tooltip")
    assert _run(repo, "main", "old-branch") == (0, ["green"])

    _git(repo, "checkout", "-q", "main")
    (repo / ".github" / "CODEOWNERS").write_text(rules + "/frontend/components/ui/Tooltip.tsx @kzaky\n")
    _git(repo, "commit", "-q", "-am", "main makes Tooltip red")
    # A three-dot diff still lists only the branch's file; the rules are main's.
    assert _run(repo, "main", "old-branch") == (1, ["red", "frontend/components/ui/Tooltip.tsx"])

    # A branch that edits CODEOWNERS to give a file back is judged by main's
    # list (and the CODEOWNERS edit is red in itself).
    _git(repo, "checkout", "-q", "-b", "sneaky", "main")
    (repo / ".github" / "CODEOWNERS").write_text(rules + "/frontend/components/ui/\n")
    (repo / "frontend" / "components" / "ui" / "Tooltip.tsx").write_text("'use client'\n// x\n")
    _git(repo, "commit", "-q", "-am", "sneaky")
    code, out = _run(repo, "main", "sneaky")
    assert code == 1 and "frontend/components/ui/Tooltip.tsx" in out


def test_a_base_without_red_by_default_rules_is_red(tmp_path):
    for codeowners in (None, "", "/backend/ @kzaky\n", "# only comments\n"):
        repo = _repo_with(tmp_path / str(abs(hash(str(codeowners)))), codeowners)
        _git(repo, "checkout", "-q", "-b", "b")
        (repo / "frontend" / "components" / "ui" / "Tooltip.tsx").write_text("'use client'\n// y\n")
        _git(repo, "commit", "-q", "-am", "edit")
        code, out = _run(repo, "main", "b")
        assert code == 1 and out[0] == "red", codeowners


def test_codeowners_rules_parse_to_ownership_rules():
    """Read from a CODEOWNERS file, the rules are exactly OWNERSHIP_RULES, so
    main's script reading main's file decides the same as the mirror."""
    rules = rz.second_review.rules_from_codeowners(open(CODEOWNERS, encoding="utf-8").read())
    assert rules == rz.second_review.OWNERSHIP_RULES
    assert rz.second_review.rules_from_codeowners("/docs/ @kzaky\n*\n") is None


def test_raw_lines_mark_links_and_submodules():
    z = "0" * 40
    text = (f":100644 100644 {z} {z} M\tfrontend/components/ui/Tooltip.tsx\n"
            f":000000 120000 {z} {z} A\tfrontend/components/ui/Link.tsx\n"
            f":160000 160000 {z} {z} M\tfrontend/components/vendor\n"
            f":120000 100644 {z} {z} T\tdocs/was-a-link.md\n"
            f":100644 100644 {z} {z} R090\tdocs/a.md\tdocs/b.md\n")
    names, links = rz.read_raw(text)
    assert names == ["frontend/components/ui/Tooltip.tsx", "frontend/components/ui/Link.tsx",
                     "frontend/components/vendor", "docs/was-a-link.md", "docs/a.md", "docs/b.md"]
    assert links == ["frontend/components/ui/Link.tsx", "frontend/components/vendor", "docs/was-a-link.md"]
    assert rz.zone(names, links=links) == ("red", sorted(links))
    assert rz.read_raw("M\tdocs/a.md\n") is None
    assert rz.read_raw(f":100644 100644 {z} {z}\tdocs/a.md\n") is None


def test_a_symbolic_link_in_a_green_folder_is_red(tmp_path):
    rules = open(CODEOWNERS, encoding="utf-8").read()
    repo = _repo_with(tmp_path, rules)
    _git(repo, "checkout", "-q", "-b", "link")
    os.symlink("../../../.github/CODEOWNERS", repo / "frontend" / "components" / "ui" / "Rules.tsx")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "link")
    assert _run(repo, "main", "link") == (1, ["red", "frontend/components/ui/Rules.tsx"])


def test_other_letter_cases_of_red_names_are_red():
    for path in ("frontend/components/Claude.md", "docs/agents.md", "AGENTS.MD", "frontend/Agents.md",
                 "frontend/app/dashboard/Settings/page.tsx", "frontend/app/dashboard/x/Route.ts",
                 "frontend/components/ui/a11yenhancer.tsx", "docs/factory.md",
                 "backend/tests/test_OldBook_case.py", "frontend/.Claude/settings.json"):
        assert rz.zone([path]) == ("red", [path]), path
    # Green lines still match only as written; other green names stay green.
    assert rz.zone(["frontend/components/claude.ts", "frontend/app/dashboard/projects/page.tsx"]) == ("green", [])


def test_a_forged_review_alone_can_never_make_a_pull_request_green():
    """Green needs BOTH main's risk_zone.py to print green AND the bot's review
    to say Green. Anyone who can post as github-actions[bot] must first add or
    change a workflow, and a pull request that does so is red by its files."""
    for path in (".github/workflows/post-green.yml", ".github/actions/second-review/review_zone.py",
                 ".github/CODEOWNERS", "frontend/app/dashboard/settings/page.tsx"):
        assert rz.zone([path, "docs/a.md"])[0] == "red", path


def test_cli_usage():
    assert rz.main(["risk_zone.py"]) == 2
