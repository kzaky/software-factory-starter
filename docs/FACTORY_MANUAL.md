# The factory: how to use it

Two short pages. The requester's first, the owner's second. The long version is `FACTORY.md`; you do not need it to use the factory.

---

# The requester's page

## The whole thing in one line

**You say what you want. It gets built, checked and reviewed. The owner puts it live. You look at it.**

You never write code, never click Merge, and never add a label. Everything you do is typing a few words on one page.

## The journey of one request

```
 YOU                    THE FACTORY                     OWNER
 1. Fill in the form
                        2. Writes a Plan (minutes)
 3. Reply "go"
    or answer / correct
                        4. Builds it and tests it
                        5. A second team reviews it
                                                        6. Tries it, puts it live
 7. Look at it in the app
```

You act at steps 1, 3 and 7. That is all.

## Step 1. Ask

Open this link (save it to your phone's home screen):

**<https://github.com/kzaky/software-factory-starter/issues/new/choose>**

Pick **Request a change** (something new or different) or **Report a problem** (something broken, wrong or confusing). Fill in the boxes in your own words:

| Box | Example |
|---|---|
| What do you want? | "Show the client's phone number on each pipeline card." |
| Why does it matter? | "I call clients from the pipeline and have to open every card." |
| How will you know it is done? | "Each card shows the number. Tapping it on my phone starts a call." |

Add a screenshot if it helps. Press **Submit**.

**What this does:** it creates a page for your request. Nothing is built yet. Filing a request costs nothing and commits you to nothing.

## Step 3. Reply to the Plan

A few minutes later a **Plan** appears on your request's page, and GitHub emails you. Read the top part: *What will change* and *Done means*. Then reply with one of these:

| You reply | What it means | What happens |
|---|---|---|
| **go** | "Yes, build exactly this." | It gets built. This is the point of commitment: after "go", work starts. |
| **A** (or "1: A, 2: B") | You are answering the plan's questions | The plan is updated with your answers. Then reply **go**. |
| A sentence saying what is wrong | "No, I meant the project page, not the pipeline." | A new plan is written. Nothing is built. |
| Nothing | You are not ready | It waits. Nothing is built, nothing breaks. |
| "cancel" or "never mind" | You changed your mind | Tell the owner or just leave it; nothing is built without a "go". |

Things to know about the Plan:

- **"Done means" is the contract.** What gets built is checked against that list, item by item. If something you care about is not on the list, say so before you reply "go".
- **Questions come with choices and a suggestion.** If you have no strong view, take the suggestion.
- **You are only asked about the shop and the product.** The plan also has a section called *Engineering notes*: you can skip it. It is there so you can see that safety, privacy and reliability were handled.
- **"Not included"** tells you what was left out to keep it small. Ask for it as a separate request if you want it.

### When the plan says "The owner gives the go-ahead"

Some requests touch things that can hurt the shop if done wrong: anything that emails or shares with a client, money and invoices, who can see what, logins, OldBook, PayDesk, the database. The plan will say so. For those, **your "go" is not enough and you do not need to do anything more**: The owner reads the plan and starts it. This is not a no. It is a second pair of eyes on the risky ones.

## Steps 4 to 6. Wait

You do nothing. It is built, tested and reviewed by a second team. A small, low-risk change then goes live without waiting for the owner's approval (his Claude session merges it once every check passes); anything touching money, clients, sign-in or data waits for the owner's approval.

- Small things: usually the same day or the next, depending on the owner's review.
- Bigger or riskier things: longer, and you may get a question along the way.

GitHub emails you when something needs you. If you hear nothing, nothing is needed from you.

## Step 7. Look

When it is live, a message headed **Live and verified** appears on your request, a few minutes after the owner puts it live. Open the app and try the "Done means" list.

"Verified" means the app is up and running after the change. It does not mean someone tried your feature. That part is you.

If the message says **Live check failed** or **Not live** instead, you do nothing. The owner is told and deals with it.

- **Right?** Nothing more to do.
- **Not right?** Reply on the same request and say what is off. Do not start a new one for the same thing.
- **Right, but now you want more?** File a new request.

## Where is my request?

Open your request and look at the coloured tags near the top. You never set these; they are set for you.

| Tag | Means | Do you need to do anything? |
|---|---|---|
| `needs-spec` | The plan is being written | No, wait a few minutes |
| `needs-answer` | The plan has a question for you | **Yes: answer it** |
| `waiting-on-owner` | the owner must approve or decide | No |
| `building` | It is being built, or waiting its turn: at most 2 builds run at once, so a build may wait up to 80 minutes to start | No |
| `in-review` | Built; the owner is reviewing it | No |
| `waiting-on-requester` | A decision only you can make | **Yes: reply with your choice** |
| `queue` / `from-queue` | An engineering fix the factory is working through by itself | No. These are the owner's, not yours |
| Closed (purple) | It is live | Look at it |
| `live-check-failed` | The check after going live found a problem | No. The owner handles it |

Everything waiting on you, on one page:
<https://github.com/kzaky/software-factory-starter/issues?q=is%3Aopen+label%3Awaiting-on-requester%2Cneeds-answer>

## Sometimes you get a "Decision"

Now and then something is already built but must not go live until you choose (for example: which designers may see fees). You get a **Decision** page with the question, the choices, a suggestion, and what stays switched off until you answer. Reply with a letter. Until you do, that work simply waits; nothing changes in the app.

## Rules of thumb

- If you are not sure it is worth asking, ask.
- One request per form. Three small ones are faster than one big one.
- Say what you want and why, not how to build it.
- Never type a password or a client's banking details. Leave client names out where you can.
- Urgent and affecting a client right now? File the problem, then message the owner as well.
- Only people with a GitHub login for this project can use the form. Today that is you and the owner. If someone on the team wants something, they tell you and you file it.

## What you never need to do

Add labels. Click Merge. Install anything. Read code. Worry about breaking the live app: every change is tested and reviewed first, anything risky waits for the owner, and a bad deploy rolls itself back.

---

# the owner's page

## Your job in one line

**Say go on the risky plans. Review and merge when a pull request is good. Answer decisions.**

## Daily, in this order (about 10 minutes)

1. **Waiting on you**: <https://github.com/kzaky/software-factory-starter/issues?q=is%3Aopen+label%3Awaiting-on-owner>
2. **Pull requests to review**: <https://github.com/kzaky/software-factory-starter/pulls?q=is%3Aopen+-label%3Aheld>
3. **Plans waiting for a go**: <https://github.com/kzaky/software-factory-starter/issues?q=is%3Aopen+label%3Arequest%2Cbug+-label%3Aready+-label%3Abuilding+-label%3Ain-review>

## The four things you do

| When | You do | What happens next |
|---|---|---|
| A plan looks right | Reply **go** on the issue (or add the label **`ready`**) | The factory builds it and opens a pull request |
| A pull request has a "Factory review" comment | Read the verdict, click through "How to check it" | See the next two rows |
| It is good | **Approve**, then **Merge** | It deploys in about 10 minutes and rolls back by itself if the deploy fails |
| It is not good | Comment **`@claude`** and say what to fix | It is fixed on the same branch and reviewed again |
| It is labelled **`needs-human`** | Read the "Needs a person" comment, then choose (see below) | Nothing more happens by itself until you do |

## After you merge: the live check

A few minutes after each deploy, a comment appears on every request that deploy closed. A pull request that closes no request gets the comment itself.

| Comment | Means | You |
|---|---|---|
| **Live and verified** | The site is up, serving pages, and nothing public is broken | Tick the boxes under "For the owner to check by hand" in the live app |
| **Live check failed** (label `live-check-failed`) | The deploy finished, but a check on the running site failed | See below |
| **Not live: the deploy failed** (label `live-check-failed`) | The deploy run failed, timed out or never started. The change is not confirmed live | Open the deploy run. Fix and merge again, or revert |

What "verified" does and does not mean: the check never logs in. It proves the app is up and its public side is sound. It does not prove the feature works, and it cannot yet tell which version is running. The boxes are the part only a person can do.

**On `live-check-failed`:**

1. Read the comment. It names what failed.
2. Open <https://app.example.com> and log in. Is the team affected?
3. **The site is broken:** undo the change (next paragraph).
4. **The site is fine and the check was wrong** (a blip, or a wrong line in the pull request's "How to check it is live"): open the failed run under Actions, press **Re-run all jobs**. A pass changes the comment to "Live and verified" and removes the label. Removing the label by hand is not enough: green merges stay stopped until the check is re-run and passes.

**The undo step:** open the merged pull request, press **Revert**, then approve and merge the pull request that creates. The previous code is live in about 10 minutes, and that deploy gets its own check. A revert does not undo a database change; the previous code is built to run on the newer database.

**A red "Live check after deploy" run with no comment anywhere** means the check itself could not do its job (GitHub refused it, or it found no pull request for the deploy). Nothing was verified. Open the run, read the summary, and look at the site by hand. The same goes for a summary saying an older version was redeployed: an old deploy run was run again, and production is on older code until you deploy `main` again.

All open failures: <https://github.com/kzaky/software-factory-starter/issues?q=label%3Alive-check-failed>

**Chat alert (optional):** add a repository secret named `FACTORY_ALERT_WEBHOOK` holding the webhook address of a "factory alerts" chat space. Failures then post one line there. Without it, you still get the comment, the label and GitHub's email about the failed run.

## The queue (engineering backlog)

Bug, reliability and security fixes run without anyone asking. You only review what arrives.

- **See it:** <https://github.com/kzaky/software-factory-starter/issues?q=is%3Aopen+label%3Aqueue%2Cfrom-queue>. `queue` is waiting in line; `from-queue` is in flight.
- **Pace:** at most 3 in flight. Merging (or closing) one starts the next.
- **Green items** are planned and built by themselves; you get a pull request with a second review, as usual.
- **Red items** stop after the plan with `waiting-on-owner`. Read the plan and reply **go** to build it, or close the issue to skip it. At most 3 wait for you at a time; they do not hold up green items.
- **Add an item:** open an issue and label it `queue`. Lower issue numbers go first.
- **Pause:** Settings → Secrets and variables → Actions → Variables → set `FACTORY_QUEUE_LIMIT` to `0`. Set it back to `3` (or delete it) to resume.
- **Stuck item:** the queue run's summary warns about any item that has not moved for a day. If its pull request was closed without merging, close the issue too (that frees the slot). If it is still `needs-spec` after half an hour: Actions → "Factory: plan a request" → Run workflow → type the issue number.

## The weekly workflow walk

Every Tuesday morning the factory picks one thing that is already live, such as a booking and its follow-up, and checks who owns what each step leaves behind. It opens one ticket whose title starts "Workflow walk:".

- **What you do:** the same as for a queue item. A red plan waits for your **go**. If it found no gap, the ticket closes by itself.
- **One at a time:** no new walk opens while the last one is open, and a red one waiting for you uses one of the 3 waiting places.
- **Run one now:** Actions → "Factory: weekly workflow walk" → Run workflow.
- **Pause:** setting `FACTORY_QUEUE_LIMIT` to `0` pauses the walk with the queue.
- **Stuck in planning:** Actions → "Factory: plan a request" → Run workflow → type the issue number.

## The weekly scorecard

Every Monday morning the factory posts its own numbers on one pinned issue, **Factory scorecard**: <https://github.com/kzaky/software-factory-starter/issues?q=is%3Aissue+in%3Atitle+%22Factory+scorecard%22>

Two minutes a week. Look at three things:

- **Is it faster?** The step times, mostly "pull request to merge".
- **Is it right the first time?** First-look accuracy should go up. Reverts should stay at zero.
- **What does it cost you?** Your touches per pull request, and the runs and minutes per step.

Each number says how it was computed. `docs/factory-metrics.md` explains them all. To get one now: Actions → "Factory: weekly scorecard" → Run workflow. You do nothing else; it never changes code.

## Reading the second review

| Verdict | Meaning | You |
|---|---|---|
| READY FOR OWNER (`review:passed`) | Nothing must be fixed | Try it, then merge |
| CHANGES NEEDED (`review:changes`) | Something must be fixed first | Comment `@claude fix the must-fix items` |
| NOT SAFE | Do not merge | Same, or close it |

Red-zone changes get two verdicts: **A** safe to merge, **B** safe to switch on. A can be yes while B is no.

Three more lines to read near the top of the comment:

- **Reviewed by** names the model that reviewed. The reviewer is not told who built the change, and the builder's name is kept out of the comment so a later review does not read it there: it is on the review run's "Post the review" summary page. The two should differ. If you see "Same model as the builder", the review may share the builder's blind spots: set `FACTORY_REVIEW_MODEL` to a different model.
- **Held-out checks** (red only): "2 of 3 passed" means the reviewer wrote three test cases of its own, which the builder never saw, and one failed. They are listed under it. Anything less than all passed is a reason to send it back.
- A comment that says **"The review did not run"**: nothing was checked on this version, and `review:passed` is off. The usual cause is a model name the Claude credential cannot use. Set `FACTORY_REVIEW_MODEL` back (or delete it) and re-run the "Factory: second review" run.
- The `review:passed` label is taken off at the start of every review and only comes back if the verdict line is exactly READY FOR OWNER. So the label always belongs to the latest push.
- The reviewer cannot post or label by itself. A separate step posts its comment. Links to sites other than GitHub and the app, and mentions of anyone but you, are posted as plain text. Hidden text in a review is shown as plain text. Only the review the review job handed over counts: another "Factory review" comment posted meanwhile is folded and never sets `review:passed`. A build is blocked from commenting on or editing pull requests, but its blocked-command list is a seatbelt, not a lock (it can still use its token from `python` or `node`, or run `gh pr close` or `gh release create`): until #149 is fixed, a hijacked build could still set `review:passed`. Trust the label only next to a "Factory review" comment.

### The check that blocks the merge button: "Factory review verdict"

- The review waits for CI. It starts only after **Tests** and **Frontend Type Check** pass on the latest push. Until then the check says "Waiting for CI".
- If CI fails, no review runs. You get one comment, "Not reviewed: CI failed on <commit>. Fix CI first.", and the check is red. That comment does not use up a fix round.
- A push that got READY FOR OWNER is not reviewed again when PR Check is re-run. Any other push is reviewed again once CI passes. To get a fresh review of a READY push, mark the pull request as draft, then ready again.
- It is green only when the latest push got READY FOR OWNER. It is red when CI failed, or the review did not run, did not pass, or could not be read. The reason is in the check's summary. Adding `review:passed` by hand does not make it green.
- It is red on a draft ("Draft: review runs when marked ready."). Mark it ready and the review starts. Pull requests from forks never get the check, so they cannot merge without you: the factory does not review them.
- It can be green on a pull request that changes `.github/workflows/factory-review.yml`, and such a pull request can change this check itself. Read the change yourself before merging.
- If you change a pull request's base branch to `main`, the check does not start by itself. Push a commit, or close and reopen the pull request.
- **To make it required** (once): Settings → Branches → the rule for `main` → Require status checks to pass → add `Factory review verdict`, spelled exactly like that.
- **If the review model is out of quota, nothing merges.** Every pull request stays red until the quota resets (then re-run the "Factory: second review" run), or you switch the model with the repository variable `FACTORY_REVIEW_MODEL` (then re-run), or you merge as admin after reading the change yourself.

### If you switched on the second reviewer

Off by default. Switching it on sends the code of red pull requests to another AI vendor, so only you decide that. How to: `FACTORY.md`, "The second reviewer from another vendor".

When it is on, red pull requests still get ONE comment. Read it like this:

| The comment | Meaning | You |
|---|---|---|
| Starts with "The two reviewers disagree" | One said ready, the other did not. The label is `review:changes` | Read both parts. The second reviewer saw only the diff, so check its finding against the code, or comment `@claude check the second reviewer's findings and fix the real ones` |
| Starts with "The second reviewer is switched on but has no key" | FACTORY_SECOND_REVIEWER is set but the secret FACTORY_SECOND_REVIEWER_KEY is not | The first review stands by itself. Add the key, or empty the variable to switch it off |
| Starts with "The second reviewer did not run" | Vendor down, or an unreadable answer. The reason is in the line | The first review stands by itself. Re-run if it keeps happening |
| Has a "Second reviewer" part at the bottom and no warning on top | Both gave the same verdict | Carry on as usual |
| Starts with "The first review did not finish" | The Claude review failed; only the short second verdict is there | Re-run the "Second review" job. Do not merge on the short verdict alone |

Its findings are marked as suspected: it cannot open other files or run tests. A disagreement is a reason to look, not proof of a fault.

Under its part the comment lists what it did not see: files left out because they may hold secrets, and files where lines that looked like credentials were blanked. The blanking is a best effort, not a guarantee.

## When a pull request says `needs-human`

After 2 reviews on the same pull request that do not say exactly READY FOR OWNER, the factory stops fixing it by itself. It adds the label `needs-human` and a comment with what is still failing. You choose:

- **Fix it once more, by hand:** comment `@claude` and say what to fix. A comment a person writes always runs. A reply tells you how many rounds there have been.
- **Allow one more automatic round:** remove the `needs-human` label. One removal is exactly one extra round, however many came before. The label comes back if the next review still says "changes needed".
- **Stop:** close the pull request, or take it over yourself.

**A factory build's draft can also say `needs-human`.** That means its new tests failed on a clean machine and the one automatic retry did not fix them (or did not run). There is no comment: the reason and the test output are at the end of the pull request's description. Fix it by hand, close it, or mark it ready to send it to review anyway.

No bot or automation can start a fix on a `needs-human` pull request. To change the limit for every pull request: Settings → Secrets and variables → Actions → Variables → `FACTORY_FIX_ROUNDS` (it is 2 when not set).

## Green and red

- **Green** (layout, wording, views of existing data): The requester's "go" starts the build. Once it has a READY review and green checks, your session may merge it without you ("Who merges what" in `docs/FACTORY.md`).
- **Red** (database, integrations, anything reaching a client, logins and permissions, jobs, deploy files): only your "go" or `ready` starts a build; these show up under "Waiting on you". Read the "For the owner" part of the plan first.

## Never merge

- A pull request labelled **`held`**. It is waiting on a decision.
- A pull request whose checks are red.
- A red-zone pull request without a second review.

## When something goes wrong

| Problem | Do this |
|---|---|
| No plan appeared on a request | Remove the `needs-spec` label and add it again |
| A bot's `@claude` comment got "Not started" | The pull request is past its fix-round limit. See "When a pull request says `needs-human`" above |
| The "Fix-round cap" job is red or shows a warning | The check could not reach GitHub. Your own `@claude` still runs. To count the review again, open the run under the Actions tab and press Re-run |
| A build failed | Do not use "Re-run failed jobs" or "Re-run all jobs" for a build (a re-run of a whole build is refused, because it would skip the line for a build slot): the build job stops, because the issue is no longer labelled `building`. Remove `waiting-on-owner` and add `ready` again, which starts a whole new build |
| A build stalled or went the wrong way | Comment `@claude` with what you want. Or start over: close the pull request, remove `in-review` (or `building`) from the issue, then add `ready` again. If you add `ready` while the old label is still there, the factory says so on the issue and takes `ready` off again |
| A note says "the plan step's output was not applied" (or the build step's) | The agent asked for something the rules do not allow: a label it may not set, `risk:red` changed to `risk:green`, or text that was too long. (Links to other sites, mentions and hidden text are not refused: they are posted as plain text.) For a build whose branch check failed, the build's own note is posted above the warning. The note names the rule; the run link shows what it wrote. The issue is labelled `waiting-on-owner`. Fix the cause if it is real, then re-run: plan from Actions → "Factory: plan a request" → Run workflow; build by removing `waiting-on-owner` and adding `ready` |
| A note says "the build changed branches or tags it may not touch" | The build pushed to `main`, a tag, or a branch that is not a factory branch, a `claude/...` branch, or the branch of a pull request that was open when the build started (still open, or merged since). Open what it names and check who pushed it. Delete a branch only if this build made it: another factory build's, an `@claude` run's or a person's is not its to delete. `building` comes off and `waiting-on-owner` goes on; if the build's pull request is open, `in-review` goes on too, so no second build starts |
| The factory is misbehaving | Delete the repository secret `CLAUDE_CODE_OAUTH_TOKEN`: every factory workflow stops at once. Nothing in the live app depends on it |
| No scorecard on Monday | Actions → "Factory: weekly scorecard" → Run workflow. If the issue lost its pin, open it and choose "Pin issue" |
| A deploy failed | It rolls back by itself. The request gets a "Not live" comment and `live-check-failed`. Check the run under the Actions tab |
| A request is labelled `live-check-failed` | See "After you merge: the live check" above |
| The live check itself is misbehaving | Actions → "Live check after deploy" → "..." → Disable workflow. Deploys carry on as before |
| The live app is broken | That is production, not the factory: check the alarm email and the last merge; revert that merge to undo it |

## What the factory's agents can and cannot do by themselves

- **Plan and review:** read only. They write what they want said to a file; a separate step with no AI checks it and posts it. They cannot label, close, push or merge.
- **Build:** pushes its own branch and opens its pull request. The token it is given cannot comment on or label the request; the same separate step does that. A check after every build, a cancelled one included, fails the run if it pushed to `main`, a tag or an unrelated branch. Known gap until the Claude action ships a fix: a build that has been talked into it could mint a fuller token (`FACTORY.md`, "Known gap").
- **`@claude`:** can push and reply. Only people with write access can start it.
- **Which agent does the work:** Claude Code, unless you set the repository variable `FACTORY_AGENT`. Only the review may ever run on another vendor's agent (`FACTORY_AGENT` = `review=<name>`), and only once someone has added an adapter for it. Any other value stops the factory's jobs with an error instead of guessing. To undo, delete the variable. See `FACTORY.md`, "Which agent runs".
- One choice is yours: GitHub cannot limit a token to one branch, so the build is checked after it pushes, not stopped before. To stop it before, you would add either a repository rule that lets only people push to branches outside `factory/*`, or a small GitHub App of the factory's own. See `FACTORY.md`, "Agents propose, a separate step writes".

## Costs and limits

- Factory runs use your Claude subscription, the same allowance as your own sessions. A burst of requests can use it up.
- At most 2 builds run at once (repository variable `FACTORY_BUILD_PARALLEL`). A later build shows `building` while it waits for a slot, oldest first, for up to 80 minutes, then starts anyway. Each waiting build holds a GitHub machine that only sleeps. To pause builds, do not say go; `0` is not a pause.
- Every push to a pull request triggers a new second review.
- A pull request gets at most 2 fix rounds before it waits for you (`needs-human`).
- The second reviewer from another vendor, if you switch it on, is billed by that vendor, once for each push to a red pull request.
- A merge redeploys production unless every file it changes is on the skip list in `deploy.yml` (`paths-ignore`): `docs/`, Markdown files at the top of the repository, `.claude/`, the issue and pull request templates, `CODEOWNERS`, and the workflow files `factory-*.yml` and `claude.yml`. Anything else deploys, even when no app code changed: that includes the factory's scripts in `.github/scripts/`, `.github/factory/` (such as `allowlist.json`), `.github/actions/`, the role briefs in `factory/roles/`, and `pr-check.yml`. The deploy ships the same app, so the risk is low, but pick a quiet moment.
