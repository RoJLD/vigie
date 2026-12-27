import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const SETUP = join(dirname(fileURLToPath(import.meta.url)), "..", "setup.mjs");
// Computed here: no text of this file has the form of a secret, and these open nothing.
const HEX = createHash("sha256").update("invented").digest("hex");
const as = (scheme: string, ...before: string[]) => `${scheme}://${before.join(":")}@example.org/kit.git`;

// Without --apply the installer only says what it would do: nothing is fetched and nothing is written.
const said = (address: string) => spawnSync(process.execPath, [SETUP, "--kit", address], { encoding: "utf8" });

describe("setup", () => {
  it("takes no token in the kit's address, and does not repeat it", () => {
    const scp = (...before: string[]) => `${before.join(":")}@example.org:some/kit.git`;
    const refused = [as("https", "sometoken"), as("https", "someone", "word"), as("HTTP", "sometoken"), ` ${as("https", "sometoken")}`,
      as("https", "me@example.com", "sometoken"), as("git", "sometoken"),
      as("ssh", "git", "sometoken"), as("ssh", "git", "some/word"), as("ssh", "git", "a%2Fsometoken"), as("ssh", "me@example.com", "sometoken"), as("ssh", "me%40example.com", "sometoken"),
      scp("git", "sometoken"), scp("git", "some/word"), scp("me@example.com", "sometoken"),
      "https://sometoken%40example.org/kit.git", "https://sometoken%2540example.org/kit.git", "https://example.org/kit.git?key=sometoken", "https://example.org/kit.git#sometoken",
      "https://example.org/kit.git%3Fkey=sometoken", `https://example.org/ghp_${HEX.slice(0, 20)}/kit.git`,
      `https://example.org/${HEX.slice(0, 32)}/kit.git`, `git@example.org:${HEX.slice(0, 32)}/kit.git`, "https://example.org/%E0%A4%A/sometoken"];
    for (const address of refused) {
      const { status, stdout, stderr } = said(address);
      expect([address, status, stdout]).toEqual([address, 2, ""]);
      for (const part of ["sometoken", "word", HEX.slice(0, 20)]) expect(stderr.replace("token or password", "")).not.toContain(part);
    }
  }, 60_000);

  it("takes an address that says only where the kit is, the ssh user included", () => {
    for (const address of ["ssh://git@example.org/some/kit.git", "ssh://git@example.org:2222/some/kit.git", "git@example.org:some/kit.git", "https://example.org/some-owner/some-long-kit-name-2030.git"]) {
      const { status, stdout } = said(address);
      expect([address, status]).toEqual([address, 0]);
      expect(stdout).toContain(address);
    }
  }, 60_000);
});
