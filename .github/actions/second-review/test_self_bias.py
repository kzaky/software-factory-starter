"""The second reviewer must not come from the builder's own vendor (issue #269).

Run: python -m pytest .github/actions/second-review/test_self_bias.py -q -p no:cacheprovider

A reviewer from the same vendor as the builder shares its blind spots, so it
is refused before any adapter is looked up and the comment says this is one
review, not two.
"""
import importlib.util
import pathlib

import pytest

HERE = pathlib.Path(__file__).parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sr = _load("second_review")
mr = _load("merge_review")

READY = "## Factory review\n**Verdict**: READY FOR OWNER\n**Reviewed by**: claude-fable-5-2 (built by claude-opus-5-5)\n"


@pytest.mark.parametrize("value", [
    "anthropic:claude-opus-5-5",
    "claude:claude-fable-5-2",
    "Anthropic:some-model",
    "openai:claude-opus-5-5",              # the builder's model behind another vendor's API
    "openai:anthropic/claude-sonnet-5-5",  # a gateway-style model id
])
def test_the_builders_own_vendor_is_refused(value):
    with pytest.raises(sr.DidNotRun) as e:
        sr.parse_reviewer(value)
    assert "builder's own vendor" in str(e.value)


def test_another_vendor_is_still_accepted():
    assert sr.parse_reviewer("openai:test-model") == ("openai", "test-model")


def test_the_refusal_holds_even_if_an_adapter_for_that_vendor_is_added(monkeypatch):
    called = []
    monkeypatch.setitem(sr.ADAPTERS, "anthropic", lambda *a: called.append(a) or "{}")
    result = sr.review("anthropic:claude-opus-5-5", "k" * 20, "t", "diff --git a/x b/x\n+1\n", "issue", "brief")
    assert result["status"] == "not_run" and "builder's own vendor" in result["reason"]
    assert called == []  # nothing was sent anywhere


def test_a_same_vendor_setting_never_counts_as_a_second_review_in_the_comment():
    second = sr.review("anthropic:claude-opus-5-5", "k" * 20, "t", "diff --git a/x b/x\n+1\n", "issue", "brief")
    comment, label = mr.merge(READY, second, "claude-fable-5-2")
    assert "**The second reviewer did not run**" in comment and "builder's own vendor" in comment
    # The whole reason reaches the comment, to its last words: the posting step cuts a reason at 200 characters.
    assert len(sr.SAME_VENDOR) < 200
    assert "Name a model from another vendor. This is one review, not two." in comment
    assert "…" not in comment
    assert "**Its verdict**" not in comment
    assert label == "review:passed"  # the first review stands alone, and says so
