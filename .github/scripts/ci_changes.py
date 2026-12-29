"""Decide whether a pull request changes only documentation (issue #172).

PR Check uses the answer to skip its heavy steps on docs-only pull requests.
The required checks still run and report success; only their work is skipped.

Reads the changed file names from stdin, one per line (for a rename, both the
new and the old name). Prints `docs_only=true` or `docs_only=false`.

Docs-only is narrow on purpose:
  - a text or picture file under docs/ (.md, .txt, .png, ... see DOC_EXTENSIONS),
    except anything under docs/runbooks/
  - a markdown file at the repository root (README.md, CHANGELOG.md, ...)
Everything else counts as code, including .md files in other folders (.claude/,
.github/, backend/, factory/ ...), anything under .github/, anything under
docs/runbooks/ (scripts there run against production during a restore drill),
and any other file under docs/ (.sh, .py, .js, no extension ...), because a
script is code wherever it lives.

It fails closed: no files, an unreadable list, or a file count that does not
match what GitHub says the pull request changed all give `false`, so every
check runs.

Nothing that CI runs or imports may live under docs/ (a script there would be
skipped on a docs-only pull request).

The workflow runs this file from the base branch, never the pull request's copy.

Usage: EXPECTED=<changed_files> COUNT=<entries listed> python ci_changes.py < files.txt
"""
import os
import re
import sys

ROOT_MARKDOWN = re.compile(r"^[^/]+\.md$")

# File types under docs/ that are only read by people. An allowlist, so a new
# kind of file (a script, a config, no extension at all) counts as code.
DOC_EXTENSIONS = (".md", ".markdown", ".txt", ".png", ".jpg", ".jpeg", ".gif",
                  ".webp", ".pdf")

# Folders under docs/ that hold things people run, not just read.
NOT_DOCS_PREFIXES = ("docs/runbooks/",)


def is_docs_file(path: str) -> bool:
    if ".." in path.split("/") or path.startswith("/"):
        return False
    if ROOT_MARKDOWN.match(path):
        return True
    if not path.startswith("docs/") or path.startswith(NOT_DOCS_PREFIXES):
        return False
    return path.lower().endswith(DOC_EXTENSIONS)


# GitHub's files endpoint returns at most 3000 entries. At or past that, the
# list may be cut short, so nothing is called docs-only.
API_CAP = 3000


def docs_only(files, expected=None, count=None) -> bool:
    """True only if every changed file is a docs file and the list is complete.

    expected: the pull request's changed_files number from GitHub.
    count: how many entries (one per file, not per name) the file list had.
    Both are required and must agree, and stay under the API cap.
    """
    names = [f.strip() for f in files if f.strip()]
    if not names:
        return False
    try:
        expected_n, count_n = int(expected), int(count)
    except (TypeError, ValueError):
        return False
    if expected_n <= 0 or expected_n >= API_CAP or count_n != expected_n:
        return False
    return all(is_docs_file(n) for n in names)


def main() -> int:
    try:
        result = docs_only(sys.stdin.read().splitlines(),
                           os.environ.get("EXPECTED"), os.environ.get("COUNT"))
    except Exception:
        result = False
    print("docs_only=" + ("true" if result else "false"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
