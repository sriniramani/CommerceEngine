"use client";
import Link from "@/components/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Draft } from "@/components/draft";
import { Badge, Page, Pick, Table, Waiting } from "@/components/ui";
import { CHANNELS, STATUS, useApi, type Overview, type Row } from "@/lib/api";

function Review() {
  const router = useRouter();
  const query = useSearchParams();
  const { data, error, load } = useApi<Row[]>("assets");
  const { data: overview } = useApi<Overview>("overview");
  const programs = overview?.programs ?? {};
  const at = { program: query.get("program") ?? "", sku: query.get("sku") ?? "", status: query.get("status") ?? "pending_hitl" };
  const go = (change: Record<string, string>) => {
    const now = new URLSearchParams(query.toString());
    for (const [k, v] of Object.entries(change)) if (v) now.set(k, v); else now.delete(k);
    router.push(`/review/?${now}`);
  };
  if (!data) return <Page title="Review"><Waiting error={error} what="the drafts" /></Page>;
  const rows = data.filter((r) => (!at.program || r.program === at.program) && (!at.sku || r.sku === at.sku) && (at.status === "all" || r.status === at.status));
  const id = Number(query.get("id"));
  if (id) {
    const others = rows.filter((r) => r.id !== id && r.status === "pending_hitl");
    const next = others.find((r) => r.id < id) ?? others[0];
    return <Draft id={id} programs={programs} onChange={load} onClose={() => go({ id: "" })} next={next ? () => go({ id: String(next.id) }) : null} />;
  }
  const link = (r: Row) => { const q = new URLSearchParams(query.toString()); q.set("id", String(r.id)); return `/review/?${q}`; };
  return (
    <Page title="Review" note="Nothing is exported, published or sent until a person approves it here.">
      <div className="flex flex-wrap gap-4">
        <Pick name="Program" value={at.program} onChange={(v) => go({ program: v })} options={[["", "All programs"], ...Object.entries(programs)]} />
        <Pick name="Product" value={at.sku} onChange={(v) => go({ sku: v })} options={[["", "All products"], ...[...new Set(data.map((r) => r.sku))].sort().map((s) => [s, s] as [string, string])]} />
        <Pick name="Status" value={at.status} onChange={(v) => go({ status: v })} options={[["all", "All"], ...Object.entries(STATUS)]} />
      </div>
      {rows.length === 0 ? <p>{data.length ? "No draft matches these filters." : <>There are no drafts yet. <Link className="text-accent underline" href="/run/">Run a program</Link>.</>}</p> : (
        <Table label="Drafts" head={["Product", "Channel", "Draft", "Judge score", "Flags", "Status"]}>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="whitespace-nowrap">{r.sku}</td>
              <td className="whitespace-nowrap">{CHANNELS[r.channel] ?? r.channel}</td>
              <td className="min-w-56"><Link className="text-accent underline" href={link(r)}>{r.title}</Link></td>
              <td className="tabular-nums">{r.score}</td>
              <td className={r.flags.length ? "font-medium text-bad" : ""}>{r.flags.length || "None"}</td>
              <td><Badge status={r.status} /></td>
            </tr>
          ))}
        </Table>
      )}
    </Page>
  );
}
export default function ReviewPage() { return <Suspense><Review /></Suspense>; }
