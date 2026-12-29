# Software factory starter

A software factory that runs on GitHub: a person files a request in plain words, an agent plans it, another builds it, tests run, a third agent on a different model reviews it, and a set of rules with no model in them decides whether it goes live.

This is the factory I built for a real small-business app, lifted out with the names changed. I wrote about it in [Ten AI Engineers Passed Every Check. A Fake Meeting Found What They Missed.](https://khaledzaky.com/blog/ten-ai-engineers-passed-every-check-a-fake-meeting-found-what-they-missed/) People asked how it works underneath. This repository is the answer you can read.

It is a home-lab project. I have not run it at the scale of a large engineering team, and I am not selling anything.

## Read this first

| | |
|---|---|
| **No key in this repository** | There is no model key, token or secret here, and nothing in it calls a model until you add your own credential as a repository secret. |
| **You can run all of its tests without one** | About 1,190 checks, and none of them calls a model or the network. |
| **The app is made up** | `backend/` and `frontend/` hold a tiny repair-job list for an imaginary bike shop. It is not hosted, and the deploy workflow deploys nothing. |
| **The rules are a worked example** | The risk lists, role briefs and manuals were written for a larger app with integrations, client emails and a sync from an older system (called OldBook here). They are kept so you can see how specific such rules get. Replace them with yours. |
| **It has not run end to end in this repository** | The workflows run in the private repository they came from. Here they have only been tested by the checks above, and the three timed workflows (scorecard, queue, weekly walk) stay off until the repository variable `FACTORY_SCHEDULES` is set to `on`. The live check stays off until `FACTORY_LIVE_CHECK` is `on`, because there is no live site here. With no model credential set, the agent steps cannot run. |

## Run the tests

```bash
pip install -r backend/requirements.txt
python -m pytest .github backend -q -p no:cacheprovider      # 691 tests: scripts, workflow permissions, the app
node .claude/hooks/guard.check.mjs                           # 362 checks on the local guard
bash .github/scripts/test_factory_fix_cap.sh                 # 104 checks on the fix-round cap
node --test .github/scripts/live_check.test.mjs .github/scripts/live_check_report.test.mjs   # 33 tests
(cd frontend && npm ci && npx tsc --noEmit)
```

## The line

```
1 Request   →  2 Plan      →  3 Build     →  4 Checks   →  5 Review        →  6 Live
a person       an agent       an agent       automatic     an agent, on a     automatic
(an issue)     (a comment)    (a pull        (tests)       different model    (deploy, then
                              request)                     (a comment)        a live check)
```

| When this happens | This runs | File |
|---|---|---|
| A request is filed (the form adds `needs-spec`) | Plan | `.github/workflows/factory-plan.yml` |
| A person replies "go" under the plan | Build | `.github/workflows/factory-build.yml` |
| The build finishes | Its new tests, on a machine with no secrets | `.github/workflows/factory-build-tests.yml` |
| Tests pass on the pull request | Review | `.github/workflows/factory-review.yml` |
| A second review says "changes needed" | The cap: no more automatic fixes | `.github/workflows/factory-fix-cap.yml` |
| A deploy finishes | A check of the live site | `.github/workflows/live-check.yml` |
| Monday morning | The scorecard | `.github/workflows/factory-scorecard.yml` |

The agents are off the shelf: [Anthropic's Claude Code GitHub Action](https://github.com/anthropics/claude-code-action), called from one file, `.github/actions/factory-agent/action.yml`. The prompting is 13 plain-text files: ten role briefs in `factory/roles/` and three step files in `.claude/skills/factory-*/`.

## Where to look

Most of my time went into what happens after the pull request exists, and none of that runs a model. Those parts are small and do not care which agent opened the pull request, so they are the parts most likely to fit a setup you already have.

| Rule | What it does | Where |
|---|---|---|
| The agent proposes, a script writes | Plan and review agents hold read-only tokens. They write a comment and a list of wanted actions to files. A job with no model checks both against an allowlist and does all of it or none | `.github/factory/factory_output.py`, `.github/factory/allowlist.json` |
| The verdict is a required check | Green for one exact phrase on the reviewed commit. A crashed, missing or out-of-quota review leaves it red | `.github/workflows/factory-review.yml`, `.github/actions/second-review/merge_review.py` |
| Red by default | A script sorts a change by its file paths. Every path needs the owner unless it is on a short low-risk list. No model has a say | `.github/actions/second-review/risk_zone.py`, `.github/CODEOWNERS` |
| The fix-round cap | After two "changes needed" reviews it stops and asks a person | `.github/scripts/factory_fix_cap.sh` |
| The live check | After each deploy, read-only requests to the live site, with the result written on the original request | `.github/scripts/live_check.mjs`, `.github/scripts/live_check_report.mjs` |
| The scorecard | Weekly numbers, including how often a first "ready" held up | `.github/scripts/factory_scorecard.py` |
| The reviewer is not told who built it | The builder's model name stays out of the review prompt and the review comment | `.github/actions/second-review/review_setup.sh`, `merge_review.py` |
| What a run used | Turns, seconds, tokens and cost at API rates, per run | `.github/actions/factory-agent/action.yml` |

The full reference is [`docs/FACTORY.md`](docs/FACTORY.md). The short manual, one page for the person asking and one for the owner, is [`docs/FACTORY_MANUAL.md`](docs/FACTORY_MANUAL.md).

## Where another template is the better start

I compared this with four public factories on December 29, 2026, and had a model from a second vendor do the same comparison blind. Re-read each before relying on this.

| If you need | Look at | Why |
|---|---|---|
| A safe place to run an agent that writes code | [Render's template](https://github.com/render-examples/software-factory) | Each agent runs in a sandbox that can reach only a short list of hosts, and the credentials that can write to the repository stay outside it. The build step here runs a shell on a GitHub runner with open network access |
| A reviewer from a different vendor, and evals for the agents | [Vercel's template](https://github.com/vercel-labs/eve-software-factory-template) | Both are on by default there. Here the second-vendor reviewer is built and off, and the tests cover the plumbing, not how the agents behave |
| Something to read in one sitting | [LaunchDarkly's write-up](https://launchdarkly.com/blog/build-a-software-factory-small-enough-to-understand/) | Closest to this in shape and much shorter |
| Triage and spec writing | [Warp's](https://github.com/warpdotdev/oz-for-oss) | Goes deeper on both |

## Known gaps

- **The build step has open network access** and a token that can push branches. Its command deny-list stops honest mistakes, not an agent that has been talked into something. See "What may run with a write token" in `docs/FACTORY.md`.
- **The reviewer reads code and cannot run it.**
- **The live check never logs in.** It proves the site is up. It says nothing about whether the feature works.
- **No evals for the agents themselves.**
- **The local guard is a Claude Code hook** (`.claude/hooks/guard.mjs`). Other agents do not run it. The pull request checks are the real boundary.
- **Names are replaced by a script, not read from a config file.** See below.

## Make it yours

1. **Names.** The owner's GitHub login, the repository and the live site's host appear all through the workflows, scripts, tests and docs. Replace them in one pass, then run the tests:

   ```bash
   python3 scripts/make_it_yours.py --owner <login> --repo <owner/name> --host <app.your-site.example>
   ```

2. **Your app.** Replace `backend/` and `frontend/`. Keep a workflow named "PR Check" with jobs named "Tests" and "Frontend Type Check", or change those names where the review waits for them (`factory-review.yml`).
3. **Your risk lists.** Rewrite the paths in `.github/CODEOWNERS` and `OWNERSHIP_RULES` in `.github/actions/second-review/second_review.py`. A test keeps the two equal. Expect to rewrite the tests in `test_second_review.py` that name the example app's paths.
4. **Your deploy.** Replace the stand-in job in `.github/workflows/deploy.yml`. Keep its name and its `paths-ignore` list.
5. **Switches.** Set the repository variables `FACTORY_SCHEDULES` and `FACTORY_LIVE_CHECK` to `on` when you want the timed workflows and the live check to run.
6. **Secrets and settings**, in your repository, never in a file: a model credential (`CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`), the Claude GitHub app, the labels, and a branch rule on `main` that requires Tests, Frontend Type Check, Sensitive files approved and Factory review verdict. "How it runs on GitHub" in `docs/FACTORY.md` lists the variables.
7. **The words.** The verdict phrase is `READY FOR OWNER`. The briefs and manuals speak of "the owner" and "the requester". Change them to suit.

## Licence

MIT. See [`LICENSE`](LICENSE).

*Views are my own.*
