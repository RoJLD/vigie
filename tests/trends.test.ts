import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { change, said, shape } from "../web/trends.js";

describe("the trends", () => {
  it("breaks the line on a day that was not read", () => {
    const s = shape([["2026-01-01", 4], ["2026-01-02", 2], ["2026-01-03", null], ["2026-01-04", 8], ["2026-01-06", 8], ["2026-01-07", 0]]);
    expect(s.lines.map((l) => l.split(" ").length)).toEqual([2, 1, 2]);
    expect(s.max).toBe(8);
    expect(s.dots[3]!.y).toBeLessThan(s.dots[0]!.y); // higher is more, from zero
    expect(s.dots).toHaveLength(5);
    expect(shape([["2026-01-01", 0]]).dots[0]!.x).toBe(6);
  });

  it("compares with a week before, and says which way is better", () => {
    const points = [["2026-01-01", 10], ["2026-01-05", 20], ["2026-01-08", 6], ["2026-01-09", null]];
    expect(change({ points, better: "down", unit: "" })).toEqual({ text: "▼ 4 de moins qu'il y a 7 jours, mieux", tone: "--c-free" });
    expect(change({ points, better: "up", unit: "" }).text).toContain("moins bien");
    expect(change({ points: points.slice(1), better: "up", unit: "" }).text).toBe("moins d'une semaine de relevés");
    expect(change({ points: [] }).text).toBe("");
  });

  it("says a duration in the unit a person would use, and a missing value as such", () => {
    expect([said(45, "min"), said(150, "min"), said(4320, "min"), said(12, ""), said(8, "s"), said(null, "")]).toEqual(["45 min", "2,5 h", "3 j", "12", "8 s", "non relevé"]);
  });

  it("reaches the page cut down, and is no missing reading when absent", async () => {
    const ask = async (trends?: unknown) => {
      const dir = mkdtempSync(join(tmpdir(), "vigie-"));
      if (trends) writeFileSync(join(dir, "trends.json"), JSON.stringify(trends));
      return (await (await createApp({ readings: dir, units: null }).request("/api/readings")).json()) as { trends: unknown; missing: string[] };
    };
    const none = await ask();
    expect(none.trends).toBeNull();
    expect(none.missing).not.toContain("trends");
    const points = [["2026-01-01", 1], ["2026-01-02", "x"], ["not a day", 3], 4];
    expect((await ask({ at: "x", days: 90, series: [{ key: "a", group: "g", title: "t", unit: "", better: "up", points, more: 1 }] })).trends)
      .toEqual({ at: "x", days: 90, series: [{ key: "a", group: "g", title: "t", unit: "", better: "up", points: [["2026-01-01", 1], ["2026-01-02", null]] }] });
  });
});
