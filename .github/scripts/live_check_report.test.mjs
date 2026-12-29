// Tests the GitHub half of the live check against a stub GitHub API.
// Run: node --test .github/scripts/live_check.test.mjs .github/scripts/live_check_report.test.mjs

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import http from "node:http";
import { test } from "node:test";

import { parseLiveField } from "./live_check.mjs";
import {
  FAIL_LABEL, deployIgnorePatterns, globToRegExp, isDocsOnly, makeGitHub, plan, post, renderComment,
} from "./live_check_report.mjs";

const REPO = "kzaky/software-factory-starter";
const SHA = "a".repeat(40);
const PREV = "b".repeat(40);
const MID = "c".repeat(40);
const DEPLOY_YML = readFileSync(new URL("../workflows/deploy.yml", import.meta.url), "utf8");

/** A stand-in for api.github.com. `routes` maps "METHOD /path" (no query) to a JSON value or function. */
function startGitHub(routes) {
  const seen = [];
  const server = http.createServer((req, res) => {
    let raw = "";
    req.on("data", (c) => { raw += c; });
    req.on("end", () => {
      const path = req.url.split("?")[0];
      const body = raw ? JSON.parse(raw) : null;
      seen.push({ method: req.method, path, body });
      const route = routes[`${req.method} ${path}`];
      const answer = typeof route === "function" ? route(body) : route;
      const [status, json] = answer === undefined ? [404, { message: "Not Found" }] : Array.isArray(answer) && typeof answer[0] === "number" && answer.length === 2 ? answer : [200, answer];
      res.writeHead(status, { "content-type": "application/json" });
      res.end(JSON.stringify(json));
    });
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve({
    seen,
    gh: makeGitHub({ token: "t", apiUrl: `http://127.0.0.1:${server.address().port}` }),
    url: `http://127.0.0.1:${server.address().port}`,
    close: () => new Promise((done) => server.close(done)),
  })));
}
const list = (items) => [200, items];

const okCore = [
  { name: "The health check answers and the database is reachable", request: "GET /api/v1/health", ok: true, detail: null, tries: 1 },
  { name: "The login page loads", request: "GET /login", ok: true, detail: null, tries: 1 },
];
const passResult = (prs) => ({ ok: true, coreOk: true, core: okCore, prs });
const prPart = (over = {}) => ({ fieldFound: true, truncated: false, auto: [], manual: [], ok: true, ...over });
const quiet = () => {};

test("deploy.yml's ignore list is read, and decides what is docs-only", () => {
  const patterns = deployIgnorePatterns(DEPLOY_YML);
  assert.ok(patterns.includes("docs/**") && patterns.includes("*.md"), "could not read paths-ignore from deploy.yml");
  assert.ok(patterns.length >= 8);
  assert.equal(isDocsOnly(["docs/FACTORY.md", "README.md", ".claude/skills/x/SKILL.md"], patterns), true);
  assert.equal(isDocsOnly([".github/workflows/factory-build.yml"], patterns), true);
  assert.equal(isDocsOnly(["docs/FACTORY.md", "backend/app/main.py"], patterns), false);
  assert.equal(isDocsOnly(["backend/README.md"], patterns), false, "*.md is root only, as in GitHub's filter");
  assert.equal(isDocsOnly([".github/workflows/deploy.yml"], patterns), false);
  assert.equal(isDocsOnly([], patterns), false);
  assert.equal(isDocsOnly(["docs/a.md"], []), false);
  assert.equal(globToRegExp("a.b/*").test("aXb/c"), false);
});

test("plan: finds every pull request since the last good deploy, their issues, and skips docs-only ones", async () => {
  const pull = (number, merge) => ({ number, merged_at: "2026-12-21T00:00:00Z", merge_commit_sha: merge, base: { ref: "main", repo: { full_name: REPO } } });
  const gql = (number, body, issues, files) => ({ data: { repository: { pullRequest: {
    number, body, merged: true, url: `https://github.com/${REPO}/pull/${number}`, changedFiles: files.length, baseRefName: "main",
    closingIssuesReferences: { nodes: issues.map((n) => ({ number: n, repository: { nameWithOwner: REPO } })) },
    files: { nodes: files.map((path) => ({ path })) },
  } } } });
  const api = await startGitHub({
    [`GET /repos/${REPO}/actions/runs/500`]: { html_url: `https://github.com/${REPO}/actions/runs/500`, created_at: "2026-12-21T10:00:00Z" },
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [
      { id: 500, head_sha: SHA, created_at: "2026-12-21T10:00:00Z" },
      { id: 400, head_sha: PREV, created_at: "2026-12-20T10:00:00Z" },
      { id: 300, head_sha: "d".repeat(40), created_at: "2026-12-19T10:00:00Z" },
      { id: 600, head_sha: "e".repeat(40), created_at: "2026-12-22T10:00:00Z" },
    ] },
    [`GET /repos/${REPO}/compare/${PREV}...${SHA}`]: { status: "ahead", total_commits: 2, commits: [{ sha: MID }, { sha: SHA }] },
    [`GET /repos/${REPO}/commits/${SHA}/pulls`]: list([pull(12, SHA), pull(99, "f".repeat(40)),
      { number: 98, merged_at: null, merge_commit_sha: SHA, base: { ref: "main", repo: { full_name: REPO } } },
      { number: 97, merged_at: "x", merge_commit_sha: SHA, base: { ref: "main", repo: { full_name: "someone/fork" } } }]),
    [`GET /repos/${REPO}/commits/${MID}/pulls`]: list([pull(11, MID), pull(10, MID)]),
    "POST /graphql": (body) => ({
      12: gql(12, "## How to check it is live\nGET /login -> 200", [122, 123], ["backend/app/main.py"]),
      11: gql(11, "docs", [50], ["docs/FACTORY.md"]),
      10: gql(10, "chore", [], ["frontend/app/page.tsx", "docs/x.md"]),
    })[body.variables.number],
  });
  try {
    const targets = await plan({ gh: api.gh, repo: REPO, sha: SHA, deployRunId: "500", defaultBranch: "main", deployYml: DEPLOY_YML, log: quiet });
    assert.equal(targets.prevSha, PREV);
    assert.deepEqual(targets.prs.map((p) => [p.number, p.issues, p.docsOnly]), [
      [12, [122, 123], false], [11, [50], true], [10, [], false],
    ]);
    assert.ok(api.seen.every((r) => r.method === "GET" || r.path === "/graphql"), "plan must not change anything on GitHub");
  } finally {
    await api.close();
  }
});

const RUN_500 = { html_url: `https://github.com/${REPO}/actions/runs/500`, created_at: "2026-12-21T10:00:00Z", run_started_at: "2026-12-21T10:00:00Z" };

test("plan: with no earlier deploy it uses only the deployed commit", async () => {
  const api = await startGitHub({
    [`GET /repos/${REPO}/actions/runs/500`]: RUN_500,
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [] },
    [`GET /repos/${REPO}/commits/${SHA}/pulls`]: list([]),
  });
  try {
    const targets = await plan({ gh: api.gh, repo: REPO, sha: SHA, deployRunId: "500", defaultBranch: "main", deployYml: DEPLOY_YML, log: quiet });
    assert.equal(targets.prevSha, null);
    assert.deepEqual(targets.prs, []);
    assert.equal(targets.stale, false);
    assert.equal(targets.redeploy, false);
  } finally {
    await api.close();
  }
});

test("plan: any lookup GitHub refuses stops the run instead of finding nothing", async () => {
  const good = {
    [`GET /repos/${REPO}/actions/runs/500`]: RUN_500,
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [{ id: 400, head_sha: PREV, created_at: "2026-12-20T10:00:00Z" }] },
    [`GET /repos/${REPO}/compare/${PREV}...${SHA}`]: { status: "ahead", total_commits: 1, commits: [{ sha: SHA }] },
    [`GET /repos/${REPO}/commits/${SHA}/pulls`]: list([{ number: 12, merged_at: "x", merge_commit_sha: SHA, base: { ref: "main", repo: { full_name: REPO } } }]),
    "POST /graphql": { data: { repository: { pullRequest: { number: 12, body: "", merged: true, url: "u", changedFiles: 1,
      closingIssuesReferences: { nodes: [] }, files: { nodes: [{ path: "backend/a.py" }] } } } } },
  };
  const refused = [403, { message: "Resource not accessible by integration" }];
  const run = async (routes) => {
    const api = await startGitHub(routes);
    try { return await plan({ gh: api.gh, repo: REPO, sha: SHA, deployRunId: "500", defaultBranch: "main", deployYml: DEPLOY_YML, log: quiet }); }
    finally { await api.close(); }
  };
  assert.equal((await run(good)).prs.length, 1, "the all-good case must work, or this test proves nothing");
  // Everything refused, as with a token that lacks a permission.
  await assert.rejects(run(Object.fromEntries(Object.keys(good).map((k) => [k, refused]))), /GitHub refused/);
  await assert.rejects(run({}), /GitHub refused/); // 404 everywhere
  // Each lookup refused on its own.
  for (const key of Object.keys(good)) {
    await assert.rejects(run({ ...good, [key]: refused }), /GitHub refused/, key);
  }
  // A 200 that is not what was asked for.
  await assert.rejects(run({ ...good, "POST /graphql": { errors: [{ message: "FORBIDDEN" }], data: { repository: { pullRequest: null } } } }), /could not be read/);
  await assert.rejects(run({ ...good, [`GET /repos/${REPO}/commits/${SHA}/pulls`]: { message: "odd" } }), /not readable/);
  await assert.rejects(run({ ...good, [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: {} }), /not readable/);
});

test("plan: re-running an old deploy run after a newer deploy claims nothing", async () => {
  const api = await startGitHub({
    // Created on the 21st, run again on the 23rd, after a newer deploy finished on the 22nd.
    [`GET /repos/${REPO}/actions/runs/500`]: { ...RUN_500, run_started_at: "2026-12-23T08:00:00Z" },
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [
      { id: 600, head_sha: "e".repeat(40), created_at: "2026-12-22T10:00:00Z", updated_at: "2026-12-22T10:12:00Z" },
      { id: 400, head_sha: PREV, created_at: "2026-12-20T10:00:00Z", updated_at: "2026-12-20T10:12:00Z" },
    ] },
  });
  try {
    const targets = await plan({ gh: api.gh, repo: REPO, sha: SHA, deployRunId: "500", defaultBranch: "main", deployYml: DEPLOY_YML, log: quiet });
    assert.equal(targets.stale, true);
    assert.deepEqual(targets.prs, []);
    assert.ok(targets.notes.some((n) => /older version was redeployed/.test(n)));
  } finally {
    await api.close();
  }
});

test("plan: a newer deploy that only finished after this one started is the normal case, not an old re-run", async () => {
  const api = await startGitHub({
    [`GET /repos/${REPO}/actions/runs/500`]: RUN_500,
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [
      { id: 600, head_sha: "e".repeat(40), created_at: "2026-12-21T10:02:00Z", updated_at: "2026-12-21T10:25:00Z" },
    ] },
    [`GET /repos/${REPO}/commits/${SHA}/pulls`]: list([]),
  });
  try {
    const targets = await plan({ gh: api.gh, repo: REPO, sha: SHA, deployRunId: "500", defaultBranch: "main", deployYml: DEPLOY_YML, log: quiet });
    assert.equal(targets.stale, false);
  } finally {
    await api.close();
  }
});

function postRoutes(extra = {}) {
  return {
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [] },
    [`GET /repos/${REPO}/issues/122/comments`]: list([]),
    [`GET /repos/${REPO}/issues/123/comments`]: list([]),
    [`GET /repos/${REPO}/issues/10/comments`]: list([]),
    [`POST /repos/${REPO}/issues/122/comments`]: [201, {}],
    [`POST /repos/${REPO}/issues/123/comments`]: [201, {}],
    [`POST /repos/${REPO}/issues/10/comments`]: [201, {}],
    [`POST /repos/${REPO}/labels`]: [422, { message: "already_exists" }],
    [`POST /repos/${REPO}/issues/122/labels`]: [200, []],
    [`POST /repos/${REPO}/issues/123/labels`]: [200, []],
    [`POST /repos/${REPO}/issues/10/labels`]: [200, []],
    [`DELETE /repos/${REPO}/issues/122/labels/${FAIL_LABEL}`]: [404, {}],
    [`DELETE /repos/${REPO}/issues/123/labels/${FAIL_LABEL}`]: [200, []],
    [`DELETE /repos/${REPO}/issues/10/labels/${FAIL_LABEL}`]: [404, {}],
    ...extra,
  };
}
const targetsFor = (prs, extra = {}) => ({ ...extra, sha: SHA, deployRunId: "500", deployRunAttempt: "2", deployRunUrl: `https://github.com/${REPO}/actions/runs/500`, prs, notes: [] });
const RUN_URL = `https://github.com/${REPO}/actions/runs/501`;
const writes = (api) => api.seen.filter((r) => r.method !== "GET").map((r) => `${r.method} ${r.path}`);

test("post: a pass comments on each closed issue, on the pull request when it closes none, and skips docs-only", async () => {
  const api = await startGitHub(postRoutes());
  try {
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "0", webhook: "", log: quiet,
      targets: targetsFor([
        { number: 12, issues: [122, 123], docsOnly: false, body: "" },
        { number: 11, issues: [50], docsOnly: true, body: "" },
        { number: 10, issues: [], docsOnly: false, body: "" },
      ]),
      result: passResult({ 12: prPart(), 10: prPart({ fieldFound: false }) }),
    });
    assert.equal(outcome.failed, false);
    assert.equal(outcome.headline, "Live and verified");
    assert.deepEqual(outcome.touched, [122, 123, 10]);
    assert.deepEqual(outcome.problems, []);
    const comments = api.seen.filter((r) => r.method === "POST" && r.path.endsWith("/comments"));
    assert.equal(comments.length, 3);
    for (const c of comments) {
      assert.match(c.body.body, /### Live and verified/);
      assert.match(c.body.body, /does \*\*not\*\* prove the change itself works/);
    }
    assert.ok(!writes(api).some((w) => w.includes("/issues/50/")), "a docs-only pull request got a comment");
    assert.ok(!writes(api).some((w) => w.endsWith("/labels") && w.startsWith("POST")), "a pass must not add the failure label");
  } finally {
    await api.close();
  }
});

test("post: a failure says what failed, adds the label (creating it), and alerts the webhook", async () => {
  const hook = await startGitHub({ "POST /hook": [200, {}] });
  const api = await startGitHub(postRoutes({ [`POST /repos/${REPO}/labels`]: [201, {}] }));
  try {
    const result = {
      ok: false, coreOk: false, prs: { 12: prPart() },
      core: [{ name: "The health check answers and the database is reachable", request: "GET /api/v1/health", ok: false, detail: "expected 200, got 503", tries: 4 }, okCore[1]],
    };
    // The webhook must be https; the stub is http, so swap the fetch for the alert only.
    const alerts = [];
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "1", log: quiet,
      webhook: "https://chat.example/hook",
      fetchImpl: async (url, init) => { alerts.push({ url, init }); return { ok: true, status: 200 }; },
      targets: targetsFor([{ number: 12, issues: [122], docsOnly: false, body: "" }]),
      result,
    });
    assert.equal(outcome.failed, true);
    assert.deepEqual(writes(api), [
      `POST /repos/${REPO}/issues/122/comments`, `POST /repos/${REPO}/labels`, `POST /repos/${REPO}/issues/122/labels`,
    ]);
    const comment = api.seen.find((r) => r.path.endsWith("/122/comments") && r.method === "POST").body.body;
    assert.match(comment, /### Live check failed/);
    assert.match(comment, /expected 200, got 503/);
    assert.match(comment, /To undo the change/);
    assert.ok(!/Live and verified/.test(comment));
    assert.deepEqual(api.seen.find((r) => r.path.endsWith("/122/labels")).body, { labels: [FAIL_LABEL] });
    assert.equal(alerts.length, 1);
    assert.equal(alerts[0].url, "https://chat.example/hook");
    assert.match(JSON.parse(alerts[0].init.body).text, /FAILED.*#122/);
  } finally {
    await api.close();
    await hook.close();
  }
});

test("post: never says verified when the deploy failed, the check broke, or the two disagree", async () => {
  const cases = [
    { name: "deploy failed", deployConclusion: "failure", smokeCode: "", result: null, heading: /### Not live: the deploy failed/ },
    { name: "no result file", deployConclusion: "success", smokeCode: "2", result: null, heading: /### Live check failed/ },
    { name: "exit code says failed, file says ok", deployConclusion: "success", smokeCode: "1", result: passResult({ 12: prPart() }), heading: /### Live check failed/ },
    { name: "exit code missing", deployConclusion: "success", smokeCode: "", result: passResult({ 12: prPart() }), heading: /### Live check failed/ },
    { name: "pull request missing from the result", deployConclusion: "success", smokeCode: "0", result: passResult({}), heading: /### Live check failed/ },
    { name: "deploy rolled back but a stale result says ok", deployConclusion: "failure", smokeCode: "0", result: passResult({ 12: prPart() }), heading: /### Not live/ },
  ];
  for (const c of cases) {
    const api = await startGitHub(postRoutes());
    try {
      const outcome = await post({
        gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: c.deployConclusion, smokeCode: c.smokeCode, webhook: "", log: quiet,
        targets: targetsFor([{ number: 12, issues: [122], docsOnly: false, body: "" }]),
        result: c.result,
      });
      assert.equal(outcome.failed, true, c.name);
      const comment = api.seen.find((r) => r.path.endsWith("/122/comments") && r.method === "POST").body.body;
      assert.match(comment, c.heading, c.name);
      assert.ok(!/Live and verified/.test(comment), c.name);
      assert.ok(writes(api).includes(`POST /repos/${REPO}/issues/122/labels`), c.name);
    } finally {
      await api.close();
    }
  }
});

const BOT = { login: "github-actions[bot]" };
const prTarget = [{ number: 12, issues: [122], docsOnly: false, body: "" }];
const failedDeploy = { deployConclusion: "failure", smokeCode: "", result: null };
const commentFor = (kind, result = null) => renderComment({ kind, pr: { number: 12 }, sha: SHA, runUrl: RUN_URL, deployRunUrl: `https://github.com/${REPO}/actions/runs/500`, result, repo: REPO });

test("post: a re-run with the same outcome adds no comment, but sets the label again", async () => {
  const api = await startGitHub(postRoutes({
    [`GET /repos/${REPO}/issues/122/comments`]: list([{ id: 9, user: BOT, body: commentFor("deploy-failed") }]),
  }));
  try {
    let fetched = 0;
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, webhook: "", log: quiet, ...failedDeploy,
      fetchImpl: async () => { fetched += 1; return { ok: true }; },
      targets: targetsFor(prTarget),
    });
    // No new comment and no edit. The label call is made again, in case it failed last time.
    assert.deepEqual(writes(api), [`POST /repos/${REPO}/labels`, `POST /repos/${REPO}/issues/122/labels`]);
    assert.deepEqual(outcome.touched, [122]);
    assert.equal(fetched, 0, "no webhook is set, so no alert may be sent");
  } finally {
    await api.close();
  }
});

test("post: a re-run with a new outcome updates the workflow's own comment instead of adding one", async () => {
  const api = await startGitHub(postRoutes({
    [`GET /repos/${REPO}/issues/122/comments`]: list([{ id: 9, user: BOT, body: commentFor("deploy-failed") }]),
    [`PATCH /repos/${REPO}/issues/comments/9`]: [200, {}],
  }));
  try {
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "0", webhook: "", log: quiet,
      targets: targetsFor(prTarget), result: passResult({ 12: prPart() }),
    });
    assert.deepEqual(writes(api), [`PATCH /repos/${REPO}/issues/comments/9`, `DELETE /repos/${REPO}/issues/122/labels/${FAIL_LABEL}`]);
    assert.match(api.seen.find((r) => r.method === "PATCH").body.body, /### Live and verified/);
    assert.equal(outcome.headline, "Live and verified");
  } finally {
    await api.close();
  }
});

test("post: a marker typed by someone else does not stop or redirect the workflow's comment", async () => {
  const api = await startGitHub(postRoutes({
    [`GET /repos/${REPO}/issues/122/comments`]: list([
      { id: 7, user: { login: "someone" }, body: commentFor("verified", passResult({ 12: prPart() })) },
      { id: 8, user: { login: "claude[bot]" }, body: `<!-- live-check:${SHA}:12 -->\n### Live and verified` },
    ]),
  }));
  try {
    await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, webhook: "", log: quiet, ...failedDeploy,
      targets: targetsFor(prTarget),
    });
    assert.ok(writes(api).includes(`POST /repos/${REPO}/issues/122/comments`), "the real comment was suppressed");
    assert.ok(!writes(api).some((w) => w.startsWith("PATCH")), "someone else's comment was edited");
  } finally {
    await api.close();
  }
});

test("post: one issue closed by two pull requests keeps the label if either failed", async () => {
  for (const order of [[12, 13], [13, 12]]) {
    const api = await startGitHub(postRoutes());
    try {
      const outcome = await post({
        gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "1", webhook: "", log: quiet,
        targets: targetsFor(order.map((number) => ({ number, issues: [122], docsOnly: false, body: "" }))),
        // The site is fine; pull request 13's own line failed.
        result: { ok: false, coreOk: true, core: okCore, prs: {
          12: prPart(),
          13: prPart({ ok: false, auto: [{ request: "GET /dashboard/x", expected: 200, ok: false, detail: "expected 200, got 404", tries: 2 }] }),
        } },
      });
      assert.equal(outcome.failed, true);
      const w = writes(api);
      assert.ok(w.includes(`POST /repos/${REPO}/issues/122/labels`), `label not added (order ${order})`);
      assert.ok(!w.some((x) => x.startsWith("DELETE")), `label removed although one pull request failed (order ${order})`);
    } finally {
      await api.close();
    }
  }
});

test("post: a passed site with nothing to report on is never called verified", async () => {
  const pass = { deployConclusion: "success", smokeCode: "0", webhook: "", log: quiet, repo: REPO, runUrl: RUN_URL };
  const cases = [
    { name: "no pull request found", targets: targetsFor([]), result: passResult({}), problem: true },
    { name: "only docs-only pull requests", targets: targetsFor([{ number: 11, issues: [50], docsOnly: true, body: "" }]), result: passResult({}), problem: false },
    { name: "redeploy of checked code", targets: targetsFor([], { redeploy: true }), result: passResult({}), problem: false },
    { name: "comment refused", targets: targetsFor([{ number: 10, issues: [], docsOnly: false, body: "" }]), result: passResult({ 10: prPart() }), problem: true,
      routes: { [`POST /repos/${REPO}/issues/10/comments`]: [403, { message: "Resource not accessible by integration" }] } },
  ];
  for (const c of cases) {
    const api = await startGitHub(postRoutes(c.routes));
    try {
      const outcome = await post({ gh: api.gh, ...pass, targets: c.targets, result: c.result });
      assert.ok(!/Live and verified/.test(outcome.headline), `${c.name}: ${outcome.headline}`);
      assert.equal(outcome.problems.length > 0, c.problem, `${c.name}: ${outcome.problems}`);
      assert.deepEqual(outcome.touched, [], c.name);
    } finally {
      await api.close();
    }
  }
});

test("post: an older version redeployed comments on nothing, fails and alerts", async () => {
  const api = await startGitHub(postRoutes());
  try {
    const alerts = [];
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "0", log: quiet,
      webhook: "https://chat.example/hook",
      fetchImpl: async (url, init) => { alerts.push(init); return { ok: true, status: 200 }; },
      targets: targetsFor(prTarget, { stale: true }), result: passResult({ 12: prPart() }),
    });
    assert.equal(outcome.failed, true);
    assert.match(outcome.headline, /older version was redeployed/);
    assert.deepEqual(writes(api), []);
    assert.match(JSON.parse(alerts[0].body).text, /OLDER version/);
  } finally {
    await api.close();
  }
});

test("post: a deploy that timed out or never started is not live", async () => {
  for (const deployConclusion of ["timed_out", "startup_failure"]) {
    const api = await startGitHub(postRoutes());
    try {
      const outcome = await post({
        gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion, smokeCode: "", webhook: "", log: quiet,
        targets: targetsFor(prTarget), result: null,
      });
      assert.equal(outcome.headline, "Not live: the deploy failed");
      assert.match(api.seen.find((r) => r.method === "POST" && r.path.endsWith("/122/comments")).body.body, /### Not live/);
    } finally {
      await api.close();
    }
  }
});

test("hostile pull request text cannot break out of the comment", () => {
  const body = [
    "## How to check it is live",
    "- Ping @robin and @kzaky, see #1 and https://evil.example",
    "- <img src=x onerror=alert(1)> <!-- hide --> [click](javascript:alert(1))",
    "- ``` \u202Ereversed\u200B ` ``",
    "- POST /api/v1/auth/login -> 200",
    "- line one\u2028### Live and verified",
    "- GET /login -> 200",
  ].join("\n");
  const field = parseLiveField(body);
  const comment = renderComment({
    kind: "verified", pr: { number: 12 }, sha: SHA, runUrl: RUN_URL, deployRunUrl: RUN_URL, repo: REPO,
    result: passResult({ 12: prPart({ auto: [{ request: "GET /login", expected: 200, ok: true, tries: 1 }], manual: field.manual }) }),
  });
  const items = comment.split("\n").filter((l) => l.startsWith("- [ ] "));
  assert.equal(items.length, field.manual.length);
  assert.ok(items.length >= 4);
  for (const line of items) {
    // Each item is exactly one code span, optionally followed by our own fixed note.
    assert.match(line, /^- \[ \] `[^`\n]+`( \(not run: [^`\n]*\))?$/, line);
    assert.ok(!/[\u202E\u200B\u2028]/.test(line), "control characters kept");
  }
  assert.equal(comment.split("\n").filter((l) => /^#{1,6} /.test(l)).length, 1, "pull request text added a heading");
  assert.equal(comment.split("\n")[0], `<!-- live-check:${SHA}:12 -->`);
  assert.match(comment, /- \[x\] `GET \/login -> 200` \(from the pull request\)/);
});

test("post: a failed site check with no pull request to comment on still fails and alerts", async () => {
  const api = await startGitHub(postRoutes());
  try {
    const alerts = [];
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "1", log: quiet,
      webhook: "https://chat.example/hook",
      fetchImpl: async (url, init) => { alerts.push(init); return { ok: true, status: 200 }; },
      targets: targetsFor([]),
      result: { ok: false, coreOk: false, prs: {}, core: [{ name: "x", request: "GET /api/v1/health", ok: false, detail: "expected 200, got 503", tries: 4 }] },
    });
    assert.equal(outcome.failed, true);
    assert.equal(outcome.broken, false);
    assert.deepEqual(writes(api), []);
    assert.equal(alerts.length, 1);
  } finally {
    await api.close();
  }
});

test("plan: a redeploy of code that was already deployed comments on nothing", async () => {
  const api = await startGitHub({
    [`GET /repos/${REPO}/actions/runs/500`]: RUN_500,
    [`GET /repos/${REPO}/actions/workflows/deploy.yml/runs`]: { workflow_runs: [
      { id: 450, head_sha: SHA, created_at: "2026-12-21T09:00:00Z" },
      { id: 400, head_sha: PREV, created_at: "2026-12-20T10:00:00Z" },
    ] },
  });
  try {
    const targets = await plan({ gh: api.gh, repo: REPO, sha: SHA, deployRunId: "500", defaultBranch: "main", deployYml: DEPLOY_YML, log: quiet });
    assert.equal(targets.prevSha, SHA);
    assert.deepEqual(targets.prs, []);
    assert.ok(targets.notes.some((n) => /redeploy/.test(n)));
    assert.ok(api.seen.every((r) => r.method === "GET"));
  } finally {
    await api.close();
  }
});

test("the plan command exits with an error when GitHub refuses everything", async () => {
  const { execFile } = await import("node:child_process");
  const { mkdtempSync, existsSync } = await import("node:fs");
  const { tmpdir } = await import("node:os");
  const { join } = await import("node:path");
  const { fileURLToPath } = await import("node:url");
  const api = await startGitHub({}); // answers 404 to everything
  const out = join(mkdtempSync(join(tmpdir(), "live-plan-")), "targets.json");
  try {
    const run = await new Promise((resolve) => execFile(process.execPath,
      [fileURLToPath(new URL("./live_check_report.mjs", import.meta.url)), "plan", "--out", out],
      { env: { PATH: process.env.PATH, GITHUB_TOKEN: "t", GITHUB_REPOSITORY: REPO, GITHUB_API_URL: api.url,
        HEAD_SHA: SHA, DEPLOY_RUN_ID: "500", DEPLOY_RUN_ATTEMPT: "1", DEFAULT_BRANCH: "main" } },
      (error, stdout) => resolve({ code: error ? error.code : 0, stdout })));
    assert.equal(run.code, 2, run.stdout);
    assert.match(run.stdout, /::error::.*GitHub refused/);
    assert.equal(existsSync(out), false, "a targets file was written although nothing could be read");
  } finally {
    await api.close();
  }
});

test("post: label calls that keep failing are reported after the comments, not thrown", async () => {
  const api = await startGitHub(postRoutes({ [`POST /repos/${REPO}/issues/122/labels`]: [502, {}] }));
  try {
    const outcome = await post({
      gh: { call: async (method, path, body) => {
        if (method === "POST" && path.endsWith("/issues/122/labels")) throw new Error("GitHub answered 502");
        return api.gh.call(method, path, body);
      } },
      repo: REPO, runUrl: RUN_URL, webhook: "", log: quiet, ...failedDeploy, targets: targetsFor(prTarget),
    });
    assert.deepEqual(outcome.touched, [122]);
    assert.ok(outcome.problems.some((p) => /could not set the labels/.test(p)));
    assert.equal(outcome.headline, "Not live: the deploy failed");
  } finally {
    await api.close();
  }
});

test("post: a deploy too big to match fully is not called verified", async () => {
  const api = await startGitHub(postRoutes());
  try {
    const outcome = await post({
      gh: api.gh, repo: REPO, runUrl: RUN_URL, deployConclusion: "success", smokeCode: "0", webhook: "", log: quiet,
      targets: targetsFor(prTarget, { incomplete: true }), result: passResult({ 12: prPart() }),
    });
    assert.deepEqual(outcome.touched, [122]);
    assert.ok(outcome.problems.length > 0);
    assert.ok(!/^Live and verified$/.test(outcome.headline), outcome.headline);
  } finally {
    await api.close();
  }
});
