# Software factory starter

[![PR Check](https://github.com/kzaky/software-factory-starter/actions/workflows/pr-check.yml/badge.svg?event=pull_request)](https://github.com/kzaky/software-factory-starter/actions/workflows/pr-check.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Checks: 1,201](https://img.shields.io/badge/checks-1%2C201%20with%20no%20model%20key-brightgreen)
![Runs on GitHub Actions](https://img.shields.io/badge/runs%20on-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Agent: Claude Code Action](https://img.shields.io/badge/agent-Claude%20Code%20Action-D97757)
![Status: starter](https://img.shields.io/badge/status-starter-lightgrey)

A software factory that runs on GitHub. A person files a request in plain words. An agent plans it, another builds it, tests run, and a third agent on a different model reviews it. Then a set of rules with no model in them decides whether it goes live.

This is the factory I built for a real small-business app, lifted out with the names changed. I wrote about it in [Ten AI Engineers Passed Every Check. A Fake Meeting Found What They Missed.](https://khaledzaky.com/blog/ten-ai-engineers-passed-every-check-a-fake-meeting-found-what-they-missed/) People asked how it works underneath, and this repository is the long answer.

It is a home-lab project. I have not run it at the scale of a large engineering team, and I am not selling anything.

<p align="center">
  <img src="docs/img/form-and-clerk.svg" width="440" alt="The agent fills in a form and the clerk holds the stamp. The plan or review agent runs the model with a read-only token and writes two files: the comment it wants posted and a list of actions. A checker that runs no model holds the write token and compares both files with an allowlist. If everything is on the list it posts the comment and applies the labels. If anything is off the list it posts a fixed note and flags the request for the owner.">
</p>

<p align="center">
  <img src="docs/img/gates-demo.gif" width="720" alt="A recording of pull request 10 in this repository. The checks start, the tests pass, a stub reviewer with no model posts its fixed Factory review comment, the pull request gets the review:passed label, and every check turns green.">
</p>

<p align="center"><sub>The steps after the review, running on <a href="https://github.com/kzaky/software-factory-starter/pull/10">pull request #10</a> with the stub reviewer and no model. About four minutes, cut to 30 seconds.</sub></p>

**Contents:** [Read this first](#read-this-first) · [Quick start](#quick-start) · [Try it](#try-the-rule-that-sorts-a-change) · [The line](#the-line) · [What starts what](#what-starts-what) · [Using it](#using-it-the-requesters-view) · [What it is made of](#what-it-is-made-of) · [The agents](#the-agents) · [After the pull request](#after-the-pull-request) · [Labels](#labels) · [Settings](#settings) · [Repository map](#repository-map) · [Other templates](#where-another-template-is-the-better-start) · [Known gaps](#known-gaps) · [Make it yours](#make-it-yours) · [Questions](#questions-people-asked)

## Read this first

| | |
|---|---|
| **No key in this repository** | There is no model key, token or secret here. Nothing calls a model until you add your own credential as a repository secret. |
| **You can run all of its tests without one** | 1,201 checks. None of them calls a model or the network. |
| **The app is made up** | `backend/` and `frontend/` hold a tiny repair-job list for an imaginary bike shop. It is not hosted, and the deploy workflow deploys nothing. |
| **The rules are a worked example** | The risk lists, role briefs and manuals were written for a larger app with integrations, client emails and a sync from an older system (called OldBook here). They are kept so you can see how specific such rules get. Replace them with yours. |
| **The steps after the review run here, on a stub** | This repository sets `FACTORY_AGENT` to `review=stub`. The stub is a stand-in reviewer with no model and no credential. It posts a fixed comment, so the posting job, the labels, the required check and the fix-round cap run for real on every pull request. It is not a review and its comment says so. |
| **Plan and build have not run here** | They need a model credential and the Claude GitHub app, and this repository has neither. They run in the private repository this came from. Here they are covered by the tests below. The three timed workflows stay off until the repository variable `FACTORY_SCHEDULES` is `on`, and the live check until `FACTORY_LIVE_CHECK` is `on`. |
| **One check is missing here on purpose** | "Sensitive files approved" does not start, because GitHub blocks `pull_request_target` on public repositories until an Actions policy allows it. |

## Quick start

You need no key and no account setup:

```bash
git clone https://github.com/kzaky/software-factory-starter && cd software-factory-starter
pip install -r backend/requirements.txt

python -m pytest .github backend -q -p no:cacheprovider      # 698 tests: scripts, workflow permissions, the app
node .claude/hooks/guard.check.mjs                           # 366 checks on the local guard
bash .github/scripts/test_factory_fix_cap.sh                 # 104 checks on the fix-round cap
node --test .github/scripts/live_check.test.mjs .github/scripts/live_check_report.test.mjs   # 33 tests
(cd frontend && npm ci && npx tsc --noEmit)                  # the frontend's whole build
```

### Try the rule that sorts a change

The script that decides who must approve a change reads only the list of files it touches. Make two small commits and ask it:

```bash
git checkout -b try-it
echo "// a comment" >> frontend/components/jobLabel.ts && git commit -qam "a label file"
python3 .github/actions/second-review/risk_zone.py main HEAD     # green

echo "# a comment" >> backend/app/jobs.py && git commit -qam "a backend file"
python3 .github/actions/second-review/risk_zone.py main HEAD     # red, and it names the file
git checkout main && git branch -D try-it
```

Green means a passing review is enough. Red means the owner has to approve that exact commit. The list of green paths is in [`.github/CODEOWNERS`](.github/CODEOWNERS).

### Watch the gates run without a model

Open a pull request against a fork that has the repository variable `FACTORY_AGENT` set to `review=stub`. The tests run, then the stub posts its fixed "Factory review" comment, the pull request gets `review:passed`, and the "Factory review verdict" check turns green for that commit. Add the label `stub:changes` and push a commit to see the other path: `review:changes`, a red check, and after two rounds the `needs-human` label.

The stub calls every change red and reads no code. Use it to learn the wiring. Never set it on a repository whose merges matter.

[Pull request #6](https://github.com/kzaky/software-factory-starter/pull/6) in this repository is a worked run. Its second commit carried the `stub:changes` label and got CHANGES NEEDED. Its third got READY FOR OWNER, and the check on that commit turned green.

Then read three files, in this order: [`AGENTS.md`](AGENTS.md) (the rules every agent starts from), [`.github/factory/factory_output.py`](.github/factory/factory_output.py) (how an agent's request is checked before anything is written), and [`.github/actions/second-review/risk_zone.py`](.github/actions/second-review/risk_zone.py) (how a change is sorted by its files).

## The line

Every change travels the same six stations. An agent works at three of them.

```mermaid
flowchart LR
    R["1 Request<br/>a person files an issue<br/>in plain words"]:::person
    P["2 Plan<br/>an agent writes a plan and<br/>a Done-means list"]:::agent
    B["3 Build<br/>after a person says go,<br/>an agent builds on its own branch"]:::agent
    C["4 Checks<br/>tests and a type check<br/>no model"]:::auto
    V["5 Review<br/>a different model reviews it<br/>against Done-means"]:::agent
    L["6 Live<br/>a merge deploys, then<br/>the live site is checked"]:::auto
    R --> P --> B --> C --> V --> L
    classDef person fill:#fde8e0,stroke:#d9480f,color:#1a1a1a
    classDef agent fill:#e3eefb,stroke:#1c64d1,color:#1a1a1a
    classDef auto fill:#f4f4f2,stroke:#8a8a80,color:#1a1a1a
```

Orange is a person, blue is an agent, grey is plain automation with no model. The same colours are used in every diagram below.

## What starts what

Everything is an event on GitHub. Nothing polls, and nothing runs on a server of yours. Each arrow below is labelled with what happened and the event name in the workflow file. The live check writes its result on the original request.

```mermaid
flowchart LR
    req(["Request filed<br/>by a person"]):::person -- "issues: labeled" --> plan["Plan"]:::agent
    plan -- "a person replies go<br/>issue_comment" --> build["Build"]:::agent
    build -- "tests pass<br/>workflow_run" --> review["Review"]:::agent
    review -- "a merge<br/>push: main" --> deploy["Deploy"]:::auto
    deploy -- "deploy ends<br/>workflow_run" --> live["Live check"]:::auto
    review -. "second 'changes needed'<br/>workflow_run" .-> cap["Stop and ask<br/>the owner"]:::auto
    mon(["Monday morning"]):::auto -- "schedule" --> score["Scorecard"]:::auto
    classDef person fill:#fde8e0,stroke:#d9480f,color:#1a1a1a
    classDef agent fill:#e3eefb,stroke:#1c64d1,color:#1a1a1a
    classDef auto fill:#f4f4f2,stroke:#8a8a80,color:#1a1a1a
```

| When this happens | This runs | File |
|---|---|---|
| A request is filed (the form adds `needs-spec`) | Plan | [`factory-plan.yml`](.github/workflows/factory-plan.yml) |
| A person replies "go" under the plan | Build | [`factory-build.yml`](.github/workflows/factory-build.yml) |
| The build finishes | Its new tests, on a machine with no secrets | [`factory-build-tests.yml`](.github/workflows/factory-build-tests.yml) |
| Tests pass on the pull request | Review | [`factory-review.yml`](.github/workflows/factory-review.yml) |
| A second review says "changes needed" | The cap: no more automatic fixes | [`factory-fix-cap.yml`](.github/workflows/factory-fix-cap.yml) |
| A deploy finishes | A check of the live site | [`live-check.yml`](.github/workflows/live-check.yml) |
| A queue slot frees up | The next backlog item | [`factory-queue.yml`](.github/workflows/factory-queue.yml) |
| Monday morning | The scorecard | [`factory-scorecard.yml`](.github/workflows/factory-scorecard.yml) |
| Once a week | A walk through one workflow, looking for gaps, filed as a request | [`factory-walk.yml`](.github/workflows/factory-walk.yml) |
| Someone with write access mentions `@claude` | A one-off fix or answer | [`claude.yml`](.github/workflows/claude.yml) |

Two GitHub behaviours shape this design:

- GitHub [will not start a new workflow run from most events caused by a workflow's own token](https://docs.github.com/en/actions/concepts/security/github_token). A job that adds a label does not wake the job listening for that label. So each hop starts from something a person did, or from another workflow finishing.
- A workflow started by another workflow finishing ([`workflow_run`](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run)) runs the file from the default branch, never the copy in the pull request. So a pull request cannot rewrite the review that judges it.

## Using it: the requester's view

The person asking never reads code. From their side the factory is three actions.

```mermaid
sequenceDiagram
    actor R as Requester
    participant F as Factory
    actor O as Owner
    R->>F: 1. Files a request (what, why, how I will know it is done)
    F-->>R: A plan: what will change, a Done-means list, questions as choices
    R->>F: 2. Replies "go" (or answers a question first)
    Note over F: Built, tested, reviewed
    alt Low-risk files only
        F->>F: Merged after a passing review
    else Anything else
        F-->>O: Waits for the owner's approval of that exact commit
        O->>F: Approves and merges
    end
    F-->>R: "Live and verified" on the request
    R->>F: 3. Looks, and ticks the Done-means list
```

- Nothing is built before "go".
- Questions are only about the product, each with a suggested answer. Engineering decisions go to the owner.
- For anything risky, the requester's "go" is not enough, and the owner gives the go-ahead.
- "Verified" means the site is up after the change. Nobody has tried the feature at that point, so the person who asked checks it.

The one-page version for a requester is in [`docs/FACTORY_MANUAL.md`](docs/FACTORY_MANUAL.md).

## What it is made of

There are five layers. I wrote two of them for this factory, and the other three are off the shelf.

| Layer | What it is | Written here? |
|---|---|---|
| People | File requests, reply "go", approve the risky changes | |
| Briefs | 13 plain-text files: 10 roles and 3 steps, about 400 lines | **Yes** |
| Agent runner | [Anthropic's Claude Code GitHub Action](https://github.com/anthropics/claude-code-action) (MIT). Runs the model with a prompt, a tool list and a turn limit | No |
| Rules with no model | Python, shell and Node scripts with their tests: who may merge, when to stop, is it live | **Yes** |
| GitHub | Issues, pull requests, labels, and Actions to run every job | No |

It uses no orchestration framework, vector database or agent platform. In numbers: 10 factory workflows, 105 files and about 19,500 lines in all, most of it tests.

## The agents

An agent's setup has two parts: what it is told and what it is allowed to do. I spent most of my time on the second part.

**What they are told.** Ten role briefs in [`factory/roles/`](factory/roles/), each about twenty lines, and three step files in [`.claude/skills/`](.claude/skills/) (`factory-plan`, `factory-build`, `factory-review`). That is all the prompting there is. It lives in the repository, so a pull request can change it like any other file.

| Role | Plan | Build | Review |
|---|---|---|---|
| Product manager | always | | |
| UX designer, UI designer | when people see something new | consult | same |
| Architect | always | consult | always |
| Backend, frontend engineer | | builds | its files |
| Integrations and data engineer | when touched | when touched | when touched |
| QA, security, reliability | always | | always |

**What they are allowed to do.**

| Step | Turn limit | Can it change code? | What its token can do |
|---|---|---|---|
| Plan | 60 | No | Read only |
| Build | 200 | Yes, on its own branch | Push that branch and open a pull request |
| Review | 100 | No | Read only |

The plan and review agents cannot comment, label or push. They write what they want done into two files. A separate job that runs no model checks those files against [`allowlist.json`](.github/factory/allowlist.json) and does all of it or none of it.

```mermaid
flowchart LR
    T["Request text<br/>written by anyone,<br/>so not trusted"]:::auto --> A["Agent<br/>read-only token<br/>cannot comment, label or push"]:::agent
    A --> F["Two files<br/>a draft comment,<br/>a list of wanted actions"]:::auto
    F --> K["Checker<br/>a script and an allowlist<br/>holds the only write token"]:::good
    K --> G["GitHub<br/>comment, label or close"]:::auto
    subgraph model["a model runs here"]
        A
    end
    subgraph nomodel["no model here"]
        K
    end
    classDef agent fill:#e3eefb,stroke:#1c64d1,color:#1a1a1a
    classDef auto fill:#f4f4f2,stroke:#8a8a80,color:#1a1a1a
    classDef good fill:#e2f3e4,stroke:#2b8a3e,color:#1a1a1a
```

An actions file looks like this:

```json
{"issue": 52, "add_labels": ["risk:red"], "remove_labels": ["needs-spec"], "close": null}
```

And this is the plan step's entry in the allowlist. Read the two label lists side by side: the plan agent can take a green label off a request, and it cannot take a red one off.

```json
"plan": {
  "max_chars": 40000,
  "add_labels": ["risk:green", "risk:red", "needs-answer", "waiting-on-owner"],
  "remove_labels": ["needs-spec", "needs-answer", "risk:green", "waiting-on-owner", "from-queue"],
  "never_swap": [["risk:red", "risk:green"]]
}
```

If anything is off the list, the checker posts a short fixed note, never the agent's own words, and flags the request for the owner.

**Which model.** Each step's model is a repository variable, and the reviewer is a different model from the builder. One file, [`.github/actions/factory-agent/action.yml`](.github/actions/factory-agent/action.yml), is the only place that names the vendor's action, so the review can move to another runtime without touching the workflows.

## After the pull request

<p align="center">
  <img src="docs/img/gates-after-review.svg" width="440" alt="After the review says ready, four gates stand before the live site. One: the verdict is a required check, green for one exact phrase on the reviewed commit. Two: a script sorts the change by its files; low risk can merge and everything else waits for the owner's approval on that commit. Three: after two failed reviews the factory stops and hands the pull request to the owner. Four: one deploy at a time, a failed one rolls back, and the result goes on the request. No model runs inside any of the four.">
</p>

Most of my time went here, and none of it runs a model. These parts are small. They work the same whichever agent opened the pull request, so they should fit a setup you already have.

```mermaid
flowchart TD
    A["Review says ready<br/>one exact phrase"]:::agent --> B["Required check is green<br/>for that commit only"]:::auto
    A -. "two 'changes needed' reviews" .-> S["Stops and asks the owner"]:::auto
    B --> D{"Low-risk<br/>files only?"}
    D -- yes --> G["Can merge without the owner<br/>layout, wording, docs"]:::auto
    D -- no --> O["The owner approves that commit<br/>a new commit cancels it"]:::person
    G --> P["Deploy, one at a time<br/>a failure rolls itself back"]:::auto
    O --> P
    P --> L["Live site is checked<br/>read-only requests"]:::auto
    L --> T["The request is told<br/>a comment on the issue"]:::auto
    classDef person fill:#fde8e0,stroke:#d9480f,color:#1a1a1a
    classDef agent fill:#e3eefb,stroke:#1c64d1,color:#1a1a1a
    classDef auto fill:#f4f4f2,stroke:#8a8a80,color:#1a1a1a
```

| Rule | What it does | Where |
|---|---|---|
| The agent proposes, a script writes | Plan and review agents hold read-only tokens. A job with no model applies what they asked for, all or nothing | [`factory_output.py`](.github/factory/factory_output.py), [`allowlist.json`](.github/factory/allowlist.json) |
| The verdict is a required check | Green for one exact phrase on the reviewed commit. A crashed, missing or out-of-quota review leaves it red | [`factory-review.yml`](.github/workflows/factory-review.yml), [`merge_review.py`](.github/actions/second-review/merge_review.py) |
| Red by default | A script sorts a change by its file paths. Every path needs the owner unless it is on a short low-risk list. No model has a say | [`risk_zone.py`](.github/actions/second-review/risk_zone.py) (133 lines), [`CODEOWNERS`](.github/CODEOWNERS) |
| The fix-round cap | After two "changes needed" reviews it stops and asks a person | [`factory_fix_cap.sh`](.github/scripts/factory_fix_cap.sh) |
| New tests run with no secrets | A build's own new tests run on a separate machine that holds no credential | [`factory-build-tests.yml`](.github/workflows/factory-build-tests.yml), [`build_tests.py`](.github/factory/build_tests.py) |
| Sensitive files | A factory build that touches the workflows, the guard or the briefs fails a check | [`sensitive_files_check.sh`](.github/scripts/sensitive_files_check.sh) |
| The live check | After each deploy, read-only requests to the live site, with the result written on the original request | [`live_check.mjs`](.github/scripts/live_check.mjs), [`live_check_report.mjs`](.github/scripts/live_check_report.mjs) |
| The scorecard | Weekly numbers, including how often a first "ready" held up | [`factory_scorecard.py`](.github/scripts/factory_scorecard.py), [`docs/factory-metrics.md`](docs/factory-metrics.md) |
| The reviewer is not told who built it | The builder's model name stays out of the review prompt and the review comment | [`review_setup.sh`](.github/actions/second-review/review_setup.sh), [`merge_review.py`](.github/actions/second-review/merge_review.py) |
| What a run used | Turns, seconds, tokens and cost at API rates, per run | [`factory-agent/action.yml`](.github/actions/factory-agent/action.yml) |

Several of these rules exist because something went wrong first:

| What went wrong | The rule it led to |
|---|---|
| The local guard refused a build's edit, and the build wrote the same file through a shell command | Agents that read untrusted text hold read-only tokens |
| A list of risky files treated any file I had not thought of as safe | Every file is risky unless it is on a short list |
| The reviewer was told which model built the change, and reviewers go easier on their own kind | The reviewer is no longer told |

## Labels

Labels are the factory's state. A request moves through them like this:

```mermaid
stateDiagram-v2
    [*] --> needs_spec: request filed
    needs_spec --> needs_answer: the plan has a question
    needs_answer --> needs_spec: the requester answers
    needs_spec --> ready: plan agreed, someone says go
    ready --> building: a build slot is free
    building --> in_review: pull request opened
    in_review --> review_changes: review says changes needed
    review_changes --> in_review: fixed and reviewed again
    review_changes --> needs_human: second failed review
    in_review --> review_passed: review says ready
    review_passed --> live: merged and deployed
    live --> [*]: live check passed
    live --> live_check_failed: live check failed
```

| Label | Meaning |
|---|---|
| `needs-spec` | Filed, waiting for the plan |
| `needs-answer` | The plan asked a question, waiting for the requester |
| `ready` / `building` / `in-review` | Plan agreed, being built, pull request open |
| `risk:green` / `risk:red` | Which changes may merge without the owner and which may not |
| `review:passed` / `review:changes` | The review's result |
| `needs-human` | The fix-round cap was reached. Nothing automatic starts until the owner steps in |
| `decision`, `waiting-on-requester`, `waiting-on-owner`, `held` | A question only a person can answer, who it waits on, and finished work that must not merge until it is answered |
| `live-check-failed` | The deploy or the check after it failed |
| `queue` / `from-queue` | An engineering backlog item waiting in line, or started |

## Settings

All of these live in your repository's settings, never in a file.

| Kind | Name | What it does | Default |
|---|---|---|---|
| Secret | `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY` | The model credential. With a subscription token, runs draw on that subscription's limits | none |
| Secret | `FACTORY_SECOND_REVIEWER_KEY` | Key for a second reviewer from another vendor | off |
| Secret | `FACTORY_ALERT_WEBHOOK` | Where to say that a live check could not report | off |
| Variable | `FACTORY_MODEL`, `FACTORY_PLAN_MODEL`, `FACTORY_REVIEW_MODEL` | The model for build, plan and review | see the workflows |
| Variable | `FACTORY_AGENT` | Which runtime runs the review | Claude Code |
| Variable | `FACTORY_SECOND_REVIEWER`, `FACTORY_SECOND_REVIEWER_URL` | Turns on the second reviewer | off |
| Variable | `FACTORY_FIX_ROUNDS` | Failed reviews allowed before it stops | 2 |
| Variable | `FACTORY_BUILD_PARALLEL` | Builds that may run at once | 2 |
| Variable | `FACTORY_QUEUE_LIMIT` | Backlog items in flight at once. `0` pauses the queue | 3 |
| Variable | `FACTORY_SCHEDULES` | `on` lets the timed workflows run | off |
| Variable | `FACTORY_LIVE_CHECK` | `on` lets the live check run | off |

On a public repository you also need to allow the `pull_request_target` event in the Actions policy, or "Sensitive files approved" will fail at startup ([GitHub's note](https://gh.io/securely-using-pull_request_target#default-policy-for-pull_request_target)). A private repository needs nothing.

You also need the Claude GitHub app on the repository, the labels above, and a branch rule on `main` that requires four checks: Tests, Frontend Type Check, Sensitive files approved, and Factory review verdict. A script creates the labels and writes the branch rule, and prints the steps it leaves to you:

```bash
bash scripts/setup_repo.sh --dry-run     # print what it would do
bash scripts/setup_repo.sh               # needs the GitHub CLI, signed in as an administrator
bash scripts/setup_repo.sh --stub        # also turn on the stub reviewer, to watch the gates with no model
```

It never sets a secret. Administrators can still merge past the rule unless you add `--enforce-admins`. "How it runs on GitHub" in [`docs/FACTORY.md`](docs/FACTORY.md) has the detail.

## Repository map

```text
.github/
  workflows/            the ten factory workflows, plus PR Check, the sensitive-files check and a stand-in deploy
  actions/
    factory-agent/      the one file that calls the agent runner
    second-review/      the review: risk_zone.py, review_zone.py, merge_review.py, second_review.py
  factory/              the apply step: factory_output.py, allowlist.json, build_tests.py, check_refs.py
  scripts/              fix-round cap, live check, scorecard, sensitive-files check
  CODEOWNERS            red by default, with a short low-risk list
  ISSUE_TEMPLATE/       the request and problem forms
.claude/
  skills/               the three step files, plus request, start, preview, ship for local sessions
  agents/               one pointer per role, for Claude Code subagents
  hooks/guard.mjs       the local guard, and guard.check.mjs, its 366 checks
factory/roles/          the ten role briefs
docs/
  FACTORY.md            the full reference
  FACTORY_MANUAL.md     one page for the requester, one for the owner
  factory-metrics.md    what each scorecard number means
backend/, frontend/     the made-up app
scripts/make_it_yours.py   replaces the owner, repository and host names
scripts/setup_repo.sh      creates the labels and the branch rule on main
AGENTS.md, CLAUDE.md    where every agent starts
```

## Where another template is the better start

I compared this with four public factories on December 29, 2026, and had a model from a second vendor do the same comparison blind. Re-read each before relying on this.

| If you need | Look at | Why |
|---|---|---|
| A safe place to run an agent that writes code | [Render's template](https://github.com/render-examples/software-factory) | Each agent runs in a sandbox that can reach only a short list of hosts, and the credentials that can write to the repository stay outside it. The build step here runs a shell on a GitHub runner with open network access |
| A reviewer from a different vendor, and evals for the agents | [Vercel's template](https://github.com/vercel-labs/eve-software-factory-template) | Both are on by default there. Here the second-vendor reviewer is built and off, and the tests cover the plumbing only |
| Something to read in one sitting | [LaunchDarkly's write-up](https://launchdarkly.com/blog/build-a-software-factory-small-enough-to-understand/) | Closest to this in shape and much shorter |
| Triage and spec writing | [Warp's](https://github.com/warpdotdev/oz-for-oss) | Goes deeper on both |

This one puts its effort into what happens after the review.

## Known gaps

- **The build step has open network access** and a token that can push branches. Its command deny-list stops honest mistakes. It does not stop an agent that has been talked into something. See "What may run with a write token" in [`docs/FACTORY.md`](docs/FACTORY.md).
- **The reviewer reads code and cannot run it.**
- **The live check never logs in.** It proves the site is up. It says nothing about whether the feature works.
- **No evals for the agents themselves.**
- **The local guard is a Claude Code hook** ([`guard.mjs`](.claude/hooks/guard.mjs)). Other agents do not run it, so rely on the pull request checks, which apply to every agent.
- **There is no config file.** A script replaces the names instead. See below.
- **The docs still describe the app this came from.** Names were replaced by pattern, so some sentences in the manuals read oddly.

## Make it yours

1. **Names.** The owner's GitHub login, the repository and the live site's host appear all through the workflows, scripts, tests and docs. Replace them in one pass, then run the tests:

   ```bash
   python3 scripts/make_it_yours.py --owner <login> --repo <owner/name> --host <app.your-site.example>
   ```

2. **Your app.** Replace `backend/` and `frontend/`. Keep a workflow named "PR Check" with jobs named "Tests" and "Frontend Type Check", or change those names where the review waits for them ([`factory-review.yml`](.github/workflows/factory-review.yml)).
3. **Your risk lists.** Rewrite the paths in [`CODEOWNERS`](.github/CODEOWNERS) and `OWNERSHIP_RULES` in [`second_review.py`](.github/actions/second-review/second_review.py). A test keeps the two equal. Expect to rewrite the tests in `test_second_review.py` that name the example app's paths.
4. **Your deploy.** Replace the stand-in job in [`deploy.yml`](.github/workflows/deploy.yml). Keep its name and its `paths-ignore` list.
5. **Your settings.** Run `bash scripts/setup_repo.sh` for the labels and the branch rule. Add the secrets and variables in the table above, and set `FACTORY_SCHEDULES` and `FACTORY_LIVE_CHECK` to `on` when you want the timed workflows and the live check.
6. **The words.** The verdict phrase is `READY FOR OWNER`. The briefs and manuals speak of "the owner" and "the requester". Change them to suit.

## Questions people asked

**Is it open source?** Yes, MIT. Use any part of it.

**What open-source software does it use?** One thing: Anthropic's Claude Code GitHub Action, to run the model. Everything else is GitHub's own features and the scripts in this repository.

**Does it call the GitHub API or the Anthropic API?** The scripts call the GitHub API, mostly through the `gh` command, to read and write issues, pull requests, labels and checks. The model is only ever called by the action, with your credential.

**Where are the prompts?** [`factory/roles/`](factory/roles/) and the three `factory-*` folders in [`.claude/skills/`](.claude/skills/). About 400 lines in 13 files.

**Are there milestones or sprints?** No. The unit of work is one request, one issue, one branch and one pull request. Labels say where each one is. A queue works through engineering backlog items a few at a time.

**What does a run cost?** Each run reports its turns, seconds, tokens and cost at API rates. The first review measured in the original repository took 26 turns and 88 seconds, and would have cost $0.63 at API rates. That is a single review of one small change, so do not read it as an average.

**What is the secret sauce?** The orchestration. Deciding which event starts which job, what each job may touch, and what must be true before a change goes live took far more of my time than the agents did.

## Licence

MIT. See [`LICENSE`](LICENSE).

*Views are my own.*
