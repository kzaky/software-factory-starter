#!/usr/bin/env python3
"""Check what a factory agent asked for, and do it only if it is allowed.

Part of the factory. See docs/FACTORY.md, "Agents propose, a separate
step writes".

The agent jobs (plan, build) run with a token that cannot comment, label or
close. The agent writes what it wants done into two files:

    factory-out/comment.md     the comment to post on the issue
    factory-out/actions.json   {"issue": 52, "add_labels": [...],
                                "remove_labels": [...], "close": null}

A later job with no model and a write token runs this script from the default
branch. It checks the request against .github/factory/allowlist.json and
either does all of it or none of it:

- the issue number must be the issue this run was started for;
- every label must be on that step's list, and nothing else may be asked for;
- the comment has a length limit and hides nothing (no HTML or markdown
  comments); every link to a host not on the list and every mention of
  someone not on the list is made plain text (see "the comment" below).

If anything is wrong, it posts a short fixed note instead, saying which rule
was broken, never repeating the agent's words, and sets the step's
"on_refused" labels so a person looks.

Usage (from a workflow; the agent's text comes in through the environment,
never on a command line):

    FACTORY_BODY=... FACTORY_ACTIONS=... GH_REPO=o/r GH_TOKEN=... \\
      python3 factory_output.py --step plan --issue 52

    --dry-run prints what it would do and calls nothing.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_FILE = os.path.join(HERE, "allowlist.json")

ON_REFUSED = {
    # Fixed here on purpose, not in the agent's reach: what happens when the
    # agent's output is refused or missing. A person looks next.
    "plan": {"add": ["waiting-on-owner"], "remove": []},
    "build": {"add": ["waiting-on-owner"], "remove": ["building"]},
}

ISSUE_RE = re.compile(r"^[0-9]{1,9}$")


def load_rules(path=RULES_FILE):
    with open(path, encoding="utf-8") as f:
        rules = json.load(f)
    if not isinstance(rules, dict) or not isinstance(rules.get("steps"), dict):
        raise ValueError("allowlist.json has no steps")
    return rules


# ---- the comment ------------------------------------------------------------
#
# Allowed by construction, not found by parsing. Markdown has too many ways to
# make a link or hide text for a list of bad patterns to catch them all. So
# every form that could link, mention or hide is broken on purpose, unless it
# is one of the few forms allowed. This is done to ALL of the text, code
# blocks included. Telling where GitHub thinks a code block starts and ends
# kept producing ways round the rules (an indented fence, a fence in a list,
# a fence closed at another indent), so this does not try. The word joiner
# it adds is invisible in code too, so code still reads as written; code
# copied from a comment may carry it. Addresses in code are made plain too.
#
# - "&" that could start a character reference (&#64; &commat; &#58;) and "<"
#   that could start HTML, a comment or an autolink (<a href>, <img>, <!--,
#   <https://...>) get a word joiner (U+2060) right after them. That breaks
#   the tag, comment or reference, and it is invisible, so "a && b" and
#   "/items/<id>" read the same in prose, inline code and indented code.
#   (&amp; and &lt; would show as written inside code, which GitHub does not
#   decode.) Raw HTML shows as text; a comment shows as text, so nothing hides.
# - inline links and images "](": broken to "] (" unless the target is an
#   absolute https:// URL on an allowed host.
# - reference definitions "[x]: ...", including comment lines "[//]: # (...)":
#   a word joiner goes between "]" and ":", so none is ever a definition, the
#   line shows as text, and a bare "[x]" can link nowhere.
# - bare "scheme://" and "www.": broken to "scheme[:]//" and "www[.]", unless
#   it is an allowed https URL.
# - "owner/repo#12" for any repository but this one: a word joiner (U+2060)
#   goes before the "#", so it is not a cross-reference.
# - "@name" for anyone but the allowed people: a word joiner goes right after
#   the "@". It still reads "@name", but GitHub cannot read it as a mention or
#   an email address. (Backticks are not safe: inside an existing code span
#   the new backticks pair up with the old ones and set the name free.)
# - a line that may open a fenced code block keeps only the first word after
#   the fence, and only if it is on the "code_languages" list in
#   allowlist.json; anything else after the fence is dropped. GitHub does not
#   show those words, and it draws some blocks (mermaid, geojson, math)
#   instead of showing code, which can hold links and hidden text.
# - invisible format characters (Unicode category Cf: zero-width, direction
#   changes) and control characters are taken out.
#
# Refused: too long. Nothing else in the text is refused: every form above is
# made visible or plain instead.

import unicodedata  # noqa: E402

_WJ = "⁠"
_OTHER_BREAKS = re.compile("[\u2028\u2029\x85\x0b\x0c\x1c-\x1e]")
_CF_OR_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LINK_OPEN = re.compile(r"\]\(")
# No look-behind: GitHub finds "http://" after a digit or a dot too ("1http://x").
_SCHEME = re.compile(r"([A-Za-z][A-Za-z0-9+.-]{0,30}):(//|\\\\)")
_WWW = re.compile(r"(?<![A-Za-z0-9])(www)\.", re.IGNORECASE)
_XREF = re.compile(r"(?<![A-Za-z0-9_./-])([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+)(#[0-9]+)")
# A line that may open (or close) a fenced block: at any indent, in a quote
# or a list item. Matching too much is safe: only its words are trimmed.
_FENCE_LINE = re.compile(r"^((?:[ \t]*>)*[ \t]*(?:(?:[-*+]|[0-9]{1,9}[.)])[ \t]+(?:>[ \t]*)*)*)(`{3,}|~{3,})(.*)$")
# What close_fences treats as an open block: a fence at most 3 spaces in.
_FENCE_OPEN = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")


def _allowed_url(text, at, hosts):
    """True when an absolute https URL on an allowed host starts at text[at]."""
    m = re.match(r"https://([A-Za-z0-9.-]+)(?=[/?#\s)>\]]|$)", text[at:])
    return bool(m) and m.group(1).lower() in hosts


def _trim_info(line, languages):
    """A fence line with only an allowed first word after the fence."""
    m = _FENCE_LINE.match(line)
    if not m:
        return line
    lead, fence, info = m.groups()
    if fence[0] == "`" and "`" in info:
        return line  # not a fence: inline code that starts the line
    words = info.split()
    word = words[0] if words and words[0].lower() in languages else ""
    return lead + fence + word


def neutralise(body, rules, max_chars):
    """(text to post, problems, how many things were made plain).

    problems are fixed sentences that never quote the comment. When there are
    none, the text is safe to post as it is.
    """
    problems = []
    hosts = {h.lower() for h in rules.get("link_hosts_allowed", [])}
    people = {m.lower() for m in rules.get("mentions_allowed", [])}
    this_repo = str(rules.get("this_repo", "")).lower()
    # Line ends first: GitHub breaks lines on \n and \r only. Other characters
    # that some readers treat as line breaks become spaces before any rule runs.
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    text = _OTHER_BREAKS.sub(" ", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = _CF_OR_CONTROL.sub("", text)
    changed = [0]

    def count(new):
        changed[0] += 1
        return new

    def prose(text):
        # A word joiner after "&" or "<" that could start a reference, tag,
        # comment or autolink. Invisible, so it is not counted as a change.
        text = re.sub(r"&(?=#?[A-Za-z0-9]+;)", "&" + _WJ, text)
        text = re.sub(r"<(?=[A-Za-z/!?])", "<" + _WJ, text)
        # Links next, while "://" is still whole.
        text = _LINK_OPEN.sub(
            lambda m: m.group(0) if _allowed_url(text, _skip_space(text, m.end()), hosts) else count("] ("), text)
        text = _SCHEME.sub(
            lambda m: m.group(0) if _allowed_url(text, m.start(), hosts)
            else count("%s[:]%s" % (m.group(1), m.group(2))), text)
        text = _WWW.sub(lambda m: count(m.group(1) + "[.]"), text)
        text, n = re.subn(r"\]:", "]" + _WJ + ":", text)
        changed[0] += n
        text = _XREF.sub(
            lambda m: m.group(0) if m.group(1).lower() == this_repo else count(m.group(1) + _WJ + m.group(2)), text)

        def at(m):
            i = m.start()
            before = text[i - 1] if i else ""
            rest = text[i + 1:]
            for name in people:
                if (not (before.isalnum() or before == "_")
                        and re.match(re.escape(name) + r"(?![A-Za-z0-9_-])(?!\.[A-Za-z0-9])", rest, re.IGNORECASE)):
                    return "@"
            return count("@" + _WJ)

        return re.sub("@", at, text)

    languages = {w.lower() for w in rules.get("code_languages", [])}
    text = "\n".join(_trim_info(line, languages) for line in text.split("\n"))
    text = prose(text)
    if len(text) > max_chars:
        problems.append("The comment is %d characters long; the limit is %d." % (len(text), max_chars))
    return text, problems, changed[0]


def _skip_space(text, i):
    while i < len(text) and text[i] in " \t\n":
        i += 1
    if text[i:i + 2] == "<" + _WJ:
        i += 2
    return i


def open_fence(text):
    """The fence string of a code block left open at the end of text, or None.

    A fence at the margin always counts. One indented 1 to 3 spaces counts
    only outside a list item: inside one, it belongs to the item, and the
    item (with its block) ends at the next line at the margin anyway.
    """
    fence, in_list = None, False
    for line in re.findall(r"[^\n]*\n|[^\n]+$", text):
        bare = line.rstrip("\n")
        if fence is None:
            m = _FENCE_OPEN.match(bare)
            if m and not (m.group(2)[0] == "`" and "`" in m.group(3)) and not (in_list and m.group(1)):
                fence = m.group(2)
            elif bare.strip() and not bare[0].isspace():
                in_list = bool(re.match(r"(?:[-*+]|[0-9]{1,9}[.)])(?:[ \t]|$)", bare))
        elif re.fullmatch(r" {0,3}%s{%d,}[ \t]*" % (re.escape(fence[0]), len(fence)), bare):
            fence = None
    return fence


def close_fences(text):
    """text with any code block left open closed, so what is added after it is not swallowed."""
    fence = open_fence(text)
    if fence is None:
        return text
    return text.rstrip("\n") + "\n" + fence + "\n"


def with_footnote(text, changed):
    if not changed:
        return text
    return close_fences(text).rstrip("\n") + (
        "\n\n_The posting step made %d link%s or mention%s plain text: only links to the allowed sites and "
        "mentions of the allowed people stay live._\n" % (changed, "" if changed == 1 else "s", "" if changed == 1 else "s"))


# ---- the actions -------------------------------------------------------------

def _label_list(value, name):
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value) or len(value) > 10:
        raise ValueError("`%s` must be a list of at most 10 label names." % name)
    return list(dict.fromkeys(value))


def _safe(word):
    """A label name fit to repeat in a note, or a stand-in."""
    return word if re.fullmatch(r"[A-Za-z0-9:_-]{1,40}", word or "") else "(a name that cannot be shown)"


def validate(step, issue, body, actions_text, rules, issue_labels=()):
    """Returns (plan, problems). plan is None unless problems is empty.

    plan = {"comment": str, "add": [...], "remove": [...], "close": str or None}
    """
    conf = rules["steps"].get(step)
    if not isinstance(conf, dict) or step not in ON_REFUSED:
        return None, ["This step may not ask for anything."]
    body = body or ""
    actions_text = actions_text or ""
    if not body.strip() and not actions_text.strip():
        return None, ["It wrote no output. It may have failed or run out of turns."]
    problems = []
    if not body.strip():
        problems.append("It wrote no comment (`factory-out/comment.md`).")
    try:
        actions = json.loads(actions_text)
        if not isinstance(actions, dict):
            raise ValueError
    except ValueError:
        return None, problems + ["Its `factory-out/actions.json` is missing or is not a JSON object."]
    unknown = sorted(set(actions) - {"issue", "add_labels", "remove_labels", "close"})
    if unknown:
        problems.append("It asked for something that is not on the list (%s)." % ", ".join(_safe(k) for k in unknown))
    got = actions.get("issue")
    if isinstance(got, bool) or str(got) != str(issue) or not ISSUE_RE.match(str(got)):
        problems.append("It named a different issue from the one this run is for.")
    try:
        add = _label_list(actions.get("add_labels"), "add_labels")
        remove = _label_list(actions.get("remove_labels"), "remove_labels")
    except ValueError as e:
        return None, problems + [str(e)]
    for label in add:
        if label not in conf.get("add_labels", []):
            problems.append("The %s step may not add the label `%s`." % (step, _safe(label)))
    for label in remove:
        if label not in conf.get("remove_labels", []):
            problems.append("The %s step may not remove the label `%s`." % (step, _safe(label)))
    both = sorted(set(add) & set(remove))
    if both:
        problems.append("It asked to add and remove the same label (`%s`)." % _safe(both[0]))
    if "risk:green" in add and "risk:red" in add:
        problems.append("It asked for both `risk:green` and `risk:red`.")
    # [from, to] pairs a step may never swap, such as risk:red for risk:green:
    # that would start a build without the owner's "go".
    for was, now in conf.get("never_swap", []):
        ends_with_now = now in add or (now in issue_labels and now not in remove)
        if was in issue_labels and ends_with_now:
            problems.append("The %s step may not change `%s` to `%s`. Only the owner may." % (step, was, now))
    close = actions.get("close")
    if close in (None, False, ""):
        close = None
    elif close not in conf.get("close", []):
        problems.append("The %s step may not close the issue that way." % step)
    elif conf.get("close_needs_label") and conf["close_needs_label"] not in issue_labels:
        problems.append("Only an issue labelled `%s` may be closed by this step." % conf["close_needs_label"])
    text, text_problems, changed = neutralise(body, rules, int(conf.get("max_chars", 20000)))
    problems += text_problems
    if problems:
        return None, problems
    # A green plan that asks nothing clears an earlier refusal's
    # "waiting-on-owner" (a refused or empty plan adds it, and a re-run that
    # only repeats this step must be able to take it off again). Without it,
    # no build would start and the item would hold a queue slot.
    ends_green = "risk:green" in add or ("risk:green" in issue_labels and "risk:green" not in remove)
    # A plan that adds risk:red is never green, even if it forgot to remove
    # risk:green: it keeps "waiting-on-owner".
    if (step == "plan" and ends_green and "risk:red" not in add and "needs-answer" not in add
            and "waiting-on-owner" not in add
            and "waiting-on-owner" in issue_labels and "waiting-on-owner" not in remove):
        remove = remove + ["waiting-on-owner"]
    return {"comment": with_footnote(text, changed), "add": add, "remove": remove, "close": close}, []


# ---- doing it ----------------------------------------------------------------

def refusal_note(step, problems, run_url):
    lines = ["**Factory: the %s step's output was not applied.**" % step, ""]
    lines += ["- %s" % p for p in problems[:10]]
    lines += [
        "",
        "Nothing it asked for was done. Its own comment was not posted and no label it asked for was changed. "
        "The owner, the run is here: %s" % run_url,
    ]
    return "\n".join(lines) + "\n"


def _gh(args, dry_run, check=True):
    print("gh " + " ".join(args))
    if dry_run:
        return ""
    done = subprocess.run(["gh"] + args, capture_output=True, text=True)
    if check and done.returncode != 0:
        sys.stderr.write(done.stderr)
        raise SystemExit("gh failed")
    return done.stdout


def apply(issue, repo, comment, add, remove, close, dry_run):
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
        f.write(comment)
        path = f.name
    _gh(["issue", "comment", issue, "--repo", repo, "--body-file", path], dry_run)
    for label in add:
        _gh(["api", "--method", "POST", "repos/%s/issues/%s/labels" % (repo, issue), "-f", "labels[]=" + label,
             "--silent"], dry_run)
    # Close before any label comes off. If GitHub fails in between, a fixed
    # queue item is closed with from-queue still on, never left open without it.
    if close:
        _gh(["issue", "close", issue, "--repo", repo, "--reason", close], dry_run)
    for label in remove:
        # A label that is not on the issue gives an error; that is fine.
        _gh(["api", "--method", "DELETE", "repos/%s/issues/%s/labels/%s" % (repo, issue, label), "--silent"],
            dry_run, check=False)


def has_open_pull_request(repo, issue, dry_run):
    """True when an open pull request comes from this issue's factory/<issue>-... branch,
    or when GitHub cannot say (then it is treated as open, the safe side)."""
    args = ["pr", "list", "--repo", repo, "--state", "open", "--limit", "200", "--json", "headRefName",
            "--jq", ".[].headRefName"]
    print("gh " + " ".join(args))
    if dry_run:
        return False
    done = subprocess.run(["gh"] + args, capture_output=True, text=True)
    if done.returncode != 0:
        return True
    out = done.stdout
    return any(re.fullmatch(r"factory/%s-[A-Za-z0-9._/-]+" % re.escape(issue), b) for b in out.split())


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("--step", required=True, choices=sorted(ON_REFUSED))
    p.add_argument("--issue", required=True)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    env = os.environ
    if not ISSUE_RE.match(args.issue):
        print("::error::Issue must be a number.")
        return 1
    repo = env.get("GH_REPO", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        print("::error::GH_REPO is not owner/name.")
        return 1
    run_url = "https://github.com/%s/actions/runs/%s" % (repo, re.sub(r"[^0-9]", "", env.get("GITHUB_RUN_ID", "")))
    rules = load_rules()

    # Build only: the separate job that compares the repository's branches and
    # tags before and after the build (check_refs.py) must have passed.
    refs_result = env.get("REFS_RESULT")
    own_note = ""
    if args.step == "build" and env.get("TURN_RESULT") not in (None, "", "success"):
        # The build never ran: waiting for a slot, or listing the branches
        # after it, failed or was cancelled. Nothing was pushed.
        plan, problems = None, ["The build did not start: waiting for a free build slot, or listing the branches "
                                "after it, failed or was cancelled. Nothing was built or pushed. Add `ready` again "
                                "to try once more."]
    elif args.step == "build" and env.get("BUILD_STOPPED") == "held":
        # The build never ran: the issue was put on hold while it waited for
        # a free build slot. Say that, not "it wrote no output".
        plan, problems = None, ["The issue was put on hold (`held`) while the build waited for a free build slot, "
                                "so the build did not start. Add `ready` again once the hold is lifted."]
    elif args.step == "build" and env.get("BUILD_STOPPED") == "github":
        plan, problems = None, ["GitHub did not answer, three times, when the build's turn came, so the build did not "
                                "start. Nothing was built or pushed. Add `ready` again to try once more."]
    elif args.step == "build" and env.get("BUILD_STOPPED") == "unlabelled":
        plan, problems = None, ["The issue was not labelled `building` when the build was due to start (it was taken "
                                "off while the build waited for a free build slot, or this is a re-run of an old "
                                "build), so the build did not start. Add `ready` again to build it."]
    elif args.step == "build" and env.get("BUILD_STOPPED") == "closed":
        plan, problems = None, ["The issue was closed while the build waited for a free build slot, so the build "
                                "did not start. Reopen it and add `ready` again if the work is still wanted."]
    elif args.step == "build" and refs_result != "success":
        # The build's own note is still worth reading, so it is posted (checked
        # like any comment) with the warning below it. Its labels are not set.
        checked, _ = validate(args.step, args.issue, env.get("FACTORY_BODY", ""), env.get("FACTORY_ACTIONS", ""),
                              rules, [])
        own_note = checked["comment"] if checked else ""
        names = [n for n in (env.get("REFS_BAD") or "").split() if re.fullmatch(r"[A-Za-z0-9._/-]{1,100}", n)][:10]
        if names:
            problems = [
                "The build changed branches or tags it may not touch: %s. A build may push only to its own "
                "`factory/%s-...` branch. Check each one, and delete it only if this build made it: a branch of "
                "another factory build, an `@claude` run or a person is not this build's to delete." % (
                    ", ".join("`%s`" % n for n in names), args.issue)
            ]
        else:
            problems = ["The check of which branches the build pushed to did not pass or did not finish, "
                        "so nothing the build asked for was done."]
        plan = None
    else:
        # The issue's labels now, always: the close rule and the never_swap
        # rule (risk:red to risk:green) both depend on them. If GitHub cannot
        # say, nothing is done.
        try:
            out = _gh(["issue", "view", args.issue, "--repo", repo, "--json", "labels", "--jq", ".labels[].name"],
                      args.dry_run)
        except SystemExit:
            out = None
        if out is None:
            plan, problems = None, ["The issue's labels could not be read, so nothing the agent asked for was done."]
        else:
            plan, problems = validate(args.step, args.issue, env.get("FACTORY_BODY", ""),
                                      env.get("FACTORY_ACTIONS", ""), rules, out.split())
    if plan is None:
        for line in problems:
            print("::error::Refused: %s" % line)
        fb = ON_REFUSED[args.step]
        add, remove = fb["add"], fb["remove"]
        if args.step == "build" and has_open_pull_request(repo, args.issue, args.dry_run):
            # "building" always comes off, so the queue slot is freed. With the
            # build's pull request open, "in-review" goes on too: the start job
            # refuses an issue in review, so a "go" cannot start a second build.
            add = add + ["in-review"]
            problems = problems + ["The build's pull request is open (or GitHub could not say), so the issue is "
                                   "marked `in-review` as well."]
        note = refusal_note(args.step, problems, run_url)
        if own_note:
            note = close_fences(own_note).rstrip("\n") + "\n\n---\n\n" + note
        apply(args.issue, repo, note, add, remove, None, args.dry_run)
        return 1
    apply(args.issue, repo, plan["comment"], plan["add"], plan["remove"], plan["close"], args.dry_run)
    if plan["close"]:
        # A close by the workflow's own token starts no workflow, so the queue
        # would not hear of it until its morning run. The workflow reads this
        # and starts the queue itself (factory-plan.yml, "refill-queue").
        with open(env.get("GITHUB_OUTPUT", os.devnull), "a", encoding="utf-8") as f:
            f.write("closed=true\n")
    print("Applied: comment posted, added %s, removed %s, close %s."
          % (plan["add"] or "nothing", plan["remove"] or "nothing", plan["close"] or "no"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
