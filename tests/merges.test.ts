import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { mergeFolder, Merges } from "../src/merges.ts";

const HEAD = "a".repeat(40);
const pr = (number: number, more = {}) => ({ repo: "me/app", number, head: HEAD, explicit: true, ...more });

function desk(folder = mkdtempSync(join(tmpdir(), "vigie-"))) {
  const clock = { now: Date.parse("2026-01-02T03:04:05Z") };
  const merges = new Merges({ folder, now: () => clock.now, heads: () => new Map(Array.from({ length: 20 }, (_, i) => [`me/app#${i + 1}`, HEAD])) });
  const put = (id: string, what: string, value: object) => writeFileSync(join(folder, `${id}.${what}.json`), JSON.stringify(value));
  const ask = (...prs: object[]) => merges.ask({ prs });
  const preview = (id: string, more = {}) => put(id, "preview", { v: 1, id, digest: "d1", nonce: "n1", expires_at: "2026-01-02T03:14:05Z", limits: { enabled: true }, prs: [{ ...pr(1), order: 1, verdict: "would_merge", why_code: "", why: "" }], ...more });
  const read = (id: string, what: string) => JSON.parse(readFileSync(join(folder, `${id}.${what}.json`), "utf8")) as Record<string, unknown>;
  return { folder, clock, merges, ask, put, preview, read };
}

describe("asking for merges", () => {
  it("writes what was picked, at the commits that were seen, and leaves no half-written file", () => {
    const { ask, merges, read, folder } = desk();
    const { status, body } = ask(pr(1), pr(2, { explicit: false }));
    expect(status).toBe(200);
    expect(read(String(body.id), "request")).toEqual({
      v: 1, id: body.id, at: "2026-01-02T03:04:05Z", ask: "preview",
      repos: [{ repo: "me/app", prs: [{ number: 1, head: HEAD, explicit: true }, { number: 2, head: HEAD, explicit: false }] }],
    });
    expect(readdirSync(folder)).toHaveLength(1);
    expect(merges.current()).toMatchObject({ id: body.id, state: "asked", asked: [{ repo: "me/app", number: 1 }, { repo: "me/app", number: 2 }] });
  });

  it("refuses what the last reading does not hold, another shape, and more than ten", () => {
    const { ask, folder } = desk();
    expect(ask(pr(1, { head: "b".repeat(40) })).body.error).toBe("changed");
    expect(ask(pr(99)).body.error).toBe("changed");
    expect(ask(pr(1, { repo: "../x/y" })).body.error).toBe("shape");
    expect(ask(pr(1, { number: "1" })).body.error).toBe("shape");
    expect(ask().body.error).toBe("empty");
    expect(ask(...Array.from({ length: 11 }, (_, i) => pr(i + 1))).body.error).toBe("too_many");
    expect(readdirSync(folder)).toEqual([]);
  });

  it("takes one at a time, until it is over, dropped, expired or never answered", () => {
    const { ask, merges, preview, put, clock } = desk();
    const next = () => { clock.now += 1000; return ask(pr(1)); };
    const first = String(next().body.id);
    expect(next().body.error).toBe("busy");
    merges.stop(first);
    expect(merges.current()?.state).toBe("cancelled");
    const second = String(next().body.id);
    preview(second);
    expect(next().body.error).toBe("busy");
    clock.now += 11 * 60e3;
    expect(merges.current()?.state).toBe("expired");
    const third = String(next().body.id);
    put(third, "result", { state: "running", prs: [] });
    expect(next().body.error).toBe("busy");
    put(third, "result", { state: "done", prs: [] });
    expect(next().status).toBe(200);
    clock.now += 31 * 60e3;
    expect(next().status).toBe(200);
  });

  it("confirms the preview that was read, once, and in time", () => {
    const { ask, merges, preview, read, clock, folder } = desk();
    const id = String(ask(pr(1)).body.id);
    expect(merges.confirm(id, "d1").body.error).toBe("late");
    preview(id);
    expect(merges.confirm(id, "another").body.error).toBe("changed");
    expect(merges.confirm("20260102030405-00000000", "d1").status).toBe(404);
    expect(merges.confirm("../../x", "d1").status).toBe(404);
    expect(existsSync(join(folder, `${id}.confirm.json`))).toBe(false);
    expect(merges.confirm(id, "d1").status).toBe(200);
    expect(read(id, "confirm")).toEqual({ v: 1, id, digest: "d1", nonce: "n1", at: "2026-01-02T03:04:05Z" });
    expect(merges.confirm(id, "d1").body.error).toBe("late");
    expect(merges.current()?.state).toBe("confirmed");
    clock.now += 1000;
  });

  it("says when nobody answers, and when the other tool is at work", () => {
    const { ask, merges, preview, clock, folder } = desk();
    const id = String(ask(pr(1)).body.id);
    expect(merges.current()).toMatchObject({ alone: false, working: false });
    clock.now += 11e3;
    expect(merges.current()).toMatchObject({ alone: true, working: false });
    writeFileSync(join(folder, ".lock"), "1");
    expect(merges.current()).toMatchObject({ alone: false, working: true });
    unlinkSync(join(folder, ".lock"));
    preview(id);
    expect(merges.current()).toMatchObject({ state: "preview", alone: false });
    merges.confirm(id, "d1");
    expect(merges.current()).toMatchObject({ state: "confirmed", alone: false });
    clock.now += 11e3;
    expect(merges.current()).toMatchObject({ state: "confirmed", alone: true });
  });

  it("never confirms a preview that has expired", () => {
    const { ask, merges, preview, clock } = desk();
    const id = String(ask(pr(1)).body.id);
    preview(id);
    clock.now += 10 * 60e3;
    expect(merges.confirm(id, "d1").body.error).toBe("expired");
  });

  it("says whether the other tool may merge, and what it did", () => {
    const { ask, merges, preview, put } = desk();
    const id = String(ask(pr(1)).body.id);
    preview(id, { limits: { enabled: false } });
    expect(merges.current()).toMatchObject({ state: "preview", enabled: false, digest: "d1", prs: [{ number: 1, verdict: "would_merge" }] });
    expect(JSON.stringify(merges.current())).not.toContain("n1");
    put(id, "result", { state: "stopped", why: "not enabled", prs: [{ repo: "me/app", number: 1, state: "held", why_code: "not_enabled", why: "x" }] });
    put(id, "result", { state: "done", prs: [{ repo: "me/app", number: 1, state: "merged", why_code: "main_moved_at_merge", main_judged: HEAD, main_merged_into: "<b>not a commit" }] });
    expect(merges.current()).toMatchObject({ prs: [{ state: "merged", why_code: "main_moved_at_merge", main_judged: HEAD, main_merged_into: "" }] });
    put(id, "result", { state: "stopped", why: "not enabled", prs: [{ repo: "me/app", number: 1, state: "held", why_code: "not_enabled", why: "x" }] });
    expect(merges.current()).toMatchObject({ state: "stopped", why: "not enabled", prs: [{ state: "held", why_code: "not_enabled" }] });
  });
});

describe("what the page says of each one", () => {
  const A = "a".repeat(40), B = "b".repeat(40);
  type Row = { state?: string; why_code?: string; main_judged?: string; main_merged_into?: string };
  const load = async () => (await import(new URL("../web/merges.js", import.meta.url).href)) as { reason: (p: Row) => string; outcome: (p: Row) => [string, string, string] };

  it.each([
    ["prototype", "elle porte l’étiquette « prototype » : elle n’est jamais fusionnée"],
    ["labels_unread", "ses étiquettes n’ont pas pu être lues, c’est peut-être un prototype"],
    ["carries_prototype", "elle contient des commits d’une PR prototype encore ouverte"],
    ["prototypes_unread", "les prototypes ouverts n’ont pas pu être lus, elle en contient peut-être un"],
    ["main_moved", "la version principale a bougé à chaque vérification : redemande"],
    ["main_unread", "la version principale n’a pas pu être lue juste avant la fusion : redemande"],
  ])("puts %s into words, in the preview and after", async (why_code, words) => {
    const { reason, outcome } = await load();
    expect(reason({ why_code })).toBe(words);
    expect(outcome({ state: "held", why_code })).toEqual(["–", "none", `retenue, ${words}`]);
  });

  it("says that one merged on a newer main is merged, on which one, and that somebody has to look", async () => {
    const { outcome } = await load();
    expect(outcome({ state: "merged", why_code: "main_moved_at_merge", main_judged: A, main_merged_into: B })).toEqual(["▲", "queued",
      "fusionnée, mais sur une version principale plus récente que celle vérifiée (vérifiée sur aaaaaaaa, fusionnée sur bbbbbbbb) : à contrôler"]);
  });

  it("does not say newer when what it landed on could not be read", async () => {
    const { outcome } = await load();
    const words = "fusionnée, mais la version principale où elle est arrivée n’a pas pu être relue : à contrôler";
    expect(outcome({ state: "merged", why_code: "main_moved_at_merge", main_judged: A, main_merged_into: "" })[2]).toBe(words);
    expect(outcome({ state: "merged", why_code: "main_at_merge_unread", main_judged: A })[2]).toBe(words);
  });

  it("never says held of a merged one, whatever the code, and escapes the code", async () => {
    const { outcome, reason } = await load();
    for (const why_code of ["brand_new", "not_read", "main_moved", "<b>", "toString"]) {
      const [, tone, words] = outcome({ state: "merged", why_code });
      expect(words).toMatch(/^fusionnée, .*à contrôler$/);
      expect(words).not.toMatch(/retenue|<b>/);
      expect(tone).toBe("queued");
    }
    expect(outcome({ state: "merged", why_code: "" })).toEqual(["✓", "green", "fusionnée"]);
    expect(outcome({ state: "held", why_code: "brand_new" })[2]).toBe("retenue, raison que cette page ne connaît pas (code brand_new)");
    expect(reason({ why_code: "" })).toBe("sans raison donnée");
  });
});

describe("what the page offers", () => {
  it("offers only what was read, is no draft and is said not to be a prototype", async () => {
    const { mergeable } = (await import(new URL("../web/merges.js", import.meta.url).href)) as { mergeable: (p: object) => boolean };
    const p = { head: HEAD, state: "free", prototype: false };
    expect(mergeable(p)).toBe(true);
    for (const odd of [{ prototype: true }, { prototype: null }, { prototype: undefined }, { state: "draft" }, { head: null }, { head: "abc" }]) expect(mergeable({ ...p, ...odd })).toBe(false);
  });
});

describe("who may ask", () => {
  const readings = mkdtempSync(join(tmpdir(), "vigie-"));
  writeFileSync(join(readings, "departures.json"), JSON.stringify({ repos: [{ repo: "me/app", prs: [{ number: 1, head: HEAD, prototype: false }, { number: 2, head: HEAD, prototype: true }, { number: 3, head: HEAD }, { number: 4, head: HEAD, prototype: null }] }] }));
  const folder = join(readings, "requests");
  const app = createApp({ readings, merges: folder });
  const HOST = "127.0.0.1:8940", PAGE = `http://${HOST}`;
  const look = async (headers: Record<string, string>) => (await (await app.request("/api/merges", { headers })).json()) as { on: boolean; token?: string };
  const post = (headers: Record<string, string>, body: unknown = { prs: [pr(1)] }, path = "/api/merges") =>
    app.request(path, { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) });

  it("gives its token to a page of this machine only", async () => {
    expect((await look({ host: HOST })).token).toMatch(/^[0-9a-f]{48}$/);
    expect(await look({ host: "vigie.example.org" })).toEqual({ on: false });
    expect(await look({ host: HOST, origin: "https://example.org" })).toEqual({ on: false });
    expect(await look({ host: "127.0.0.1.example.org" })).toEqual({ on: false });
    expect((await app.request("/api/merges", { headers: { host: HOST } })).headers.get("cache-control")).toBe("no-store");
  });

  it("takes a request from its own page, with the token, and from nowhere else", async () => {
    const token = String((await look({ host: HOST })).token), key = { "x-vigie-token": token };
    expect((await post({ host: HOST, origin: PAGE })).status).toBe(403);
    expect((await post({ host: HOST, origin: PAGE, "x-vigie-token": "0".repeat(48) })).status).toBe(403);
    expect((await post({ host: HOST, origin: "https://example.org", ...key })).status).toBe(403);
    expect((await post({ host: "evil.example.org", origin: "http://evil.example.org", ...key })).status).toBe(403);
    expect((await post({ host: HOST, ...key })).status).toBe(403);
    expect(existsSync(folder)).toBe(false);
    // a prototype, one whose reading does not say it (an older reading), one it could not say: never
    for (const n of [2, 3, 4]) expect((await post({ host: HOST, origin: PAGE, ...key }, { prs: [pr(n)] })).status).toBe(409);
    const res = await post({ host: HOST, origin: PAGE, ...key });
    expect(res.status).toBe(200);
    const { id } = (await res.json()) as { id: string };
    expect((await post({ host: HOST, origin: PAGE }, {}, `/api/merges/${id}/stop`)).status).toBe(403);
    expect((await post({ host: HOST, origin: PAGE, ...key }, {}, `/api/merges/${id}/stop`)).status).toBe(200);
    expect((await post({ host: HOST, origin: PAGE, ...key }, { digest: "d" }, `/api/merges/${id}/confirm`)).status).toBe(409);
  });

  it("is off unless this machine names a folder", async () => {
    const off = createApp({ readings, merges: null });
    expect(await (await off.request("/api/merges", { headers: { host: HOST } })).json()).toEqual({ on: false });
    const root = mkdtempSync(join(tmpdir(), "vigie-"));
    expect(mergeFolder(root)).toBeNull();
    mkdirSync(join(root, "data"));
    const set = (v: unknown) => { writeFileSync(join(root, "data", "vigie.json"), JSON.stringify({ merge_requests: v })); return mergeFolder(root); };
    expect([set(false), set(""), set("beside/the/app")]).toEqual([null, null, null]);
    expect(set(true)).toMatch(/merge-requests$/);
    expect(set(root)).toBe(root);
  });
});
