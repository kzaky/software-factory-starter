#!/usr/bin/env node
// The GitHub half of the "Live and verified" check. See docs/FACTORY.md.
//
//   plan: works out which merged pull requests a deploy put live, and the
//         issues each one closes. Writes targets.json.
//   post: reads targets.json and the smoke test's result.json, then comments on
//         each issue (or on the pull request when it closes none), sets or
//         clears the `live-check-failed` label, and alerts the optional webhook.
//
// It never touches the live site: that is live_check.mjs, which gets no token.
// Pull request text is untrusted. It is only parsed, and shown inside code spans.

import { appendFileSync, existsSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const FAIL_LABEL = "live-check-failed";
// The account a workflow's own token comments as.
export const BOT_LOGIN = "github-actions[bot]";
const SITE = "https://app.example.com";
const MAX_COMMITS = 60;
const MAX_PRS = 10;

// ---------- small pure helpers ----------

/** The paths-ignore list of deploy.yml: files that never cause a deploy. */
export function deployIgnorePatterns(deployYml) {
  const lines = String(deployYml).split("\n");
  const start = lines.findIndex((l) => /^\s*paths-ignore:\s*$/.test(l));
  if (start === -1) return [];
  const patterns = [];
  for (const line of lines.slice(start + 1)) {
    if (/^\s*(#.*)?$/.test(line)) continue;
    const m = /^\s+-\s+"([^"]+)"\s*$/.exec(line);
    if (!m) break;
    patterns.push(m[1]);
  }
  return patterns;
}

/** GitHub's path filter rules, as far as deploy.yml uses them: * and **. */
export function globToRegExp(glob) {
  const body = glob.split(/(\*\*|\*)/).map((part) => {
    if (part === "**") return ".*";
    if (part === "*") return "[^/]*";
    return part.replace(/[.+?^${}()|[\]\\]/g, "\\$&");
  }).join("");
  return new RegExp(`^${body}$`);
}

/**
 * True only when every changed file is one deploy.yml ignores. Unknown is not
 * docs-only: no file list, or no patterns, means the pull request is checked.
 */
export function isDocsOnly(files, patterns) {
  if (!Array.isArray(files) || files.length === 0 || patterns.length === 0) return false;
  const tests = patterns.map(globToRegExp);
  return files.every((f) => tests.some((t) => t.test(f)));
}

const codeSpan = (text) => `\`${String(text).replace(/`/g, "'")}\``;
const short = (sha) => String(sha).slice(0, 7);

/**
 * The comment for one pull request.
 * kind: "verified" | "failed" | "broken" (the check could not run) | "deploy-failed".
 */
export function renderComment({ kind, pr, sha, runUrl, deployRunUrl, result, repo }) {
  // One comment per pull request and deployed commit. A re-run updates it.
  const marker = `<!-- live-check:${sha}:${pr.number} -->`;
  const mine = result?.prs?.[String(pr.number)] || { auto: [], manual: [], fieldFound: false };
  const out = [marker];
  const undo = [
    "**To undo the change:** open pull request #" + pr.number + ", press **Revert**, then approve and merge the pull request that creates. That deploys the previous code in about 10 minutes. A database change is not undone by a revert.",
  ];

  if (kind === "deploy-failed") {
    out.push("### Not live: the deploy failed", "");
    out.push(`The deploy of pull request #${pr.number} (commit ${codeSpan(short(sha))}) failed, so this change is **not confirmed live**. A failed deploy normally rolls itself back and the previous version keeps running.`);
    out.push("", `**What to do, the owner:** open [the deploy run](${deployRunUrl}) to see which step failed. When the next deploy succeeds, this issue gets a new comment.`);
    return out.join("\n");
  }

  if (kind === "broken") {
    out.push("### Live check failed", "");
    out.push(`The deploy of pull request #${pr.number} (commit ${codeSpan(short(sha))}) finished, but the check that follows it could not run. Nothing was verified.`);
    out.push("", `**What to do, the owner:** open [the check run](${runUrl}), then check ${SITE} by hand.`, "", ...undo);
    return out.join("\n");
  }

  const coreLines = (result.core || []).map((c) => {
    const req = c.request ? ` (${codeSpan(c.request)})` : "";
    return c.ok
      ? `- [x] ${c.name}${req}`
      : `- **Failed:** ${c.name}${req}: ${codeSpan(c.detail)}${c.tries > 1 ? `, after ${c.tries} tries` : ""}`;
  });
  const autoLines = (mine.auto || []).map((a) => (a.ok
    ? `- [x] ${codeSpan(`${a.request} -> ${a.expected}`)} (from the pull request)`
    : `- **Failed:** ${codeSpan(`${a.request} -> ${a.expected}`)} (from the pull request): ${codeSpan(a.detail)}${a.tries > 1 ? `, after ${a.tries} tries` : ""}`));
  const all = [...coreLines, ...autoLines];

  if (kind === "verified") {
    out.push("### Live and verified", "");
    out.push(`Pull request #${pr.number} is deployed (commit ${codeSpan(short(sha))}) and ${SITE} passed the check that runs after every deploy.`);
    out.push("", "**What \"verified\" means:** the site is up, it is serving pages, and nothing public is broken. The check never logs in, so it does **not** prove the change itself works.");
    out.push("", "**Checked** (GET and HEAD requests only, not logged in):", ...all);
  } else {
    out.push("### Live check failed", "");
    out.push(`Pull request #${pr.number} is deployed (commit ${codeSpan(short(sha))}), but the check that runs after every deploy found a problem on ${SITE}.`);
    out.push("", "**What failed:**", ...all.filter((l) => l.startsWith("- **Failed")));
    const passed = all.filter((l) => l.startsWith("- [x]"));
    if (passed.length) out.push("", "**What passed:**", ...passed);
    out.push("", `**What to do, the owner:** open ${SITE} and see if the team is affected. Details are in [the check run](${runUrl}). If the site is fine and the check was wrong, remove the ${codeSpan(FAIL_LABEL)} label.`, "", ...undo);
  }

  if (mine.manual?.length) {
    out.push("", "**For the owner to check by hand** (from \"How to check it is live\" in the pull request):");
    for (const m of mine.manual) {
      out.push(`- [ ] ${codeSpan(m.text)}${m.reason ? ` (${m.reason.replace(/`/g, "'")})` : ""}`);
    }
    if (mine.truncated) out.push("- [ ] More items are in the pull request description.");
  } else if (!mine.fieldFound) {
    out.push("", "The pull request has no \"How to check it is live\" section, so only the standard checks ran.");
  }
  out.push("", "Not checked: that the running version is this commit. The app does not report its version yet.");
  if (result.newerDeploy) {
    out.push("", "Note: a newer deploy started while this check ran. It gets its own check.");
  }
  out.push("", `<sub>[Check run](${runUrl})</sub>`);
  return out.join("\n");
}

// ---------- GitHub API ----------

export function makeGitHub({ token, apiUrl = "https://api.github.com", fetchImpl = fetch }) {
  async function call(method, path, body) {
    let lastError;
    for (let tryNo = 1; tryNo <= 3; tryNo += 1) {
      try {
        const res = await fetchImpl(`${apiUrl}${path}`, {
          method,
          headers: {
            authorization: `Bearer ${token}`,
            accept: "application/vnd.github+json",
            "x-github-api-version": "2022-11-28",
            "user-agent": "factory-live-check",
            ...(body ? { "content-type": "application/json" } : {}),
          },
          body: body ? JSON.stringify(body) : undefined,
          signal: AbortSignal.timeout(20000),
        });
        if (res.status >= 500) throw new Error(`GitHub answered ${res.status}`);
        const text = await res.text();
        let json = null;
        try { json = text ? JSON.parse(text) : null; } catch { /* not JSON */ }
        return { status: res.status, ok: res.ok, json };
      } catch (err) {
        lastError = err;
        if (tryNo < 3) await new Promise((r) => setTimeout(r, 1500 * tryNo));
      }
    }
    throw lastError;
  }
  return { call };
}

const PR_QUERY = `query($owner:String!,$name:String!,$number:Int!){
  repository(owner:$owner,name:$name){
    pullRequest(number:$number){
      number body merged url changedFiles
      baseRefName
      closingIssuesReferences(first:20){ nodes { number repository { nameWithOwner } } }
      files(first:100){ nodes { path } }
    }
  }
}`;

/** A GitHub answer the check cannot go on without. Anything but 2xx stops the run. */
function must(res, what) {
  if (!res || !res.ok) throw new Error(`GitHub refused to ${what} (status ${res?.status})`);
  return res;
}

/** Which pull requests did this deploy put live? Any lookup GitHub refuses stops the run. */
export async function plan({ gh, repo, sha, deployRunId, deployRunAttempt = "1", defaultBranch, deployYml, log = console.log }) {
  const [owner, name] = repo.split("/");
  const notes = [];
  const patterns = deployIgnorePatterns(deployYml);
  if (patterns.length === 0) notes.push("Could not read the deploy workflow's ignore list, so no pull request is treated as docs-only.");

  const mine = must(await gh.call("GET", `/repos/${repo}/actions/runs/${deployRunId}`), "read the deploy run");
  const createdAt = mine.json?.created_at;
  if (typeof createdAt !== "string" || !createdAt) throw new Error("the deploy run has no start time");
  const deployRunUrl = mine.json?.html_url || `https://github.com/${repo}/actions/runs/${deployRunId}`;

  const runs = must(await gh.call("GET", `/repos/${repo}/actions/workflows/deploy.yml/runs?status=success&branch=${encodeURIComponent(defaultBranch)}&per_page=30`), "list earlier deploys");
  if (!Array.isArray(runs.json?.workflow_runs)) throw new Error("the list of earlier deploys was not readable");
  const others = runs.json.workflow_runs.filter((r) =>
    String(r.id) !== String(deployRunId) && /^[0-9a-f]{40}$/.test(r.head_sha || "") && typeof r.created_at === "string");

  // The last deploy that succeeded before this one. Everything merged since
  // then went live with this deploy, including merges whose own deploy was
  // cancelled or failed.
  const earlier = others.filter((r) => r.created_at < createdAt).sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
  const prevSha = earlier[0]?.head_sha || null;
  // A deploy of other code that started after this one and already succeeded
  // means this run is an old deploy run again: production went back to older
  // code. Nothing is claimed for any issue then.
  // "Already" matters: in the normal case of two merges close together, the
  // newer deploy only starts after this one ends, so it cannot have finished
  // before this run (or this attempt of it) started.
  const startedAt = typeof mine.json?.run_started_at === "string" ? mine.json.run_started_at : createdAt;
  const stale = others.some((r) => r.created_at > createdAt && r.head_sha !== sha
    && typeof r.updated_at === "string" && r.updated_at < startedAt);
  const redeploy = !stale && prevSha === sha;

  let incomplete = false; // some pull requests in this deploy may get no comment
  let shas = [sha];
  if (stale) {
    shas = [];
    notes.push("A newer deploy had already succeeded when this older deploy run finished. An older version was redeployed, so nothing is claimed for any issue.");
  } else if (redeploy) {
    // The same code was already deployed and checked. Deploying it again (by
    // hand) puts nothing new live, so nobody gets a second comment. A failure
    // still fails this run and sends the alert.
    shas = [];
    notes.push("This commit was already deployed successfully before; this is a redeploy, so no issue gets a new comment.");
  } else if (prevSha) {
    const cmp = must(await gh.call("GET", `/repos/${repo}/compare/${prevSha}...${sha}?per_page=100`), "compare with the previous deploy");
    const commits = cmp.json?.commits;
    if (cmp.json?.status === "ahead" && Array.isArray(commits) && commits.length > 0
        && commits.length === cmp.json.total_commits) {
      shas = commits.map((c) => c.sha).filter((s) => /^[0-9a-f]{40}$/.test(s)).reverse();
      if (!shas.includes(sha)) shas.unshift(sha);
      if (shas.length > MAX_COMMITS) {
        notes.push(`This deploy carried ${shas.length} commits; only the newest ${MAX_COMMITS} were matched to pull requests.`);
        incomplete = true;
        shas = shas.slice(0, MAX_COMMITS);
      }
    } else {
      notes.push("Could not list the commits since the previous deploy; using only the deployed commit.");
      incomplete = true;
    }
  } else {
    notes.push("No earlier successful deploy found; using only the deployed commit.");
  }

  const inRange = new Set(shas);
  const numbers = [];
  for (const s of shas) {
    const res = must(await gh.call("GET", `/repos/${repo}/commits/${s}/pulls?per_page=20`), "list the pull requests of a commit");
    if (!Array.isArray(res.json)) throw new Error("the pull requests of a commit were not readable");
    for (const p of res.json) {
      if (!Number.isInteger(p.number) || !p.merged_at) continue;
      if (p.base?.ref !== defaultBranch || p.base?.repo?.full_name !== repo) continue;
      if (!inRange.has(p.merge_commit_sha)) continue; // merged outside this deploy
      if (!numbers.includes(p.number)) numbers.push(p.number);
    }
  }
  if (numbers.length > MAX_PRS) {
    notes.push(`This deploy carried ${numbers.length} pull requests; only ${MAX_PRS} get a comment: ${numbers.slice(MAX_PRS).map((n) => `#${n}`).join(", ")} do not.`);
    incomplete = true;
    numbers.length = MAX_PRS;
  }

  const prs = [];
  for (const number of numbers) {
    const res = must(await gh.call("POST", "/graphql", { query: PR_QUERY, variables: { owner, name, number } }), `read pull request #${number}`);
    const pr = res.json?.data?.repository?.pullRequest;
    if (res.json?.errors?.length || !pr || !pr.merged) throw new Error(`pull request #${number} could not be read`);
    const files = (pr.files?.nodes || []).map((f) => f.path);
    const complete = files.length === pr.changedFiles;
    prs.push({
      number,
      url: pr.url,
      body: typeof pr.body === "string" ? pr.body : "",
      issues: (pr.closingIssuesReferences?.nodes || [])
        .filter((i) => i.repository?.nameWithOwner === repo && Number.isInteger(i.number))
        .map((i) => i.number),
      docsOnly: complete && isDocsOnly(files, patterns),
    });
  }
  for (const p of prs) log(`#${p.number}: ${p.docsOnly ? "docs only, skipped" : `closes ${p.issues.map((i) => `#${i}`).join(", ") || "no issue (comment goes on the pull request)"}`}`);
  for (const n of notes) log(`note: ${n}`);
  return { sha, deployRunId: String(deployRunId), deployRunAttempt: String(deployRunAttempt), deployRunUrl, prevSha, stale, redeploy, incomplete, prs, notes };
}

/**
 * The comment this workflow already wrote for this pull request and commit, if
 * any. Only a comment by the workflow's own account counts: anyone can type
 * the marker into a comment of their own.
 */
async function findOwnComment(gh, repo, target, marker, botLogin) {
  for (let page = 1; page <= 3; page += 1) {
    const res = must(await gh.call("GET", `/repos/${repo}/issues/${target}/comments?per_page=100&page=${page}`), `list the comments on #${target}`);
    const list = Array.isArray(res.json) ? res.json : [];
    const own = list.find((c) => c?.user?.login === botLogin && typeof c.body === "string" && c.body.startsWith(marker));
    if (own) return own;
    if (list.length < 100) break;
  }
  return null;
}

/** Posts the outcome. Returns { failed, headline, problems, ... }. */
export async function post({
  gh, repo, targets, result, deployConclusion, smokeCode, runUrl, webhook,
  botLogin = BOT_LOGIN, fetchImpl = fetch, log = console.log,
}) {
  const sha = targets.sha;
  const deployFailed = deployConclusion !== "success";
  const broken = !deployFailed && (!result || typeof result.ok !== "boolean" || !Array.isArray(result.core)
    || (smokeCode !== "0" && smokeCode !== "1") || (smokeCode === "0") !== result.ok);
  const stale = targets.stale === true;
  const problems = [];
  const touched = []; // issues and pull requests that now carry this deploy's comment
  // The site result counts even when there is no pull request to comment on:
  // a failed check must still fail the run and send the alert. So does an
  // older version going back out.
  let anyFailed = deployFailed || broken || result?.ok !== true || stale;

  // Did another deploy start while this check ran? Then the site may already
  // be serving newer code, and the comment says so.
  if (result && !deployFailed) {
    try {
      const runs = await gh.call("GET", `/repos/${repo}/actions/workflows/deploy.yml/runs?per_page=5`);
      result.newerDeploy = (runs.json?.workflow_runs || []).some((r) =>
        Number(r.id) > Number(targets.deployRunId) && ["in_progress", "queued", "waiting", "pending"].includes(r.status));
    } catch { /* a note only */ }
  }

  // One issue can be closed by two pull requests in the same deploy. Its label
  // is decided once, across all of them: any failure wins.
  const issueFailed = new Map();
  const reportable = stale ? [] : (targets.prs || []).filter((p) => !p.docsOnly);

  for (const pr of reportable) {
    const mine = result?.prs?.[String(pr.number)];
    const prFailed = deployFailed || broken || !result.coreOk || !mine || mine.ok !== true;
    if (prFailed) anyFailed = true;
    const kind = deployFailed ? "deploy-failed" : broken ? "broken" : prFailed ? "failed" : "verified";
    const body = renderComment({ kind, pr, sha, runUrl, deployRunUrl: targets.deployRunUrl, result, repo });
    const marker = body.split("\n")[0];
    const where = pr.issues.length ? pr.issues : [pr.number];
    for (const target of where) {
      issueFailed.set(target, issueFailed.get(target) === true || prFailed);
      try {
        // A re-run of the same deploy, or of this check, updates the comment
        // it wrote before instead of adding another.
        const own = await findOwnComment(gh, repo, target, marker, botLogin);
        if (own && own.body === body) {
          log(`#${target}: comment already says this`);
        } else if (own) {
          must(await gh.call("PATCH", `/repos/${repo}/issues/comments/${own.id}`, { body }), "update the comment");
          log(`#${target}: comment updated (${kind})`);
        } else {
          must(await gh.call("POST", `/repos/${repo}/issues/${target}/comments`, { body }), "comment");
          log(`#${target}: ${kind}`);
        }
        if (!touched.includes(target)) touched.push(target);
      } catch (err) {
        problems.push(`could not comment on #${target}: ${err.message}`);
      }
    }
  }

  // Labels are set on every run, whether or not a comment was new, so a label
  // call that failed last time is made again on a re-run.
  try {
    if ([...issueFailed.values()].some(Boolean)) {
      const res = await gh.call("POST", `/repos/${repo}/labels`, {
        name: FAIL_LABEL, color: "B60205",
        description: "The check after a deploy failed, or the deploy failed. See docs/FACTORY_MANUAL.md",
      });
      if (!res.ok && res.status !== 422) problems.push(`could not create the ${FAIL_LABEL} label (${res.status})`);
    }
    for (const [target, failed] of issueFailed) {
      if (failed) {
        const lab = await gh.call("POST", `/repos/${repo}/issues/${target}/labels`, { labels: [FAIL_LABEL] });
        if (!lab.ok) problems.push(`could not label #${target} (${lab.status})`);
      } else {
        // A pass clears a label left by an earlier failed deploy of the same work.
        const lab = await gh.call("DELETE", `/repos/${repo}/issues/${target}/labels/${encodeURIComponent(FAIL_LABEL)}`);
        if (!lab.ok && lab.status !== 404) problems.push(`could not clear the label on #${target} (${lab.status})`);
      }
    }
  } catch (err) {
    // The comments are already out. A label call that keeps failing is a
    // problem to report, not a reason to stop before the summary and alert.
    problems.push(`could not set the labels: ${err.message}`);
  }

  if (targets.incomplete) problems.push("this deploy carried more than the check could match to pull requests, so some may have no comment (see the notes)");

  // "Live and verified" is only ever the headline when a comment saying so is
  // on GitHub. A site that passed with nothing to report on says exactly that.
  let headline;
  if (deployFailed) headline = "Not live: the deploy failed";
  else if (broken) headline = "Live check failed: the check could not run";
  else if (stale) headline = `An older version was redeployed. Site check ${result.ok ? "passed" : "FAILED"}; nothing is claimed for any issue`;
  else if (anyFailed) headline = "Live check failed";
  else if (targets.redeploy) headline = "Site check passed after a redeploy of code already checked. No new comment";
  else if ((targets.prs || []).length === 0) {
    headline = "Site check passed, but no pull request was found for this deploy. Nothing was reported";
    problems.push("no pull request was found for this deploy, so nothing was reported on any issue");
  } else if (reportable.length === 0) headline = "Site check passed. Only docs-only pull requests were found, so there is nothing to report on";
  else if (problems.length || touched.length === 0) headline = "Site check passed, but the report did not fully arrive";
  else headline = "Live and verified";

  if (anyFailed && webhook) {
    try {
      if (!/^https:\/\//.test(webhook)) throw new Error("the webhook address is not https");
      const what = deployFailed ? "A deploy FAILED" : stale ? "An OLDER version was redeployed" : "The check after a deploy FAILED";
      const text = `the app: ${what} (commit ${short(sha)}). ${touched.length ? `See ${touched.map((n) => `#${n}`).join(", ")}. ` : ""}Run: ${runUrl}`;
      const res = await fetchImpl(webhook, {
        method: "POST",
        headers: { "content-type": "application/json; charset=UTF-8" },
        body: JSON.stringify({ text }),
        signal: AbortSignal.timeout(15000),
      });
      if (!res.ok) throw new Error(`it answered ${res.status}`);
      log("alert sent");
    } catch (err) {
      // Only our own short reasons are shown: a network error's text can
      // contain the webhook address, which is a secret.
      const own = /^(it answered \d{3}|the webhook address is not https)$/.test(err?.message || "");
      problems.push(`could not send the alert (${own ? err.message : "the request failed"})`);
    }
  }
  return { failed: anyFailed, headline, broken, deployFailed, stale, problems, touched };
}

// ---------- command line ----------

function need(name, pattern) {
  const value = process.env[name] || "";
  if (!pattern.test(value)) throw new Error(`${name} is missing or not in the expected form`);
  return value;
}

async function main() {
  const mode = process.argv[2];
  const file = (flag) => {
    const i = process.argv.indexOf(flag);
    if (i === -1 || !process.argv[i + 1]) throw new Error(`missing ${flag}`);
    return process.argv[i + 1];
  };
  const repo = need("GITHUB_REPOSITORY", /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/);
  const gh = makeGitHub({
    token: need("GITHUB_TOKEN", /^\S+$/),
    apiUrl: process.env.GITHUB_API_URL || "https://api.github.com",
  });
  const summary = (text) => {
    if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, `${text}\n`);
  };

  if (mode === "plan") {
    const targets = await plan({
      gh, repo,
      sha: need("HEAD_SHA", /^[0-9a-f]{40}$/),
      deployRunId: need("DEPLOY_RUN_ID", /^[0-9]+$/),
      deployRunAttempt: need("DEPLOY_RUN_ATTEMPT", /^[0-9]+$/),
      defaultBranch: need("DEFAULT_BRANCH", /^[A-Za-z0-9._/-]+$/),
      deployYml: readFileSync(new URL("../workflows/deploy.yml", import.meta.url), "utf8"),
    });
    writeFileSync(file("--out"), JSON.stringify(targets, null, 2));
    return 0;
  }

  if (mode === "post") {
    const targets = JSON.parse(readFileSync(file("--targets"), "utf8"));
    const resultPath = file("--result");
    let result = null;
    try { if (existsSync(resultPath)) result = JSON.parse(readFileSync(resultPath, "utf8")); } catch { result = null; }
    const runUrl = `${process.env.GITHUB_SERVER_URL || "https://github.com"}/${repo}/actions/runs/${need("GITHUB_RUN_ID", /^[0-9]+$/)}`;
    const outcome = await post({
      gh, repo, targets, result, runUrl,
      deployConclusion: need("DEPLOY_CONCLUSION", /^[a-z_]+$/),
      smokeCode: process.env.SMOKE_CODE || "",
      webhook: process.env.FACTORY_ALERT_WEBHOOK || "",
    });
    const headline = outcome.headline;
    summary(`## ${headline}\n`);
    summary(`Commit \`${short(targets.sha)}\`. Commented on: ${outcome.touched.map((n) => `#${n}`).join(", ") || "nothing"}.\n`);
    for (const c of result?.core || []) summary(`- ${c.ok ? "pass" : "FAIL"}: ${c.name}${c.ok ? "" : ` (\`${String(c.detail).replace(/`/g, "'")}\`)`}`);
    for (const n of [...(targets.notes || []), ...outcome.problems]) summary(`- note: ${n}`);
    for (const p of outcome.problems) console.log(`::warning::${p}`);
    // Tells the workflow's last step that the result was reported, pass or fail.
    if (process.env.GITHUB_OUTPUT) appendFileSync(process.env.GITHUB_OUTPUT, "done=true\n");
    if (outcome.failed) { console.log(`::error::${headline}`); return 1; }
    if (outcome.problems.length) { console.log(`::error::${headline}`); return 1; }
    return 0;
  }
  throw new Error("usage: live_check_report.mjs plan --out targets.json | post --targets targets.json --result result.json");
}

const isMain = (() => {
  try { return realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url)); }
  catch { return false; }
})();
if (isMain) {
  main().then(
    (code) => { process.exitCode = code; },
    (err) => { console.log(`::error::live check report could not run: ${err?.message || err}`); process.exitCode = 2; },
  );
}
