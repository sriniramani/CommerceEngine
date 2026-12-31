"use client";
import { useState } from "react";
import { Bar, Legend } from "@/components/scores";
import { Progress, type Point } from "@/components/progress";
import { Page, Pick, Section, Table, Waiting } from "@/components/ui";
import { label, safe, useApi } from "@/lib/api";

type Visibility = {
  progress: Point[];
  engines: Record<string, { answers: number; us: number; leader: number }>;
  kinds: [string, number][];
  sources: { url: string; site: string; kind: string; count: number; skus: string[] }[];
  prompts: { sku: string; engine: string; prompt: string; kind: string; answer: string; urls: string[]; us: boolean; leader: boolean }[];
};

export default function Visible() {
  const { data, error } = useApi<Visibility>("visibility");
  const [picked, setSku] = useState<string | null>(null);
  if (!data) return <Page title="AI visibility"><Waiting error={error} what="the answers" /></Page>;
  const engines = Object.entries(data.engines);
  const skus = [...new Set(data.prompts.map((p) => p.sku))];
  const sku = picked ?? skus[0] ?? "";
  const share = (n: number, of: number) => (of ? Math.round((100 * n) / of) : 0);
  return (
    <Page title="AI visibility" note="Who the AI engines name when shoppers ask, and which pages they rely on. Search volume for these questions isn't available from the engines, so none is shown.">
      {engines.length === 0 && <p>No AI engine has been asked yet.</p>}
      {engines.length > 0 && (
        <Section title="Share of answers that name each brand, in %">
          <div className="space-y-4 rounded-lg border border-line bg-card p-4">
            <Legend ours="Our brand" leader="The leading brand" plan={false} />
            {engines.map(([name, e]) => (
              <div key={name} className="grid gap-2 sm:grid-cols-[14rem_1fr]">
                <p className="text-sm font-medium">{name}<span className="block font-normal text-soft">{e.answers} answers</span></p>
                <div className="space-y-1">
                  <Bar kind="ours" value={share(e.us, e.answers)} name="Our brand" />
                  <Bar kind="leader" value={share(e.leader, e.answers)} name="The leading brand" />
                </div>
              </div>
            ))}
          </div>
        </Section>
      )}
      {data.progress.length > 1 && (
        <Section title="Share of answers over time, in %">
          <Progress points={data.progress} ours="Our brand" leader="Leading brands" unit="%" />
        </Section>
      )}
      <Section title="Pages the engines cite" note={`Being mentioned on these pages helps most. By kind: ${data.kinds.map(([k, n]) => `${label(k).toLowerCase()} ${n}`).join(", ") || "none"}.`}>
        <Table label="Cited pages" head={["Times cited", "Page", "Kind", "Products"]}>
          {data.sources.map((s) => (
            <tr key={s.url}>
              <td className="tabular-nums">{s.count}</td>
              <td className="[overflow-wrap:anywhere]"><a className="text-accent underline" href={safe(s.url)} target="_blank" rel="noreferrer noopener">{s.url.replace(/^https?:\/\/(www\.)?/, "")}</a></td>
              <td>{label(s.kind)}</td><td>{s.skus.join(", ")}</td>
            </tr>
          ))}
        </Table>
      </Section>
      <Section title="Questions and answers">
        <Pick name="Product" value={sku} onChange={setSku} options={[["", "All products"], ...skus.map((s) => [s, s] as [string, string])]} />
        <ul className="mt-3 divide-y divide-line rounded-lg border border-line bg-card">
          {data.prompts.filter((p) => !sku || p.sku === sku).map((p, i) => (
            <li key={i} className="px-4 py-3">
              <details>
                <summary>{p.prompt} <span className="text-sm text-soft">{p.engine}. {p.us ? "Names us" : "Doesn't name us"}{p.leader ? ", names the leader" : ""}.</span></summary>
                <p className="mt-2 max-w-[75ch] whitespace-pre-line text-sm">{p.answer}</p>
              </details>
            </li>
          ))}
        </ul>
      </Section>
    </Page>
  );
}
