import { mkdirSync, mkdtempSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { refresher, refreshSetting } from "../src/refresh.ts";

const MIN = 60e3;

function board(minutes = 10) {
  const file = join(mkdtempSync(join(tmpdir(), "vigie-")), "departures.json");
  const state = { now: 1_800_000_000_000, starts: 0, end: () => {} };
  const ask = refresher({ file, minutes, now: () => state.now, start: (ended) => { state.starts += 1; state.end = ended; } });
  const write = (doc = '{"floor_minutes": 5}') => { writeFileSync(file, doc); utimesSync(file, state.now / 1000, state.now / 1000); };
  return { ask, state, write };
}

describe("refresh", () => {
  it("reads the board again only once it is old", () => {
    const { ask, state, write } = board();
    write();
    expect(ask()).toBe("fresh");
    state.now += 11 * MIN;
    expect(ask()).toBe("started");
    expect(state.starts).toBe(1);
  });

  it("starts one collection at a time, and waits as long after one that wrote nothing", () => {
    const { ask, state } = board();
    expect(ask()).toBe("started");
    state.now += 60 * MIN;
    expect(ask()).toBe("running");
    state.end();
    expect(ask()).toBe("started");
    state.end();
    state.now += MIN;
    expect(ask()).toBe("fresh");
    expect(state.starts).toBe(2);
  });

  it("does not stay blocked by a start that fails", () => {
    let now = 1_800_000_000_000;
    let starts = 0;
    const ask = refresher({ file: join(tmpdir(), "no-such-board.json"), minutes: 10, now: () => now, start: () => { starts += 1; throw new Error("no log"); } });
    expect([ask(), ask()]).toEqual(["started", "fresh"]);
    now += 11 * MIN;
    expect(ask()).toBe("started");
    expect(starts).toBe(2);
  });

  it("never goes under what the last pass's cost allows, whatever the setting says", () => {
    for (const [doc, floor] of [['{"floor_minutes": 5}', 5], ['{"floor_minutes": 24}', 24], ['{"floor_minutes": 0}', 10], ["{}", 10], ["cut sho", 10]] as const) {
      const { ask, state, write } = board(0.1);
      write(doc);
      state.now += (floor - 1) * MIN;
      expect([doc, ask()]).toEqual([doc, "fresh"]);
      state.now += 2 * MIN;
      expect([doc, ask()]).toEqual([doc, "started"]);
    }
  });

  it("is off without a setting, with a broken one and with none for it", () => {
    const root = mkdtempSync(join(tmpdir(), "vigie-"));
    mkdirSync(join(root, "data"));
    expect(refreshSetting(root, root)()).toBe("off");
    for (const text of ["{ not json", "{}", '{"refresh_minutes": 0}', '{"refresh_minutes": "soon"}']) {
      writeFileSync(join(root, "data", "vigie.json"), text);
      expect(refreshSetting(root, root)()).toBe("off");
    }
  });

  it("answers the page with what it did, and only to a POST", async () => {
    const app = createApp({ readings: tmpdir(), units: null, bottlenecks: null, refresh: () => "started" });
    const res = await app.request("/api/departures/refresh", { method: "POST" });
    expect(await res.json()).toEqual({ state: "started" });
    expect((await app.request("/api/departures/refresh")).status).toBe(404);
  });
});
