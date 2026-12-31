"use client";
import Link from "@/components/link";
import { useState } from "react";
import { Button, Page, Pick, Problem, Waiting } from "@/components/ui";
import { CHANNELS, call, label, useApi } from "@/lib/api";

type Action = {
  id: number; sku: string; product: string; channel: string; priority: string; lift: number; title: string;
  steps: string; keywords: string[]; status: string;
};
const STATE: Record<string, string> = {
  accepted: "Accepted, a draft is made", dismissed: "Dismissed", done: "Done", needs_person: "Waiting for a person",
};

export default function Actions() {
  const { data, error, load } = useApi<Action[]>("actions");
  const [sku, setSku] = useState("");
  const [problem, setProblem] = useState("");
  if (!data) return <Page title="Action center"><Waiting error={error} what="the plan" /></Page>;
  const products = [...new Map(data.map((a) => [a.sku, a.product]))];
  const set = async (a: Action, status: string) => {
    try { await call(`actions/${a.id}/${status}`, {}); setProblem(""); await load(); }
    catch (e) { setProblem((e as Error).message); }
  };
  return (
    <Page title="Action center" note="The plan for each product, with the biggest expected gain first. Dismissed tasks get no draft in the next run.">
      <Pick name="Product" value={sku} onChange={setSku} options={[["", "All products"], ...products as [string, string][]]} />
      {problem && <Problem>{problem}</Problem>}
      {data.length === 0 && <p>There is no plan yet. <Link href="/run/" className="text-accent underline">Run the audit</Link>.</p>}
      <ol className="space-y-3">
        {data.filter((a) => !sku || a.sku === sku).map((a) => (
          <li key={a.id} className="rounded-lg border border-line bg-card p-4">
            <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
              <div>
                <h2 className="font-semibold">{a.title}</h2>
                <p className="text-sm text-soft">{a.product}, {CHANNELS[a.channel] ?? label(a.channel)}</p>
              </div>
              <p className="text-right"><span className="text-lg font-semibold tabular-nums">+{a.lift}</span> <span className="text-sm text-soft">points, {a.priority} priority</span></p>
            </div>
            <details className="mt-2">
              <summary className="text-sm text-accent">Steps</summary>
              <p className="mt-2 max-w-[75ch] whitespace-pre-line text-sm">{a.steps}</p>
              {a.keywords.length > 0 && <p className="mt-2 max-w-[75ch] text-sm"><span className="text-soft">Phrases to use: </span>{a.keywords.join(", ")}</p>}
            </details>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <span className="text-sm">{STATE[a.status] ?? label(a.status)}</span>
              {a.status === "accepted" && <Button onClick={() => set(a, "dismissed")}>Dismiss</Button>}
              {a.status === "dismissed" && <Button onClick={() => set(a, "accepted")}>Accept</Button>}
              {a.status === "needs_person" && <Button onClick={() => set(a, "done")}>Mark as done</Button>}
            </div>
          </li>
        ))}
      </ol>
    </Page>
  );
}
