import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { bottlenecksFile, readingsDir, unitsSetting } from "../src/readings.ts";
import { CONSOLE, consoleAddress, waiting } from "../src/waiting.ts";

// A whole path on this system: Windows, macOS and Linux do not write one the same way.
const ELSEWHERE = join(tmpdir(), "elsewhere", "report.json");

// Made-up readings: no real repository, account or host is ever written in this repo.
function folder(files: Record<string, unknown>): string {
  const dir = mkdtempSync(join(tmpdir(), "vigie-"));
  for (const [name, value] of Object.entries(files)) writeFileSync(join(dir, `${name}.json`), typeof value === "string" ? value : JSON.stringify(value));
  return dir;
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the page reads this JSON untyped, and so do its tests
async function read(files: Record<string, unknown>): Promise<any> {
  return (await createApp({ readings: folder(files), units: null }).request("/api/readings")).json();
}

describe("the page", () => {
  // Two elements of one name: a view writes into the other's table, and its own stays empty.
  it("gives each element a name of its own", () => {
    const page = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
    const ids = [...page.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]);
    expect(ids.length).toBeGreaterThan(20);
    expect(ids.filter((id, i) => ids.indexOf(id) !== i)).toEqual([]);
  });
});

describe("app", () => {
  it("answers the hub's health check on /api/health", async () => {
    const res = await createApp().request("/api/health");
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true, app: "vigie" });
  });

  it("says which readings are missing instead of inventing them", async () => {
    const body = await read({});
    expect(body.rows).toEqual([]);
    expect(body.coverage).toBeNull();
    expect(body.missing).toEqual(["tower", "coverage", "release_train", "runners", "security", "ops", "sessions", "dependencies", "engine", "tokens", "inventory", "doors", "machine", "departures"]);
  });

  it("gives the machine's load and its test runs, never a command line", async () => {
    const machine = {
      at: "x", machine: "laptop", states: [["alone", "Seul"]], limits: { cpu: 85, mem: 90 }, counts: { alone: 1 }, errors: [],
      now: { at: "x", cpu: 50, mem: 60, free_mb: 100, processes: 9, families: [{ name: "browser", count: 2, cpu: 1, ram_mb: 30, session: "local_1234" }] },
      history: { n: 1, cpu_median: 50, hours: [{ until: "x", n: 1, cpu: 50, mem: 60, raw: "no" }] },
      runs: [{ label: "Tests", pid: 12, state: "alone", age_min: 90, processes: 3, ram_mb: 40, cmd: "run /home/someone/private" }], // personal:allow, an invented name
    };
    const extensions = [{ name: "Browser", copies: 2, processes: 4, ram_mb: 75, state: "used", calls: 4, last: "2026-01-09", cmd: "run /home/someone" }]; // personal:allow, an invented name
    const body = await read({ machine: { ...machine, extensions } });
    expect(body.machine.extensions[0].copies).toBe(2);
    expect(JSON.stringify(body)).not.toMatch(/someone|local_1234|raw/);
    expect(body.machine.runs).toEqual([{ label: "Tests", pid: 12, state: "alone", age_min: 90, processes: 3, ram_mb: 40 }]);
    expect(body.machine.now.families[0].name).toBe("browser");
    expect((await read({ machine: { at: "x", now: null, history: null, runs: null, errors: ["non lu"] } })).machine.runs).toBeNull();
  });

  it("gives the tokens by name and state, and nothing else a reading would hold", async () => {
    const secret = { repo: "me/app", url: "u", environment: "review", name: "MODEL_TOKEN", set_at: "x", state: "refused", why: "w", try: { at: "x", refused: true, log: "a line" }, value: "a value" };
    const body = await read({ tokens: { at: "x", states: [], counts: { refused: 1 }, secrets: [secret], accesses: [{ id: "model-ci", state: "ok", purpose: "free text" }], unread: [], errors: [] } });
    expect(body.tokens.secrets[0].try.refused).toBe(true);
    expect(body.tokens.accesses[0].id).toBe("model-ci");
    expect(JSON.stringify(body)).not.toMatch(/a line|a value|free text/);
  });

  it("gives the sessions cut down, without a session's ids, and of the queue its counts alone", async () => {
    const sessions = {
      at: "x", states: [["running", "Travaille"]], settings: { per_repo: 3 }, errors: [], counts: { live: 1 },
      sessions: [{ title: "Fix the door", name: "door", key: "local_1234", state: "running", live: true, quiet_min: 2, prs: [{ repo: "me/app", number: 3, url: "u" }], repos: ["me/app"], items: ["wi-door"] }],
      repos: [{ repo: "me/app", sessions: ["Fix the door"], n: 1, prs: 1, over: false }], shared: [],
      queue: { total: 1, kinds: { action: 1 }, bands: { week: 1 }, refusals: { total: 4 }, projects: [{ project: "p", n: 1, soon: 1 }], top: [{ id: "ddr-1", project: "p", kind: "action", title: "Sign it", age_days: 3, unblocks: 2, band: "week", how: "a command" }] },
    };
    const body = await read({ sessions });
    expect(JSON.stringify(body)).not.toContain("local_1234");
    expect(JSON.stringify(body)).not.toContain("a command");
    expect(body.sessions.sessions[0].title).toBe("Fix the door");
    expect(body.sessions.queue).toEqual({ total: 1, refusals: { total: 4 } }); // a reading written before keeps its titles: they stop here
    expect((await read({ sessions: { at: "x", sessions: null, queue: null, errors: ["non lu"] } })).sessions.sessions).toBeNull();
  });

  it("gives the lots to the page, cut down to what it draws", async () => {
    const lots = {
      state: "read",
      repos: [
        { repo: "me/app", read: true, over: 3, note: "kept out", rows: [{ name: "", cap: null, cap_state: "none", lots: 9, over: 0, pulls: [1, 2] }, { name: "entry", cap: 1, cap_state: "set", lots: 4, over: 3, pulls: [5] }] },
        { repo: "me/dark", read: false, over: 0, rows: [] },
      ],
    };
    const body = await read({ sessions: { at: "x", sessions: [], queue: null, lots } });
    expect(body.sessions.lots).toEqual({
      state: "read",
      repos: [
        { repo: "me/app", read: true, over: 3, rows: [{ name: "", cap: null, cap_state: "none", lots: 9, over: 0 }, { name: "entry", cap: 1, cap_state: "set", lots: 4, over: 3 }] },
        { repo: "me/dark", read: false, over: 0, rows: [] },
      ],
    });
    // a reading written before the lots, an unread one, and one of a shape nobody wrote
    expect((await read({ sessions: { at: "x", sessions: [], queue: null } })).sessions.lots).toEqual({ state: "unset", repos: [] });
    expect((await read({ sessions: { at: "x", sessions: [], queue: null, lots: { state: "unread", repos: [{ repo: "x" }] } } })).sessions.lots).toEqual({ state: "unread", repos: [] });
    expect((await read({ sessions: { at: "x", sessions: [], queue: null, lots: { state: "weird", repos: 3 } } })).sessions.lots).toEqual({ state: "unset", repos: [] });
  });

  it("gives the departures board, and none of what a reading holds beside it", async () => {
    const repo = { repo: "me/app", url: "u", state: "stuck", why: ["no_room"], open: 9, drafts: 1, conflicts: 0, crossing: 4, opened: 12, closed: 8, lead: { median: 56 }, tests: { wait: 20 }, tests_unread: "", empty_h: 9.7, files: ["secret/path"], prs: [{ number: 3, title: "A change", opened_at: "x", state: "crossing", zone: "control", meets: [4], size: 1, lines: 153, by_tool: 900, files: 8, sure: true, paths: ["secret/path"], tests: { state: "running", cats: [{ name: "Tests", total: 7, done: 6, bad: 0, run: 1, step: "The app's tests", files: [49, 112], seconds: null, raw: "secret/path" }] } }] };
    const body = await read({ departures: { at: "x", days: 2, limits: {}, errors: [], repos: [repo] } });
    expect(body.departures.repos[0]).toMatchObject({ repo: "me/app", state: "stuck", why: ["no_room"], empty_h: 9.7 });
    expect(body.departures.repos[0].prs[0]).toMatchObject({ number: 3, size: 1, lines: 153, by_tool: 900, files: 8, sure: true, zone: "control", meets: [4], tests: { state: "running", partial: false } });
    expect(body.departures.repos[0].prs[0].tests.cats[0]).toMatchObject({ done: 6, total: 7, files: [49, 112] });
    expect(JSON.stringify(body)).not.toContain("secret/path");
    // a reading written before the pull requests were in it
    const before = await read({ departures: { at: "x", days: 2, limits: {}, errors: [], repos: [{ repo: "me/app", url: "u", state: "ok", open: 9 }] } });
    expect(before.departures.repos[0].prs).toEqual([]);
    expect(before.departures.others).toEqual([]);
  });

  it("names the repositories without a queue, says what is private, and what each pull request lacks", async () => {
    const steps = { quick: "ok", full: "none", review: "none" };
    const repo = { repo: "me/app", url: "u", state: "ok", open: 1, private: true, fork: false, seen: ["raw"], merged: [{ number: 7, commit: "abc", minutes: 8 }], prs: [{ number: 3, steps, missing: ["full", "review"], zone: "waiting" }] };
    const others = [{ repo: "me/old", url: "u", private: false, fork: true, archived: true, pushed_at: "x", open: 0, moved_at: "raw" }];
    const { departures } = await read({ departures: { at: "x", days: 2, limits: {}, errors: [], repos: [repo], others } });
    expect(departures.repos[0]).toMatchObject({ private: true, fork: false, merged: [{ number: 7, minutes: 8 }] });
    expect(departures.repos[0].prs[0]).toMatchObject({ steps, missing: ["full", "review"] });
    expect(departures.others).toEqual([{ repo: "me/old", url: "u", private: false, fork: true, archived: true, pushed_at: "x", open: 0 }]);
    expect(JSON.stringify(departures)).not.toContain("raw");
  });

  it("never lets the page or a proxy keep the readings", async () => {
    const res = await createApp({ readings: folder({}) }).request("/api/readings");
    expect(res.headers.get("cache-control")).toBe("no-store");
  });

  it("gives the tower's rows, sources and flow as the collector wrote them", async () => {
    const tower = { at: "2026-01-02T03:04:00+00:00", sources: [{ name: "Host", type: "github", count: 1, error: "" }], flow: { "me/app": [0, 2] }, rows: [{ repo: "me/app", number: 7, cat: "free", why: "rien ne la retient" }] };
    const body = await read({ tower });
    expect(body.at).toBe(tower.at);
    expect(body.rows).toEqual(tower.rows);
    expect(body.flow).toEqual(tower.flow);
    expect(body.flow_unread).toEqual([]);
    expect((await read({ tower: { ...tower, flow: {}, flow_unread: ["Host"] } })).flow_unread).toEqual(["Host"]);
    expect(body.missing).not.toContain("tower");
    expect(body.cats[0]).toEqual(["hold", "Attend un geste"]);
  });

  it("keeps the sensitive paths and the unpinned actions of the security reading out of the page", async () => {
    const security = {
      at: "x", checks: [["secrets", "Secrets"]], verdicts: [["gaps", "Manques"]],
      matrix: [{ control: "C-1", text: "t", declared: "partial", measured: { present: 1 }, reading: "optimistic", absent_in: ["me/a", "me/b"] }],
      repos: [{ repo: "me/app", url: "u", verdict: "gaps", alerts: 0, gaps: 1, sensitive: ["secrets/prod.env"], unpinned: [{ file: "ci.yml" }], cells: { secrets: { state: "gap", why: "w", controls: ["C-1"] } } }],
    };
    const body = await read({ security });
    expect(JSON.stringify(body)).not.toContain("prod.env");
    expect(JSON.stringify(body)).not.toContain("ci.yml");
    expect(body.security.repos[0].cells.secrets).toEqual({ state: "gap", why: "w" });
    expect(body.security.matrix[0].absent_n).toBe(2);
    expect(JSON.stringify(body.security.matrix)).not.toContain("me/a");
  });

  it("gives an alert's level, subject and age, never its raw message", async () => {
    const ops = {
      at: "x", machine: "PC", areas: [["alerts", "Alertes"]], states: [["gap", "Manque"]], counts: { alerts: { gap: 1 } },
      lines: [{ area: "alerts", kind: "alert", name: "n", state: "gap", why: "raw text" }, { area: "deploy", kind: "checkout", name: "app", state: "late", why: "3 commit(s)" }],
      worst_alerts: [{ project: "p", level: "error", subject: "s", message: "a token-looking string", since_days: 1 }],
    };
    const body = await read({ ops });
    expect(JSON.stringify(body)).not.toContain("token-looking");
    expect(body.ops.alerts).toEqual([{ project: "p", level: "error", subject: "s", since_days: 1 }]);
    expect(body.ops.lines).toEqual([{ area: "deploy", kind: "checkout", name: "app", state: "late", why: "3 commit(s)" }]);
  });

  it("counts the repositories with no version tag, whether the collector gave a number or a list", async () => {
    const a = await read({ release_train: { at: "x", states: [], untagged: 48, pins: [], wagons: [] } });
    const b = await read({ release_train: { at: "x", states: [], untagged: ["r1", "r2"], pins: [], wagons: [] } });
    expect([a.train.untagged, b.train.untagged]).toEqual([48, 2]);
  });

  it("gives the inventory's units cut down to what a row shows", async () => {
    const inventory = {
      schema: "vigie.inventory/v1", at: "x", machine: "laptop", inventory: { problems: [] }, states: [{ id: "ok", label: "En ordre" }],
      counts: { units: 1, by_state: { ok: 1 }, by_exposure: { internet: 1 }, exposed_not_ok: 0, by_machine: { cluster: 1 } },
      units: [{ id: "service:wiki@cluster", name: "wiki", on: "cluster", kind: "service", deployer: "argocd", root: "/srv/wiki", wanted: { kind: "branch", ref: "HEAD" }, exposure: "internet", via: "tunnel", running: { state: "ok", why: "Synced", revision: "abc123", sync: "Synced" } }],
      undeclared: [], unread: [{ what: "the NAS", why: "no reader" }],
    };
    const body = await read({ inventory });
    expect(JSON.stringify(body)).not.toContain("/srv/wiki");
    expect(JSON.stringify(body)).not.toContain("abc123");
    expect(body.inventory.units[0]).toEqual({ id: "service:wiki@cluster", name: "wiki", on: "cluster", kind: "service", deployer: "argocd", exposure: "internet", via: "tunnel", stage: null, wanted: { kind: "branch", ref: "HEAD" }, running: { state: "ok", why: "Synced", behind: null, read_hours_ago: null, since: null, was: null } });
    expect(body.inventory.unread).toEqual([{ what: "the NAS", why: "no reader" }]);
  });

  it("reads the units computed elsewhere when recent, and its own inventory otherwise", async () => {
    const unit = (name: string) => ({ id: name, name, on: "laptop", running: { state: "ok", why: "" } });
    const own = { schema: "vigie.inventory/v1", at: "x", states: [], counts: { units: 1 }, units: [unit("mine")] };
    const dir = folder({ inventory: own, hub: { schema: "hub.units/v1", at: new Date().toISOString(), states: [], counts: { units: 1 }, units: [unit("theirs")] }, old: { schema: "hub.units/v1", at: "2020-01-01T00:00:00Z", units: [unit("stale")] }, broken: "{\"units\": [" });
    const ask = async (file: string | null) => (await createApp({ readings: dir, units: file ? { file: join(dir, file), maxHours: 6 } : null }).request("/api/readings")).json() as Promise<{ inventory: { from: string; units: { name: string }[] } }>;
    expect((await ask("hub.json")).inventory).toMatchObject({ from: "hub", units: [{ name: "theirs" }] });
    for (const file of ["old.json", "broken.json", "absent.json", null]) expect((await ask(file)).inventory).toMatchObject({ from: "vigie", units: [{ name: "mine" }] });
  });

  it("takes the age of that reading from its writer's index when there is one", async () => {
    const unit = { id: "u", name: "theirs", on: "laptop", running: { state: "ok", why: "" } };
    const own = { schema: "vigie.inventory/v1", at: "x", states: [], counts: {}, units: [{ ...unit, name: "mine" }] };
    const fresh = new Date().toISOString();
    const ask = async (index: unknown, at: string) => {
      const dir = folder({ inventory: own, units: { schema: "hub.units/v1", at, units: [unit] }, ...(index ? { index } : {}) });
      return ((await (await createApp({ readings: dir, units: { file: join(dir, "units.json"), maxHours: 6 } }).request("/api/readings")).json()) as { inventory: { from: string; at: string } }).inventory;
    };
    const entry = (more: object) => ({ schema: "hub.readings/v1", readings: { units: { file: "units.json", ...more } } });
    expect(await ask(entry({ at: fresh, ok: true }), "2020-01-01T00:00:00Z")).toMatchObject({ from: "hub", at: fresh }); // the index says it is recent
    expect((await ask(entry({ at: "2020-01-01T00:00:00Z", ok: true }), fresh)).from).toBe("vigie"); // the index says it is old
    expect((await ask(entry({ at: fresh, ok: false }), fresh)).from).toBe("vigie"); // its last run failed
    expect((await ask({ schema: "hub.readings/v1", readings: { other: { file: "other.json", at: "2020-01-01T00:00:00Z" } } }, fresh)).from).toBe("hub"); // not listed: the file speaks
  });

  it("finds where that reading is from the environment, then from data/vigie.json", () => {
    const root = mkdtempSync(join(tmpdir(), "vigie-root-"));
    expect(unitsSetting(root, {})).toBeNull();
    expect(unitsSetting(root, { VIGIE_UNITS: ELSEWHERE })).toEqual({ file: ELSEWHERE, maxHours: 6 });
  });

  it("shows the ranking another tool wrote, cut down, and tells none set from one it cannot read", async () => {
    const seen = { key: "a:b", family: "projects", title: "Slow build", measure: "50 min", value: 50, lost_h: 2, goal: null, goal_name: "Ship", item: null, item_status: null, remedy: "Cache it", path: "/home/someone" }; // personal:allow, an invented name
    const dir = folder({
      ranking: { v: 1, at: "2026-01-10T06:00:00Z", host: "laptop", window_days: 7, kept: [seen, { ...seen, key: "c", goal: "ms-ship" }], others: [{ ...seen, aside: true }],
        coverage: [{ project: "app", speed: ["CI"], prs: 3 }, { project: "site", speed: [], prs: null }], unread: { Cost: "partial ledger" } },
      broken: "{\"kept\": [",
      other: { at: "2026-01-10T06:00:00Z", rows: [] },
    });
    const ask = async (file: string | null) => {
      const res = await createApp({ readings: dir, units: null, bottlenecks: file && join(dir, file) }).request("/api/readings");
      return ((await res.json()) as { bottlenecks: { state: string; kept: { goal_name: string | null }[]; others: unknown[]; projects: unknown[]; unread: unknown[] } }).bottlenecks;
    };
    const got = await ask("ranking.json");
    expect(got.kept.map((f) => f.goal_name)).toEqual([null, "Ship"]); // a goal already reached is not said
    expect(got).toMatchObject({ state: "read", host: "laptop", window_days: 7, others: [{ title: "Slow build", aside: true }], unread: [{ what: "Cost", why: "partial ledger" }] });
    expect(got.projects).toEqual([{ project: "app", speed: ["CI"] }, { project: "site", speed: [] }]);
    expect(JSON.stringify(got)).not.toContain("someone");
    for (const file of ["broken.json", "other.json", "absent.json"]) expect(await ask(file)).toEqual({ state: "unread" });
    expect(await ask(null)).toEqual({ state: "unset" });
    expect((await read({})).missing).not.toContain("bottlenecks"); // nobody has to set one
  });

  it("finds the ranking from the environment, then from data/vigie.json", () => {
    const root = mkdtempSync(join(tmpdir(), "vigie-root-"));
    expect(bottlenecksFile(root, {})).toBeNull();
    mkdirSync(join(root, "data"));
    writeFileSync(join(root, "data", "vigie.json"), JSON.stringify({ bottlenecks: "data/ranking.json" }));
    expect(bottlenecksFile(root, {})).toBe(join(root, "data/ranking.json"));
    expect(bottlenecksFile(root, { VIGIE_BOTTLENECKS: ELSEWHERE })).toBe(ELSEWHERE);
  });

  it("says what the last collection failed to read", async () => {
    const body = await read({ collect: { started: "a", ended: "b", mode: "auto", ran: ["tower.py"], failed: ["tower.py"] } });
    expect(body.collect).toEqual({ started: "a", ended: "b", mode: "auto", step: null, failed: ["tower.py"], too_long: [], stopped: false, cut_short: null });
    expect((await read({})).collect).toBeNull();
  });

  it("tells a collection cut short from one still running", async () => {
    const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
    const pass = async (more: object) => (await read({ collect: { started: ago(300), ended: null, mode: "auto", ran: [], failed: [], step_minutes: 45, ...more } })).collect;
    expect(await pass({ step: "tower.py", step_started: ago(5) })).toMatchObject({ stopped: false, step: "tower.py" }); // long, but moving
    expect((await pass({ step: "tower.py", step_started: ago(70) })).stopped).toBe(true);
    expect((await pass({})).stopped).toBe(true); // written before the steps were
    const next = await pass({ step_started: ago(1), cut_short: { started: "a", step: "tower.py", raw: "no" }, too_long: ["tower.py"] });
    expect(next.cut_short).toEqual({ started: "a", step: "tower.py" });
    expect(next.too_long).toEqual(["tower.py"]);
  });

  it("treats a file a collector is still writing as missing", async () => {
    const body = await read({ tower: "{\"rows\": [" });
    expect(body.missing).toContain("tower");
  });
});

describe("what waits for the owner", () => {
  const answers = (body: unknown, status = 200) => () => Promise.resolve(typeof body === "string" ? new Response(body, { status }) : Response.json(body, { status }));
  const figure = { v: 1, at: "2026-05-01T10:00:00.000Z", total: 7, by_band: { now: 2, week: 2, later: 3 }, by_kind: { decision: 7 }, unknown: false };

  it("passes the Console's figure on, with its address and none of its other keys", async () => {
    const got = await waiting(CONSOLE, answers({ ...figure, entries: [{ title: "Sign it" }] }));
    expect(got).toEqual({ state: "read", url: CONSOLE, at: figure.at, total: 7, bands: { now: 2, week: 2, later: 3 }, sure: true });
    expect(await waiting(CONSOLE, answers({ ...figure, unknown: true }))).toMatchObject({ total: 7, sure: false });
    expect(await waiting(CONSOLE, answers({ ...figure, total: 0, by_band: {} }))).toMatchObject({ state: "read", total: 0, bands: { now: 0, week: 0, later: 0 } });
  });

  it("never turns a missing figure into zero", async () => {
    for (const bad of [{ ...figure, total: null, unknown: true }, { ...figure, v: 2 }, { ...figure, total: "7" }, null, "<html>"])
      expect(await waiting(CONSOLE, answers(bad))).toEqual({ state: "unread", url: CONSOLE });
    expect(await waiting(CONSOLE, answers({ error: "no" }, 403))).toEqual({ state: "unread", url: CONSOLE });
    expect(await waiting(CONSOLE, () => Promise.reject(new TypeError("fetch failed")))).toEqual({ state: "off", url: CONSOLE });
  });

  it("answers the page even when the Console is off, and lets nothing keep the answer", async () => {
    const res = await createApp({ readings: folder({}), units: null, console: "http://127.0.0.1:1/" }).request("/api/waiting");
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(await res.json()).toEqual({ state: "off", url: "http://127.0.0.1:1/" });
  });

  it("finds the Console from the environment, then from data/vigie.json, then at its usual address", () => {
    const root = mkdtempSync(join(tmpdir(), "vigie-root-"));
    expect(consoleAddress(root, {})).toBe(CONSOLE);
    mkdirSync(join(root, "data"));
    writeFileSync(join(root, "data", "vigie.json"), JSON.stringify({ console: "http://localhost:9000" }));
    expect(consoleAddress(root, {})).toBe("http://localhost:9000/");
    expect(consoleAddress(root, { VIGIE_CONSOLE: "http://127.0.0.1:9100/x?y" })).toBe("http://127.0.0.1:9100/");
    for (const bad of ["javascript:alert(1)", "not an address"]) expect(consoleAddress(root, { VIGIE_CONSOLE: bad })).toBe(CONSOLE);
  });
});

describe("where the readings are", () => {
  it("takes VIGIE_READINGS first, then data/vigie.json, then data/readings", () => {
    const root = mkdtempSync(join(tmpdir(), "vigie-root-"));
    expect(readingsDir(root, {})).toBe(join(root, "data", "readings"));
    expect(readingsDir(root, { VIGIE_READINGS: "D:/elsewhere" })).toBe("D:/elsewhere");
  });
});
