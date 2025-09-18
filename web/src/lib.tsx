// Shared pieces: address state, formatting, data loading hook, small UI parts.
import { useEffect, useState, type ReactNode } from "react";
import { load } from "./data";

export const REPO = "https://github.com/eigenreza/shopfloor-mlops";
export const API = (import.meta.env.VITE_API_URL as string | undefined) ?? "https://shopfloor-mlops.azurewebsites.net";

// ---------- address state (?tab=health&period=test2020&approach=anomaly) ----------
export function useParam<T extends string>(key: string, fallback: T, allowed: readonly T[]): [T, (v: T) => void] {
  const read = () => {
    const v = new URLSearchParams(location.search).get(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  };
  const [value, setValue] = useState<T>(read);
  useEffect(() => {
    const on = () => setValue(read());
    addEventListener("popstate", on);
    return () => removeEventListener("popstate", on);
  });
  const set = (v: T) => {
    const p = new URLSearchParams(location.search);
    p.set(key, v);
    history.pushState(null, "", `?${p.toString()}`);
    setValue(v);
  };
  return [value, set];
}

export function setParams(params: Record<string, string>) {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => p.set(k, v));
  history.pushState(null, "", `?${p.toString()}`);
  dispatchEvent(new PopStateEvent("popstate"));
}

// ---------- formatting ----------
const OSLO = "Europe/Oslo";
export function fmtTime(iso: string): string {
  const d = new Date(iso);
  const t = d.toLocaleTimeString("en-GB", { timeZone: OSLO, hour: "2-digit", minute: "2-digit" });
  const zone = new Intl.DateTimeFormat("en-GB", { timeZone: OSLO, timeZoneName: "short" })
    .formatToParts(d).find((p) => p.type === "timeZoneName")?.value ?? "";
  return `${t} ${zone.replace("GMT+1", "CET").replace("GMT+2", "CEST")}`;
}
export function fmtDate(iso: string, tz = OSLO): string {
  return new Date(iso).toLocaleDateString("en-GB", { timeZone: tz, day: "numeric", month: "short", year: "numeric" });
}
export function fmtDateTime(iso: string): string {
  return `${fmtDate(iso)}, ${fmtTime(iso)}`;
}
export function fmtDatasetDate(s: string): string {
  // dataset dates are naive "YYYY-MM-DD HH:MM"
  const d = new Date(s.replace(" ", "T") + "Z");
  return d.toLocaleDateString("en-GB", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" });
}
export function fmtNum(v: number | null | undefined, digits = 0): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "Too few to tell";
  return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
export function fmtDuration(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = minutes / 60;
  return h < 48 ? `${fmtNum(h, h < 10 ? 1 : 0)} h` : `${fmtNum(h / 24, 1)} days`;
}
export function minutesSince(iso: string | null): number | null {
  return iso ? Math.max(0, Math.round((Date.now() - Date.parse(iso)) / 60000)) : null;
}

// ---------- data hook with honest states ----------
export type Loaded<T> = { state: "loading" } | { state: "error"; message: string } | { state: "ready"; data: T };
export function useData<T>(name: string | null): Loaded<T> {
  const [v, setV] = useState<Loaded<T>>({ state: "loading" });
  useEffect(() => {
    if (!name) return;
    let live = true;
    setV({ state: "loading" });
    load<T>(name)
      .then((data) => live && setV({ state: "ready", data }))
      .catch(() => live && setV({ state: "error", message: "This data could not be loaded. Please try again later." }));
    return () => { live = false; };
  }, [name]);
  return v;
}

export function Loading() {
  return (<div role="status"><div className="progress" /><p className="muted">Loading</p></div>);
}
export function Failed({ message }: { message: string }) {
  return <p role="alert">{message}</p>;
}
export function Gate<T>({ d, children }: { d: Loaded<T>; children: (data: T) => ReactNode }) {
  if (d.state === "loading") return <Loading />;
  if (d.state === "error") return <Failed message={d.message} />;
  return <>{children(d.data)}</>;
}

// ---------- small UI parts ----------
export function Segmented<T extends string>(props: {
  label: string; value: T; options: { value: T; label: string; disabled?: string }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={props.label}>
      {props.options.map((o) => {
        const selected = o.value === props.value;
        return (
          <button key={o.value} type="button" role="radio" aria-checked={selected}
            aria-disabled={o.disabled ? true : undefined}
            title={o.disabled}
            className={selected ? "seg on" : "seg"}
            onClick={() => !o.disabled && props.onChange(o.value)}
            onKeyDown={(e) => {
              const i = props.options.findIndex((x) => x.value === props.value);
              const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
              if (!step) return;
              e.preventDefault();
              for (let j = 1; j <= props.options.length; j++) {
                const n = props.options[(i + step * j + props.options.length) % props.options.length];
                if (!n.disabled) { props.onChange(n.value); break; }
              }
            }}>
            {o.label}
            {o.disabled && <span className="sr-only"> (unavailable: {o.disabled})</span>}
          </button>
        );
      })}
    </div>
  );
}

export function DisabledReason({ options, label }: { options: { label: string; disabled?: string }[]; label: string }) {
  const off = options.filter((o) => o.disabled);
  if (!off.length) return null;
  return <p className="small muted">{off.map((o) => `${o.label} is unavailable for ${label}: ${o.disabled}.`).join(" ")}</p>;
}

export function Details({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className="details">
      <summary>{summary}</summary>
      <div className="body">{children}</div>
    </details>
  );
}

export function ReplayTag({ cycle }: { cycle?: number | null }) {
  const tip = "Played back from a real recording, on today's clock" + (cycle && cycle > 1 ? `; pass ${cycle} through the recording` : "");
  return <span className="tag" title={tip}>{cycle && cycle > 1 ? `Replay cycle ${cycle}` : "Replay"}<span className="sr-only">: {tip}</span></span>;
}

export const AUTHOR = "Reza Azad Gholami";

// Plain-language reading guide shown open at the top of a page.
export function Guide({ title = "How to read this page", items }: { title?: string; items: ReactNode[] }) {
  return (
    <section className="guide" aria-label={title}>
      <h2>{title}</h2>
      <ul>{items.map((it, i) => <li key={i}>{it}</li>)}</ul>
    </section>
  );
}

export function Intro({ what, how }: { what: string; how?: string }) {
  return (
    <div className="intro">
      <p className="lead">{what}</p>
      {how && <p className="muted">{how}</p>}
    </div>
  );
}
