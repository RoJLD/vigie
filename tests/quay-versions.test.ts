import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { versionText } from "../web/arrivals.js";

const unit = (name: string, more: Record<string, unknown>) => ({ id: `app:${name}@box`, name, on: "box", kind: "app", wanted: { kind: "branch", ref: "main" }, running: { state: "ok", why: "x" }, ...more });
const runs = (revision: string) => ({ state: "ok", why: "x", revision });

// The lengths the readings really write: the publications reading a whole commit (40 characters), a hub's units
// reading its first ten.
const WHOLE = { old: "1a2b3c4d5e".padEnd(40, "0"), newest: "9f8e7d6c5b".padEnd(40, "1"), family: "abcdef0123".padEnd(40, "2"), other: "0123456789".padEnd(40, "3") };
const ten = (whole: string) => whole.slice(0, 10);

describe("a unit among its repository's versions", () => {
  const publications = { schema: "vigie.publications/v1", at: "x", repos: [
    { repo: "Someone/One", visibility: "private", versions: [
      { tag: "v1.0.0", commit: WHOLE.old, date: "2026-01-01T10:00:00Z" },
      { tag: "v1.1.0", commit: WHOLE.newest, date: "2026-01-10T10:00:00Z" },
      { tag: "kit-v9.0.0", commit: WHOLE.family, date: "2026-01-20T10:00:00Z" },
    ] },
    { repo: "someone/family-only", visibility: "private", versions: [{ tag: "kit-v1.0.0", commit: WHOLE.other, date: "2026-01-02T10:00:00Z" }] },
  ] };
  const ask = async (units: unknown[], withPublications = true) => {
    const dir = mkdtempSync(join(tmpdir(), "vigie-"));
    writeFileSync(join(dir, "inventory.json"), JSON.stringify({ schema: "vigie.inventory/v1", at: "x", machine: "box", states: [], counts: {}, units }));
    if (withPublications) writeFileSync(join(dir, "publications.json"), JSON.stringify(publications));
    // units: null, so that a machine's own setting of a hub's reading never replaces this inventory
    const body = (await (await createApp({ readings: dir, units: null }).request("/api/readings")).json()) as { inventory: { units: { name: string; version?: unknown }[] } };
    return Object.fromEntries(body.inventory.units.map((u) => [u.name, u.version]));
  };

  it("names the newest plain version, and the one whose commit runs, a commit cut to ten characters against a whole one", async () => {
    const got = await ask([
      unit("at-newest", { source: "someone/one", running: runs(ten(WHOLE.newest)) }),
      unit("at-older", { source: "someone/one", running: runs(ten(WHOLE.old)) }),
      unit("whole-commit", { source: "someone/one", running: runs(WHOLE.old) }),
      unit("other-case", { source: "someone/one", running: runs(ten(WHOLE.newest).toUpperCase()) }),
      unit("between", { source: "someone/one", running: runs(ten(WHOLE.other)) }),
      unit("at-a-family-tag", { source: "someone/one", running: runs(ten(WHOLE.family)) }),
      unit("commit-unsaid", { source: "someone/one" }),
    ]);
    expect(got["at-newest"]).toEqual({ newest: "v1.1.0", running: "v1.1.0" });
    expect(got["at-older"]).toEqual({ newest: "v1.1.0", running: "v1.0.0" });
    expect(got["whole-commit"]).toEqual({ newest: "v1.1.0", running: "v1.0.0" });
    expect(got["other-case"]).toEqual({ newest: "v1.1.0", running: "v1.1.0" });
    expect(got["between"]).toEqual({ newest: "v1.1.0", running: null });
    expect(got["at-a-family-tag"]).toEqual({ newest: "v1.1.0", running: null });
    expect(got["commit-unsaid"]).toEqual({ newest: "v1.1.0" });
  });

  it("says nothing of which version runs from a commit too short to be sure, or that is no commit", async () => {
    const got = await ask([
      unit("six", { source: "someone/one", running: runs(WHOLE.newest.slice(0, 6)) }),
      unit("seven", { source: "someone/one", running: runs(WHOLE.newest.slice(0, 7)) }),
      unit("not-hex", { source: "someone/one", running: runs("main-branch") }),
      unit("empty", { source: "someone/one", running: runs("") }),
    ]);
    expect(got["six"]).toEqual({ newest: "v1.1.0" });
    expect(got["seven"]).toEqual({ newest: "v1.1.0", running: "v1.1.0" });
    expect(got["not-hex"]).toEqual({ newest: "v1.1.0" });
    expect(got["empty"]).toEqual({ newest: "v1.1.0" });
  });

  it("says nothing of a unit it cannot tie to a version", async () => {
    const got = await ask([
      unit("no-source", {}),
      unit("unknown-repo", { source: "someone/elsewhere" }),
      unit("a-product-s-family-only", { source: "someone/family-only", running: runs(ten(WHOLE.other)) }),
    ]);
    expect(got).toEqual({ "no-source": undefined, "unknown-repo": undefined, "a-product-s-family-only": undefined });
    expect(await ask([unit("no-reading", { source: "someone/one" })], false)).toEqual({ "no-reading": undefined });
  });

  it("keeps no commit and no repository name on the unit the page gets", async () => {
    const dir = mkdtempSync(join(tmpdir(), "vigie-"));
    writeFileSync(join(dir, "inventory.json"), JSON.stringify({ schema: "vigie.inventory/v1", at: "x", units: [unit("one", { source: "someone/one", running: runs(ten(WHOLE.newest)) })] }));
    writeFileSync(join(dir, "publications.json"), JSON.stringify(publications));
    const body = (await (await createApp({ readings: dir, units: null }).request("/api/readings")).json()) as { inventory: unknown };
    expect(JSON.stringify(body.inventory)).not.toMatch(/9f8e7d6c5b|someone\/one|revision/);
  });

  it("is said in words on the quay", () => {
    expect(versionText(null)).toBe("");
    expect(versionText({ newest: "v1.1.0" })).toBe("dernière version sortie : v1.1.0");
    expect(versionText({ newest: "v1.1.0", running: "v1.1.0" })).toBe("dernière version sortie : v1.1.0, c'est elle qui tourne");
    expect(versionText({ newest: "v1.1.0", running: "v1.0.0" })).toBe("dernière version sortie : v1.1.0, ici tourne v1.0.0");
    expect(versionText({ newest: "v1.1.0", running: null })).toBe("dernière version sortie : v1.1.0, ici tourne un commit qui n'est pas une version");
  });
});
