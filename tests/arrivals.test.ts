import { describe, expect, it } from "vitest";
import { ago, quays } from "../web/arrivals.js";

const NOW = Date.parse("2026-12-28T18:00:00Z");
const unit = (name: string, on: string, running: Record<string, unknown>) => ({ id: `app:${name}@${on}`, name, on, kind: "app", wanted: { kind: "branch", ref: "main" }, running });

describe("the arrivals board", () => {
  it("has one quay per machine, the reading's own first, then the read ones", () => {
    const list = quays({ machine: "B", units: [unit("x", "A", { state: "unknown" }), unit("y", "B", { state: "ok" }), unit("z", "C", { state: "late" })] }, NOW);
    expect(list.map((q: { machine: string }) => q.machine)).toEqual(["B", "C", "A"]);
    expect(list.map((q: { read: boolean }) => q.read)).toEqual([true, true, false]);
    expect(list[0].counts).toEqual({ gap: 0, late: 0, unknown: 0, ok: 1 });
  });

  it("puts first what a reading saw change lately, then what is wrong", () => {
    const list = quays({ machine: "A", units: [
      unit("fine", "A", { state: "ok", since: "2026-12-20T00:00:00Z" }),
      unit("down", "A", { state: "gap", since: "2026-12-20T00:00:00Z" }),
      unit("landed", "A", { state: "ok", since: "2026-12-28T17:00:00Z", was: "late" }),
      unit("old-change", "A", { state: "ok", since: "2026-12-01T00:00:00Z", was: "late" }),
      unit("first-seen", "A", { state: "late", since: "2026-12-28T17:30:00Z" }),
    ] }, NOW);
    expect(list[0].rows.map((r: { name: string }) => r.name)).toEqual(["landed", "down", "first-seen", "fine", "old-change"]);
    expect(list[0].changed).toBe(1);
  });

  it("shows nothing without a reading, and dates nothing it cannot read", () => {
    expect(quays(null, NOW)).toEqual([]);
    expect(quays({ missing: true, units: [] }, NOW)).toEqual([]);
    expect(ago(null, NOW)).toBeNull();
    expect(ago("x", NOW)).toBeNull();
    expect(ago("2026-12-28T17:15:00Z", NOW)).toBe("depuis 45 min");
    expect(ago("2026-12-28T05:00:00Z", NOW)).toBe("depuis 13 h");
    expect(ago("2026-12-20T18:00:00Z", NOW)).toBe("depuis 8 j");
  });
});
