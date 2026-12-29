---
name: request
description: Turn something the person wants (a new feature, a change, a problem) into a clear written request on GitHub, without building it. Use when the requester or anyone says "I want", "can we have", "request", "add to the list", "log this", or describes a problem they do not want fixed right now.
---

The person asking may not be a developer. Speak plainly. This skill only writes the request down; it changes no code. The full process is in `docs/FACTORY.md`.

1. Ask what they want, if they have not said. Then ask only what is still missing, one or two questions at a time:
   - What do you want? (one thing; split bigger asks into separate requests)
   - Why does it matter? What goes wrong today?
   - How will you know it is done? What would you click, and what should you see?
   - Who uses it (the owner, staff, customers)?
   - How soon?
   Ask about the product only: what they see, what they do, who it is for. Never ask the person to make an engineering choice (database, security, how systems connect, performance, deployment). They are bike mechanics; those decisions belong to the factory and to the owner. When a product question is needed, give two or three options and say which you suggest and why.
2. Look at the relevant code and pages, read-only, so the request names the real page and the real fields. Do not create a branch and do not edit files.
3. Check for an existing request that already covers it: `gh issue list --search "<keywords>" --state all --limit 10`. If one exists, show it and offer to add a comment there instead.
4. Work out the risk zone and say it in one line:
   - Green: page layout, wording, colours, new views of data that already exists.
   - Red: database changes, integrations (OldBook, PayDesk, SignPad, Mail sync, SlotBook), anything sent to a client, logins and permissions, scheduled jobs.
5. Read the request back in this shape and ask "Shall I file it?":
   - **What**: one or two sentences.
   - **Why**
   - **Done means**: a short checklist someone can tick by clicking through the app.
   - **Who uses it** and **How soon**
   - **Risk zone**: Green or Red, with the reason.
   - **Engineering notes** (you fill this in, the person does not): go through the table in `docs/FACTORY.md` (security and privacy, data safety, reaching clients, reliability, growth, connected systems, correct numbers, going live and undoing, running it). One plain line for each that applies; leave out the ones that do not.
   - **Questions for the requester**: product questions only, each with a suggested answer.
   - **For the owner**: any engineering decision or risk he must weigh.
   If the request is risky as asked, say so plainly and propose a safer way to get the same result.
6. Only after they say yes, file it:
   `gh issue create --title "Request: <plain summary>" --label request --label needs-spec --body "<the text above>"`
   For a problem, use the title prefix `Problem:` and the label `bug` in place of `request`.
7. Give them the link and tell them what happens next: Claude posts a plan on that page, they answer any questions there, and nothing is built until the request is marked ready.

Never put passwords, keys or client banking details in a request. If the person wants it built right now and it is in the Green zone, offer `/start` once the request is filed and mention its number in the branch and pull request.
