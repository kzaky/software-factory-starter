#!/usr/bin/env node
// The "Live and verified" check: a read-only smoke test of the running site.
// Runs after every production deploy (.github/workflows/live-check.yml).
// See docs/FACTORY.md, "Step 6: live".
//
// Safety rules. live_check.test.mjs proves them against a stub server:
//   - GET and HEAD only. Never a request body, a login, a cookie or a token.
//   - One host only: the site's own. Redirects are never followed.
//   - Text from a pull request is untrusted. It is only ever parsed, never run.
//     A line is requested only if it is exactly `GET /path -> status` and the
//     path passes safePathProblem() below. Everything else is left for a person.
//
// This file must not talk to GitHub and gets no GitHub token. Posting the
// result is the job of live_check_report.mjs.

import { readFileSync, realpathSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

export const DEFAULT_BASE = "https://app.example.com";
export const LIVE_HEADING = "How to check it is live";
export const MAX_AUTO = 10; // automated lines per pull request
export const MAX_MANUAL = 15; // checklist items per pull request
export const MAX_ITEM_LEN = 200;
const MAX_BODY_CHARS = 70000; // GitHub caps a pull request body at 65536
const MAX_READ_BYTES = 512 * 1024;

// Letters, digits and / _ - . only. No query string, no %, no spaces.
const PATH_RE = /^\/[A-Za-z0-9_\-./]{0,199}$/;
const LINE_RE = /^GET[ \t]+(\S+)[ \t]+->[ \t]+(\d{3})$/;
const METHOD_WORD_RE = /^(GET|HEAD|POST|PUT|PATCH|DELETE|OPTIONS|TRACE|CONNECT)\b/i;
// The only addresses the check may ever request. A path must be one of the
// exact paths, or sit under one of the prefixes. Anything not listed here is
// refused, so a new kind of address is unsafe until someone adds it on purpose.
//   - Pages: static shells built ahead of time. They show no data and do
//     nothing on the server until the browser logs in.
//   - API: read-only GETs that answer 401 without a login, plus the health
//     check. Nothing under /api/v1/auth (except "who am I"), /integrations,
//     /public (client review links opened by a secret token), /cron or /admin.
const ALLOWED_EXACT = ["/", "/login", "/privacy", "/eula", "/api/v1/health", "/api/v1/auth/me"];
const ALLOWED_PREFIXES = [
  "/dashboard",
  "/_next/static",
  ...["contacts", "opportunities", "activities", "proposals", "projects", "deliverables", "tasks",
    "vendors", "procurement", "expenses", "project-templates", "email-templates", "users",
    "settings", "reports", "billing", "client-review"].map((name) => `/api/v1/${name}`),
];
// A second lock on top of the list above: these words mean a sign-in step, a
// webhook or a secret link, wherever they appear.
const BLOCKED_WORDS = [
  "callback", "webhook", "oauth", "integrations", "logout", "token", "unsubscribe",
];

/** Why a path may not be requested, or null if it is safe. */
export function safePathProblem(path) {
  if (typeof path !== "string" || !PATH_RE.test(path)) {
    return "the path may only use letters, digits and / _ - . (no query string)";
  }
  if (path.includes("//")) return "the path has an empty part (//)";
  if (path.split("/").some((part) => part === "." || part === "..")) {
    return "the path has a . or .. part";
  }
  const lower = path.toLowerCase();
  const word = BLOCKED_WORDS.find((w) => lower.includes(w));
  if (word) return `paths containing "${word}" are never requested`;
  const listed = ALLOWED_EXACT.includes(path)
    || ALLOWED_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));
  if (!listed) return "the path is not on the list of addresses the check may request";
  return null;
}

/** One line of untrusted text, made safe to show inside a Markdown code span. */
export function cleanText(text) {
  let out = String(text)
    .replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, " ")
    .replace(/`/g, "'")
    .replace(/\s+/g, " ")
    .trim();
  if (out.length > MAX_ITEM_LEN) out = out.slice(0, MAX_ITEM_LEN - 3) + "...";
  return out;
}

/**
 * Reads the "How to check it is live" section of a pull request description.
 * Returns the lines safe to run (`auto`) and everything else (`manual`), which
 * becomes an unticked checklist for the owner.
 */
export function parseLiveField(body) {
  const result = { found: false, auto: [], manual: [] };
  if (typeof body !== "string" || !body) return result;
  const text = body
    .slice(0, MAX_BODY_CHARS)
    .replace(/\r\n?|[\x0b\x0c\x85\u{2028}\u{2029}]/gu, "\n")
    .replace(/<!--[\s\S]*?-->/g, "");
  const lines = text.split("\n");
  const start = lines.findIndex((l) =>
    /^#{1,6}[ \t]+how to check it is live[ \t]*#*[ \t]*$/i.test(l));
  if (start === -1) return result;
  result.found = true;

  const addManual = (raw, reason) => {
    const clean = cleanText(raw);
    if (!clean) return;
    if (result.manual.length < MAX_MANUAL) result.manual.push({ text: clean, reason });
    else result.truncated = true;
  };

  for (const rawLine of lines.slice(start + 1)) {
    if (/^#{1,6}[ \t]+\S/.test(rawLine)) break; // next section
    let line = rawLine.trim();
    if (!line || /^(```|~~~)/.test(line)) continue;
    line = line.replace(/^(?:[-*+]|\d{1,3}[.)])[ \t]+(?:\[[ xX]\][ \t]+)?/, "").trim();
    const ticks = /^`([^`]*)`$/.exec(line);
    if (ticks) line = ticks[1].trim();
    if (!line || /^(none|n\/a|nothing)\.?$/i.test(line)) continue;

    const m = LINE_RE.exec(line);
    if (m) {
      const [, path, statusText] = m;
      const status = Number(statusText);
      const problem = safePathProblem(path)
        || (status < 200 || status > 499 ? "the status must be between 200 and 499" : null);
      if (problem) {
        addManual(line, `not run: ${problem}`);
      } else if (result.auto.some((a) => a.path === path && a.status === status)) {
        // the same line twice: run it once
      } else if (result.auto.length >= MAX_AUTO) {
        addManual(line, `not run: only the first ${MAX_AUTO} lines are run`);
      } else {
        result.auto.push({ path, status });
      }
    } else if (METHOD_WORD_RE.test(line)) {
      addManual(line, "not run: only lines written exactly as `GET /path -> 200` are run");
    } else {
      addManual(line, null);
    }
  }
  return result;
}

function checkBase(base) {
  const url = new URL(base);
  const local = url.hostname === "127.0.0.1" || url.hostname === "localhost";
  if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) {
    throw new Error("the site address must be https");
  }
  if (url.pathname !== "/" || url.search || url.hash || url.username || url.password) {
    throw new Error("the site address must be a bare origin");
  }
  return url.origin;
}

/**
 * The only place this file makes a web request. Every path goes through the
 * same rules, including the one taken from the site's own login page.
 */
export function makeClient(base, { fetchImpl = fetch, timeoutMs = 15000 } = {}) {
  const origin = checkBase(base);
  const requests = [];
  async function request(method, path, { timeout = timeoutMs } = {}) {
    if (method !== "GET" && method !== "HEAD") {
      throw new Error(`the live check may only send GET or HEAD, not ${method}`);
    }
    const problem = safePathProblem(path);
    if (problem) throw new Error(`refusing ${path}: ${problem}`);
    const url = new URL(origin + path);
    if (url.origin !== origin || url.pathname !== path || url.search || url.hash) {
      throw new Error(`refusing ${path}: it does not stay on ${origin}`);
    }
    const entry = { method, path, status: null };
    requests.push(entry);
    const res = await fetchImpl(url, {
      method,
      redirect: "manual",
      headers: { "user-agent": "factory-live-check", accept: "*/*" },
      signal: AbortSignal.timeout(timeout),
    });
    entry.status = res.status;
    let body = "";
    if (method === "GET") {
      body = (await res.text()).slice(0, MAX_READ_BYTES);
    } else if (res.body) {
      await res.body.cancel().catch(() => {});
    }
    return {
      status: res.status,
      type: res.headers.get("content-type") || "",
      location: res.headers.get("location") || "",
      body,
    };
  }
  return { origin, request, requests };
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Each check returns null when it passes, or one plain line saying what is wrong.
const expectStatus = (want) => (r) => (r.status === want ? null : `expected ${want}, got ${r.status}`);

function coreChecks(origin) {
  return [
    {
      name: "The health check answers and the database is reachable",
      method: "GET", path: "/api/v1/health",
      verdict(r) {
        if (r.status !== 200) return `expected 200, got ${r.status}`;
        let json;
        try { json = JSON.parse(r.body); } catch { return "the answer was not JSON"; }
        if (json?.status !== "healthy") return "the app does not report itself healthy";
        if (json?.database !== "ok") return "the app does not report the database as ok";
        return null;
      },
    },
    {
      name: "The front page answers",
      method: "HEAD", path: "/",
      verdict: expectStatus(200),
    },
    {
      name: "The login page loads",
      method: "GET", path: "/login",
      verdict(r, ctx) {
        if (r.status !== 200) return `expected 200, got ${r.status}`;
        if (!/text\/html/i.test(r.type) || !/<html/i.test(r.body)) return "the answer was not a web page";
        const assets = r.body.match(/\/_next\/static\/[A-Za-z0-9_\-./]+\.(?:js|css)/g) || [];
        ctx.asset = assets.find((a) => !safePathProblem(a)) || null;
        return null;
      },
    },
    {
      name: "A script or style file the login page needs loads",
      method: "GET",
      path: (ctx) => ctx.asset,
      missing: "the login page did not load, or it lists no script or style file",
      verdict: expectStatus(200),
    },
    {
      name: "The dashboard page answers a signed-out visitor without an error",
      method: "GET", path: "/dashboard",
      // Today the page shell loads and the browser sends a signed-out visitor
      // to login. A redirect to login or a 401/403 is just as good.
      verdict(r) {
        if (r.status === 200 && /text\/html/i.test(r.type)) return null;
        if (r.status === 401 || r.status === 403) return null;
        if ([301, 302, 303, 307, 308].includes(r.status)) {
          let to;
          try { to = new URL(r.location, origin); } catch { return "it redirects to an unreadable address"; }
          return to.origin === origin && to.pathname.startsWith("/login")
            ? null : "it redirects somewhere other than the login page";
        }
        return `expected the page, a redirect to login or 401, got ${r.status}`;
      },
    },
    {
      name: "The account API refuses a request with no login",
      method: "GET", path: "/api/v1/auth/me",
      verdict: (r) => (r.status === 401 ? null : `expected 401, got ${r.status}`),
    },
    {
      name: "The deals API refuses a request with no login",
      method: "GET", path: "/api/v1/opportunities/",
      verdict(r) {
        if (r.status === 401) return null;
        if (r.status === 200) return "it answered 200 with no login: data may be exposed";
        return `expected 401, got ${r.status}`;
      },
    },
  ];
}

/**
 * Runs the fixed checks, then each pull request's safe lines.
 * `prs` is a list of { number, body }.
 */
export async function runLiveCheck({
  base = DEFAULT_BASE, prs = [], fetchImpl, attempts = 4, retryMs = 10000,
  timeoutMs = 15000, budgetMs = 2 * 60 * 1000, prBudgetMs = 20 * 1000, prTimeoutMs = 8000,
} = {}) {
  const client = makeClient(base, { fetchImpl, timeoutMs });
  // The fixed checks share one time budget. Each pull request then gets its
  // own, so slow or wrong lines in one cannot use up another's time.
  // Worst case: 2 min + 15 s, then 10 pull requests x (20 s + 8 s): under 7 min.
  const coreDeadline = Date.now() + budgetMs;
  const startedAt = new Date().toISOString();

  // Tries a few times, because right after a deploy an old copy of the app can
  // still be finishing behind the load balancer.
  async function attempt(method, path, verdict, deadline, timeout) {
    let detail = "not tried: the check ran out of time";
    let tries = 0;
    // Out of time: stop here, so the result is still written and the comment
    // can name what failed instead of the whole step being cut off.
    if (Date.now() > deadline) return { ok: false, detail, tries };
    while (tries < attempts) {
      tries += 1;
      try {
        detail = verdict(await client.request(method, path, { timeout }));
      } catch (err) {
        detail = err?.name === "TimeoutError" ? "no answer in time" : `request failed (${cleanText(err?.message || err)})`;
      }
      if (detail === null) return { ok: true, detail: null, tries };
      if (tries >= attempts || Date.now() + retryMs > deadline) break;
      await sleep(retryMs);
    }
    return { ok: false, detail, tries };
  }

  const ctx = {};
  const core = [];
  for (const check of coreChecks(client.origin)) {
    const path = typeof check.path === "function" ? check.path(ctx) : check.path;
    if (!path) {
      core.push({ name: check.name, request: null, ok: false, detail: check.missing, tries: 0 });
      continue;
    }
    const outcome = await attempt(check.method, path, (r) => check.verdict(r, ctx), coreDeadline, timeoutMs);
    core.push({ name: check.name, request: `${check.method} ${path}`, ...outcome });
  }

  const perPr = {};
  for (const pr of prs) {
    const field = parseLiveField(pr.body);
    const auto = [];
    const prDeadline = Date.now() + prBudgetMs;
    for (const line of field.auto) {
      const outcome = await attempt("GET", line.path, expectStatus(line.status), prDeadline, prTimeoutMs);
      auto.push({ request: `GET ${line.path}`, expected: line.status, ...outcome });
    }
    perPr[String(pr.number)] = {
      fieldFound: field.found,
      truncated: Boolean(field.truncated),
      auto,
      manual: field.manual,
      ok: auto.every((a) => a.ok),
    };
  }

  const coreOk = core.every((c) => c.ok);
  return {
    base: client.origin,
    startedAt,
    finishedAt: new Date().toISOString(),
    coreOk,
    ok: coreOk && Object.values(perPr).every((p) => p.ok),
    core,
    prs: perPr,
    requests: client.requests,
  };
}

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i];
    if (!["--targets", "--body-file", "--out"].includes(key) || argv[i + 1] === undefined) {
      throw new Error("usage: live_check.mjs [--targets targets.json | --body-file body.md] [--out result.json]");
    }
    args[key.slice(2)] = argv[i + 1];
  }
  return args;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  let prs = [];
  if (args.targets) {
    const targets = JSON.parse(readFileSync(args.targets, "utf8"));
    prs = (targets.prs || [])
      .filter((p) => Number.isInteger(p.number) && !p.docsOnly)
      .map((p) => ({ number: p.number, body: typeof p.body === "string" ? p.body : "" }));
  } else if (args["body-file"]) {
    prs = [{ number: 0, body: readFileSync(args["body-file"], "utf8") }];
  }
  const num = (name, fallback) => {
    const n = Number(process.env[name]);
    return Number.isFinite(n) && n >= 0 && process.env[name] !== undefined && process.env[name] !== "" ? n : fallback;
  };
  const result = await runLiveCheck({
    base: process.env.LIVE_CHECK_BASE_URL || DEFAULT_BASE,
    prs,
    attempts: Math.max(1, Math.min(6, num("LIVE_CHECK_ATTEMPTS", 4))),
    retryMs: Math.min(30000, num("LIVE_CHECK_RETRY_MS", 10000)),
  });
  if (args.out) writeFileSync(args.out, JSON.stringify(result, null, 2));

  console.log(`Live check of ${result.base} (GET and HEAD only, not logged in)`);
  for (const c of result.core) {
    console.log(`  ${c.ok ? "PASS" : "FAIL"}  ${c.name}${c.request ? ` [${c.request}]` : ""}${c.ok ? "" : `: ${c.detail}`}${c.tries > 1 ? ` (${c.tries} tries)` : ""}`);
  }
  for (const [number, pr] of Object.entries(result.prs)) {
    const label = number === "0" ? "the description given" : `pull request #${number}`;
    for (const a of pr.auto) {
      console.log(`  ${a.ok ? "PASS" : "FAIL"}  ${a.request} -> ${a.expected} (from ${label})${a.ok ? "" : `: ${a.detail}`}`);
    }
    for (const m of pr.manual) {
      console.log(`  HAND  ${JSON.stringify(m.text)}${m.reason ? ` (${m.reason})` : ""} (from ${label})`);
    }
  }
  console.log(`Requests sent: ${result.requests.map((r) => `${r.method} ${r.path} ${r.status ?? "no answer"}`).join("; ")}`);
  console.log(result.ok ? "RESULT: passed" : "RESULT: FAILED");
  return result.ok ? 0 : 1;
}

const isMain = (() => {
  try { return realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url)); }
  catch { return false; }
})();
if (isMain) {
  main().then(
    (code) => { process.exitCode = code; },
    (err) => { console.error(`live check could not run: ${err?.message || err}`); process.exitCode = 2; },
  );
}
