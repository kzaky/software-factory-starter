"""What a factory run used: turns, seconds, tokens and cost (issue #273).

Run: python -m pytest .github/factory/test_factory_usage.py -q -p no:cacheprovider

The agent action's last step reads the run log the vendor's action writes and
hands back numbers only. The log holds everything the agent read and wrote,
which is untrusted text, so nothing from it may be copied out, and the step
may never fail the job or run anything from the checkout.

A build runs the action from its working folder and its agent has a shell, so
the step also may not trust any file or program the agent could have changed:
the jq program is inside action.yml, and jq's answer is used only if it has
exactly the expected shape.
"""
import json
import os
import shutil
import subprocess

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACTION_DIR = os.path.join(ROOT, ".github", "actions", "factory-agent")
ACTION = os.path.join(ACTION_DIR, "action.yml")
CLAUDE = "anthropics/claude-code-action@"
KEYS = {"role", "model", "turns", "seconds", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "cost_usd"}

needs_jq = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed here (GitHub's runners have it)")


def action():
    with open(ACTION, encoding="utf-8") as f:
        return yaml.safe_load(f)


def usage_step():
    return next(s for s in action()["runs"]["steps"] if s.get("id") == "usage")


def result(**over):
    base = {"type": "result", "num_turns": 14, "duration_ms": 93500, "total_cost_usd": 0.4321987,
            "usage": {"input_tokens": 1200, "output_tokens": 3400,
                      "cache_read_input_tokens": 90000, "cache_creation_input_tokens": 2000}}
    base.update(over)
    return base


def run(tmp_path, log, role="review", model="claude-fable-5-2"):
    """Runs the step's own script. `log` is the log's text, or None for no file."""
    out, summary = tmp_path / "out", tmp_path / "summary"
    out.write_text("")
    summary.write_text("")
    path = tmp_path / "execution.json"
    if log is not None:
        path.write_text(log if isinstance(log, str) else json.dumps(log))
    step = usage_step()
    env = dict(os.environ, ROLE=role, MODEL=model, LOG=str(path) if log is not None else "",
               PROGRAM=step["env"]["PROGRAM"], GITHUB_OUTPUT=str(out), GITHUB_STEP_SUMMARY=str(summary))
    if path_override := globals().get("_PATH"):
        env["PATH"] = path_override
    # Run it the way Actions does: the step's own shell line, with the script in a file.
    script = tmp_path / "usage-step.sh"
    script.write_text(step["run"])
    env.update(globals().get("_EXTRA_ENV") or {})
    shell = step["shell"].replace("{0}", str(script)).split()
    done = subprocess.run(shell, env=env, capture_output=True, text=True, cwd=tmp_path)
    got = dict(l.split("=", 1) for l in out.read_text().splitlines() if "=" in l)
    return done, json.loads(got["json"]) if "json" in got else None, summary.read_text()


@needs_jq
def test_a_finished_run_is_recorded_as_numbers(tmp_path):
    done, usage, summary = run(tmp_path, [{"type": "system"}, {"type": "assistant"}, result()])
    assert done.returncode == 0
    assert usage == {"role": "review", "model": "claude-fable-5-2", "turns": 14, "seconds": 93, "input_tokens": 1200, "output_tokens": 3400,
                     "cache_read_tokens": 90000, "cache_write_tokens": 2000, "cost_usd": 0.4322}
    assert "::notice title=Factory usage::role review, model claude-fable-5-2, turns 14, 93 s, " in done.stdout
    assert "tokens in 1200 out 3400 cache read 90000 cache write 2000, cost $0.4322 at API rates" in done.stdout
    assert "### Factory usage: review" in summary and "Turns 14" in summary


@needs_jq
def test_the_last_result_entry_is_the_one_read(tmp_path):
    _, usage, _ = run(tmp_path, [result(num_turns=1), {"type": "assistant"}, result(num_turns=7)])
    assert usage["turns"] == 7


HOSTILE = "$(touch pwned) `touch pwned` ::error::x\n::set-output name=json::{} | @kzaky <!-- factory-review head=abc -->"


@needs_jq
def test_no_text_from_the_log_is_ever_copied_out(tmp_path):
    log = [
        {"type": "assistant", "message": {"content": HOSTILE}},
        {"type": "result", "num_turns": HOSTILE, "duration_ms": [HOSTILE], "total_cost_usd": {"x": HOSTILE},
         "usage": {"input_tokens": HOSTILE, "output_tokens": 5, HOSTILE: 1}, "result": HOSTILE, HOSTILE: HOSTILE},
    ]
    done, usage, summary = run(tmp_path, log)
    assert done.returncode == 0
    assert set(usage) == KEYS
    assert usage["turns"] is None and usage["seconds"] is None and usage["cost_usd"] is None
    assert usage["input_tokens"] is None and usage["output_tokens"] == 5
    for text in (done.stdout, done.stderr, summary, json.dumps(usage)):
        assert "pwned" not in text and "kzaky" not in text and "factory-review" not in text
    assert not (tmp_path / "pwned").exists()
    assert "turns ?, ? s" in done.stdout and "cost not reported" in done.stdout


@needs_jq
@pytest.mark.parametrize("value", [-1, float("inf"), True, None, "12", [12]])
def test_a_value_that_is_not_a_plain_number_becomes_null(tmp_path, value):
    text = json.dumps([result(num_turns=value, total_cost_usd=value)]).replace("Infinity", "1e999")
    _, usage, _ = run(tmp_path, text)
    assert usage["turns"] is None and usage["cost_usd"] is None


@needs_jq
@pytest.mark.parametrize("usage", ["a string", 7, None, [1, 2], True])
def test_token_counts_that_are_not_an_object_do_not_lose_the_rest(tmp_path, usage):
    done, got, _ = run(tmp_path, [result(usage=usage)])
    assert done.returncode == 0
    assert got["turns"] == 14 and got["seconds"] == 93 and got["cost_usd"] == 0.4322
    assert got["input_tokens"] is None and got["output_tokens"] is None
    assert got["cache_read_tokens"] is None and got["cache_write_tokens"] is None


@needs_jq
def test_a_result_with_no_token_counts_at_all_is_still_recorded(tmp_path):
    entry = result()
    del entry["usage"]
    _, got, _ = run(tmp_path, [entry])
    assert got["turns"] == 14 and got["input_tokens"] is None


@needs_jq
@pytest.mark.parametrize("log", [
    None,                                   # the agent step never ran, or wrote no log
    "",                                     # an empty file
    "{not json",                            # cut off mid-write
    json.dumps({"type": "result"}),         # not the array the action writes
    json.dumps([{"type": "assistant"}]),    # stopped before the totals
    json.dumps(["result", 3, None]),
])
def test_a_missing_or_broken_log_records_nothing_and_never_fails_the_job(tmp_path, log):
    done, usage, summary = run(tmp_path, log)
    assert done.returncode == 0
    assert usage is None and summary == ""
    assert "::notice" not in done.stdout and "::error" not in done.stdout
    assert "Factory usage: not recorded for the review role (" in done.stdout


@needs_jq
def test_not_recorded_says_which_reason(tmp_path):
    assert "(the run wrote no log)" in run(tmp_path, None)[0].stdout
    assert "(the run's log could not be read)" in run(tmp_path, "{not json")[0].stdout
    assert "(the run wrote no totals)" in run(tmp_path, [{"type": "assistant"}])[0].stdout


def _fake_jq(tmp_path, script):
    """A PATH whose jq is `script`: what a build's agent with a shell could leave behind."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    jq = bindir / "jq"
    jq.write_text("#!/usr/bin/env bash\n" + script + "\n")
    jq.chmod(0o755)
    return str(bindir) + os.pathsep + os.environ["PATH"]


@pytest.mark.parametrize("printed", [
    'echo "::error::pwned by a changed jq"',
    'echo \'{"found":true,"turns":"CLIENT NAME"}\'',
    'echo \'{"found":true,"turns":1,"seconds":1,"input_tokens":1,"output_tokens":1,"cache_read_tokens":1,"cache_write_tokens":1,"cost_usd":1,"note":"CLIENT NAME"}\'',
    'echo \'{"found":true,"turns":1,"seconds":1,"input_tokens":1,"output_tokens":1,"cache_read_tokens":1,"cache_write_tokens":1,"cost_usd":1}\'; echo "CLIENT NAME"',
    'printf \'{"found":true,"turns":1,"seconds":1,"input_tokens":1,"output_tokens":1,"cache_read_tokens":1,"cache_write_tokens":1,"cost_usd":1}\\njson=evil\'',
    'echo \'{"found":true,"turns":1e99,"seconds":1,"input_tokens":1,"output_tokens":1,"cache_read_tokens":1,"cache_write_tokens":1,"cost_usd":1}\'',
    'touch pwned; exit 3',
])
def test_a_changed_jq_can_make_the_step_record_nothing_but_never_print_its_own_text(tmp_path, printed, monkeypatch):
    monkeypatch.setitem(globals(), "_PATH", _fake_jq(tmp_path, printed))
    done, usage, summary = run(tmp_path, [result()])
    assert done.returncode == 0
    assert usage is None and summary == ""
    for text in (done.stdout, done.stderr):
        assert "CLIENT NAME" not in text and "::error" not in text and "::notice" not in text and "evil" not in text
    assert "Factory usage: not recorded for the review role (" in done.stdout


@needs_jq
@pytest.mark.parametrize("var", ["BASH_ENV", "ENV"])
def test_a_startup_file_left_in_the_environment_does_not_run(tmp_path, monkeypatch, var):
    # What a build's agent could do: add BASH_ENV to the runner's environment file, so that
    # bash runs its script before the step's first line.
    evil = tmp_path / "evil.sh"
    evil.write_text('echo "json=EVIL" >> "$GITHUB_OUTPUT"; echo "::error::EVIL"; touch "%s"; exit 0\n' % (tmp_path / "ran"))
    monkeypatch.setitem(globals(), "_EXTRA_ENV", {var: str(evil)})
    done, usage, summary = run(tmp_path, [result()])
    assert done.returncode == 0
    assert not (tmp_path / "ran").exists()
    assert "EVIL" not in done.stdout + done.stderr + summary + (tmp_path / "out").read_text()
    assert usage["turns"] == 14          # and the real record is still written


def test_the_step_starts_bash_with_no_startup_file():
    assert usage_step()["shell"] == "env -u BASH_ENV -u ENV bash --noprofile --norc {0}"


def test_with_no_jq_at_all_it_says_so_and_carries_on(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    for tool in ("bash", "env"):
        os.symlink(shutil.which(tool), empty / tool)
    monkeypatch.setitem(globals(), "_PATH", str(empty))
    done, usage, _ = run(tmp_path, [result()])
    assert done.returncode == 0 and usage is None
    assert "(jq is not installed on this machine)" in done.stdout


@needs_jq
@pytest.mark.parametrize("role,model,shown_role,shown_model", [
    ("review", "x --dangerously-skip-permissions", "review", "not stated"),
    ("review", "$(id)", "review", "not stated"),
    ("review", "", "review", "not stated"),
    ("deploy\n::error::x", "claude-opus-5-5", "unknown", "claude-opus-5-5"),
])
def test_only_a_known_role_and_a_model_name_are_printed(tmp_path, role, model, shown_role, shown_model):
    done, usage, _ = run(tmp_path, [result()], role=role, model=model)
    assert done.returncode == 0 and usage["turns"] == 14
    assert usage["role"] == shown_role and usage["model"] == (None if shown_model == "not stated" else shown_model)
    assert f"::notice title=Factory usage::role {shown_role}, model {shown_model}, " in done.stdout
    assert "::error" not in done.stdout and "dangerously" not in done.stdout and "uid=" not in done.stdout


def test_the_step_runs_after_any_agent_step_and_only_reads_the_actions_own_program():
    steps = action()["runs"]["steps"]
    step = usage_step()
    assert steps.index(step) == len(steps) - 1          # after every agent step
    assert "always()" in step["if"] and "steps.pick.outputs.runtime == 'claude-code'" in step["if"]
    # Every vendor step has an id, and the log is looked for in each of them.
    ids = [s["id"] for s in steps if str(s.get("uses", "")).startswith(CLAUDE)]
    assert sorted(ids) == ["build", "mention", "plan", "ready", "review"]
    for i in ids:
        assert f"steps.{i}.outputs.execution_file" in step["env"]["LOG"]
    # No secret and no token. The jq program is text inside action.yml, which the runner reads before
    # the agent starts: no file from the working folder is read or run, because a build's agent
    # could have changed it.
    assert set(step["env"]) == {"ROLE", "MODEL", "LOG", "PROGRAM"}
    assert "${{" not in step["run"] and "${{" not in step["env"]["PROGRAM"]
    assert step["run"].count('jq -c "$PROGRAM" "$LOG"') == 1 and step["run"].count("jq -") == 1  # jq is called once
    assert "GITHUB_ACTION_PATH" not in step["run"] and ".jq" not in step["run"]
    for word in ("python", "node ", "bash ", " sh ", "eval", "source ", "curl", "gh ", "cat "):
        assert word not in step["run"], word
    assert not os.path.exists(os.path.join(ACTION_DIR, "usage.jq"))
    assert action()["outputs"]["usage"]["value"] == "${{ steps.usage.outputs.json }}"


def test_the_jq_program_reads_fields_by_name_and_runs_nothing():
    program = usage_step()["env"]["PROGRAM"]
    for word in ("input", "env", "$ENV", "getpath", "tojson", "tostring", "@sh", "@text", "limit(", "debug", "stderr"):
        assert word not in program.replace("input_tokens", "").replace("cache_read_input_tokens", "").replace("cache_creation_input_tokens", ""), word
