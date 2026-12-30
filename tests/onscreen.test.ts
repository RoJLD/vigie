import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { onScreen } from "../web/onscreen.js";

type Say = (entries: { isIntersecting: boolean }[]) => void;

// A browser that says what is in its frame when the test says so.
const browser = () => {
  const at = { say: (() => undefined) as Say, watched: [] as unknown[], ended: 0 };
  vi.stubGlobal("IntersectionObserver", class {
    constructor(say: Say) { at.say = say; }
    observe(stage: unknown) { at.watched.push(stage); }
    disconnect() { at.ended++; }
  });
  return at;
};
const stage = {} as Element;

describe("a scene in the window's frame", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("is drawn until the browser says it is out, then again once it is back, from a fresh picture", () => {
    const at = browser(), back = vi.fn();
    const eye = onScreen(stage, back);
    expect(at.watched).toEqual([stage]);
    expect(eye.seen()).toBe(true);
    at.say([{ isIntersecting: false }]);
    expect(eye.seen()).toBe(false);
    expect(back).not.toHaveBeenCalled();
    at.say([{ isIntersecting: true }]);
    expect(eye.seen()).toBe(true);
    expect(back).toHaveBeenCalledTimes(1);
  });

  it("believes the last of several changes said at once", () => {
    const at = browser();
    const eye = onScreen(stage, () => undefined);
    at.say([{ isIntersecting: true }, { isIntersecting: false }]);
    expect(eye.seen()).toBe(false);
  });

  it("is always drawn by a browser that cannot say", () => {
    vi.stubGlobal("IntersectionObserver", undefined);
    expect(onScreen(stage, () => undefined).seen()).toBe(true);
  });

  it("is watched no more once the scene ends", () => {
    const at = browser();
    onScreen(stage, () => undefined).end();
    expect(at.ended).toBe(1);
  });

  // The airport needs a graphics card, which no test has: only its use of the guard is read here.
  it("is what the airport asks before it draws", () => {
    const airport = readFileSync(new URL("../web/airport.js", import.meta.url), "utf8");
    expect(airport).toContain("!world || !eye.seen()) return;");
    expect(airport).toContain("eye.end();");
  });
});
