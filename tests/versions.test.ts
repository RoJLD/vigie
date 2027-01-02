import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { announced, versions } from "../src/versions.ts";
import { heldBy, holds, summary, unitState, unitText } from "../web/versions.js";

const wagon = (more: Record<string, unknown> = {}) => ({ repo: "me/engine", url: "https://example.org/me/engine", state: "loaded", why: "w", default: "main", tag: "v1.2.0", tag_age: 3, signature: "verified", ahead: 2, since: 1.5, prepared: "", awaiting: null, held_prs: 0, waiting: [{ number: 8, title: "A door" }], waiting_cut: false, ...more });
const pull = (number: number, title: string, more: Record<string, unknown> = {}) => ({ repo: "Me/Engine", number, title, url: `https://example.org/${number}`, cat: "free", why: "prête", ...more });
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- the page reads this JSON untyped, and so do its tests
const first = (from: Record<string, unknown>, w = wagon()): any => (versions({ train: { at: "x", wagons: [w], pins: [], untagged: 0 }, publications: null, tower: null, coverage: null, inventory: null, ...from } as any) as any).projects[0];

describe("the version being prepared", () => {
  it("is announced by the start of a title, and only when newer than the last tag", () => {
    expect(announced("Release v1.3.0", "v1.2.0")).toBe("v1.3.0");
    expect(announced("1.10.0: the pins and the dates", "v1.9.2")).toBe("1.10.0");
    expect(announced("chore(release): version 2.0.0", "v1.9.2")).toBe("2.0.0");
    expect(announced("Version 1.2.0", "v1.2.0")).toBeNull();
    expect(announced("Kit 9.1.0 (9.0.0 before)", "v1.2.0")).toBeNull();
    expect(announced("Take library 3.1.0", "v1.2.0")).toBeNull();
    expect(announced("1.3.0.4 of something", "v1.2.0")).toBeNull();
    expect(announced("v1.3.0 read again; two findings", "v1.2.0")).toBeNull();
    expect(announced("v1.3.0", "v1.2.0")).toBe("v1.3.0");
    expect(announced("v1.3.0 - the pins", "v1.2.0")).toBe("v1.3.0");
  });

  it("is named by the tag someone owes, else by the branch, else by its pull request", () => {
    const tower = { rows: [pull(9, "Release v1.4.0"), pull(7, "Release v1.3.0"), pull(5, "Fix"), { ...pull(1, "Release v9.9.9"), repo: "me/other" }] };
    expect(first({ tower }).next).toBe("v1.3.0");
    expect(first({ tower }, wagon({ prepared: "v1.3.1" })).next).toBe("v1.3.1");
    expect(first({ tower }, wagon({ prepared: "v1.3.1", awaiting: { tag: "v1.3.2", who: "you", reason: "sign" } })).next).toBe("v1.3.2");
    expect(first({}).next).toBeNull();
  });
});

describe("a version merged and not tagged", () => {
  it("is the next one, named as the tags are, and waits for its tag", () => {
    const w = wagon({ waiting: [{ number: 9, title: "A later fix" }, { number: 8, title: "Version 1.3.0: rates and risk" }] });
    const p = first({ tower: { rows: [pull(10, "Version 1.4.0")] } }, w);
    expect(p.next).toBe("v1.3.0");
    expect(heldBy(p)[0]!.text).toBe("le tag v1.3.0 n'est pas posé");
    expect(first({ tower: { rows: [pull(10, "Version 1.4.0")] } }).next).toBe("v1.4.0");
  });
});

describe("what holds it back", () => {
  it("lists the gesture, the pull request and the red CI of the default branch", () => {
    const tower = { rows: [pull(7, "Release v1.3.0", { cat: "ci_red", why: "CI rouge" })] };
    const coverage = { repos: [{ repo: "me/engine", workflows: [{ name: "ci", state: "red", branch: "main" }, { name: "try", state: "red", branch: "a-branch" }, { name: "ok", state: "ok", branch: "main" }] }] };
    const p = first({ tower, coverage }, wagon({ awaiting: { tag: "v1.3.0", who: "you", reason: "sign it" }, prepared: "v1.3.0" }));
    expect(heldBy(p).map((h) => h.text)).toEqual(["you : sign it (tag v1.3.0)", "sa PR #7 : CI rouge", "CI rouge sur la branche principale : ci"]);
    expect(heldBy(first({}, wagon({ prepared: "v1.3.0" })))[0]!.text).toBe("le tag v1.3.0 n'est pas posé");
    expect(heldBy(first({ tower: { rows: [pull(7, "Release v1.3.0")] } }))[0]!.text).toBe("sa PR #7 est prête, à fusionner");
  });

  it("never says that nothing holds it when a reading is missing", () => {
    const p = first({});
    expect(heldBy(p, [])[0]!.text).toBe("rien ne la retient dans ce qui est lu");
    expect(heldBy(p, ["tower", "inventory"])[0]!.text).toBe("non lu en entier (il manque les pull requests)");
    expect(heldBy({ ...p, ahead: 0 }, ["tower"])[0]!.text).toContain("rien à sortir");
  });
});

describe("what it holds", () => {
  it("counts the pull requests and the commits, and says what was not read", () => {
    expect(holds(first({}))).toBe("1 PR, 2 commits, le plus ancien attend depuis 2 jours");
    expect(holds(first({}, wagon({ waiting: null })))).toContain("PR non lues");
    expect(holds(first({}, wagon({ waiting_cut: true })))).toContain("1 PR ou plus");
    expect(holds(first({}, wagon({ ahead: 0 })))).toBe("aucun commit depuis le dernier tag");
    expect(holds(first({}, wagon({ tag: "", ahead: null })))).toContain("première version");
  });
});

describe("the machines", () => {
  const publications = { repos: [{ repo: "me/engine", versions: [
    { tag: "v1.2.0", commit: "b".repeat(40), date: "2026-01-10T10:00:00Z", release: { draft: false, published_at: "x" } },
    { tag: "v1.1.0", commit: "a".repeat(40), date: "2026-01-01T10:00:00Z", release: null }] }] };
  const unit = (more: Record<string, unknown>) => ({ name: "engine", on: "box", source: "me/engine", wanted: { kind: "tag" }, running: { state: "late", why: "w", revision: "a".repeat(10) }, ...more });

  it("says the version wanted and the one installed", () => {
    const say = (u: unknown) => unitText(first({ publications, inventory: { units: [u] } }).units[0]);
    expect(say(unit({}))).toBe("voulue v1.2.0, la dernière, installée v1.1.0");
    expect(say(unit({ wanted: { kind: "branch", ref: "main" }, running: { state: "ok", revision: "c".repeat(10) } }))).toBe("suit la branche main, installée : un commit entre deux versions");
    expect(say(unit({ wanted: null, running: {} }))).toBe("version voulue non dite, version installée non lue");
  });

  it("does not call up to date a machine that runs an older version than the last one out", () => {
    const say = (u: unknown) => unitState(first({ publications, inventory: { units: [u] } }).units[0]).text;
    expect(say(unit({ running: { state: "ok", revision: "a".repeat(10) } }))).toBe("dite à jour, mais v1.2.0 est sortie");
    expect(say(unit({ running: { state: "ok", revision: "b".repeat(10) } }))).toBe("à jour");
    expect(say(unit({}))).toBe("en retard");
  });

  it("does not say that no machine installs a project when no unit names its repository", () => {
    const unread = (units: unknown[]) => (versions({ train: { wagons: [] }, publications, tower: {}, coverage: {}, inventory: { units } } as never) as { unread: string[] }).unread;
    expect(unread([unit({ source: undefined })])).toEqual(["inventory"]);
    expect(unread([unit({})])).toEqual([]);
  });

  it("says whether the last tag is published, and null when that was not read", () => {
    expect(first({ publications }).released).toBe(true);
    expect(first({ publications }, wagon({ tag: "v1.1.0" })).released).toBe(false);
    expect(first({}).released).toBeNull();
  });
});

describe("the reading, as the page gets it", () => {
  const ask = async (files: Record<string, unknown>) => {
    const dir = mkdtempSync(join(tmpdir(), "vigie-"));
    for (const [name, value] of Object.entries(files)) writeFileSync(join(dir, `${name}.json`), JSON.stringify(value));
    return (await (await createApp({ readings: dir, units: null }).request("/api/readings")).json()) as { versions: { projects: unknown[]; unread: string[] } | null };
  };

  it("is null without the release train, and names the readings it lacks", async () => {
    expect((await ask({})).versions).toBeNull();
    const body = await ask({ release_train: { at: "x", states: [], wagons: [wagon()], sources: [{ name: "GitHub", error: "pas de réponse" }, { name: "Other", error: "" }], pins: [{ repo: "me/app", of: "me/engine", pinned: "v1.1.0", behind: 1, state: "late", file: "secret/place.json" }], untagged: 3 } });
    expect(body.versions!.unread).toEqual(["tower", "coverage", "publications", "inventory"]);
    expect(body.versions).toHaveProperty("sources_unread", ["GitHub"]);
    expect(JSON.stringify(body.versions)).toContain("v1.1.0");
    expect(JSON.stringify(body.versions)).not.toContain("place.json");
    expect(summary(body.versions)).toContain("1 projet(s) à versions : 1 avec du travail");
  });
});
