"use client";
import { useState, type KeyboardEvent } from "react";

export type Point = { day: string; ours: number | null; leader: number | null };
const W = 720, H = 220, L = 34, R = 150, T = 14, B = 30;
const date = (day: string) => new Date(`${day}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

/** Two lines over time on one scale from 0 to 100, with the same numbers as a table below. */
export function Progress({ points, ours, leader, unit = "" }: { points: Point[]; ours: string; leader: string; unit?: string }) {
  const [at, setAt] = useState<number | null>(null);
  if (points.length < 2) return null;
  const start = Date.parse(points[0].day), span = Date.parse(points[points.length - 1].day) - start || 1;
  const x = (p: Point) => L + ((Date.parse(p.day) - start) / span) * (W - L - R);
  const y = (n: number) => T + (1 - n / 100) * (H - T - B);
  const last = points[points.length - 1];
  const lines = [["ours", ours], ["leader", leader]] as const;
  const near = Math.abs((last.ours ?? 0) - (last.leader ?? 0)) < 9;
  const shown = at === null ? null : points[at];
  const every = Math.ceil(points.length / 6);
  const move = (px: number) => setAt(points.reduce((best, p, i) => (Math.abs(x(p) - px) < Math.abs(x(points[best]) - px) ? i : best), 0));
  const key = (e: KeyboardEvent) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) { e.preventDefault(); setAt((n) => Math.min(points.length - 1, Math.max(0, (n ?? points.length - 1) + step))); }
  };
  return (
    <div className="rounded-lg border border-line bg-card p-4">
      <div className="flex min-h-6 flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        {lines.map(([k, name]) => (
          <span key={k} className="inline-flex items-center gap-2">
            <i className="h-0.5 w-4" style={{ background: `var(--${k})` }} /> {name}
            {shown && <b className="font-semibold tabular-nums">{shown[k] ?? "–"}{unit}</b>}
          </span>
        ))}
        {shown && <span className="text-soft">{date(shown.day)}</span>}
      </div>
      <div className="overflow-x-auto"><svg viewBox={`0 0 ${W} ${H}`} className="mt-2 w-full min-w-[34rem]" role="img" tabIndex={0} onKeyDown={key} onBlur={() => setAt(null)}
        aria-label={`${ours}: ${points[0].ours}${unit} on ${date(points[0].day)}, ${last.ours}${unit} on ${date(last.day)}. ${leader}: ${last.leader ?? "not measured"}${unit}.`}
        onPointerMove={(e) => { const b = e.currentTarget.getBoundingClientRect(); move(((e.clientX - b.left) / b.width) * W); }}
        onPointerLeave={() => setAt(null)}>
        {[0, 50, 100].map((n) => (
          <g key={n}><line x1={L} x2={W - R} y1={y(n)} y2={y(n)} stroke="var(--line)" /><text x={L - 8} y={y(n) + 4} textAnchor="end" fontSize="12" fill="var(--soft)">{n}</text></g>
        ))}
        {points.map((p, i) => i % every === 0 && <text key={p.day} x={x(p)} y={H - 8} textAnchor="middle" fontSize="12" fill="var(--soft)">{date(p.day)}</text>)}
        {shown && <line x1={x(shown)} x2={x(shown)} y1={T} y2={H - B} stroke="var(--soft)" />}
        {lines.map(([k, name]) => {
          const known = points.filter((p) => p[k] !== null);
          const end = known[known.length - 1];
          if (!end) return null;
          const above = (end[k] ?? 0) >= (last[k === "ours" ? "leader" : "ours"] ?? 0);
          return (
            <g key={k}>
              <polyline points={known.map((p) => `${x(p)},${y(p[k]!)}`).join(" ")} fill="none" stroke={`var(--${k})`} strokeWidth="2" strokeLinejoin="round" />
              {known.map((p) => <circle key={p.day} cx={x(p)} cy={y(p[k]!)} r="4" fill={`var(--${k})`} stroke="var(--card)" strokeWidth="2" />)}
              <text x={x(end) + 12} y={y(end[k]!) + 4 + (near ? (above ? -8 : 8) : 0)} fontSize="13" fill="var(--ink)">{name} {end[k]}{unit}</text>
            </g>
          );
        })}
      </svg></div>
      <details className="mt-1 text-sm">
        <summary className="text-accent">Show as a table</summary>
        <table className="mt-2 text-left tabular-nums [&_:is(td,th)]:py-1 [&_:is(td,th)]:pr-8">
          <thead className="text-soft"><tr><th scope="col">Date</th><th scope="col">{ours}</th><th scope="col">{leader}</th></tr></thead>
          <tbody>{points.map((p) => <tr key={p.day}><td>{date(p.day)}</td><td>{p.ours ?? "–"}{unit}</td><td>{p.leader ?? "–"}{unit}</td></tr>)}</tbody>
        </table>
      </details>
    </div>
  );
}
