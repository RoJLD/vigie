// What the page shows: the readings the collectors left as JSON files (tower.json, coverage.json, release_train.json,
// runners.json, security.json, ops.json), cut down to what a screen needs. The app never calls a code host itself and
// never writes a reading: the collectors do, on their own schedule. A reading that is missing is said, not guessed.
import { existsSync, readFileSync } from "node:fs";
import { basename, dirname, isAbsolute, join } from "node:path";

type Json = Record<string, unknown>;
type Rows = Json[];

export const CATEGORIES: [string, string][] = [
  ["hold", "Attend un geste"],
  ["draft", "Brouillon"],
  ["conflict", "En conflit"],
  ["stacked", "Empilée sur une autre PR"],
  ["ci_red", "CI rouge"],
  ["ci_run", "CI en cours"],
  ["ordered", "Prête, à passer dans l'ordre"],
  ["free", "Prête, voie libre"],
  ["branch", "Branche poussée sans PR"],
];

export const FILES = ["tower", "coverage", "release_train", "runners", "security", "ops", "sessions", "dependencies", "engine", "tokens", "inventory", "machine", "departures"] as const;

// Where the readings are: VIGIE_READINGS, else "readings" in data/vigie.json (this machine's setting, out of git),
// else data/readings in the app's folder.
export function readingsDir(root: string, env: NodeJS.ProcessEnv = process.env): string {
  const fromEnv = (env.VIGIE_READINGS ?? "").trim();
  if (fromEnv) return fromEnv;
  const local = load(join(root, "data", "vigie.json"));
  const set = local && typeof local.readings === "string" ? local.readings.trim() : "";
  if (set) return isAbsolute(set) ? set : join(root, set);
  return join(root, "data", "readings");
}

export function load(path: string): Json | null {
  if (!existsSync(path)) return null;
  try {
    const value: unknown = JSON.parse(readFileSync(path, "utf8"));
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Json) : null;
  } catch {
    return null; // a file half written by a collector: the next read has it whole
  }
}

const rows = (value: unknown): Rows => (Array.isArray(value) ? (value.filter((x) => x && typeof x === "object") as Rows) : []);
const pick = (from: Json, keys: string[]): Json => Object.fromEntries(keys.map((k) => [k, from[k] ?? null]));

function coverage(c: Json | null): Json | null {
  if (!c) return null;
  return { at: c.at, kinds: c.kinds, verdicts: c.verdicts, repos: rows(c.repos).map((r) => pick(r, ["repo", "url", "verdict", "why", "kinds"])) };
}

function train(t: Json | null): Json | null {
  if (!t) return null;
  const untagged = Array.isArray(t.untagged) ? t.untagged.length : Number(t.untagged ?? 0);
  return {
    at: t.at,
    states: t.states,
    untagged,
    pins: rows(t.pins).map((p) => pick(p, ["name", "pinned", "latest", "behind", "state"])),
    wagons: rows(t.wagons).map((w) => pick(w, ["repo", "url", "state", "why", "tag", "tag_age", "ahead", "held_prs", "signature"])),
  };
}

function runners(r: Json | null): Json | null {
  if (!r) return null;
  const figures = ["jobs", "minutes", "wait_median", "wait_p90"];
  return {
    at: r.at,
    days: r.days,
    total: r.total,
    refused: r.refused,
    unread: rows(r.unread),
    pools: rows(r.pools).map((p) => pick(p, ["name", "kind", "online", "busy_now", "short", ...figures])),
    repos: rows(r.repos).slice(0, 8).map((p) => pick(p, ["repo", "refused", ...figures])),
    heaviest: rows(r.heaviest).slice(0, 6),
  };
}

// States and reasons only: the list of sensitive paths stays in security.json, on the machine that made it.
function security(s: Json | null): Json | null {
  if (!s) return null;
  return {
    at: s.at,
    checks: s.checks,
    verdicts: s.verdicts,
    matrix_error: s.matrix_error ?? null,
    matrix: rows(s.matrix).map((m) => ({
      ...pick(m, ["control", "text", "priority", "declared", "measured", "reading"]),
      absent_n: Array.isArray(m.absent_in) ? m.absent_in.length : 0,
    })),
    repos: rows(s.repos).map((r) => ({
      ...pick(r, ["repo", "url", "verdict", "alerts", "gaps"]),
      cells: Object.fromEntries(
        Object.entries((r.cells ?? {}) as Record<string, Json>).map(([check, cell]) => [check, { state: cell.state ?? "unknown", why: cell.why ?? "" }]),
      ),
    })),
  };
}

// An alert's message is raw engine text: the page takes its level, its subject and its age.
function ops(o: Json | null): Json | null {
  if (!o) return null;
  return {
    at: o.at,
    machine: o.machine ?? null,
    areas: o.areas,
    states: o.states,
    counts: o.counts,
    cluster: o.cluster ?? null,
    nodes: rows(o.nodes).map((n) => pick(n, ["name", "ready", "schedulable", "cpu_pct", "mem_pct"])),
    lines: rows(o.lines)
      .filter((l) => l.area !== "alerts" || l.kind === "cluster_policy")
      .map((l) => pick(l, ["area", "kind", "name", "state", "why"])),
    alerts: rows(o.worst_alerts).map((a) => pick(a, ["project", "level", "subject", "since_days"])),
  };
}

// Titles of sessions as the collector cut them; a session's ids are left out. Of what waits on the owner, the counts
// alone: the Console lists it (waiting.ts).
function sessions(s: Json | null): Json | null {
  if (!s) return null;
  const queue = s.queue && typeof s.queue === "object" ? (s.queue as Json) : null;
  return {
    at: s.at,
    states: s.states,
    settings: s.settings ?? {},
    errors: Array.isArray(s.errors) ? s.errors : [],
    counts: s.counts ?? {},
    sessions: s.sessions === null ? null : rows(s.sessions).map((x) => pick(x, ["title", "role", "parent", "state", "quiet_min", "live", "ctx_pct", "blocked", "items", "prs", "repos"])),
    repos: rows(s.repos).map((r) => pick(r, ["repo", "sessions", "n", "prs", "over"])),
    shared: rows(s.shared).map((r) => pick(r, ["kind", "what", "sessions"])),
    queue: queue && pick(queue, ["total", "refusals"]),
    lots: lots(s.lots),
  };
}

// The lots of each repository against their ceiling, as the collector cut them: the page draws the counts, so the
// numbers of the pull requests stop here. A reading written before the lots has none: `unset`, and nothing is drawn.
function lots(l: unknown): Json {
  const doc = l && typeof l === "object" && !Array.isArray(l) ? (l as Json) : null;
  const state = doc && (doc.state === "read" || doc.state === "unread") ? doc.state : "unset";
  return {
    state,
    repos: state === "read" && doc
      ? rows(doc.repos).map((r) => ({ ...pick(r, ["repo", "read", "over"]), rows: rows(r.rows).map((x) => pick(x, ["name", "cap", "cap_state", "lots", "over"])) }))
      : [],
  };
}

// The deposited secrets by name, and the accesses' ends: no value exists in the reading, and only these fields go on.
function tokens(t: Json | null): Json | null {
  if (!t) return null;
  return {
    ...pick(t, ["at", "states", "counts", "soon_days", "accesses_set"]),
    secrets: rows(t.secrets).map((s) => ({
      ...pick(s, ["repo", "url", "environment", "name", "set_at", "state", "why", "access", "ends", "days", "renew"]),
      try: s.try && typeof s.try === "object" ? pick(s.try as Json, ["at", "workflow", "url", "refused", "conclusion"]) : null,
    })),
    accesses: rows(t.accesses).map((a) => pick(a, ["id", "service", "machine", "ends", "days", "state", "renew", "deposits"])),
    unread: rows(t.unread).map((u) => pick(u, ["what", "why"])),
    errors: Array.isArray(t.errors) ? t.errors.map(String) : [],
  };
}

// Names of projects and of the commands that change, nothing of a checkout's path.
const dependencies = (d: Json | null): Json | null =>
  d && {
    ...pick(d, ["at", "kinds", "states", "counts"]),
    release: d.release && typeof d.release === "object" ? pick(d.release as Json, ["provider", "range", "files", "consumers"]) : null,
    unread: Array.isArray(d.unread) ? d.unread.map(String) : [],
    nodes: rows(d.nodes).map((n) => pick(n, ["id", "label", "needs", "feeds", "held"])),
    links: rows(d.links).map((l) => pick(l, ["from", "to", "kind", "state", "detail", "source", "at", "weight"])),
  };

// What should run and whether it does (vigie.inventory/v1). Names of units and machines, never an address: the
// collector prints none, and only the fields a row shows are kept.
// A unit's place among its repository's versions: the newest version the publications reading holds for the repository
// the unit names (`source`, a hub's reading gives it), and the version whose commit is the one that runs. Only plain
// version tags count (v1.2.0): a product's own family (kit-v1.2.0) is not the version of every unit of its repository.
// `running`: a tag, null when the commit that runs is no version, absent when the reading does not say which commit runs.
const PLAIN_VERSION = /^v?\d+\.\d+\.\d+$/;
const MIN_COMMIT = 7;
function unitVersion(u: Json, byRepo: Map<string, Json[]>): Json | null {
  const versions = typeof u.source === "string" ? byRepo.get(u.source.toLowerCase()) : undefined;
  if (!versions || !versions.length) return null;
  const run = u.running && typeof u.running === "object" ? (u.running as Json) : {};
  const revision = typeof run.revision === "string" && run.revision ? run.revision : null;
  // A units reading may cut the commit short (a hub's writes ten characters), the publications reading writes it whole:
  // the same commit when one begins with the other. Under MIN_COMMIT characters nothing is said, two commits could match.
  const known = revision && /^[0-9a-f]+$/i.test(revision) && revision.length >= MIN_COMMIT ? revision.toLowerCase() : null;
  const at = known ? versions.find((v) => { const c = String(v.commit).toLowerCase(); return c.length >= MIN_COMMIT && (c.startsWith(known) || known.startsWith(c)); }) : undefined;
  return { newest: versions[0]?.tag ?? null, ...(known ? { running: at ? at.tag : null } : {}) };
}

function versionsByRepo(p: Json | null): Map<string, Json[]> {
  const out = new Map<string, Json[]>();
  for (const r of rows(p?.repos)) {
    const plain = rows(r.versions).filter((v) => PLAIN_VERSION.test(String(v.tag)) && typeof v.commit === "string")
      .sort((a, b) => (Date.parse(String(b.date)) || 0) - (Date.parse(String(a.date)) || 0));
    if (typeof r.repo === "string" && plain.length) out.set(r.repo.toLowerCase(), plain);
  }
  return out;
}

function inventory(v: Json | null, published: Json | null = null): Json | null {
  if (!v) return null;
  const own = v.inventory && typeof v.inventory === "object" ? (v.inventory as Json) : {};
  const byRepo = versionsByRepo(published);
  return {
    at: v.at,
    machine: v.machine ?? null,
    missing: Boolean(v.missing),
    from: v.from === "hub" ? "hub" : "vigie",
    states: rows(v.states).map((s) => pick(s, ["id", "label"])),
    counts: v.counts ?? {},
    problems: Array.isArray(own.problems) ? own.problems : [],
    units: rows(v.units).map((u) => ({
      ...pick(u, ["id", "name", "on", "kind", "deployer", "exposure", "via", "stage"]),
      wanted: u.wanted && typeof u.wanted === "object" ? pick(u.wanted as Json, ["kind", "ref"]) : null,
      running: u.running && typeof u.running === "object" ? pick(u.running as Json, ["state", "why", "behind", "read_hours_ago", "since", "was"]) : null,
      ...(unitVersion(u, byRepo) ? { version: unitVersion(u, byRepo) } : {}),
    })),
    undeclared: rows(v.undeclared).map((u) => pick(u, ["name", "on", "state", "why"])),
    unread: rows(v.unread).map((u) => pick(u, ["what", "why"])),
  };
}

// The machine under load: figures, families of programs and test runs by label. Never a command line nor a path.
function machine(m: Json | null): Json | null {
  if (!m) return null;
  const now = m.now && typeof m.now === "object" ? (m.now as Json) : null;
  const past = m.history && typeof m.history === "object" ? (m.history as Json) : null;
  return {
    ...pick(m, ["at", "machine", "states", "limits", "counts", "unused_days"]),
    extensions: Array.isArray(m.extensions) ? rows(m.extensions).map((e) => pick(e, ["name", "copies", "processes", "ram_mb", "state", "calls", "last"])) : null,
    errors: Array.isArray(m.errors) ? m.errors.map(String) : [],
    now: now && {
      ...pick(now, ["at", "cpu", "mem", "free_mb", "processes"]),
      families: rows(now.families).map((f) => pick(f, ["name", "count", "cpu", "ram_mb"])),
    },
    history: past && {
      ...pick(past, ["n", "cpu_median", "mem_max", "processes_max", "cpu_high_pct", "mem_high_pct"]),
      hours: rows(past.hours).map((h) => pick(h, ["until", "n", "cpu", "mem"])),
    },
    runs: Array.isArray(m.runs) ? rows(m.runs).map((r) => pick(r, ["label", "pid", "state", "age_min", "processes", "ram_mb"])) : null,
  };
}

// The last pass of the collectors (run_all.py): when, which scripts failed or were stopped for taking too long, and
// whether it was cut short. Not a reading: its absence is not said. A pass writes the script it is at, and stops one
// past its limit: with no end written and a script begun well past that limit, no pass is running any more.
const STEP_MINUTES = 45;
const GRACE_MINUTES = 20; // the command of another tool runs before its own collector, 15 minutes at most
function collect(c: Json | null, now = Date.now()): Json | null {
  if (!c) return null;
  const since = Date.parse(String(c.step_started ?? c.started));
  const limit = (Number(c.step_minutes) || STEP_MINUTES) + GRACE_MINUTES;
  const names = (v: unknown) => (Array.isArray(v) ? v.map(String) : []);
  return {
    ...pick(c, ["started", "ended", "mode", "step"]),
    failed: names(c.failed),
    too_long: names(c.too_long),
    stopped: !c.ended && now - since > limit * 60_000,
    cut_short: c.cut_short ? pick(c.cut_short as Json, ["started", "step"]) : null,
  };
}

// The state of the units computed elsewhere (a hub's `hub.units/v1`, the same shape as vigie.inventory/v1): where its
// file is and how old it may be. VIGIE_UNITS, else "units" in data/vigie.json; without either, none is read.
export interface UnitsSetting {
  file: string;
  maxHours: number;
}

export function unitsSetting(root: string, env: NodeJS.ProcessEnv = process.env): UnitsSetting | null {
  const local = load(join(root, "data", "vigie.json")) ?? {};
  const file = (env.VIGIE_UNITS ?? "").trim() || (typeof local.units === "string" ? local.units.trim() : "");
  if (!file) return null;
  const hours = Number(local.units_max_hours);
  return { file: isAbsolute(file) ? file : join(root, file), maxHours: Number.isFinite(hours) && hours > 0 ? hours : 6 };
}

// That reading when it is there and recent, else null: the app then shows its own collector's inventory.
function unitsFrom(setting: UnitsSetting | null, now: number): Json | null {
  if (!setting) return null;
  const doc = load(setting.file);
  if (!doc || !Array.isArray(doc.units)) return null;
  // Its writer may keep an index beside it (`index.json`: per reading its file, its date, whether it went well).
  // When it names this file, the index says how old the reading is and whether to believe it; else the file does.
  const index = load(join(dirname(setting.file), "index.json"));
  const listed = index && index.readings && typeof index.readings === "object" ? (Object.values(index.readings as Json) as Json[]) : [];
  const entry = listed.find((r) => r && typeof r === "object" && r.file === basename(setting.file));
  if (entry && entry.ok === false) return null;
  const said = String((entry && entry.at) ?? doc.at ?? "");
  const at = Date.parse(said);
  if (!Number.isFinite(at) || now - at > setting.maxHours * 3600e3 || at - now > 3600e3) return null;
  return { ...doc, at: said };
}

// What slows the owner the most, ranked by another tool (vigie.bottlenecks/v1, docs/collect/BOTTLENECKS.md): Vigie draws
// it and ranks nothing. Its file is VIGIE_BOTTLENECKS, else "bottlenecks" in data/vigie.json; without either, the view
// says that none is set, and it is not a missing reading.
export function bottlenecksFile(root: string, env: NodeJS.ProcessEnv = process.env): string | null {
  const local = load(join(root, "data", "vigie.json")) ?? {};
  const file = (env.VIGIE_BOTTLENECKS ?? "").trim() || (typeof local.bottlenecks === "string" ? local.bottlenecks.trim() : "");
  return file ? (isAbsolute(file) ? file : join(root, file)) : null;
}

function bottlenecks(file: string | null): Json {
  if (!file) return { state: "unset" };
  const b = load(file);
  if (!b || !Array.isArray(b.kept) || !Number.isFinite(Date.parse(String(b.at)))) return { state: "unread" };
  const row = (f: Json) => pick(f, ["key", "family", "title", "measure", "lost_h", "lost_is", "goal_name", "item", "item_status", "remedy"]);
  const unread = b.unread && typeof b.unread === "object" ? (b.unread as Json) : {};
  return {
    state: "read",
    ...pick(b, ["at", "host", "window_days"]),
    // the goal's name is said only when the bottleneck holds it up now
    kept: rows(b.kept).map((f) => ({ ...row(f), goal_name: f.goal ? (f.goal_name ?? f.goal) : null })),
    others: rows(b.others).map((f) => ({ ...pick(f, ["title", "measure", "lost_h"]), aside: Boolean(f.aside) })),
    projects: rows(b.coverage).map((p) => ({ project: p.project ?? null, speed: Array.isArray(p.speed) ? p.speed.map(String) : [] })),
    unread: Object.entries(unread).map(([what, why]) => ({ what, why: String(why) })),
  };
}

// The versions of each repository and whether each is really out (vigie.publications/v1, docs/collect/PUBLICATIONS.md),
// cut down to what the flights board shows. Its collector runs with the slow readings and may not have run yet: an
// absent file is null, and it is not a missing reading. A value the collector did not read stays said as unread
// (`release_unread`, `checks_unread`, ...): never a false « no ». No link, no file name, no commit is kept.
function publications(p: Json | null): Json | null {
  if (!p || !Array.isArray(p.repos)) return null;
  const said = (v: unknown) => (typeof v === "string" && v ? v : null);
  return {
    at: p.at ?? null,
    sources: rows(p.sources).map((s) => ({ ...pick(s, ["name", "type", "count"]), error: said(s.error), off: said(s.off) })),
    repos: rows(p.repos).filter((r) => rows(r.versions).length).map((r) => ({
      ...pick(r, ["codehost", "repo", "visibility", "archived", "fork"]),
      older_versions_unread: said(r.older_versions_unread),
      versions: rows(r.versions).map((v) => {
        const release = v.release && typeof v.release === "object" ? (v.release as Json) : null;
        const pull = v.pull && typeof v.pull === "object" ? (v.pull as Json) : null;
        const checks = Array.isArray(v.checks) ? rows(v.checks) : null;
        return {
          ...pick(v, ["tag", "date", "signature"]),
          previous: v.previous && typeof v.previous === "object" ? ((v.previous as Json).tag ?? null) : null,
          // null: the code host answered that the tag has no release; absent with release_unread: not read
          release: release && { draft: Boolean(release.draft), prerelease: Boolean(release.prerelease), published_at: release.published_at ?? null, assets: rows(release.assets).length },
          release_unread: said(v.release_unread),
          pull: pull && pick(pull, ["number", "merged_at"]),
          pull_unread: said(v.pull_unread),
          checks: checks && { total: checks.length, failed: checks.filter((c) => ["failure", "timed_out", "cancelled", "action_required", "error"].includes(String(c.conclusion))).length, running: checks.filter((c) => c.conclusion == null).length },
          checks_unread: said(v.checks_unread),
          signature_unread: said(v.signature_unread),
        };
      }),
    })),
  };
}

// Where one pull request's tests are, category by category.
function planeTests(value: unknown): Json {
  const t = (value && typeof value === "object" ? value : {}) as Json;
  return { state: t.state ?? "none", partial: Boolean(t.partial), cats: rows(t.cats).map((c) => pick(c, ["name", "total", "done", "bad", "run", "step", "files", "seconds"])) };
}

// The departures board: per active repository its queue, its times and what they say.
function departures(d: Json | null): Json | null {
  if (!d) return null;
  return {
    ...pick(d, ["at", "days", "limits", "cost", "sizes", "fast_minutes"]),
    repos: rows(d.repos).map((r) => ({
      ...pick(r, ["repo", "url", "state", "open", "read", "drafts", "conflicts", "crossing", "opened", "closed", "lead", "tests", "tests_unread", "empty_h", "private", "fork", "read_at"]),
      merged: rows(r.merged).map((m) => ({ number: Number(m.number), minutes: typeof m.minutes === "number" ? m.minutes : null })),
      why: Array.isArray(r.why) ? r.why.map(String) : [],
      prs: rows(r.prs).map((p) => ({
        ...pick(p, ["number", "title", "opened_at", "head", "state", "zone", "size", "lines", "by_tool", "files", "sure", "steps", "prototype"]),
        missing: Array.isArray(p.missing) ? p.missing.map(String) : null,
        meets: Array.isArray(p.meets) ? p.meets.map(Number) : [],
        tests: planeTests(p.tests),
      })),
    })),
    others: rows(d.others).map((r) => pick(r, ["repo", "url", "private", "fork", "archived", "pushed_at", "open"])),
    errors: Array.isArray(d.errors) ? d.errors.map(String) : [],
  };
}

// The pull requests of the last board, "owner/name#7" to the commit it showed. Only those said not to be a
// prototype can be merged: a reading that does not say it, an older one, offers none.
export function headsOf(dir: string): Map<string, string> {
  return new Map(rows(load(join(dir, "departures.json"))?.repos).flatMap((r) => rows(r.prs).filter((p) => p.prototype === false).map((p) => [`${String(r.repo)}#${Number(p.number)}`, String(p.head ?? "")] as [string, string])));
}

export function readings(dir: string, units: UnitsSetting | null = null, now: number = Date.now(), ranking: string | null = null): Json {
  const raw = Object.fromEntries(FILES.map((name) => [name, load(join(dir, `${name}.json`))])) as Record<(typeof FILES)[number], Json | null>;
  const elsewhere = unitsFrom(units, now);
  if (elsewhere) raw.inventory = { ...elsewhere, from: "hub" };
  const tower = raw.tower;
  // optional, and read once: the flights board shows it, and the units are placed among its versions
  const published = load(join(dir, "publications.json"));
  return {
    at: tower ? tower.at : null,
    cats: CATEGORIES,
    rows: tower ? rows(tower.rows) : [],
    sources: tower ? rows(tower.sources) : [],
    flow: tower && tower.flow && typeof tower.flow === "object" ? tower.flow : {},
    flow_unread: tower && Array.isArray(tower.flow_unread) ? tower.flow_unread.map(String) : [],
    coverage: coverage(raw.coverage),
    train: train(raw.release_train),
    runners: runners(raw.runners),
    security: security(raw.security),
    ops: ops(raw.ops),
    sessions: sessions(raw.sessions),
    dependencies: dependencies(raw.dependencies),
    engine: raw.engine && pick(raw.engine, ["at", "repo", "branch", "days", "guards", "main", "errors"]),
    tokens: tokens(raw.tokens),
    inventory: inventory(raw.inventory, published),
    machine: machine(raw.machine),
    bottlenecks: bottlenecks(ranking),
    departures: departures(raw.departures),
    publications: publications(published),
    collect: collect(load(join(dir, "collect.json"))),
    missing: FILES.filter((name) => !raw[name]),
  };
}
