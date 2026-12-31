"use client";
import { Page, Table, Waiting } from "@/components/ui";
import { label, useApi, type Json } from "@/lib/api";

type Log = { intact: boolean; rows: { id: number; at: string; actor: string; event: string; detail: { [k: string]: Json }; hash: string }[] };
const show = (v: Json): string =>
  Array.isArray(v) ? v.map(show).join("; ") : v && typeof v === "object" ? JSON.stringify(v) : String(v);

export default function LogPage() {
  const { data, error } = useApi<Log>("log");
  if (!data) return <Page title="Log"><Waiting error={error} what="the log" /></Page>;
  return (
    <Page title="Log" note={data.intact
      ? "Every step and decision. Each entry seals the one before it, and the chain is intact."
      : "Warning: the chain is broken. An entry was changed or removed outside this program."}>
      <Table label="Log" head={["Entry", "Time (UTC)", "Who", "What", "Details", "Seal"]}>
        {data.rows.map((r) => (
          <tr key={r.id}>
            <td className="tabular-nums">{r.id}</td><td className="whitespace-nowrap tabular-nums">{r.at.slice(0, 19).replace("T", " ")}</td>
            <td>{r.actor}</td><td>{label(r.event)}</td>
            <td className="[overflow-wrap:anywhere]">{Object.entries(r.detail).filter(([k, v]) => k !== "text" && v !== "" && !(Array.isArray(v) && !v.length)).map(([k, v]) => `${label(k)}: ${show(v).replace(/\.$/, "")}`).join(". ")}</td>
            <td className="font-mono text-xs">{r.hash}</td>
          </tr>
        ))}
      </Table>
    </Page>
  );
}
