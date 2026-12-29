"""Tests for review_zone.py: only an unedited review by the posting job, for the
current head commit, can say Green."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import merge_review  # noqa: E402
import review_zone as rz  # noqa: E402

HEAD = "a" * 40
OLD = "b" * 40
AT = "2026-12-22T10:00:00Z"


def review(zone="Green", verdict="READY FOR OWNER", head=HEAD):
    body = f"## Factory review\n**Verdict**: {verdict}\n**Risk zone**: {zone}\n"
    return merge_review.with_head_marker(body, head) if head else body


def c(body, login="github-actions[bot]", kind="Bot", at=AT, updated=None, cid=1):
    return {"id": cid, "body": body, "created_at": at, "updated_at": updated or at,
            "user": {"login": login, "type": kind}}


def test_green_from_the_posting_job_for_this_commit_counts():
    assert rz.review_zone([c(review())], HEAD) == "green"
    assert rz.review_zone([c(review("Green (copy change only)"))], HEAD) == "green"


def test_no_review_or_no_head_is_red():
    assert rz.review_zone([], HEAD) == "red"
    assert rz.review_zone([c(review())], "") == "red"
    assert rz.review_zone([c(review())], "not-a-sha") == "red"


def test_a_review_of_another_commit_does_not_count():
    assert rz.review_zone([c(review(head=OLD))], HEAD) == "red"
    assert rz.review_zone([c(review(head=None))], HEAD) == "red"  # no marker at all


def test_two_head_markers_are_red():
    body = review() + "<!-- factory-review head=%s -->\n" % OLD
    assert rz.review_zone([c(body)], HEAD) == "red"


def test_an_edited_review_does_not_count():
    edited = c(review(), updated="2026-12-22T10:05:00Z")
    assert rz.review_zone([edited], HEAD) == "red"


def test_forged_green_from_anyone_else_is_ignored():
    real = c(review("Red (models)"), at="2026-12-22T10:00:00Z", cid=1)
    for login, kind in (("kzaky", "User"), ("SomeOrg", "User"), ("claude[bot]", "Bot"),
                        ("robin", "User"), ("github-actions", "User")):
        forged = c(review(), login=login, kind=kind, at="2026-12-22T11:00:00Z", cid=2)
        assert rz.review_zone([real, forged], HEAD) == "red", login
        assert rz.review_zone([forged], HEAD) == "red", login


def test_any_red_review_of_this_commit_is_red():
    old_green = c(review(), at="2026-12-22T10:00:00Z", cid=1)
    new_red = c(review("Red"), at="2026-12-22T11:00:00Z", cid=2)
    assert rz.review_zone([old_green, new_red], HEAD) == "red"
    # A later Green does not wash out a Red of the same commit.
    assert rz.review_zone([new_red, c(review(), at="2026-12-22T12:00:00Z", cid=3)], HEAD) == "red"
    # Two Greens of the same commit are fine.
    assert rz.review_zone([old_green, c(review(), at="2026-12-22T12:00:00Z", cid=3)], HEAD) == "green"


def test_green_then_an_edited_red_is_red():
    green = c(review(), at="2026-12-22T10:00:00Z", cid=1)
    edited_red = c(review("Red"), at="2026-12-22T11:00:00Z", updated="2026-12-22T11:30:00Z", cid=2)
    assert rz.review_zone([green, edited_red], HEAD) == "red"
    # Even if the edit moved it to another commit.
    edited_other = c(review("Red", head=OLD), at="2026-12-22T11:00:00Z", updated="2026-12-22T11:30:00Z", cid=2)
    assert rz.review_zone([green, edited_other], HEAD) == "red"


def test_an_older_green_never_counts_once_a_newer_review_exists():
    green = c(review(), at="2026-12-22T10:00:00Z", cid=1)
    newer_other_commit = c(review(head=OLD), at="2026-12-22T11:00:00Z", cid=2)
    newer_unmarked = c(review(head=None), at="2026-12-22T11:00:00Z", cid=2)
    assert rz.review_zone([green, newer_other_commit], HEAD) == "red"
    assert rz.review_zone([green, newer_unmarked], HEAD) == "red"


def test_reviews_of_older_commits_do_not_block_a_green_head():
    old_red = c(review("Red", head=OLD), at="2026-12-22T09:00:00Z", cid=1)
    assert rz.review_zone([old_red, c(review(), at="2026-12-22T10:00:00Z", cid=2)], HEAD) == "green"


def test_unparseable_review_of_this_commit_is_red():
    green = c(review(), at="2026-12-22T10:00:00Z", cid=1)
    broken = c(merge_review.with_head_marker("## Factory review\nno lines here\n", HEAD),
               at="2026-12-22T09:00:00Z", cid=0)
    assert rz.review_zone([broken, green], HEAD) == "red"


def test_green_needs_ready():
    for verdict in ("CHANGES NEEDED", "NOT SAFE"):
        assert rz.review_zone([c(review(verdict=verdict))], HEAD) == "red", verdict


def test_loose_or_mixed_zone_lines_are_red():
    for zone in ("Green / Red", "Green by path, but Red because it changes who sees budgets",
                 "Green (but Red for roles)", "Greenish", "green-ish (maybe)", "Green (a) (b)",
                 "Red", "", "Unknown", "green", "GREEN", "**Green**", "Green, mostly", "Green: Red",
                 "Green.Red", "Mostly Green", "Green - Red", "Green. Red for roles."):
        assert rz.review_zone([c(review(zone))], HEAD) == "red", zone
    for line in ("Risk zone - Green", "*Risk zone*: Green", "**Risk zone:** Green",
                 "**Risk zone**:Green", "**Risk zone**:  Green", "## Risk zone: Green"):
        assert rz.zone_word(line) is None, line


def _real_zone_lines():
    path = os.path.join(HERE, "testdata", "real_zone_lines.txt")
    with open(path, encoding="utf-8") as f:
        return [tuple(l.rstrip("\n").split("\t", 1)) for l in f if l.strip() and not l.startswith("#")]


def test_every_real_review_zone_line_reads_as_its_word():
    lines = _real_zone_lines()
    greens = [line for want, line in lines if want == "Green"]
    assert len(greens) == 12 and len(lines) == 47
    for want, line in lines:
        assert rz.zone_word(line) == want, line
    # In a full review for the head commit, each real Green line reads green.
    for line in greens:
        body = f"## Factory review\n**Verdict**: READY FOR OWNER\n{line}\n"
        assert rz.review_zone([c(merge_review.with_head_marker(body, HEAD))], HEAD) == "green", line


def test_the_letters_red_in_a_reason_do_not_make_it_red():
    for reason in ("shared", "required", "rendered", "`risk:red`", "red-zone", "the red list"):
        assert rz.zone_word(f"**Risk zone**: Green ({reason})") == "Green", reason
        assert rz.zone_word(f"**Risk zone**: Green. It is {reason}.") == "Green", reason


def test_the_machine_line_the_skill_writes():
    """The factory-review skill must tell the reviewer the exact line, and it must read."""
    skill = os.path.join(HERE, "..", "..", "..", ".claude", "skills", "factory-review", "SKILL.md")
    with open(skill, encoding="utf-8") as f:
        text = f.read()
    for word in ("Green", "Red"):
        assert f"`**Risk zone**: {word}`" in text, word
        assert rz.zone_word(f"**Risk zone**: {word}") == word
    # The comment template shows the zone line on its own, reason on the next line.
    template = [l.strip() for l in text.splitlines() if l.strip().startswith("**Risk zone**")]
    assert template == ["**Risk zone**: Green / Red"], template
    assert any(l.strip().startswith("**Zone reason**:") for l in text.splitlines())
    assert rz.zone_word(template[0]) is None  # the placeholder itself is never green


def test_two_zone_or_verdict_lines_are_red():
    body = merge_review.with_head_marker(
        "## Factory review\n**Verdict**: READY FOR OWNER\n**Risk zone**: Red\n**Risk zone**: Green\n", HEAD)
    assert rz.review_zone([c(body)], HEAD) == "red"
    body = merge_review.with_head_marker(
        "## Factory review\n**Verdict**: NOT SAFE\n**Verdict**: READY FOR OWNER\n**Risk zone**: Green\n", HEAD)
    assert rz.review_zone([c(body)], HEAD) == "red"


def test_not_a_review_heading_is_red():
    body = merge_review.with_head_marker("Not a review\n**Verdict**: READY FOR OWNER\n**Risk zone**: Green\n", HEAD)
    assert rz.review_zone([c(body)], HEAD) == "red"


def test_merge_review_writes_the_marker_only_for_a_full_sha():
    assert merge_review.with_head_marker("## Factory review\nx\n", HEAD).endswith(
        "<!-- factory-review head=%s -->\n" % HEAD)
    assert merge_review.with_head_marker("## Factory review\nx\n", "abc") == "## Factory review\nx\n"
    assert merge_review.with_head_marker("", HEAD) == ""


def test_merge_review_main_adds_the_marker(tmp_path, monkeypatch):
    comments = tmp_path / "c.json"
    comments.write_text("[]")
    out, amend = tmp_path / "out.md", tmp_path / "amend.md"
    for k, v in {"FIRST_BODY": "## Factory review\n**Verdict**: READY FOR OWNER\n**Risk zone**: Green\n",
                 "REVIEW_RESULT": "success", "STARTED": AT, "SECOND_WANTED": "false",
                 "SECOND_JSON": "{}", "HEAD_SHA": HEAD}.items():
        monkeypatch.setenv(k, v)
    merge_review.main(["--comments", str(comments), "--out", str(out), "--amend-out", str(amend)])
    posted = out.read_text()
    assert rz.review_zone([c(posted)], HEAD) == "green"


def test_cli_refuses_a_bad_argument():
    assert rz.main(["review_zone.py"]) == 2
    assert rz.main(["review_zone.py", "abc"]) == 2
