#!/usr/bin/env node
// Claude Code PreToolUse guard for the app.
//
// Runs before every Bash command and file edit Claude makes in this repo.
//   - Hard-blocks actions that could break production, lose work, or leak secrets
//     (exit 2 — Claude sees the reason and must take another path).
//   - Asks for confirmation before editing high-risk areas (migrations,
//     integrations, OldBook sync, auth, CI/infra).
//
// Admin bypass: The owner sets `export FACTORY_ADMIN=1` in his shell profile.

import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// Fail closed (issue #114). If this script itself breaks (bad input, a bug in
// a rule), refuse the action instead of letting it through: a crash would
// otherwise exit 1, which Claude Code treats as "allowed". The owner's own
// session (FACTORY_ADMIN=1) gets a warning and goes ahead.
const crashed = (err) => {
  const what = err && err.message ? err.message : String(err);
  if (process.env.FACTORY_ADMIN === "1") {
    process.stderr.write(`WARNING: the factory guard crashed (${what}). Allowed because FACTORY_ADMIN=1. Fix .claude/hooks/guard.mjs.\n`);
    process.exit(0);
  }
  process.stderr.write(`BLOCKED by factory guardrails: the guard itself crashed (${what}), so this action was refused to be safe. Stop and tell the owner; do not try another way.\n`);
  process.exit(2);
};
process.on("uncaughtException", crashed);
process.on("unhandledRejection", crashed);

// Read the input first, so a crash here is reported to the owner too.
const input = JSON.parse(readFileSync(0, "utf8"));

if (process.env.FACTORY_ADMIN === "1") process.exit(0);
const tool = input.tool_name;
const args = input.tool_input || {};

const block = (why) => {
  process.stderr.write(`BLOCKED by factory guardrails: ${why}\n`);
  process.exit(2);
};

const ask = (why) => {
  process.stdout.write(JSON.stringify({
    hookSpecificOutput: {
      hookEventName: "PreToolUse",
      permissionDecision: "ask",
      permissionDecisionReason: why,
    },
  }));
  process.exit(0);
};

const currentBranch = () => {
  try {
    return execSync("git rev-parse --abbrev-ref HEAD", { cwd: input.cwd, encoding: "utf8" }).trim();
  } catch {
    return "";
  }
};

// ─── Shell commands ──────────────────────────────────────────────────────────
if (tool === "Bash") {
  const cmd = args.command || "";
  const has = (re) => re.test(cmd);

  // Production infrastructure only changes through GitHub (PR → merge → deploy).
  if (has(/(^|[\s;&|(])aws\s/)) block("AWS commands are off-limits. Production only changes by merging a PR on GitHub, which deploys automatically.");
  if (has(/\bmake\s+(deploy|push|build|rollback|ecr-login)\b/)) block("Manual deploys bypass tests and auto-rollback. Ship through a PR instead (/ship).");
  if (has(/\bgh\s+(workflow\s+run|secret|variable|repo\s+(edit|delete|rename)|ruleset)\b/)) block("Changing GitHub settings, secrets, or triggering workflows is admin-only.");
  if (has(/\bgh\s+pr\s+merge\b/)) block("Merging deploys to the live site, so a human does it: open the PR on GitHub, wait for green checks, then click Merge.");
  if (has(/\bgh\s+api\b.*(-X|--method)\s*(POST|PUT|PATCH|DELETE)/i)) block("Write calls to the GitHub API are admin-only.");

  // Git: work on branches, never rewrite or discard history.
  if (has(/\bgit\s+push\b/)) {
    if (has(/\s(--force|-f\b|--force-with-lease|--delete|-d\b)/) || has(/\s\+\S/)) block("Force-pushing or deleting remote branches can erase work.");
    if (has(/\bmain\b/) || currentBranch() === "main") block("Never push to main directly. Work on a branch and open a PR (/ship).");
  }
  if (has(/\bgit\s+(commit|merge|rebase|cherry-pick)\b/) && currentBranch() === "main") block("You're on main. Start a branch first (/start).");
  if (has(/\bgit\s+(reset\s+--hard|clean\s+-\S*f|checkout\s+(--\s+)?\.\s*$|restore\s+\.\s*$|branch\s+-D|stash\s+(drop|clear))/)) block("This would permanently throw away changes. Ask the owner if you really need it.");

  // Local data & secrets.
  if (has(/\balembic\s+(downgrade|stamp)\b/)) block("Rolling back database migrations is admin-only.");
  if (has(/\bdocker(-|\s+)compose\s+down\b.*(\s-v\b|--volumes)/) || has(/\bdocker\s+(volume\s+(rm|prune)|system\s+prune)/)) block("This deletes the local database. Use `docker compose down` (no -v) to just stop things.");
  if (has(/\b(DROP|TRUNCATE)\s+(TABLE|DATABASE|SCHEMA)\b/i) || has(/\bDELETE\s+FROM\b/i)) block("Destructive SQL is admin-only.");
  if (has(/\brm\s+-\S*r\S*\s+(\/|~|\$HOME|\.\.?(\/)?(\s|$)|\*)/)) block("Recursive delete of a top-level folder.");
  // Secret files. Code that mentions process.env.X is not one, so that text is
  // taken out first; os.environ never looks like a file name.
  const secretMsg = "Secret files (.env) stay private. Use .env.example to see which settings exist. If this was a commit message or PR text that only names the file, write \"env file\" instead, or put the text in a file and use `git commit -F <file>` or `gh pr create --body-file <file>`.";
  const envCmd = cmd.replace(/\bprocess\.env\b/g, "process_env");
  // Rules 1 and 2 judge the whole command, messages included. A commit message
  // or PR body that names an env file is refused, in a few more forms than on
  // main: `.env` in backticks, `.env,` and `.env:` count too, because inside
  // double quotes backticks really do run a command. That is on
  // purpose (issue #166, item 1 dropped): every way of taking messages out was
  // bypassed in review. Write "env file" instead, or use `git commit -F <file>`
  // and `gh pr create --body-file <file>`.
  const judged = envCmd;
  // 1. The rule main has always had, unchanged, so nothing it refused is let through.
  if (/(cat|less|more|head|tail|bat|grep|sed|awk|cp|scp|curl)\b[^|;&]*\.env(\.local|\.production)?(["'\s]|$)/.test(judged)) block(secretMsg);
  // 2. Any command at all that names an env file, however it is handed over:
  //    "< .env", "curl -d @.env", "curl -T.env", "docker cp app:.env", "--env-file=.env",
  //    "cat .env>x", "cat .env*", "cat .env.*", "cat .env{,.prod}",
  //    "docker run -v .env:/app/.env" (issue #166).
  //    Any ending but .example counts (.env.prod, .env.production.local).
  if (/(?:^|[\s'"=(/@<>:\x60]|\s-[A-Za-z]+)\.env(?:\.(?!example\b)[A-Za-z0-9_.-]+)?(?=["'\s);|&<>*?[:,\x60{]|\.[*?[{]|$)/.test(judged)) block(secretMsg);
  if (has(/\bnpm\s+publish\b/)) block("Publishing packages is not part of this project.");

  // Writing a protected file through the shell instead of the edit tools. A
  // build once did exactly this after its direct edit was refused (issue #114).
  // This is a best effort, not a wall: a shell has too many ways to write a
  // file to catch them all. The pull request's own check
  // (.github/scripts/sensitive_files_check.sh) is the one that cannot be
  // talked round.
  const approvedBuildSh = process.env.FACTORY_APPROVED_BUILD === "1" && process.env.GITHUB_ACTIONS === "true";
  const B = String.raw`(?:^|[\s'"=(/>])`;     // what may come just before a path (">" for ">CLAUDE.md")
  const E = String.raw`(?:/|(?=[\s'";)])|$)`;  // a folder named with or without its slash
  const targets = {
    // The guard itself and the factory's instructions: CLAUDE.md, AGENTS.md,
    // the skills, the role briefs (factory/roles/) and their pointers
    // (.claude/agents/). Not .github/factory/, which is the pipeline below.
    guard: new RegExp(B + String.raw`(?:\.claude(?:/?(?=[\s'";)]|$)|/hooks` + E + String.raw`|/skills` + E + String.raw`|/agents` + E
      + String.raw`|/settings(?:\.local)?\.json)|(?:CLAUDE|AGENTS)\.md(?=[\s'";)]|$)|(?<!\.github/)factory(?:/?(?=[\s'";)]|$)|/roles` + E + String.raw`))`),
    secret: new RegExp(B + String.raw`\.env(?:\.(?!example\b)[A-Za-z0-9_.-]+)?(?=[\s'";)]|$)`),
    pipeline: new RegExp(B + String.raw`(?:\.github` + E + String.raw`|Dockerfile|docker-compose|docker-entrypoint|Makefile|bootstrap_db\.py|test_no_automated_client_send\.py)`),
    sensitive: new RegExp(B + String.raw`(?:alembic(?:/versions)?` + E + String.raw`|app/services/(?:integrations|migration|automation)` + E
      + String.raw`|app/services/scheduler|app/core/(?:deps|rbac|security|config)|app/models` + E + String.raw`|requirements\.txt|package(?:-lock)?\.json)`),
  };
  const WRITERS = new Set(["tee", "cp", "mv", "rm", "install", "ln", "truncate", "dd", "touch", "rsync", "unlink", "shred", "sponge", "ed", "ex", "vi", "vim", "nano"]);
  const LAST_ONLY = new Set(["cp", "rsync", "install", "ln"]); // these write only their last argument
  const WRAPPERS = new Set(["sudo", "env", "time", "command", "nohup", "exec", "builtin", "do", "then", "else", "!", "{", "(", "timeout"]);
  const ANY = /[\s\S]/;
  const base = (w) => w.replace(/^\\/, "").replace(/^.*\//, "");
  // Does this one command (no ; && || | inside) write to a path the pattern names?
  const segmentWrites = (seg, re) => {
    if (!re.test(seg)) return false;
    // A redirect into it: > file, >> file. (Not 2>&1, not /dev/null.)
    const redirects = (seg.match(/>{1,2}\s*["']?[^\s"'|;&<>]+/g) || [])
      .map((r) => r.replace(/^>{1,2}\s*["']?/, ""))
      .filter((r) => r && !r.startsWith("&") && !r.startsWith("/dev/"));
    if (redirects.some((r) => re.test(" " + r))) return true;
    // Words of the command, without redirects, comments or cache folders.
    let words = seg.trim().split(/\s+/);
    const hash = words.findIndex((w) => w.startsWith("#"));
    if (hash >= 0) words = words.slice(0, hash);
    words = words.filter((w) => !/^\d*>/.test(w) && !/__pycache__|\.pyc$/.test(w));
    let i = 0;
    while (i < words.length && (/^[A-Za-z_][A-Za-z0-9_]*=/.test(words[i]) || WRAPPERS.has(words[i]) || (i > 0 && words[i - 1] === "timeout"))) i++;
    const inPlace = (w) => /^-[A-Za-z]*i/.test(w) || w.startsWith("--in-place");
    const isWriter = (name, args) => {
      if (!args.some((a) => re.test(" " + a))) return false; // the path must be one of its own arguments
      if (WRITERS.has(name)) return !LAST_ONLY.has(name) || re.test(" " + (args[args.length - 1] || ""));
      if (name === "sed" || name === "perl" || name === "ruby") return args.some(inPlace);
      if (name === "awk" || name === "gawk") return args.includes("inplace");
      if (name === "curl" || name === "wget") return args.some((a) => /^(-o|-O|--output|--output-document)/.test(a));
      if (name === "git") {
        const sub = args.find((a) => !a.startsWith("-")) || "";
        if (sub === "restore") return !args.includes("--staged") || args.includes("--worktree");
        return /^(checkout|rm|mv)$/.test(sub);
      }
      return false;
    };
    const first = base(words[i] || "");
    const rest = words.slice(i + 1);
    if (isWriter(first, rest)) return true;
    // find … -exec <writer>, xargs <writer>
    if (first === "find" || first === "xargs") {
      return rest.some((w, k) => isWriter(base(w), [...rest.slice(0, k), ...rest.slice(k + 1)]));
    }
    return false;
  };
  // Here-document bodies are text (a commit message, a file's contents), not
  // commands: keep the line that starts one, drop the body.
  const noBodies = cmd.replace(/(<<-?\s*["']?(\w+)["']?[^\n]*)\n[\s\S]*?\n[ \t]*\2(?=\s|$)/g, "$1");
  // Inside quotes, ; | & > are text, not shell. ">|" is a redirect, not a pipe.
  const masked = noBodies.replace(/>\|/g, ">").replace(/'[^']*'|"(?:[^"\\]|\\.)*"/g, (q) => q.replace(/[;|&>]/g, "_"));
  const segments = masked.split(/\n|;|&&|\|\||\|/);
  // Code run inline (python -c, node -e, bash -c, eval, a here-document fed to
  // an interpreter) cannot be read reliably. It counts as a write when it both
  // names the path and contains something that writes.
  const inlineCode = /\b(python[0-9.]*|node|ruby|perl|php|bash|sh|zsh|eval)\b[^\n|;&]*(\s-[A-Za-z]*[ce]\b|<<|\beval\b)|\beval\s/.test(cmd);
  const writeHint = /write|unlink|remove|rename|shutil|truncate|\bopen\([^)]*,\s*["'][wax]|sed\s+-[A-Za-z]*i|\b(tee|cp|mv|rm)\b/.test(cmd);
  // "cd <protected folder>" followed by any write: the write names no path.
  const cdInto = (re) => segments.some((seg) => /^\s*(cd|pushd)\s/.test(seg) && re.test(seg));
  // "for f in <protected files>; do <write> $f": the write names only the variable.
  const loopOver = (re) => segments.some((seg) => /^\s*for\s/.test(seg) && re.test(seg));
  const anyWrite = segments.some((seg) => segmentWrites(seg, ANY));
  const writesTo = (re) => {
    if (!re.test(cmd)) return false;
    if (inlineCode && writeHint) return true;
    if ((cdInto(re) || loopOver(re)) && anyWrite) return true;
    return segments.some((seg) => segmentWrites(seg, re));
  };
  if (writesTo(targets.guard)) block("The guardrails and the factory's instructions (CLAUDE.md, AGENTS.md, skills, role briefs) are admin-only, whichever way the file is written.");
  if (writesTo(targets.secret)) block("Secret files (.env) are managed by the owner.");
  if (writesTo(targets.pipeline)) ask("⚠️ This shell command would change the deploy pipeline, how the app is built and started in production, or the test that stops automation from reaching clients. Only approve if the owner agreed to this change.");
  if (!approvedBuildSh) {
    const why = "If the guard refused an edit, do not make the change another way: stop and say so. Only approve if the owner agreed to this change.";
    if (writesTo(targets.sensitive)) ask("⚠️ This shell command would change a high-risk file (database changes, integrations, OldBook sync, background jobs, permissions, models or dependencies). " + why);
    // A patch names its files inside the patch, not on the command line.
    if (segments.some((seg) => /^\s*(git\s+(apply|am)\b|patch\s)/.test(seg))) ask("⚠️ A patch can change any file, including high-risk ones. " + why);
    // These create or change a high-risk file without naming it.
    if (segments.some((seg) => /^\s*(\S+=\S*\s+)*alembic\s+revision\b/.test(seg))) ask("⚠️ This creates a database migration. " + why);
  }
}

// ─── File edits ──────────────────────────────────────────────────────────────
if (["Edit", "Write", "MultiEdit", "NotebookEdit"].includes(tool)) {
  // Judge the full path: a relative one ("backend/alembic/x.py") would
  // otherwise slip past every rule below, which all look for "/folder/".
  const given = args.file_path || args.notebook_path || "";
  const path = (given ? resolve(input.cwd || process.cwd(), given) : "").replace(/\\/g, "/");

  if (/(^|\/)\.env(\.[^/]*)?$/.test(path) && !/\.env\.example$/.test(path)) block("Secret files (.env) are managed by the owner.");
  if (/\/\.claude\/(hooks\/|skills\/|settings(\.local)?\.json$)/.test(path)) block("The guardrails themselves are admin-only.");
  if (/\/CLAUDE\.md$/.test(path)) block("CLAUDE.md holds the rules every session and build follows. Only the owner changes it.");
  if (/\/AGENTS\.md$/.test(path)) block("AGENTS.md holds the rules every agent, session and build follows. Only the owner changes it.");
  if (/\/\.claude\/agents\//.test(path) || /(?<!\/\.github)\/factory\/roles\//.test(path)) block("The role briefs (factory/roles/, with their pointers in .claude/agents/) are the factory's instructions. Only the owner changes them.");

  const sensitive = [
    [/\/backend\/alembic\//, "database migrations (changes the live database structure on deploy)"],
    [/\/backend\/app\/services\/integrations\//, "an integration (Mail sync, PayDesk, SignPad, SlotBook, OldBook…) that touches real client data or money"],
    [/\/backend\/app\/services\/migration\//, "OldBook sync (a past bug here corrupted records in OldBook)"],
    [/\/backend\/app\/services\/(scheduler|automation\/)/, "background jobs and automations (they send emails/alerts on their own)"],
    [/\/backend\/app\/core\/(deps|rbac|security|config)/, "login, permissions, or core config"],
    [/\/backend\/app\/models\//, "database models (usually needs a migration)"],
    [/\/\.github\//, "the deploy pipeline"],
    [/(Dockerfile|docker-compose|docker-entrypoint|Makefile|\/backend\/scripts\/bootstrap_db\.py$)/, "how the app is built and started in production (bootstrap_db.py migrates the live database on every start)"],
    [/\/backend\/tests\/test_no_automated_client_send\.py$/, "the test that proves no rule or scheduled job can reach a client"],
    [/(requirements\.txt|package(-lock)?\.json$)/, "dependencies"],
  ];
  // A factory build that the owner started himself (his "go", his `ready` label,
  // or his own run from the Actions tab) has nobody to ask, so it may edit the
  // high-risk areas above. factory-build.yml sets this, and only for him.
  // Everything blocked earlier in this file stays blocked. The deploy pipeline
  // (.github/) and the files that build and start the app in production still
  // ask, which stops an unattended run. Only counts on GitHub Actions.
  const approvedBuild = process.env.FACTORY_APPROVED_BUILD === "1" && process.env.GITHUB_ACTIONS === "true";
  const stillAsks = /\/\.github\/|Dockerfile|docker-compose|docker-entrypoint|Makefile|\/backend\/scripts\/bootstrap_db\.py$|\/backend\/tests\/test_no_automated_client_send\.py$/;
  for (const [re, what] of sensitive) {
    if (re.test(path)) {
      if (approvedBuild && !stillAsks.test(path)) continue;
      ask(`⚠️ High-risk area: ${what}. File: ${path}. Only approve if the owner agreed to this change — he'll be asked to review the PR.`);
    }
  }
}

process.exit(0);
