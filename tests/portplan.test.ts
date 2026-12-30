import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { CARGO, PER_ROW, PLANES, QUAY_GAP, QUAY_X, cargoOf, crateTip, flightTip, portPlan, signHtml, unitTip } from "../web/portplan.js";

const NOW = Date.parse("2026-12-28T18:00:00Z");
const unit = (name: string, on: string, state: string, more: Record<string, unknown> = {}) => ({ id: `app:${name}@${on}`, name, on, kind: "app", wanted: { kind: "branch", ref: "main" }, running: { state, why: "x" }, ...more });

describe("the plan of the port", () => {
  const inventory = { machine: "B", units: [
    unit("one", "A", "unknown"),
    unit("two", "B", "ok", { version: { newest: "v1.1.0", running: "v1.1.0" } }),
    unit("three", "B", "late", { version: { newest: "v2.0.0", running: "v1.9.0" } }),
    unit("four", "B", "late", { version: { newest: "v0.2.0" } }),
    unit("five", "B", "gap"),
    unit("six", "C", "late", { version: { newest: "v3.0.0", running: null } }),
  ] };
  const publications = { repos: [{ repo: "a/one", visibility: "public", versions: Array.from({ length: 9 }, (_, k) => ({ tag: `v1.${k}.0`, date: `2026-12-${String(10 + k).padStart(2, "0")}T10:00:00Z`, release: null })) }] };

  it("gives each machine a quay, side by side, the reading's own first, and each unit a place on it", () => {
    const plan = portPlan(inventory, publications, NOW);
    expect(plan.docks.map((d: { machine: string }) => d.machine)).toEqual(["B", "C", "A"]);
    // side by side, water between them: no quay reaches into its neighbour
    for (let i = 1; i < plan.docks.length; i++) expect(plan.docks[i].z - plan.docks[i - 1].z).toBeGreaterThanOrEqual((plan.docks[i].wide + plan.docks[i - 1].wide) / 2 + QUAY_GAP - 1e-9);
    expect(plan.docks[0].z + plan.docks[2].z).toBeCloseTo(0);
    expect(plan.docks.map((d: { read: boolean }) => d.read)).toEqual([true, true, false]);
    const places = plan.docks[0].places;
    expect(places).toHaveLength(4);
    expect(places.every((p: { x: number }) => p.x > QUAY_X)).toBe(true);
    expect(new Set(places.map((p: { x: number; z: number }) => `${p.x}|${p.z}`)).size).toBe(4);
    expect(plan.empty).toBe(false);
  });

  it("puts a container at its place only when the newest version runs there, else in the yard before the quays", () => {
    const plan = portPlan(inventory, publications, NOW);
    const cargo = Object.fromEntries(plan.docks.flatMap((d: { places: { name: string; cargo: string | null }[] }) => d.places.map((p) => [p.name, p.cargo])));
    // six follows a branch and runs a commit that is no version: at its place, neither late nor up to date is said
    expect(cargo).toEqual({ one: null, two: "docked", three: "waiting", four: "unread", five: null, six: "branch" });
    expect(plan.yard.map((c: { name: string; cargo: string; quay: number }) => [c.name, c.cargo, c.quay]).sort()).toEqual([["four", "unread", 0], ["three", "waiting", 0]]);
    expect(plan.yard.every((c: { x: number }) => c.x > 0 && c.x < QUAY_X)).toBe(true);
  });

  it("tells an app that goes on past its last tag from one that waits for a version", () => {
    const at = (version: unknown, kind = "branch") => cargoOf({ version, wanted: { kind, ref: "main" } });
    expect(at({ newest: "v1.1.0", running: null })).toBe("branch");
    expect(at({ newest: "v1.1.0", running: null }, "tag")).toBe("waiting");
    expect(at({ newest: "v1.1.0", running: "v1.0.0" })).toBe("waiting");
    expect(at({ newest: "v1.1.0", running: "v1.1.0" })).toBe("docked");
    expect(at({ newest: "v1.1.0" })).toBe("unread");
    expect(at(null)).toBeNull();
    expect(cargoOf({ version: { newest: "v1.1.0", running: null } })).toBe("branch");
    expect(Object.keys(CARGO).sort()).toEqual(["branch", "docked", "unread", "waiting"]);
    expect(new Set(Object.values(CARGO)).size).toBe(4);
  });

  it("says a unit's version in the table's own words, and escapes every text of a reading", () => {
    const evil = '<img src=x onerror="alert(1)">';
    expect(unitTip({ name: "one", state: "late", why: "x", version: { newest: "v1.1.0", running: null } }, "box")).toContain("Dernière version sortie : v1.1.0, ici tourne un commit qui n&#39;est pas une version.");
    expect(crateTip({ name: "one", cargo: "branch", version: { newest: "v1.1.0", running: null } }, "box")).toContain("ici tourne un commit qui n&#39;est pas une version");
    const texts = [
      unitTip({ name: evil, state: evil, why: evil, was: evil, changed: true, version: { newest: evil, running: evil } }, evil),
      crateTip({ name: evil, cargo: "waiting", version: { newest: evil, running: null } }, evil),
      flightTip({ repo: evil, tag: evil, kind: evil, date: null, at: 0, checks: { word: evil } }),
      signHtml({ machine: evil, read: true, counts: { ok: evil, late: evil, gap: evil }, places: [] }),
      signHtml({ machine: evil, read: false, places: [] }),
    ];
    for (const text of texts) {
      expect(text).not.toMatch(/<img|onerror="/);
      expect(text).toContain("&#60;img");
    }
  });

  it("wraps a long quay in rows, and shows the newest versions only on the apron", () => {
    const many = { machine: "A", units: Array.from({ length: PER_ROW * 2 + 3 }, (_, k) => unit(`u${k}`, "A", "ok")) };
    const plan = portPlan(many, publications, NOW);
    expect(new Set(plan.docks[0].places.map((p: { z: number }) => p.z)).size).toBe(3);
    expect(plan.docks[0].wide).toBeGreaterThan(plan.docks[0].places[PER_ROW].z - plan.docks[0].places[0].z);
    expect(plan.apron).toHaveLength(PLANES);
    expect(plan.apron[0].tag).toBe("v1.8.0");
    expect(plan.apron.every((f: { x: number }) => f.x < 0)).toBe(true);
  });

  it("is empty without a reading, and stands without versions", () => {
    expect(portPlan(null, null, NOW).empty).toBe(true);
    const plan = portPlan(inventory, null, NOW);
    expect(plan.apron).toEqual([]);
    expect(plan.docks).toHaveLength(3);
  });
});

describe("the port's place in the page", () => {
  const page = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
  it("has its own stage and buttons, each id once", () => {
    for (const id of ["arrv-table", "arrv-port", "arrcam", "arrwhole", "arrabove", "arrin", "arrout", "arrmove", "arrport", "arrstage", "arrwait", "arrkeys"]) {
      expect(page.split(`id="${id}"`).length - 1, id).toBe(1);
    }
  });
});
