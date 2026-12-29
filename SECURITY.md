# Security

## Reporting a problem

Report it privately through GitHub: open the repository's **Security** tab and choose **Report a vulnerability**. Do not open a public issue or pull request for it.

Include what you did, what happened, and which file or workflow is involved. I aim to answer within a week. This is a personal project with one maintainer, so there is no bounty and no guaranteed fix time.

## What counts

This repository is a set of GitHub workflows, scripts and agent instructions. The reports I most want:

- A way for text in an issue, a comment or a pull request to make an agent write, push, merge or approve something the rules refuse.
- A way for a pull request to run its own code with a write token or a secret.
- A way to get a passing "Factory review verdict" on a commit the reviewer did not pass.
- A way around the local guard, the allowlist checker or the "Sensitive files approved" check.
- A secret or token that ends up in a log, a comment or an artifact.

## Known gaps

The README's "Known gaps" section and `docs/FACTORY.md` list weaknesses I already know about, including the build step's open network access and its push token. A report that one of those can be used in a way the docs do not describe is still welcome.

## Supported versions

Only the latest commit on `main`.
