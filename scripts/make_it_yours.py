#!/usr/bin/env python3
"""Put your own names into the factory.

The factory names three things all through its workflows, scripts, tests and
docs: the owner's GitHub login, the repository, and the live site's host. This
script replaces them in every tracked text file. Run it once, on a branch, then
run the tests (see README.md).

    python3 scripts/make_it_yours.py --owner octocat --repo octocat/shop-app --host app.shop.example

    --dry-run lists the files it would change and changes nothing.

It does not change which paths are low-risk and which need the owner. Those are
in .github/CODEOWNERS and in OWNERSHIP_RULES in
.github/actions/second-review/second_review.py, and a test keeps the two equal.
"""
import argparse
import re
import subprocess
import sys

OLD_OWNER = "kzaky"
OLD_REPO = "kzaky/software-factory-starter"
OLD_HOST = "app.example.com"
SKIP = ("scripts/make_it_yours.py", "LICENSE", "frontend/package-lock.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--owner", required=True, help="GitHub login of the one person who approves risky changes")
    ap.add_argument("--repo", required=True, help="owner/name of your repository")
    ap.add_argument("--host", required=True, help="host of your live site, with no https://")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", a.owner):
        sys.exit("--owner must be a GitHub login")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}", a.repo):
        sys.exit("--repo must look like owner/name")
    if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", a.host):
        sys.exit("--host must be a host name such as app.shop.example")

    files = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout.split("\n")
    changed = 0
    for path in filter(None, files):
        if path in SKIP:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                old = f.read()
        except (UnicodeDecodeError, IsADirectoryError, FileNotFoundError):
            continue
        new = old.replace(OLD_REPO, a.repo)
        new = new.replace(OLD_HOST.replace(".", r"\."), a.host.replace(".", r"\."))
        new = new.replace(OLD_HOST, a.host)
        new = re.sub(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9-])" % OLD_OWNER, a.owner, new)
        if new != old:
            changed += 1
            print(path)
            if not a.dry_run:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
    print(("would change" if a.dry_run else "changed"), changed, "files")


if __name__ == "__main__":
    main()
