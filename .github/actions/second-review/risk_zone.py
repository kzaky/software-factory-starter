#!/usr/bin/env python3
"""Is a change green or red by path? The one command for whoever opens a pull request.

Part of the factory. See docs/FACTORY.md, "Who merges what".

Usage: python3 .github/actions/second-review/risk_zone.py <base> <head>
       (for example: origin/main HEAD)

Reads `git diff --raw -M <base>...<head>` and checks every name it
lists: both the old and the new name of a renamed or copied file, deleted
files, and added files. A symbolic link or a submodule, added, changed or
removed, is red wherever it is. A red line also matches other letter cases. Each is checked against the rules in
.github/CODEOWNERS AS IT IS IN <base> (`git show <base>:.github/CODEOWNERS`),
never the copy on the branch: red by default, green is a short allowlist, the
last matching line wins. So a file that main made red after the branch was
started is red here too. If <base> has no readable CODEOWNERS whose first
rule is `* @owner`, everything is red.

Run main's copy of this script, never the pull request's (a branch could
change the script itself). In the factory build, GitHub checks out main's
copy into .factory-base/ first. By hand, see docs/FACTORY.md, "Who merges
what", for the commands.

Prints `green` only when every name is green. Otherwise prints `red` and the
red names. No changes, a git error, or a line it cannot read are all `red`.
Exits 0 for green, 1 for red, 2 for wrong usage.

A green path is not the whole answer: the pull request is green only if its
issue is labelled risk:green too.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import second_review  # noqa: E402


def names_from_name_status(text):
    """Every path in `git diff --name-status -M` output, or None if a line cannot be read."""
    names = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        status = fields[0]
        if not status or status[0] not in "ACDMRTUX":
            return None
        want = 3 if status[0] in "RC" else 2
        if len(fields) != want or not all(fields[1:]):
            return None
        names += fields[1:]
    return names


LINK_OR_SUBMODULE = ("120000", "160000")  # git's file modes for a symbolic link and a submodule


def read_raw(text):
    """(names, links) from `git diff --raw -M` output, or None if a line cannot be read.

    names are as in names_from_name_status; links are the names whose old or
    new version is a symbolic link or a submodule. A link can point a green
    path at a red file, and a submodule brings in code nobody reviewed here."""
    names, links = [], []
    for line in text.splitlines():
        if not line.strip():
            continue
        meta, _, rest = line.partition("\t")
        fields = meta.split()
        if not meta.startswith(":") or len(fields) != 5 or not rest:
            return None
        got = names_from_name_status(fields[4] + "\t" + rest)
        if got is None:
            return None
        names += got
        if fields[0][1:] in LINK_OR_SUBMODULE or fields[1] in LINK_OR_SUBMODULE:
            links += got
    return names, links


def zone(names, rules=None, links=()):
    """('green' | 'red', red names). Nothing to check is red.

    `rules` are (pattern, owned) pairs, as read from the base's CODEOWNERS;
    without them, this copy's OWNERSHIP_RULES (the same list on main).
    Every name in `links` (a symbolic link or submodule) is red wherever it is."""
    if not names:
        return "red", ["(no changed files could be read)"]
    red = sorted({n for n in names if n in links or second_review.is_red_path(n, rules)})
    return ("red", red) if red else ("green", [])


def base_rules(base):
    """The ownership rules in <base>'s .github/CODEOWNERS, or None if unreadable."""
    try:
        text = subprocess.run(["git", "show", f"{base}:.github/CODEOWNERS"],
                              capture_output=True, text=True, check=True).stdout
    except Exception:
        return None
    return second_review.rules_from_codeowners(text)


def main(argv):
    if len(argv) != 3:
        print("usage: risk_zone.py <base> <head>", file=sys.stderr)
        return 2
    try:
        out = subprocess.run(
            ["git", "-c", "core.quotePath=false", "diff", "--raw", "--no-abbrev", "-M",
             f"{argv[1]}...{argv[2]}"],
            capture_output=True, text=True, check=True).stdout
    except Exception as exc:
        print(f"red\n(git diff failed: {exc})")
        return 1
    got = read_raw(out)
    if got is None:
        print("red\n(could not read the list of changed files)")
        return 1
    names, links = got
    rules = base_rules(argv[1])
    if rules is None:
        print(f"red\n(could not read the rules in {argv[1]}:.github/CODEOWNERS)")
        return 1
    result, red = zone(names, rules, links)
    print(result)
    for n in red:
        print(n)
    return 0 if result == "green" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
