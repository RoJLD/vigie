import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { doorsSaid } from "../web/doors.js";

describe("the open doors", () => {
  it("never says that all is closed when something was not read", () => {
    expect(doorsSaid({ missing: true })).toContain("ne sait pas");
    expect(doorsSaid({ read: [], counts: {} })).toContain("ne sait pas");
    expect(doorsSaid({ read: ["tunnel"], counts: { gap: 0, late: 1 } })).toBe("Aucune porte à fermer parmi celles qui sont lues. 1 à regarder. Lu : le tunnel.");
    expect(doorsSaid({ read: ["tunnel", "ports"], counts: { gap: 2 } })).toBe("2 portes à fermer ou à déclarer. Lu : le tunnel, les ports de cette machine.");
  });

  it("reaches the page cut down to what a row shows", async () => {
    const dir = mkdtempSync(join(tmpdir(), "vigie-doors-"));
    const door = { kind: "internet", name: "docs.example.org", unit: "service:docs@cluster", keeps: 1, state: "ok", why: "w" };
    writeFileSync(join(dir, "doors.json"), JSON.stringify({ at: "x", states: [{ id: "ok", label: "Attendue" }], counts: { ok: 1 }, read: ["tunnel"], doors: [{ ...door, service: "http://10.0.0.1" }], unread: [{ what: "the router", why: "no reader" }] }));
    const body = (await (await createApp({ readings: dir, units: null }).request("/api/readings")).json()) as { doors: { doors: unknown[]; unread: unknown[] }; missing: string[] };
    expect(body.doors.doors).toEqual([door]);
    expect(body.doors.unread).toEqual([{ what: "the router", why: "no reader" }]);
    expect(body.missing).not.toContain("doors");
  });
});
