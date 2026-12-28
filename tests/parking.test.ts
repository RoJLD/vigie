import { describe, expect, it } from "vitest";

// The page's own module, plain JavaScript: read as the browser reads it.
const { park } = (await import(new URL("../web/parking.js", import.meta.url).href)) as {
  park: (list: { index: number; long: number; row?: boolean }[], from: number, room?: number) => { at: [number, number, number][]; end: number };
};
const small = (index: number) => ({ index, long: 1.15 });
const giant = (index: number) => ({ index, long: 3.4, row: true });

describe("the parking", () => {
  it("puts the planes two by two, away from the runway", () => {
    const { at, end } = park([small(0), small(1), small(2)], -1);
    expect(at.map(([i]) => i)).toEqual([0, 1, 2]);
    expect(at[0]?.[2]).toBe(at[1]?.[2]);
    expect(at[0]?.[1]).toBeLessThan(0);
    expect(at[1]?.[1]).toBeGreaterThan(0);
    expect(at[2]?.[2]).toBeLessThan(at[0]?.[2] ?? 0);
    expect(end).toBeCloseTo(-1 - 2 * 1.35);
  });

  it("gives a giant its row, and the place it leaves open to the next small one", () => {
    const { at } = park([small(0), giant(1), small(2)], 0);
    const z = Object.fromEntries(at.map(([i, , deep]) => [i, deep]));
    expect(z[0]).toBe(z[2]);
    expect(at.find(([i]) => i === 1)?.[1]).toBe(0);
    expect(z[1]).toBeLessThan((z[0] ?? 0) - 2);
  });

  it("keeps them all in the room there is", () => {
    const { at, end } = park(Array.from({ length: 40 }, (_, i) => (i % 9 ? small(i) : giant(i))), -0.6, 17);
    expect(at).toHaveLength(40);
    expect(end).toBeCloseTo(-17.6);
    expect(park([], -3).end).toBe(-3);
  });
});
