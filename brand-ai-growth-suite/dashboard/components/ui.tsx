import { CircleAlert, CircleCheck, Clock, LoaderCircle, Send, X } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { STATUS, type Status } from "@/lib/api";

export function Page({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto w-full max-w-6xl px-4 py-7 sm:px-6">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {note && <p className="mt-1 max-w-[70ch] text-soft">{note}</p>}
      <div className="mt-6 space-y-8">{children}</div>
    </main>
  );
}

export function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-lg font-semibold">{title}</h2>
      {note && <p className="mt-0.5 max-w-[70ch] text-sm text-soft">{note}</p>}
      <div className="mt-3">{children}</div>
    </section>
  );
}

export function Button({ main, className = "", ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { main?: boolean }) {
  const look = main
    ? "bg-accent text-on-accent hover:opacity-90"
    : "border border-line bg-card hover:bg-fill";
  return (
    <button
      type="button"
      className={`inline-flex min-h-10 items-center justify-center gap-2 rounded-md px-4 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-50 ${look} ${className}`}
      {...rest}
    />
  );
}

export function Badge({ status }: { status: Status }) {
  const [Icon, color] = {
    pending_hitl: [Clock, "text-warn"], judging: [LoaderCircle, "text-soft"], approved: [CircleCheck, "text-good"],
    publishing: [LoaderCircle, "text-soft"], published: [Send, "text-good"], rejected: [X, "text-bad"],
    check_platform: [CircleAlert, "text-bad"],
  }[status] as [typeof Clock, string];
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-sm">
      <Icon size={15} className={color} aria-hidden /> {STATUS[status]}
    </span>
  );
}

export function Problem({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="flex items-start gap-2 rounded-md border border-bad bg-card px-3 py-2 text-sm">
      <CircleAlert size={17} className="mt-0.5 shrink-0 text-bad" aria-hidden /> <span>{children}</span>
    </p>
  );
}

export function Waiting({ error, what }: { error: string; what: string }) {
  return error ? <Problem>{error}</Problem> : <p className="text-soft">Loading {what}…</p>;
}

export function Table({ head, children, label }: { head: ReactNode[]; children: ReactNode; label: string }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-line bg-card" tabIndex={0} role="region" aria-label={label}>
      <table className="w-full text-left text-sm [&_td]:border-t [&_td]:border-line [&_td]:px-3 [&_td]:py-2.5 [&_td]:align-top [&_th]:px-3 [&_th]:py-2 [&_th]:font-medium">
        <thead className="text-soft"><tr>{head.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function Pick({ name, value, options, onChange }: {
  name: string; value: string; options: [string, string][]; onChange: (v: string) => void;
}) {
  return (
    <label className="block w-fit text-sm">
      <span className="mb-1 block text-soft">{name}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="min-h-10 rounded-md border border-line bg-card px-3">
        {options.map(([v, text]) => <option key={v} value={v}>{text}</option>)}
      </select>
    </label>
  );
}

export const field = "w-full rounded-md border border-line bg-card px-3 py-2 text-sm";
