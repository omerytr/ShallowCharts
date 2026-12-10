// Trading sessions inside each UTC day: Asia, London and New York (same rules as server/sessions.py).
//
// Asia     00:00 UTC        -> London open (08:00 London time)
// London   London open      -> New York open (09:30 New York time)
// New York New York open    -> 24:00 UTC
//
// The opens follow daylight saving time in London and New York, so the sessions always start
// at the local opening time. The three sessions cover the whole UTC day.

export type SessionName = "Asia" | "London" | "New York";
export const SESSION_NAMES: SessionName[] = ["Asia", "London", "New York"];
export const SESSION_SHORT: Record<SessionName, string> = { Asia: "AS", London: "LDN", "New York": "NY" };

/** day of month (1..31) of the n-th (1-based) or last (n = -1) Sunday of a month (0-based) */
function sunday(year: number, month: number, n: number): number {
  if (n > 0) {
    const first = new Date(Date.UTC(year, month, 1)).getUTCDay();
    return 1 + ((7 - first) % 7) + (n - 1) * 7;
  }
  const lastDay = new Date(Date.UTC(year, month + 1, 0));
  return lastDay.getUTCDate() - lastDay.getUTCDay();
}

const cache = new Map<number, [number, number]>();

/** [London open, New York open] of a UTC day, in seconds after 00:00 UTC */
export function opens(day: number): [number, number] {
  const hit = cache.get(day);
  if (hit) return hit;
  const d = new Date(day * 86400_000);
  const y = d.getUTCFullYear();
  const m = d.getUTCMonth();
  const dom = d.getUTCDate();
  const key = m * 100 + dom;
  // Europe: last Sunday of March to last Sunday of October
  const euStart = 2 * 100 + sunday(y, 2, -1);
  const euEnd = 9 * 100 + sunday(y, 9, -1);
  const bst = key >= euStart && key < euEnd;
  // United States: second Sunday of March to first Sunday of November
  const usStart = 2 * 100 + sunday(y, 2, 2);
  const usEnd = 10 * 100 + sunday(y, 10, 1);
  const edt = key >= usStart && key < usEnd;
  const out: [number, number] = [(bst ? 7 : 8) * 3600, (edt ? 13.5 : 14.5) * 3600];
  cache.set(day, out);
  return out;
}

/** session index (0 Asia, 1 London, 2 New York) of a moment in unix seconds */
export function sessionIndex(t: number): number {
  const day = Math.floor(t / 86400);
  const s = t - day * 86400;
  const [lo, ny] = opens(day);
  return s < lo ? 0 : s < ny ? 1 : 2;
}

/** a number that changes at every session start: day * 3 + session */
export function sessionKey(t: number): number {
  return Math.floor(t / 86400) * 3 + sessionIndex(t);
}

/** start (unix seconds) of the session a moment falls in */
export function sessionStart(t: number): number {
  const day = Math.floor(t / 86400);
  const s = t - day * 86400;
  const [lo, ny] = opens(day);
  return day * 86400 + (s < lo ? 0 : s < ny ? lo : ny);
}

export function sessionName(key: number): SessionName {
  return SESSION_NAMES[((key % 3) + 3) % 3];
}
