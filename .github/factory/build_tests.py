#!/usr/bin/env python3
"""Run a build's new tests on a clean machine that holds no secrets.

Part of the factory. See docs/FACTORY.md, "The build's new tests"
(issue #181).

The build agent opens its pull request as a draft. After the agent's job ends,
a job with no Claude credential, no id-token and a read-only token runs only
the test files the build added or changed. If they pass, the pull request is
marked ready, which starts the review. If they fail, the build gets one retry.
If they still fail, the pull request stays a draft and is labelled
`needs-human`, so no model review is spent on it.

This script is the fixed part. It always runs from the default branch's copy,
and only before any of the build's code runs on that machine.

Usage:
    build_tests.py branch          find the build's branch: the one factory/<issue>-...
                                   branch that is new or moved since the list taken
                                   before the build. Needs ISSUE, BEFORE, GH_REPO,
                                   GH_TOKEN. Writes branch= and sha= to $GITHUB_OUTPUT.
    build_tests.py select BASE DIR in the build's checkout: list the test files the
                                   branch added or changed against origin/BASE, one
                                   per line, into DIR/backend-tests.txt and
                                   DIR/frontend-tests.txt. Writes backend=<n>,
                                   frontend=<n> to $GITHUB_OUTPUT.
    build_tests.py pr              find the build's open pull request. Needs the same
                                   as branch. Writes pr= and draft= to $GITHUB_OUTPUT.
    build_tests.py hold            keep the pull request a draft, label it
                                   needs-human and add the failure to its
                                   description. Needs the same as branch, plus LOG
                                   and RUN_URL. Never starts a review.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from check_refs import gh_json, own_branch, parse  # noqa: E402
from factory_output import close_fences, load_rules, neutralise  # noqa: E402

# Only these files are run. The names are checked here, so a list handed to a
# shell later holds no spaces, options or anything else.
BACKEND_TEST = re.compile(r"backend/tests/(?:[A-Za-z0-9_]+/)*test_[A-Za-z0-9_]+\.py")
FRONTEND_TEST = re.compile(r"frontend/tests/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.test\.tsx?")
MAX_FILES = 40
LOG_CHARS = 12000
LABEL = "needs-human"
NOTE_HEADING = "## Factory: the build's new tests failed"


def select(paths):
    """(backend files relative to backend/, frontend files relative to frontend/)."""
    backend, frontend = [], []
    for p in paths:
        if BACKEND_TEST.fullmatch(p):
            backend.append(p[len("backend/"):])
        elif FRONTEND_TEST.fullmatch(p):
            frontend.append(p[len("frontend/"):])
    return sorted(set(backend))[:MAX_FILES], sorted(set(frontend))[:MAX_FILES]


def changed_own_branches(before, after, issue):
    """[(ref, sha)] of this issue's factory branches that are new or moved since `before`."""
    return sorted((ref, sha) for ref, sha in after.items()
                  if own_branch(ref, issue) and before.get(ref) != sha)


def tail(text, n=LOG_CHARS):
    text = text or ""
    return text if len(text) <= n else "[... the start is cut ...]\n" + text[-n:]


def hold_note(log, run_url, retry="success", missing=""):
    """The section added to the pull request's description. The log is the
    build's own output, so it is made plain like any agent text, and fenced
    with more tildes than it holds, so it cannot end the block. retry is the
    retry job's result: only "success" means the tests ran a second time."""
    rules = load_rules()
    text, _, _ = neutralise(tail(log) or "(no output: the test job did not finish)", rules, 10 ** 6)
    longest = max([len(m) for m in re.findall(r"~+", text)] + [3])
    fence = "~" * (longest + 1)
    run = run_url if re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/actions/runs/[0-9]+", run_url or "") else ""
    gone = [m for m in (missing or "").split(", ") if re.fullmatch(r"(backend|frontend)/[A-Za-z0-9_./-]{1,200}", m)]
    if retry == "success" and gone:
        what = ("The test files this build added or changed failed on a clean machine. The automatic retry then "
                "removed, renamed or reverted some of them instead of fixing them: %s. A failing test must be "
                "fixed, never removed." % ", ".join("`%s`" % m for m in gone))
    elif retry == "success":
        what = ("The test files this build added or changed failed on a clean machine, and still failed after one "
                "automatic retry.")
    else:
        what = ("The test files this build added or changed failed on a clean machine, and the automatic retry "
                "did not run to the end (it was refused because the branch changes the agent's settings or the "
                "pipeline, or it failed or was stopped: see the run log). The tests did not run a second time.")
    lines = [
        NOTE_HEADING,
        "",
        what + " So no model review was started: the pull request stays a draft and is labelled "
        "`needs-human`. The owner decides what happens next (fix it by hand, mark it ready to send it to review "
        "anyway, or close it and build again).",
        "",
    ]
    if run:
        lines += ["[Run log](%s)" % run, ""]
    lines += ["Last output (written by the build's own tests):", "", fence + "text", text.rstrip("\n"), fence, ""]
    return "\n".join(lines)


def with_note(body, note):
    """The description with the note at the end, replacing an older note."""
    body = body or ""
    at = body.find("\n" + NOTE_HEADING)
    if body.startswith(NOTE_HEADING):
        at = 0
    if at >= 0:
        body = body[:at]
    return close_fences(body).rstrip("\n") + "\n\n" + note


def _env():
    env = os.environ
    repo, issue = env.get("GH_REPO", ""), env.get("ISSUE", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not re.fullmatch(r"[0-9]{1,9}", issue):
        raise SystemExit("::error::GH_REPO or ISSUE is missing.")
    return repo, issue


def _out(**kv):
    with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write("%s=%s\n" % (k, v))


def find_branch(repo, issue):
    before = parse(os.environ.get("BEFORE", ""))
    if not before:
        raise SystemExit("::error::There is no list of branches from before the build.")
    pages = gh_json(["api", "--paginate", "--slurp", "repos/%s/git/matching-refs/heads/factory/%s-" % (repo, issue)])
    if not isinstance(pages, list):
        raise SystemExit("::error::Could not list the factory branches.")
    after = {}
    for page in pages:
        for r in page if isinstance(page, list) else []:
            after[r["ref"]] = r["object"]["sha"]
    found = changed_own_branches(before, after, issue)
    if len(found) != 1:
        raise SystemExit("::error::Expected the build to have pushed one factory/%s-... branch; found %d."
                         % (issue, len(found)))
    ref, sha = found[0]
    return ref[len("refs/heads/"):], sha


def find_pr(repo, branch):
    owner = repo.split("/")[0]
    pulls = gh_json(["api", "repos/%s/pulls?state=open&head=%s:%s" % (repo, owner, branch)])
    if not isinstance(pulls, list) or len(pulls) != 1:
        raise SystemExit("::error::Expected one open pull request from %s." % branch)
    return int(pulls[0]["number"]), bool(pulls[0].get("draft")), pulls[0].get("body") or ""


def gh(args):
    done = subprocess.run(["gh"] + args, capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        raise SystemExit("::error::gh %s failed." % args[0])
    return done.stdout


def main(argv):
    cmd = argv[1:2]
    if cmd == ["select"] and len(argv) == 4:
        base, outdir = argv[2], argv[3]
        if not re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", base):
            raise SystemExit("::error::The base branch name is not usable.")
        done = subprocess.run(["git", "diff", "--name-only", "-z", "--no-renames", "--diff-filter=AM",
                               "origin/%s...HEAD" % base], capture_output=True, text=True)
        if done.returncode != 0:
            sys.stderr.write(done.stderr)
            raise SystemExit("::error::Could not compare the branch with %s." % base)
        backend, frontend = select([p for p in done.stdout.split("\0") if p])
        for name, files in (("backend", backend), ("frontend", frontend)):
            with open(os.path.join(outdir, "%s-tests.txt" % name), "w", encoding="utf-8") as f:
                f.write("".join(x + "\n" for x in files))
            print("%s test files the build added or changed: %s" % (name.capitalize(), ", ".join(files) or "none"))
        _out(backend=len(backend), frontend=len(frontend))
        return 0
    if cmd not in (["branch"], ["pr"], ["hold"]):
        print(__doc__)
        return 2
    repo, issue = _env()
    branch, sha = find_branch(repo, issue)
    if cmd == ["branch"]:
        print("The build's branch: %s at %s" % (branch, sha))
        _out(branch=branch, sha=sha)
        return 0
    number, draft, body = find_pr(repo, branch)
    if cmd == ["pr"]:
        print("Pull request #%d from %s, draft: %s" % (number, branch, draft))
        _out(pr=number, draft="true" if draft else "false")
        return 0
    # hold. The label and the note first: they are what tells the owner. Turning
    # a ready pull request back into a draft is the call most likely to be
    # refused, so it comes last and its failure does not undo the rest.
    gh(["api", "--method", "POST", "repos/%s/issues/%d/labels" % (repo, number), "-f", "labels[]=" + LABEL, "--silent"])
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump({"body": with_note(body, hold_note(os.environ.get("LOG", ""), os.environ.get("RUN_URL", ""),
                                                 os.environ.get("RETRY", "success"), os.environ.get("MISSING", "")))}, f)
    gh(["api", "--method", "PATCH", "repos/%s/pulls/%d" % (repo, number), "--input", f.name, "--silent"])
    if not draft:
        # The build opened it ready, against its instructions. A review may
        # already be running; turning it back into a draft stops the next ones.
        done = subprocess.run(["gh", "pr", "ready", str(number), "--undo"], capture_output=True, text=True)
        if done.returncode != 0:
            sys.stderr.write(done.stderr)
            print("::error::Pull request #%d was opened ready and could not be turned back into a draft. "
                  "It is labelled %s; mark it as a draft by hand." % (number, LABEL))
            return 1
    print("::error::The build's new tests failed twice. Pull request #%d stays a draft, labelled %s." % (number, LABEL))
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
