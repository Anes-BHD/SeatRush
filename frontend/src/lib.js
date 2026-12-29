/** Logic with no React in it, so it can be unit tested. */

export async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const error = new Error(
      typeof body?.detail === "string" ? body.detail : "The box office did not answer. Try again.",
    );
    error.status = response.status;
    throw error;
  }
  return response.json();
}

export function formatCountdown(ms) {
  const total = Math.max(Math.ceil(ms / 1000), 0);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const two = (n) => String(n).padStart(2, "0");
  return `${hours ? `${hours}:` : ""}${two(minutes)}:${two(total % 60)}`;
}

/** [{label: "B3"}, ...] -> [["A", [seats]], ["B", [seats]]], keeping the given order. */
export function seatRows(seats) {
  const rows = new Map();
  for (const seat of seats) {
    const row = seat.label.replace(/\d+$/, "");
    if (!rows.has(row)) rows.set(row, []);
    rows.get(row).push(seat);
  }
  return [...rows];
}

// crypto.randomUUID needs HTTPS, and phones on the local network use plain HTTP.
export function randomKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
}

/** The same seat and name keep the same key, so a repeated click is one order. */
export function keyFor(previous, seatId, name, makeKey = randomKey) {
  const signature = JSON.stringify([seatId, name.trim()]);
  return previous?.signature === signature ? previous : { signature, key: makeKey() };
}

export const isFinal = (status) => status === "rejected" || status === "ticket_ready";
