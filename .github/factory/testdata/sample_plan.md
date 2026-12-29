## Plan
**What you asked for**: On the **Jobs** page, each job should show how many days the shop has held the bike, so the mechanics can see which jobs have waited longest.

**Checked against today's code**: still open. The page lists the jobs the shop holds (`frontend/app/dashboard/page.ts`), and the label for each job comes from `frontend/components/jobLabel.ts`. Neither shows a date.

**What will change**: Each job on the Jobs page gets "held 3 days" after the stage. Nothing else on the page moves.

**Done means**
- [ ] Every job the shop still holds shows "held N days", counted from the day it was booked in.
- [ ] A job booked in today shows "held today", not "held 0 days".
- [ ] Collected jobs are not on the page, as now.

**Not included**: sorting the list by how long a job has waited. Ask for that separately if you want it.

**Size**: Small

**Risk zone**: Red, because the job record gains a booked-in date (`backend/app/jobs.py`), and every backend file needs the owner.

### Questions for you
None.

### What happens next
This one changes what the app stores, so it waits for the owner to reply **go**.

### Engineering notes (handled by the factory, no action needed from you)
- **How it works**: `JobList.add` records the day a job is booked. The label reads that day through `/jobs/<id>/label` and words it.
- **Data safety**: jobs created before this change have no date. They show no "held" text and are not guessed at.
- **Going live and undoing**: no new setting or secret. Undoing the change removes the text and loses nothing.

**Tests** (in `backend/tests/test_jobs.py`):
- A new job has today's date.
- A job with no date gets no "held" text.

### For the owner
- Red zone (a stored field). Reply **go** to start the build. No new dependency and no new secret.
