import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const SETUP = join(dirname(fileURLToPath(import.meta.url)), "..", "setup.mjs");

// Without --apply the installer only says what it would do: nothing is fetched and nothing is written.
function plan(address: string) {
  const r = spawnSync(process.execPath, [SETUP, "--kit", address], { encoding: "utf8" });
  return { status: r.status, said: r.stdout + r.stderr };
}

// Made-up values on a host that does not exist.
const REFUSED = [
  "https://made-up@example.org/kit.git",
  "HTTPS://made-up@example.org/kit.git",
  "https://made-up:x@example.org/kit.git", // gitleaks:allow
  "https://me:made-up@example.org/kit.git", // gitleaks:allow
  "ssh://me:made-up@example.org/kit.git", // gitleaks:allow
  " https://made-up@example.org/kit.git",
  "https://example.org/kit.git?t=made-up",
  "https://example.org/kit.git#made-up",
  "https://example.org?made-up",
  "ssh://git@example.org/kit.git?t=made-up",
];

describe("setup", () => {
  it("takes no credential in the kit's address, and does not repeat it", () => {
    for (const address of REFUSED) {
      const { status, said } = plan(address);
      expect(status, address).toBe(2);
      expect(said).toContain("refused");
      expect(said).not.toContain("made-up");
    }
  });

  it("takes an address that names no credential, the ssh user included", () => {
    for (const address of ["https://example.org/me/kit.git", "ssh://git@example.org/me/kit.git", "git@example.org:me/kit.git"]) {
      const { status, said } = plan(address);
      expect(status, address).toBe(0);
      expect(said).toContain(address);
    }
  });
});
