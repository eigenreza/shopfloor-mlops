// Hand-drawn SVG charts: direct labels, no legends, light gridlines on the value axis only.
import { useEffect, useRef, useState } from "react";

export type Point = { t: string; s: number };
export type Band = { start: string; end: string; id?: string; label?: string };

function useWidth(min = 300) {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(900);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setW(Math.max(min, Math.round(e[0].contentRect.width))));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [min]);
  return [ref, w] as const;
}

function ticks(x0: number, x1: number, n: number): number[] {
  const step = (x1 - x0) / n;
  return Array.from({ length: n + 1 }, (_, i) => x0 + i * step);
}

function dayLabel(ms: number, clock: "replay" | "dataset") {
  return new Date(ms).toLocaleDateString("en-GB", {
    timeZone: clock === "replay" ? "Europe/Oslo" : "UTC", day: "numeric", month: "short",
  });
}

export function ScoreChart(props: {
  points: Point[]; threshold: number; alarms: Band[]; failures: Band[];
  brackets?: { from: string; to: string; label: string }[];
  color: string; clock: "replay" | "dataset"; alt: string; height?: number;
  onAlarm?: (id: string) => void; start?: string; end?: string;
}) {
  const [ref, W] = useWidth();
  const H = props.height ?? (W < 600 ? 200 : 260);
  const nBr = (props.brackets ?? []).length;
  const P = { l: 44, r: 12, t: 24 + (props.failures.length > 1 ? 16 : 0) + (nBr ? 18 * Math.min(nBr, 2) : 0), b: 26 };
  const xs = props.points.map((p) => Date.parse(p.t));
  const x0 = props.start ? Date.parse(props.start) : Math.min(...xs);
  const x1 = props.end ? Date.parse(props.end) : Math.max(...xs);
  const maxS = Math.max(props.threshold * 1.6, ...props.points.map((p) => p.s));
  const yMax = Number.isFinite(maxS) ? maxS * 1.05 : 1;
  const x = (t: number) => P.l + ((t - x0) / Math.max(1, x1 - x0)) * (W - P.l - P.r);
  const y = (v: number) => H - P.b - (Math.min(v, yMax) / yMax) * (H - P.t - P.b);
  // gaps longer than three steps break the line
  let d = "";
  let prev = 0;
  const gap = xs.length > 1 ? 3 * Math.min(...xs.slice(1).map((v, i) => v - xs[i]).filter((v) => v > 0)) : Infinity;
  props.points.forEach((p, i) => {
    const t = xs[i];
    d += `${i === 0 || t - prev > gap ? "M" : "L"}${x(t).toFixed(1)},${y(p.s).toFixed(1)}`;
    prev = t;
  });
  const yTicks = [0, props.threshold, yMax * 0.95].filter((v, i, a) => a.indexOf(v) === i);
  const nX = W < 600 ? 3 : 6;
  return (
    <div ref={ref} className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role={props.onAlarm ? "group" : "img"} aria-label={props.alt}>
        <defs>
          <pattern id="hatch" width="6" height="6" patternTransform="rotate(45)" patternUnits="userSpaceOnUse">
            <line x1="0" y1="0" x2="0" y2="6" stroke="#57534E" strokeWidth="1.5" />
          </pattern>
        </defs>
        {yTicks.map((v) => (
          <g key={v}>
            <line x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} stroke="#E7E5E4" />
            <text x={P.l - 6} y={y(v) + 4} textAnchor="end" fontSize="12" fill="#57534E">{v.toFixed(v < 10 ? 2 : 0)}</text>
          </g>
        ))}
        {(() => {
          // labels that would overlap go to a second row
          let lastEnd = -Infinity, row = 0;
          return props.failures.map((f, i) => {
            const a = x(Date.parse(f.start)), b = Math.max(x(Date.parse(f.end)), a + 3);
            const text = W < 600 ? String(i + 1) : f.label ?? "";
            const w = text.length * 6.5;
            row = a < lastEnd + 8 ? 1 - row : 0;
            lastEnd = Math.max(lastEnd, a + w);
            const anchorEnd = a + w > W - P.r;
            return (
              <g key={`f${i}`}>
                <rect x={a} y={P.t} width={b - a} height={H - P.t - P.b} fill="url(#hatch)" opacity="0.55" />
                <line x1={a} x2={a} y1={12 + row * 16} y2={P.t} stroke="#57534E" />
                <text x={anchorEnd ? a - 3 : a + 3} y={12 + row * 16} fontSize="12" fill="#1C1C1A"
                  textAnchor={anchorEnd ? "end" : "start"}>{text}</text>
              </g>
            );
          });
        })()}
        {props.alarms.map((al, i) => {
          const a = x(Date.parse(al.start)), b = Math.max(x(Date.parse(al.end)), a + 3);
          const label = `Alarm from ${new Date(al.start).toUTCString()}`;
          return (
            <g key={`a${i}`} className="alarm-band" role={props.onAlarm ? "button" : "img"}
              tabIndex={props.onAlarm ? 0 : undefined} aria-label={label}
              onClick={() => props.onAlarm && al.id && props.onAlarm(al.id)}
              onKeyDown={(e) => { if ((e.key === "Enter" || e.key === " ") && props.onAlarm && al.id) { e.preventDefault(); props.onAlarm(al.id); } }}>
              <rect x={a - 1} y={P.t} width={b - a + 2} height={H - P.t - P.b} fill={props.color} opacity="0.18" />
              <rect x={a - 1} y={H - P.b - 4} width={b - a + 2} height="4" fill={props.color} />
            </g>
          );
        })}
        <line x1={P.l} x2={W - P.r} y1={y(props.threshold)} y2={y(props.threshold)} stroke="#57534E" strokeDasharray="4 3" />
        <text x={W - P.r} y={y(props.threshold) - 5} textAnchor="end" fontSize="12" fill="#57534E">Alarm threshold</text>
        <path d={d} fill="none" stroke={props.color} strokeWidth="1.5" />
        {(props.brackets ?? []).map((b, i) => {
          const a = x(Date.parse(b.from)), c = x(Date.parse(b.to));
          const yy = P.t - 10 - (i % 2) * 16;
          return (
            <g key={`b${i}`}>
              <path d={`M${a},${yy + 5}V${yy}H${c}V${yy + 5}`} fill="none" stroke="#1C1C1A" />
              <text x={c - 3} y={yy - 3} textAnchor="end" fontSize="12" fill="#1C1C1A">{b.label}</text>
            </g>
          );
        })}
        {ticks(x0, x1, nX).map((t, i) => (
          <text key={i} x={x(t)} y={H - 8} fontSize="12" fill="#57534E"
            textAnchor={i === 0 ? "start" : i === nX ? "end" : "middle"}>{dayLabel(t, props.clock)}</text>
        ))}
      </svg>
      {W < 600 && props.failures.length > 0 && (
        <p className="axis-note">{props.failures.map((f, i) => `${i + 1}: ${f.label} ${new Date(f.start).toLocaleDateString("en-GB", { timeZone: props.clock === "replay" ? "Europe/Oslo" : "UTC", day: "numeric", month: "short" })}`).join("; ")}</p>
      )}
      <p className="axis-note">Health score (higher means less normal){props.clock === "dataset" ? "; dates are the dataset's own" : ""}</p>
    </div>
  );
}

export function SmallMultiple(props: { label: string; unit: string; points: { t: string; v: number }[]; clock: "replay" | "dataset"; start: string; end: string }) {
  const [ref, W] = useWidth(200);
  const H = 90, P = { l: 40, r: 8, t: 8, b: 18 };
  const x0 = Date.parse(props.start), x1 = Date.parse(props.end);
  const vs = props.points.map((p) => p.v);
  const lo = Math.min(...vs), hi = Math.max(...vs);
  const span = hi - lo || 1;
  const x = (t: number) => P.l + ((t - x0) / Math.max(1, x1 - x0)) * (W - P.l - P.r);
  const y = (v: number) => H - P.b - ((v - lo) / span) * (H - P.t - P.b);
  const d = props.points.map((p, i) => `${i ? "L" : "M"}${x(Date.parse(p.t)).toFixed(1)},${y(p.v).toFixed(1)}`).join("");
  return (
    <div ref={ref} className="small-multiple">
      <p className="small"><strong>{props.label}</strong> ({props.unit})</p>
      {props.points.length === 0 ? <p className="small muted">No data for this period yet.</p> : (
        <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img"
          aria-label={`${props.label}: between ${lo.toFixed(2)} and ${hi.toFixed(2)} ${props.unit} in this period`}>
          <line x1={P.l} x2={W - P.r} y1={y(lo)} y2={y(lo)} stroke="#E7E5E4" />
          <line x1={P.l} x2={W - P.r} y1={y(hi)} y2={y(hi)} stroke="#E7E5E4" />
          <text x={P.l - 4} y={y(hi) + 4} fontSize="11" textAnchor="end" fill="#57534E">{hi.toFixed(1)}</text>
          <text x={P.l - 4} y={y(lo) + 4} fontSize="11" textAnchor="end" fill="#57534E">{lo.toFixed(1)}</text>
          <path d={d} fill="none" stroke="#1C1C1A" strokeWidth="1" />
          <text x={P.l} y={H - 4} fontSize="11" fill="#57534E">{dayLabel(x0, props.clock)}</text>
          <text x={W - P.r} y={H - 4} fontSize="11" fill="#57534E" textAnchor="end">{dayLabel(x1, props.clock)}</text>
        </svg>
      )}
    </div>
  );
}
