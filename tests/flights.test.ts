import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { checksOf, flights, kindOf } from "../web/flights.js";

const out = { draft: false, prerelease: false, published_at: "2026-01-10T10:05:00Z", assets: 1 };

describe("the flights board", () => {
  it("names a flight by the repository's visibility and the tag's release", () => {
    expect(kindOf({ visibility: "public" }, { release: out })).toBe("line");
    expect(kindOf({ visibility: "public" }, { release: null })).toBe("tagged");
    expect(kindOf({ visibility: "public" }, { release: { ...out, draft: true } })).toBe("tagged");
    expect(kindOf({ visibility: "public" }, { release: null, release_unread: "pas de réponse" })).toBe("unread");
    expect(kindOf({ visibility: "private" }, { release: out })).toBe("inner");
    expect(kindOf({ visibility: "internal" }, { release: null })).toBe("inner");
    expect(kindOf({}, { release: out })).toBe("unread");
  });

  it("says of the checks what was read, never a false success", () => {
    expect(checksOf({ checks: { total: 3, failed: 0, running: 0 } }).word).toBe("3 réussies");
    expect(checksOf({ checks: { total: 3, failed: 1, running: 1 } }).word).toBe("1 en échec sur 3");
    expect(checksOf({ checks: { total: 2, failed: 0, running: 1 } }).word).toBe("1 en cours sur 2");
    expect(checksOf({ checks: { total: 0, failed: 0, running: 0 } }).word).toBe("aucune");
    expect(checksOf({ checks: null }).word).toBe("non lues");
    expect(checksOf({ checks: { total: 3, failed: 0, running: 0 }, checks_unread: "trop de lignes" }).word).toBe("non lues");
  });

  it("lists every version, the newest first", () => {
    const list = flights({ repos: [
      { repo: "a/one", visibility: "public", versions: [{ tag: "v1.1.0", date: "2026-01-10T10:00:00Z", release: out, previous: "v1.0.0" }, { tag: "v1.0.0", date: "2026-01-01T10:00:00Z", release: null }] },
      { repo: "a/two", visibility: "private", versions: [{ tag: "v0.2.0", date: "2026-01-05T10:00:00Z", release: null, pull: { number: 7 } }, { tag: "v0.1.0", release: null, pull_unread: "pas de réponse" }] },
    ] });
    expect(list.map((f: { repo: string; tag: string }) => `${f.repo} ${f.tag}`)).toEqual(["a/one v1.1.0", "a/two v0.2.0", "a/one v1.0.0", "a/two v0.1.0"]);
    expect(list.map((f: { kind: string }) => f.kind)).toEqual(["line", "inner", "tagged", "inner"]);
    expect(list.map((f: { pull: unknown }) => f.pull)).toEqual([null, { number: 7 }, null, undefined]);
    expect(flights(null)).toEqual([]);
  });
});

describe("the publications reading, as the page gets it", () => {
  const ask = async (publications: unknown) => {
    const dir = mkdtempSync(join(tmpdir(), "vigie-"));
    if (publications) writeFileSync(join(dir, "publications.json"), JSON.stringify(publications));
    return (await (await createApp({ readings: dir, units: null }).request("/api/readings")).json()) as { publications: { repos: { repo: string; versions: Record<string, unknown>[] }[] } | null; missing: string[] };
  };

  it("is null when the collector has not run, and is no missing reading", async () => {
    const body = await ask(null);
    expect(body.publications).toBeNull();
    expect(body.missing).not.toContain("publications");
  });

  it("keeps what the board shows and no link, file name or commit", async () => {
    const body = await ask({ schema: "vigie.publications/v1", at: "x", sources: [{ name: "GitHub", type: "github", count: 2, error: "" }], repos: [
      { codehost: "github", repo: "a/one", url: "https://example.org/a/one", visibility: "public", archived: false, fork: false, versions: [{
        tag: "v1.1.0", commit: "abc", date: "2026-01-10T10:00:00Z", signature: "verified", previous: { tag: "v1.0.0", commit: "def" },
        release: { draft: false, prerelease: false, published_at: "2026-01-10T10:05:00Z", url: "https://example.org/r", assets: [{ name: "one.zip", size: 1, digest: "sha256:x" }] },
        pull: { number: 12, merged_at: "2026-01-10T09:55:00Z", base: "main" },
        checks: [{ name: "tests", conclusion: "success" }, { name: "lint", conclusion: "failure" }, { name: "build", conclusion: null }] }] },
      { codehost: "github", repo: "a/untagged", visibility: "private", versions: [] },
      { codehost: "github", repo: "a/two", visibility: "private", versions: [{ tag: "v0.1.0", release_unread: "pas de réponse", checks_unread: "au-delà des trois derniers tags" }] },
    ] });
    expect(body.publications?.repos.map((r) => r.repo)).toEqual(["a/one", "a/two"]);
    expect(body.publications?.repos[0]?.versions[0]).toEqual({
      tag: "v1.1.0", date: "2026-01-10T10:00:00Z", signature: "verified", previous: "v1.0.0",
      release: { draft: false, prerelease: false, published_at: "2026-01-10T10:05:00Z", assets: 1 }, release_unread: null,
      pull: { number: 12, merged_at: "2026-01-10T09:55:00Z" }, pull_unread: null,
      checks: { total: 3, failed: 1, running: 1 }, checks_unread: null, signature_unread: null,
    });
    expect(body.publications?.repos[1]?.versions[0]).toMatchObject({ release: null, release_unread: "pas de réponse", checks: null, checks_unread: "au-delà des trois derniers tags" });
    expect(JSON.stringify(body.publications)).not.toMatch(/example\.org|one\.zip|sha256|abc|def/);
  });
});
