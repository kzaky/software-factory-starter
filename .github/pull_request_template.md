<!-- Green changes go live after a READY review and green checks; red ones after the owner approves ("Who merges what" in docs/FACTORY.md). Fill in every section; write "none" where it does not apply. -->

Closes #

## What changed
<!-- In the words of the person who uses the app: which page, what is different. -->

## Done means
<!-- Copy the "Done means" list from the request and tick each item you checked yourself. -->
- [ ]

## How to check it
<!-- Exact steps: page, what to click, what you should see. Add screenshots for anything visual (desktop and phone width). -->

## How to check it is live
<!-- What to check on https://app.example.com after the deploy. One item per line. Write "none" if there is nothing beyond the standard checks.

A line written exactly like this is run by itself after the deploy, not logged in:

GET /login -> 200
GET /api/v1/auth/me -> 401

Rules for those lines: GET only, a path on the app starting with /, then the status you expect. Letters, digits and / _ - . only, so no query string and no address of another site. Only pages (/login, /dashboard/...) and read-only API paths that need a login (/api/v1/projects/..., which answer 401) are run; the full list is in docs/FACTORY.md under "The live check". Anything else is left for the owner.

Every other line (for example "Open a deal and see the phone number on the card") becomes an unticked box for the owner in the "Live and verified" comment on the request. Never put a password, a secret link or a client's name here. -->

## Risk
<!-- One of: Green (pages, wording, layout) / Red (database, integrations, automatic messages, logins and permissions, OldBook sync, deploy files). One line of why. -->

- Database migration: yes / no
- Can anything reach a client (email, Drive share, portal)? yes / no
- Changes a number someone relies on (reports, totals, overdue)? yes / no
- How to undo: revert this PR / other:

## Engineering check
<!-- Filled in by the builder, checked by the owner. One plain line each; "not affected" is a fine answer. See the table in docs/FACTORY.md. -->
- Security and privacy:
- Data safety (and OldBook-owned fields):
- Reliability when a connected system fails:
- Growth (10x the records):
- Correct numbers:
- Running it (how a failure would be noticed):

## Tests
<!-- What new tests were added, and the result of the full run. Say plainly if something was not tested. -->
