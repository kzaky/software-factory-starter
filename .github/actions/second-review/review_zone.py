#!/usr/bin/env python3
"""Read a pull request's risk zone from its Factory review: the only trusted source.

Part of the factory. See docs/FACTORY.md, "Who merges what".

The merging session reads "Risk zone: Green" to decide whether a pull request
may ship without the owner. Anyone with write access can post a comment headed
"## Factory review", and can edit a bot's comment too (it still shows the bot
as author). So only comments by github-actions[bot], of type Bot (the review's
posting job), are read, and the answer is "green" only when ALL of these hold:

- none of those reviews was ever edited (updated_at equals created_at);
- the newest one names the pull request's current head commit in its hidden
  line `<!-- factory-review head=<sha> -->` (merge_review.py writes it), so an
  older Green never counts once a newer review exists;
- every review of that commit has exactly one verdict line reading
  "**Verdict**: READY FOR OWNER" and exactly one zone line reading
  "**Risk zone**: Green".

The zone line. The factory-review skill writes exactly one of these two lines,
alone on its line, with the reason on the next line:

    **Risk zone**: Green
    **Risk zone**: Red

The zone is the single word after "**Risk zone**: ", spelled exactly "Green"
or "Red". Reviews written before this rule put the reason on the same line,
as "Green. <reason>" or "Green (<reason>)"; those still read as their word,
so the 12 real Green reviews on pull requests #133-#200 read as green. Such a
reason is unreadable only if it names the other zone as the capitalised word
("Green (but Red for roles)"); the letters "red" inside other words
("shared", "required", "red-zone", "`risk:red`") change nothing. Anything else on the zone line
("Green / Red", "Green by path, but Red", "Mostly green", "**Green**",
"green") cannot be read, and is "red", as are: no review for this commit, an
edited one, two zone or verdict lines, or another verdict.

This answer alone never makes a pull request green: any workflow can post
as github-actions[bot]. Green needs main's risk_zone.py to print green too,
and a pull request that adds or changes a workflow is red by its files.

CI runs this script from main's copy, never the pull request's: see
docs/FACTORY.md, "Who merges what". By hand, run it from an up-to-date main.

Usage: python3 review_zone.py <pull request number> [<head sha>]
Prints green or red; exits 0 only for green. Without a head sha it asks GitHub.
"""
import json
import re
import subprocess
import sys

TRUSTED_AUTHOR = "github-actions[bot]"
HEADING = "## factory review"
HEAD_MARKER = re.compile(r"^<!-- factory-review head=([0-9a-f]{40}) -->$", re.MULTILINE)

# Same strict verdict line as merge_review.py and the verdict gate.
VERDICT_LINE = re.compile(
    r"^\s*\*{0,2}Verdict\*{0,2}\s*:\s*\*{0,2}\s*(READY FOR OWNER|CHANGES NEEDED|NOT SAFE)\s*\*{0,2}\s*\.?\s*$")
# The machine line: "**Risk zone**: Green" or "**Risk zone**: Red", alone.
# Older reviews only: the same, then ". <reason>" or " (<reason>)" on the line.
ZONE_LINE = re.compile(
    r"^(?:\*\*Risk zone\*\*|Risk zone): (Green|Red)(?:\.? *| \([^()]*\)\.? *|\. +\S.*)$")


def _bot_review(comment):
    """A "## Factory review" comment by the posting job (whatever it now says)."""
    user = comment.get("user") or {}
    return (user.get("login") == TRUSTED_AUTHOR and user.get("type") == "Bot"
            and (comment.get("body") or "").lstrip().lower().startswith(HEADING))


def _edited(comment):
    return not comment.get("created_at") or comment.get("created_at") != comment.get("updated_at")


def _lines(prefix, body):
    return [line for line in body.splitlines()
            if re.match(r"^\s*\*{0,2}" + prefix + r"\b", line, re.IGNORECASE)]


def _says_green(body):
    """True only for exactly one "Risk zone: Green" line and one READY FOR OWNER line."""
    zones, verdicts = _lines("Risk zone", body), _lines("Verdict", body)
    if len(zones) != 1 or len(verdicts) != 1:
        return False
    v = VERDICT_LINE.match(verdicts[0])
    return zone_word(zones[0]) == "Green" and bool(v) and v.group(1) == "READY FOR OWNER"


def zone_word(line):
    """'Green' or 'Red' for a zone line it can read, else None (which counts as red)."""
    z = ZONE_LINE.match(line.strip())
    if not z:
        return None
    # An older same-line reason that names the other zone ("Green (but Red for
    # roles)") cannot be read. Only the capitalised word counts: "shared",
    # "red-zone" and "`risk:red`" are not it.
    other = "Red" if z.group(1) == "Green" else "Green"
    return None if re.search(rf"\b{other}\b", line.strip()[z.end(1):]) else z.group(1)


def review_zone(comments, head):
    """'green' or 'red' for a list of issue comments (GitHub API objects) and a head sha.

    Every review the posting job left on the pull request is considered:
    - any of them edited: red (an edit can turn Red into Green, or hide a
      review by changing its head line);
    - the newest one is not about the head commit: red (a newer review
      always replaces an older one, so an older Green never counts);
    - any review about the head commit is not exactly Green and READY: red.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return "red"
    reviews = sorted((c for c in comments if isinstance(c, dict) and _bot_review(c)),
                     key=lambda c: (str(c.get("created_at") or ""), c.get("id") or 0))
    if not reviews or any(_edited(c) for c in reviews):
        return "red"
    if HEAD_MARKER.findall(reviews[-1].get("body") or "") != [head]:
        return "red"
    for_head = [c for c in reviews if head in HEAD_MARKER.findall(c.get("body") or "")]
    if any(HEAD_MARKER.findall(c.get("body") or "") != [head] or not _says_green(c.get("body") or "")
           for c in for_head):
        return "red"
    return "green"


def _gh(*args):
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def main(argv):
    if len(argv) not in (2, 3) or not argv[1].isdigit():
        print("usage: review_zone.py <pull request number> [<head sha>]", file=sys.stderr)
        return 2
    try:
        head = argv[2] if len(argv) == 3 else _gh(
            "pr", "view", argv[1], "--json", "headRefOid", "-q", ".headRefOid").strip()
        pages = json.loads(_gh("api", f"repos/{{owner}}/{{repo}}/issues/{argv[1]}/comments?per_page=100",
                               "--paginate", "--slurp"))
        comments = [c for p in pages for c in (p if isinstance(p, list) else [p])]
        zone = review_zone(comments, head)
    except Exception as exc:  # cannot read: never green
        print(f"red (could not read the pull request: {exc})")
        return 1
    print(zone)
    return 0 if zone == "green" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
