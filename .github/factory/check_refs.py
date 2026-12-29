#!/usr/bin/env python3
"""Did the build push anywhere but its own branch?

Part of the factory. See docs/FACTORY.md, "Agents propose, a separate
step writes".

GitHub cannot give a workflow a token that writes to one branch only. So the
build workflow takes a list of every branch and tag before the build starts
and again after it ends, each in a job of its own that runs no model, and this
script compares the two.

Not this run's concern, because other factory runs and "@claude" fixes push
there all the time and every such push is reviewed again:
  - a `refs/heads/factory/...` branch that already existed before the build;
  - a NEW `refs/heads/factory/<m>-...` branch when issue <m> is labelled
    `building` or `in-review` now, or was labelled `building` at any time
    since this build started (its timeline says so): another build ran next
    to this one, even if it then failed. Two builds that overlap must not
    blame each other;
  - the branch of a pull request in this repository that already existed
    before the build and whose pull request was open when the build started:
    opened before the start, and open now or MERGED after the start (never
    `main`). Merging an "@claude" fix during a build must not blame the build.
    A pull request closed without a merge during the build does not excuse
    its branch: deleting a branch closes its pull request, and so does
    `gh pr close`.
  - any `refs/heads/claude/...` branch. An "@claude" request on an issue
    pushes its work to a new one. These are never deployed: they reach
    `main` only through a pull request the owner merges.
Everything else that changed fails the run: `main`, any tag, and any other
branch created, moved or deleted, including a branch the build created and
then opened a pull request from. Before failing on a branch, the script asks
GitHub's activity list who pushed it; when every push in the window came from
someone other than the factory's accounts (a person), it is let through with a
warning. If it cannot tell, it fails.

What it cannot see: a push that was undone before the second listing (moved
and moved back); a push by this build to a branch listed above as not its
concern (that pull request is reviewed again, but the push is not flagged);
a new factory branch for another issue that is building at the time; and
a push by this build to a `claude/...` branch.

Usage:
    check_refs.py snapshot            print "sha ref" lines (needs GH_REPO, GH_TOKEN)
    check_refs.py check               compare BEFORE (env) with now; needs ISSUE,
                                      STARTED (ISO time), GH_REPO, GH_TOKEN.
                                      Writes bad=<refs> to $GITHUB_OUTPUT and
                                      exits 1 when anything is wrong.
"""
import json
import os
import re
import subprocess
import sys

# The accounts a factory build pushes as. A push by any of them to a branch
# that is not the build's own is never let through.
FACTORY_PUSHERS = {"claude[bot]", "claude", "github-actions[bot]"}

SAFE_NAME = re.compile(r"[A-Za-z0-9._/-]{1,200}")


def parse(text):
    """{ref: sha} from "sha ref" lines."""
    refs = {}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{40,64}", parts[0]):
            refs[parts[1]] = parts[0]
    return refs


def own_branch(ref, issue):
    m = re.fullmatch(r"refs/heads/factory/([0-9]+)-[A-Za-z0-9._/-]+", ref)
    return bool(m) and m.group(1) == str(issue)


def not_our_concern(ref, existed, open_pr_branches, build_running):
    """See the module text. existed: the ref was in the list from before the build."""
    if ref.startswith("refs/heads/claude/"):
        return True
    m = re.fullmatch(r"refs/heads/factory/([0-9]+)-[A-Za-z0-9._/-]+", ref)
    if ref.startswith("refs/heads/factory/"):
        return existed or bool(m and build_running(m.group(1)))
    name = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else None
    return existed and bool(name) and name != "main" and name in open_pr_branches


def judge(before, after, issue, someone_else, open_pr_branches=(), build_running=lambda m: False):
    """Returns (bad, let_through), each a sorted list of refs.

    someone_else(ref) -> True only when GitHub says every push to that branch
    during the build came from an account that is not the factory's.
    build_running(m) -> True when issue m is labelled building or in-review,
    or was labelled building at any time since this build started.
    """
    bad, let_through = [], []
    for ref in sorted(set(before) | set(after)):
        if (before.get(ref) == after.get(ref) or own_branch(ref, issue)
                or not_our_concern(ref, ref in before, open_pr_branches, build_running)):
            continue
        if ref.startswith("refs/heads/") and someone_else(ref):
            let_through.append(ref)
        else:
            bad.append(ref)
    return bad, let_through


def pr_branches(pages, repo, started):
    """Head branches in `repo` of pull requests open at `started`: created at or
    before it, and still open or merged at or after it.

    pages: lists of pull requests from GitHub (one page or several). Times are
    ISO, UTC, so they compare as text. A missing time never excuses.
    """
    names = set()
    for page in pages if isinstance(pages, list) else []:
        for pr in page if isinstance(page, list) else [page]:
            if not isinstance(pr, dict):
                continue
            head = pr.get("head") or {}
            created = str(pr.get("created_at") or "")
            if not created or created > started:
                continue
            if pr.get("closed_at") or pr.get("state") == "closed":
                merged = str(pr.get("merged_at") or "")
                if not merged or merged < started:
                    continue
            if ((head.get("repo") or {}).get("full_name") or "").lower() == repo.lower() and head.get("ref"):
                names.add(head["ref"])
    return names


def pushers_since(entries, started):
    """The accounts that changed a ref at or after `started`, or None when that cannot be read."""
    if not isinstance(entries, list):
        return None
    who = set()
    for e in entries:
        if not isinstance(e, dict):
            return None
        if str(e.get("timestamp") or "") >= started:
            login = ((e.get("actor") or {}).get("login") or "").strip()
            if not login:
                return None
            who.add(login)
    return who


def by_someone_else(who):
    return bool(who) and not (who & FACTORY_PUSHERS)


def shown(ref):
    return ref if SAFE_NAME.fullmatch(ref) else "a-ref-with-an-unusual-name"


def building_during(events, started):
    """True when the issue was labelled building at any time from started on.

    events: the issue's timeline (pages or one list). Times are ISO, UTC,
    so they compare as text.
    """
    flat = []
    for page in events if isinstance(events, list) else []:
        flat.extend(page if isinstance(page, list) else [page])
    on_at_start = False
    for e in sorted((e for e in flat if isinstance(e, dict)), key=lambda e: str(e.get("created_at") or "")):
        if e.get("event") not in ("labeled", "unlabeled") or ((e.get("label") or {}).get("name")) != "building":
            continue
        when = str(e.get("created_at") or "")
        if when >= started:
            return True  # put on or taken off during the build: it was on at some point
        on_at_start = e["event"] == "labeled"
    return on_at_start


def gh_json(args):
    done = subprocess.run(["gh"] + args, capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        return None
    try:
        return json.loads(done.stdout or "null")
    except ValueError:
        return None


def snapshot(repo):
    lines = []
    for kind in ("heads", "tags"):
        data = gh_json(["api", "--paginate", "--slurp", "repos/%s/git/matching-refs/%s" % (repo, kind)])
        if not isinstance(data, list):
            raise SystemExit("::error::Could not list the repository's %s." % kind)
        for page in data:
            for r in page if isinstance(page, list) else []:
                lines.append("%s %s" % (r["object"]["sha"], r["ref"]))
    return "\n".join(sorted(lines))


def main(argv):
    env = os.environ
    repo = env.get("GH_REPO", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        print("::error::GH_REPO is not owner/name.")
        return 1
    if argv[1:] == ["snapshot"]:
        print(snapshot(repo))
        return 0
    if argv[1:] != ["check"]:
        print(__doc__)
        return 2
    issue, started = env.get("ISSUE", ""), env.get("STARTED", "")
    if not re.fullmatch(r"[0-9]{1,9}", issue) or not re.fullmatch(r"[0-9TZ:.+-]{10,40}", started):
        print("::error::ISSUE or STARTED is missing.")
        return 1
    before = parse(env.get("BEFORE", ""))
    if not before:
        print("::error::There is no list of branches from before the build.")
        return 1
    after = parse(snapshot(repo))
    pulls = gh_json(["api", "--paginate", "--slurp", "repos/%s/pulls?state=open&per_page=100" % repo])
    # Plus pull requests merged since the build started: the 100 most recently
    # updated closed ones cover any build. If GitHub cannot say, fewer
    # branches are excused, the safe side.
    closed = gh_json(["api", "repos/%s/pulls?state=closed&sort=updated&direction=desc&per_page=100" % repo])
    open_pr_branches = (pr_branches(pulls, repo, started)
                        | pr_branches([closed] if isinstance(closed, list) else [], repo, started))

    def build_running(m):
        if m == issue:
            return False
        labels = gh_json(["api", "repos/%s/issues/%s" % (repo, m), "--jq", "[.labels[].name]"])
        if isinstance(labels, list) and {"building", "in-review"} & set(labels):
            return True
        # Started later and failed first: "building" has come off again.
        events = gh_json(["api", "--paginate", "--slurp", "repos/%s/issues/%s/timeline?per_page=100" % (repo, m)])
        return building_during(events, started)

    def someone_else(ref):
        entries = gh_json(["api", "-X", "GET", "repos/%s/activity" % repo, "-f", "ref=" + ref,
                           "-f", "time_period=day", "-f", "per_page=100"])
        who = pushers_since(entries, started)
        if by_someone_else(who):
            print("::warning::%s changed during the build, pushed by %s, not by the build. Let through."
                  % (shown(ref), ", ".join(sorted(shown(w) for w in who))))
            return True
        return False

    bad, _ = judge(before, after, issue, someone_else, open_pr_branches, build_running)
    names = " ".join(shown(r) for r in bad)
    with open(env.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as f:
        f.write("bad=%s\n" % names)
    if bad:
        for r in bad:
            print("::error::The build changed %s, which it may not touch. A build may push only to "
                  "refs/heads/factory/%s-..." % (shown(r), issue))
        return 1
    print("Only the build's own branch changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
