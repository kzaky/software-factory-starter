"""The factory's agent action and the files it points to (issue #125).

Run: python -m pytest .github/factory -q -p no:cacheprovider

Every workflow that runs an agent calls .github/actions/factory-agent with a
role. That action maps the role to the runtime the repository variable
FACTORY_AGENT picks, and it is the only place that names the vendor's action.
Unset, everything runs exactly as before: Claude Code, same pin, same
settings. Only the review may ever run elsewhere, and asking for a runtime
that has no adapter fails the job. See docs/FACTORY.md, "Which agent runs".
"""
import glob
import os
import re
import subprocess

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WF = os.path.join(ROOT, ".github", "workflows")
ACTION = os.path.join(ROOT, ".github", "actions", "factory-agent", "action.yml")
CLAUDE = "anthropics/claude-code-action@"
PIN = "anthropics/claude-code-action@bbf0250c9672175517039bce8e01e0ec1dfc7b23"  # v1.0.298

# Which role each agent job asks for.
CALLS = {
    ("factory-plan.yml", "plan"): "plan",
    ("factory-build.yml", "build"): "build",
    # Issue #181: the one retry when the build's new tests fail is the build
    # role again; marking a passing build's draft ready is its own small role.
    ("factory-build.yml", "retry"): "build",
    ("factory-build.yml", "ready"): "ready",
    ("factory-review.yml", "review"): "review",
    ("claude.yml", "claude"): "mention",
}


def load(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def action():
    return load(ACTION)


def workflows():
    return {os.path.basename(p): load(p) for p in sorted(glob.glob(os.path.join(WF, "*.yml")))}


def calls_agent(step):
    return str(step.get("uses", "")).endswith(".github/actions/factory-agent")


def vendor_steps():
    return [s for s in action()["runs"]["steps"] if str(s.get("uses", "")).startswith(CLAUDE)]


def pick(role, value, tmp_path):
    step = next(s for s in action()["runs"]["steps"] if s.get("id") == "pick")
    out = tmp_path / "out"
    out.write_text("")
    env = dict(os.environ, ROLE=role, AGENT=value, GITHUB_OUTPUT=str(out))
    done = subprocess.run(["bash", "-c", step["run"]], env=env, capture_output=True, text=True)
    got = dict(l.split("=", 1) for l in out.read_text().splitlines() if "=" in l)
    return done, got.get("runtime")


# ---- the workflows ---------------------------------------------------------------

def test_only_the_agent_action_names_the_vendor():
    found = []
    for name, wf in workflows().items():
        for j, job in (wf.get("jobs") or {}).items():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith(CLAUDE):
                    found.append((name, j, step.get("name")))
    # No workflow calls the vendor directly, the review included (#201).
    assert found == []
    # The vendor's action, at the same pin as before, one step per role.
    assert [s["uses"] for s in vendor_steps()] == [PIN] * 5


def test_every_agent_job_calls_the_action_with_its_role_and_the_variable():
    found = {}
    for name, wf in workflows().items():
        for j, job in (wf.get("jobs") or {}).items():
            for step in job.get("steps", []):
                if calls_agent(step):
                    assert (name, j) not in found, (name, j)
                    found[(name, j)] = step
    assert set(found) == set(CALLS)
    for key, step in found.items():
        assert step["with"]["role"] == CALLS[key], key
        assert step["with"]["runtime"] == "${{ vars.FACTORY_AGENT }}", key
        # No vendor settings in the workflow: they live in the action.
        assert not {"claude_args", "github_token", "additional_permissions", "allowed_bots"} & set(step["with"]), key


def test_the_models_are_the_same_variables_as_before():
    wf = workflows()
    model = lambda n, j: next(s for s in wf[n]["jobs"][j]["steps"] if calls_agent(s))["with"].get("model")
    assert model("factory-plan.yml", "plan") == "${{ vars.FACTORY_PLAN_MODEL || vars.FACTORY_MODEL || 'claude-opus-5-5' }}"
    assert model("factory-build.yml", "build") == "${{ vars.FACTORY_MODEL || 'claude-opus-5-5' }}"
    assert model("factory-review.yml", "review") == "${{ steps.models.outputs.review }}"
    assert model("claude.yml", "claude") is None


def test_the_review_runs_the_default_branchs_copy_of_the_action():
    steps = load(os.path.join(WF, "factory-review.yml"))["jobs"]["review"]["steps"]
    call = next(i for i, s in enumerate(steps) if calls_agent(s))
    assert steps[call]["uses"] == "./.factory-agent/.github/actions/factory-agent"
    fetch = next(i for i, s in enumerate(steps) if (s.get("with") or {}).get("path") == ".factory-agent")
    # The pull request's code: the exact commit the "find" job checked CI on (issue #180).
    pr = next(i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("actions/checkout@")
              and (s.get("with") or {}).get("ref") == "${{ needs.find.outputs.sha }}")
    clear = next(i for i, s in enumerate(steps) if ".factory-agent" in str(s.get("run", "")).split())
    assert pr < clear < fetch < call
    w = steps[fetch]["with"]
    assert w["ref"] == "${{ github.event.repository.default_branch }}" and w["persist-credentials"] is False
    assert w["sparse-checkout"].split() == [".github/actions/factory-agent", ".github/CODEOWNERS",
                                            "factory/roles", "docs"]
    # The reviewer's briefs, the docs they point to and the path rule are
    # main's, not the pull request's: they replace the checkout's copies
    # before the agent runs.
    swap = next(i for i, s in enumerate(steps) if s.get("id") == "agent")
    assert fetch < swap < call
    assert "rm -rf factory && mkdir factory && cp -R .factory-agent/factory/roles factory/roles" in steps[swap]["run"]
    assert "rm -rf docs && cp -R .factory-agent/docs docs" in steps[swap]["run"]
    assert "cp .factory-agent/.github/CODEOWNERS .github/CODEOWNERS" in steps[swap]["run"]
    # One review step, no fallback (#201). It does not start unless main's
    # .claude/, CLAUDE.md and the like were put back first.
    assert [s.get("name") for s in steps if s.get("name", "").startswith("Review")] == ["Review"]
    assert "on_main" not in steps[call]["if"]
    assert "steps.base-config.outputs.restored == 'true'" in steps[call]["if"]
    assert "pull request's briefs" not in steps[swap]["run"]
    assert "calls the Claude action directly" not in steps[swap]["run"]


def _swap_step():
    steps = load(os.path.join(WF, "factory-review.yml"))["jobs"]["review"]["steps"]
    return next(s for s in steps if s.get("id") == "agent")["run"]


MAIN_COPY = {
    "factory/roles": "dir",
    "docs": "dir",
    ".github/CODEOWNERS": "file",
    ".github/actions/factory-agent/action.yml": "file",
}


def _run_swap(tmp_path, leave_out=None):
    """Run the swap step's shell in a scratch checkout whose .factory-agent
    holds main's copy of all four, except `leave_out`."""
    work = tmp_path / "w"
    (work / "factory" / "roles").mkdir(parents=True)
    (work / "factory" / "roles" / "qa-engineer.md").write_text("pull request's brief")
    (work / "docs").mkdir()
    (work / "docs" / "FACTORY.md").write_text("pull request's docs")
    (work / ".github").mkdir()
    (work / ".github" / "CODEOWNERS").write_text("pull request's rule")
    for path, kind in MAIN_COPY.items():
        if path == leave_out:
            continue
        p = work / ".factory-agent" / path
        if kind == "dir":
            p.mkdir(parents=True)
            (p / "main.md").write_text("main")
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("main")
    out = tmp_path / "out"
    out.write_text("")
    done = subprocess.run(["bash", "-e", "-c", _swap_step()], cwd=work, capture_output=True, text=True,
                          env=dict(os.environ, GITHUB_OUTPUT=str(out)))
    return done, work


@pytest.mark.parametrize("leave_out", sorted(MAIN_COPY))
def test_the_review_fails_closed_when_mains_copy_is_missing(tmp_path, leave_out):
    """No review on the pull request's own briefs, docs, path rule or action (#201)."""
    done, work = _run_swap(tmp_path, leave_out)
    assert done.returncode != 0
    assert "::error::" in done.stdout and leave_out in done.stdout
    assert (work / "factory" / "roles" / "qa-engineer.md").read_text() == "pull request's brief"


def test_the_review_uses_mains_copy_when_it_is_all_there(tmp_path):
    done, work = _run_swap(tmp_path)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (work / "factory" / "roles" / "main.md").exists()
    assert not (work / "factory" / "roles" / "qa-engineer.md").exists()
    assert (work / "docs" / "main.md").exists() and not (work / "docs" / "FACTORY.md").exists()
    assert (work / ".github" / "CODEOWNERS").read_text() == "main"


PR_EVENTS = {"pull_request", "pull_request_target", "pull_request_review", "pull_request_review_comment"}


def test_a_job_that_can_see_pull_request_code_runs_mains_copy_of_the_action():
    """The action holds the Claude credential, so a pull request must never supply it.

    Plan and build start only on issue events and by hand, whose checkout is
    the default branch. Any workflow that can start on a pull request event
    (its checkout is then the pull request's code) must call the copy it
    fetched from the default branch by name, after deleting any folder of that
    name the checkout brought.
    """
    for name, wf in workflows().items():
        events = set(wf.get(True) or wf.get("on") or {})  # yaml reads "on" as True
        for j, job in (wf.get("jobs") or {}).items():
            steps = job.get("steps", [])
            calls = [i for i, s in enumerate(steps) if calls_agent(s)]
            if not calls:
                continue
            if not events & PR_EVENTS:
                assert all(steps[i]["uses"] == "./.github/actions/factory-agent" for i in calls), (name, j)
                continue
            for i in calls:
                assert steps[i]["uses"] == "./.factory-agent/.github/actions/factory-agent", (name, j)
                fetch = [k for k, s in enumerate(steps[:i]) if (s.get("with") or {}).get("path") == ".factory-agent"]
                assert len(fetch) == 1, (name, j)
                w = steps[fetch[0]]["with"]
                assert str(steps[fetch[0]]["uses"]).startswith("actions/checkout@")
                assert w["ref"] == "${{ github.event.repository.default_branch }}" and w["persist-credentials"] is False
                assert ".github/actions/factory-agent" in w["sparse-checkout"].split()
                clear = [k for k, s in enumerate(steps[:fetch[0]])
                         if "rm -rf" in str(s.get("run", "")) and ".factory-agent" in str(s.get("run", "")).split()]
                assert clear, (name, j)
    assert {"pull_request_review", "pull_request_review_comment"} <= set(load(os.path.join(WF, "claude.yml"))[True])


def test_mention_fetches_mains_role_briefs_and_agents_md_points_there():
    """@claude on a pull request reads main's briefs, not the pull request's (#201)."""
    steps = load(os.path.join(WF, "claude.yml"))["jobs"]["claude"]["steps"]
    fetch = next(s for s in steps if (s.get("with") or {}).get("path") == ".factory-agent")["with"]
    assert fetch["sparse-checkout"].split() == [".github/actions/factory-agent", "factory/roles"]
    with open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8") as f:
        agents = f.read()
    assert "when `.factory-agent/factory/roles/` exists, it is the default branch's copy" in agents


def test_the_fetched_copies_are_git_ignored_and_never_tracked():
    """A branch that commits a .factory-agent/ or .factory-base/ folder could pass off
    its own files as main's copy. The ignore lines stop it by accident; this test
    makes such a branch visible, since it fails on it (#201)."""
    with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
        lines = [l.strip() for l in f]
    assert ".factory-agent/" in lines and ".factory-base/" in lines
    tracked = subprocess.run(["git", "ls-files", ".factory-agent", ".factory-base"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
    assert tracked == ""


def test_a_change_to_only_the_factorys_briefs_or_agent_action_does_not_deploy():
    ignored = load(os.path.join(WF, "deploy.yml"))[True]["push"]["paths-ignore"]
    assert "factory/**" in ignored and ".github/actions/factory-agent/**" in ignored
    # The app's own code still deploys.
    assert not any(p.startswith(("backend", "frontend")) for p in ignored)


def test_prompts_point_at_the_neutral_role_briefs():
    for name in ("factory-plan.yml", "factory-build.yml", "factory-review.yml"):
        with open(os.path.join(WF, name), encoding="utf-8") as f:
            text = f.read()
        assert ".claude/agents" not in text, name
        assert "brief in factory/roles/" in text, name


# ---- the action ------------------------------------------------------------------

def test_each_role_has_one_claude_code_step_and_only_build_gets_the_guards_approval():
    steps = vendor_steps()
    for role in ("plan", "build", "review", "mention", "ready"):
        mine = [s for s in steps if f"inputs.role == '{role}'" in s["if"]]
        assert len(mine) == 1, role
        assert "steps.pick.outputs.runtime == 'claude-code'" in mine[0]["if"], role
    for s in steps:
        if "inputs.role == 'build'" in s["if"]:
            assert s["env"] == {"FACTORY_APPROVED_BUILD": "${{ inputs.approved_build }}"}
        else:
            assert "env" not in s
    mention = next(s for s in steps if "inputs.role == 'mention'" in s["if"])["with"]
    assert set(mention) == {"claude_code_oauth_token", "additional_permissions"}
    assert mention["additional_permissions"].split() == ["actions:", "read"]
    # Ready: the Claude app's token turned down to pull requests only, one command.
    ready = next(s for s in steps if "inputs.role == 'ready'" in s["if"])["with"]
    assert ready["additional_permissions"].split() == ["contents:", "write", "issues:", "read"]
    assert "github_token" not in ready and '--allowedTools "Bash(gh pr ready:*)"' in ready["claude_args"]
    assert "--max-turns 3" in ready["claude_args"]


def test_unset_or_claude_code_runs_every_role_on_claude_code(tmp_path):
    for role in ("plan", "build", "review", "mention", "ready"):
        for value in ("", "claude-code", "review=claude-code"):
            done, runtime = pick(role, value, tmp_path)
            assert done.returncode == 0 and runtime == "claude-code", (role, value, done.stdout + done.stderr)


def test_another_runtime_is_for_the_review_only_and_never_a_silent_fallback(tmp_path):
    # Only the review may move. Without an adapter it fails, it does not fall back to Claude.
    done, runtime = pick("review", "review=codex", tmp_path)
    assert done.returncode != 0 and runtime is None
    assert "no adapter" in done.stdout and "codex" in done.stdout
    # The other roles stay on Claude Code when only the review was moved.
    for role in ("plan", "build", "mention", "ready"):
        done, runtime = pick(role, "review=codex", tmp_path)
        assert done.returncode == 0 and runtime == "claude-code", role
    # A runtime for every role, or for plan or build, or a value nobody knows: refused for every role.
    for value in ("codex", "openai", "plan=codex", "build=codex", "review=", "Claude-Code", " claude-code", "claude-code,review=x"):
        for role in ("plan", "build", "review", "mention"):
            done, runtime = pick(role, value, tmp_path)
            assert done.returncode != 0 and runtime is None, (role, value)
            assert "::error::" in done.stdout, (role, value)


def test_the_stub_is_for_the_review_only_and_holds_no_model_or_secret(tmp_path):
    # review=stub: the review runs on the stub, every other role stays on Claude Code.
    done, runtime = pick("review", "review=stub", tmp_path)
    assert done.returncode == 0 and runtime == "stub", done.stdout + done.stderr
    for role in ("plan", "build", "mention", "ready"):
        done, runtime = pick(role, "review=stub", tmp_path)
        assert done.returncode == 0 and runtime == "claude-code", role
    # Never for every role, and never by another spelling.
    for value in ("stub", "plan=stub", "build=stub", "review=Stub", "review=stub "):
        done, runtime = pick("review", value, tmp_path)
        assert done.returncode != 0 and runtime in (None, ""), value
    action = yaml.safe_load(open(os.path.join(ROOT, ".github", "actions", "factory-agent", "action.yml")))
    stubs = [s for s in action["runs"]["steps"] if "'stub'" in s.get("if", "")]
    assert len(stubs) == 1
    stub = stubs[0]
    assert stub["if"] == "steps.pick.outputs.runtime == 'stub' && inputs.role == 'review'"
    # A shell step: no vendor action, no credential input, only the job's own token.
    assert "uses" not in stub and "with" not in stub
    assert set(stub["env"]) == {"PROMPT", "GH_TOKEN", "GH_REPO"}
    assert stub["env"]["GH_TOKEN"] == "${{ github.token }}"
    text = stub["run"]
    assert "anthropic" not in text.lower() and "secrets." not in text
    # It says what it is, calls every change red, and writes only the hand-off file.
    assert "stub (no model)" in text and "No model read this change." in text
    assert 'echo "**Risk zone**: Red"' in text and "Green" not in text
    assert "> factory-review-out/first-review.md" in text
    for banned in ("git push", "gh pr comment", "gh pr merge", "gh pr review", "--method"):
        assert banned not in text, banned


def test_the_stub_review_names_no_model_and_needs_no_credential():
    review = open(os.path.join(ROOT, ".github", "workflows", "factory-review.yml")).read()
    assert "vars.FACTORY_AGENT == 'review=stub' && 'stub-no-model' || vars.FACTORY_REVIEW_MODEL" in review
    assert review.count('[ "$A" = "review=stub" ]') == 2
    # No other workflow starts an agent without a credential.
    for name in ("factory-plan.yml", "factory-build.yml", "factory-queue.yml", "factory-walk.yml", "claude.yml"):
        assert "review=stub" not in open(os.path.join(ROOT, ".github", "workflows", name)).read(), name


def test_an_unknown_role_fails(tmp_path):
    for role in ("", "builder", "plan review"):
        done, runtime = pick(role, "", tmp_path)
        assert done.returncode != 0 and runtime is None, role


# ---- the role briefs -------------------------------------------------------------

ROLES = os.path.join(ROOT, "factory", "roles")
POINTERS = os.path.join(ROOT, ".claude", "agents")


def names(folder):
    return sorted(os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(folder, "*.md")))


def test_every_role_brief_has_a_claude_code_pointer_and_nothing_more():
    assert names(ROLES) == names(POINTERS) and len(names(ROLES)) == 10
    for name in names(POINTERS):
        with open(os.path.join(POINTERS, name + ".md"), encoding="utf-8") as f:
            text = f.read()
        _, front, body = text.split("---", 2)
        # Claude Code's front matter is "key: value" lines, not strict YAML.
        meta = dict(l.split(": ", 1) for l in front.strip().splitlines())
        assert meta["name"] == name and meta["description"] and "Read" in meta["tools"]
        # A pointer, not a second copy of the brief.
        assert f"`factory/roles/{name}.md`" in body
        assert len(body.strip().splitlines()) == 1, name


def test_the_role_briefs_are_not_tied_to_one_vendor():
    for name in names(ROLES):
        with open(os.path.join(ROLES, name + ".md"), encoding="utf-8") as f:
            text = f.read()
        assert not text.startswith("---"), name  # no runtime's front matter
        assert not re.search(r"claude|anthropic|codex|openai", text, re.I), name
        assert "Read `AGENTS.md` and `docs/FACTORY.md` first." in text, name


# ---- the new paths are protected -------------------------------------------------

def test_codeowners_owns_the_moved_files():
    """CODEOWNERS is red by default (`* @kzaky` first). The factory's files stay
    owned: no green allowlist line (a pattern with no owner) may cover them,
    and the agent instruction files are owned again at the end."""
    with open(os.path.join(ROOT, ".github", "CODEOWNERS"), encoding="utf-8") as f:
        rules = [l.split() for l in f if l.strip() and not l.startswith("#")]
    assert rules[0] == ["*", "@kzaky"]
    green = [r[0] for r in rules if len(r) == 1]
    for path in ("/factory/", "/.github/", "/.claude/", "/AGENTS.md", "/CLAUDE.md"):
        assert not any(path.startswith(g.rstrip("*")) for g in green if g.endswith("/")), path
    owned = {r[0] for r in rules if len(r) > 1}
    assert {"AGENTS.md", "CLAUDE.md", ".claude/"} <= owned


def _sensitive_check(tmp_path, files, head_ref="factory/9-x", author="Bot"):
    listing = tmp_path / "files.txt"
    listing.write_text("\n".join(files) + "\n")
    env = dict(os.environ, OFFLINE="1", HEAD_REF=head_ref, AUTHOR_TYPE=author, BODY="Closes #9",
               FILES_FROM=str(listing), APPROVED="yes")
    return subprocess.run(["bash", os.path.join(ROOT, ".github", "scripts", "sensitive_files_check.sh")],
                          env=env, capture_output=True, text=True)


def test_a_factory_build_may_never_change_the_factorys_instructions(tmp_path):
    for path in ("factory/roles/qa-engineer.md", "factory/roles/new.md", "AGENTS.md", ".claude/agents/sre.md",
                 ".github/actions/factory-agent/action.yml", "CLAUDE.md"):
        done = _sensitive_check(tmp_path, ["frontend/app/page.tsx", path])
        # Even with the owner's go: these are in the "never" list.
        assert done.returncode == 1 and path in done.stdout, (path, done.stdout)
    assert _sensitive_check(tmp_path, ["docs/FACTORY.md", "frontend/app/page.tsx"]).returncode == 0
    # A person's own pull request is the owner's to review as code owner.
    assert _sensitive_check(tmp_path, ["factory/roles/sre.md"], head_ref="chore/125-x", author="User").returncode == 0
