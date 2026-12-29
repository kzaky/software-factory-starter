# The factory scorecard

Every Monday morning the factory measures itself. The numbers are posted on one pinned GitHub issue called **Factory scorecard**:

<https://github.com/kzaky/software-factory-starter/issues?q=is%3Aissue+in%3Atitle+%22Factory+scorecard%22>

The top of that issue always shows the newest scorecard. Each week is also kept as a comment underneath, so you can scroll back and see the trend.

This file does not hold the numbers. It explains them. The numbers are not written into the repository, because every commit to `main` is a merge that someone has to review.

## What it is for

Three questions, answered from GitHub data only:

- Is the factory getting **faster**? (the step times)
- Is it getting **more accurate**? (first-look accuracy, reverts, failed live checks)
- Is it getting **more expensive**, in the owner's time, in runs or in money? (his touches, runs and minutes, Actions minutes this month)

Every number is shown twice, for the last 7 days and for the last 28, except Actions minutes, which are for the current calendar month because that is how GitHub bills them. On the scorecard each number has a line under it that says how it was computed. The same explanations are below, with what to read into them.

## The numbers

| Number | What it counts | How to read it |
|---|---|---|
| **Requests filed, by person** | Issues opened in the period, by the GitHub user who opened them, split by kind: request or bug, queue item, decision, other | Who is feeding the factory, and with what |
| **Request to plan** (median) | From an issue being opened to the first "## Plan" comment on it written by the factory (`github-actions[bot]` or `claude[bot]`) | Queue items wait in line before they are planned, so this includes that wait |
| **Plan to pull request** (median) | From the latest factory plan on an issue to the pull request that closes it being opened | Includes the wait for someone to say "go" |
| **Pull request to merge** (median) | From a pull request being opened to its merge | Mostly review time: the second review, fixes, and the owner |
| **Merge to "Live and verified"** (median) | From the merge to the first "Live and verified" comment. Only the live check's own comment counts: posted by `github-actions[bot]`, starting with its hidden `<!-- live-check:` marker, with the heading `### Live and verified` | Says "not measured yet" until the first such comment exists |
| **First-look accuracy** | Of the merged pull requests whose first review verdict was READY, how many were merged with no fix after it | Low means the reviewer says "ready" too early. A fix is a commit added after that verdict, or a later "changes needed" review. A commit that only merges `main` in is not a fix. Open pull requests are left out until they merge |
| **Ready after N rounds** | The same merged pull requests, by how many "changes needed" reviews came before the first READY: none, 1, 2 or more, or never | How much back-and-forth a change needs before the reviewer is satisfied |
| **Two vendors, same answer** | Of the review comments on merged pull requests that carry two verdicts (the first review's, and a second reviewer's from another vendor), how many times both said READY FOR OWNER or neither did | A check on the reviewers themselves. Always the same answer means the second reviewer adds nothing; rarely the same means one of them is noise. Says "no two-vendor reviews yet" until the second reviewer is switched on and a red pull request has merged |
| **Second reviewer's first look** | Of the merged pull requests where the second reviewer's first verdict was READY, how many needed no fix afterwards (a later commit that is not a merge, or a later review that is not ready). Counted once per pull request, on its first verdict there, exactly like first-look accuracy | The second reviewer's own first-look accuracy, like for like with the first reviewer's. Says "its first verdict was never READY" with the count when it reviewed but never opened with READY, which is worth knowing by itself |
| **The owner's touches per pull request** | Comments under the owner's login on each merged pull request, and how many of them were fix requests to Claude (`@claude` comments) | A stand-in for his minutes. Sessions that run under his login count as him |
| **14-day revert rate** | Merged pull requests that were reverted within 14 days | Should stay at or near zero. Recent merges can still be reverted, so the newest number can rise |
| **`live-check-failed`** | Issues and pull requests carrying that label that changed in the period | Says "not measured yet" until the label exists (factory upgrade 1) |
| **Runs and minutes per step** | For `claude.yml` and each `factory-*.yml`: runs that started a job, runs that were skipped, and clock minutes | Cost. Minutes are clock time, close to but not the same as billed minutes |
| **Actions minutes this month** | Every job of every workflow in the repository since the first of the month (UTC), re-runs included, each rounded up to a whole minute as GitHub bills it. Shown against the 3,000 minutes GitHub Pro includes, with the cost at $0.006 a minute past that, a projection to month end at the month's pace, and minutes by workflow | The money question. The included minutes are shared by all of the account's private repositories, so GitHub's billing page has the account total. Jobs that never got a runner (refused for lack of budget) and Dependabot's own runs count nothing. Jobs are read newest run first, and the reading stops at 500 runs, after 4 minutes, or while 200 of the hour's API requests are left (the same token posts the scorecard and runs other workflows); then the total is scaled up and marked "about". If the reads fail, the table is left out with a note and the rest of the scorecard is posted |

A median is the middle value: half took less, half took more. One very slow item does not move it much. "n" is how many items the median is made from. With n under 5, treat the number as a hint.

## What it does not measure

- **A month's final Actions minutes.** The scorecard runs on Mondays and shows the current month, so the last days of a month after its last Monday never appear. GitHub's billing page has the final figure. A run created last month and re-run this month is not counted either.
- **Turns per run.** They exist only inside each run's log text, which cannot be read reliably. The scorecard says so and reports runs and minutes.
- **The owner's real minutes.** Touches are a stand-in.
- **Whether a feature works for the shop.** That is what "Live and verified" and the requester's own look are for.

## What is in it, and what is not

Counts, times, and the GitHub usernames of the people who filed requests. No titles, no comment text, no client names, nothing from the app's database.

## How it runs

- Workflow: `.github/workflows/factory-scorecard.yml`. Mondays at 13:07 UTC.
- Script: `.github/scripts/factory_scorecard.py`. Python standard library and GitHub's API. It only reads. The workflow then writes to the one scorecard issue and nowhere else.
- It may read code, issues, pull requests and runs, and write issues. It has no cloud or production access and does not run Claude.
- Run it now: Actions → "Factory: weekly scorecard" → Run workflow.
- Run it on a laptop, changing nothing: `GH_TOKEN=$(gh auth token) GH_REPO=kzaky/software-factory-starter python3 .github/scripts/factory_scorecard.py`
- The arithmetic is tested on every pull request: `python -m pytest .github/scripts/test_factory_scorecard.py`.
- The job only ever writes to the issue its own bot opened (it carries a hidden marker). An issue a person opens with the same title is left alone. If the scorecard issue is closed, the next run reopens it.
- One comment per week. Running the job again in the same week rewrites that week's comment.
- If the issue is not pinned, open it and choose "Pin issue" once.
