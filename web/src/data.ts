// Reads the published static data. The manifest is read first; each file is checked
// against the manifest's size so a half-published state is noticed.

export type Manifest = {
  version: number;
  generated_replay_time: string;
  files: Record<string, { sha256: string; bytes: number }>;
  counts: Record<string, number>;
};

export type Status = {
  state: "normal" | "warning" | "alarm";
  warnings_24h: number;
  warnings_7d: number;
  last_data_utc: string | null;
  last_dataset_minute: string | null;
  replay_cycle: number | null;
  model: string | null;
  parts_checked_today: number | null;
  parts_rejected_share: number | null;
};

export type Health = {
  threshold: number;
  unit: string;
  points: { t: string; s: number }[];
  alarms: { start: string; end: string }[];
  failures: { start: string; end: string; type: string }[];
};

const BASE = `${import.meta.env.BASE_URL}data/`;

let manifestPromise: Promise<Manifest> | null = null;

export function manifest(): Promise<Manifest> {
  manifestPromise ??= fetch(`${BASE}manifest.json`, { cache: "no-cache" }).then((r) => {
    if (!r.ok) throw new Error(`manifest ${r.status}`);
    return r.json();
  });
  return manifestPromise;
}

export async function load<T>(name: string): Promise<T> {
  const m = await manifest();
  const meta = m.files[name];
  if (!meta) throw new Error(`${name} is not published`);
  const r = await fetch(`${BASE}${name}?v=${meta.sha256.slice(0, 12)}`);
  if (!r.ok) throw new Error(`${name} ${r.status}`);
  const text = await r.text();
  if (new TextEncoder().encode(text).length !== meta.bytes) throw new Error(`${name} incomplete`);
  return JSON.parse(text) as T;
}
