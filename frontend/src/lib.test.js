import { webcrypto } from "node:crypto";
import { describe, expect, it } from "vitest";
import { formatCountdown, isFinal, keyFor, randomKey, seatRows } from "./lib.js";

// Browsers and Node 19+ have this already.
globalThis.crypto ??= webcrypto;

describe("formatCountdown", () => {
  it("rounds up so it never shows zero early", () => {
    expect(formatCountdown(1)).toBe("00:01");
    expect(formatCountdown(61_000)).toBe("01:01");
    expect(formatCountdown(3_600_000)).toBe("1:00:00");
    expect(formatCountdown(-5)).toBe("00:00");
  });
});

describe("seatRows", () => {
  it("groups by row letter", () => {
    const rows = seatRows([{ label: "A1" }, { label: "A2" }, { label: "AA1" }]);
    expect(rows.map(([row, seats]) => [row, seats.length])).toEqual([["A", 2], ["AA", 1]]);
  });
});

describe("keyFor", () => {
  it("keeps the key for the same seat and name only", () => {
    const first = keyFor(null, 4, "Sam");
    expect(keyFor(first, 4, " Sam ").key).toBe(first.key);
    expect(keyFor(first, 5, "Sam").key).not.toBe(first.key);
    expect(keyFor(first, 4, "Kim").key).not.toBe(first.key);
  });

  it("makes 32 character keys without randomUUID", () => {
    expect(randomKey()).toMatch(/^[0-9a-f]{32}$/);
  });
});

describe("isFinal", () => {
  it("stops polling only at the two end states", () => {
    expect(["pending", "confirmed", "rejected", "ticket_ready"].map(isFinal)).toEqual([false, false, true, true]);
  });
});
