"use client";
import Link from "@/components/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Progress, type Point } from "@/components/progress";
import { ScoreChart } from "@/components/scores";
import { Page, Section, Table, Waiting } from "@/components/ui";
import { CHANNELS, label, safe, useApi, type Json, type Scores } from "@/lib/api";

type Gap = {
  check: string; pillar: string; label: string; ours: number; leader: number | null; behind: number;
  lift: number; priority: string; fix: string; channel: string; needs_person: boolean;
};
type Attributes = { [k: string]: Json };
type Product = {
  sku: string; name: string; page_source: string; progress: Point[]; gaps: Gap[]; questions: string[]; ours: Scores;
  theirs: Scores | null; projected: Scores | null;
  leader: { name: string; url: string; google_rank: number | null; source: string; ai_share: number | null; attributes: Attributes } | null;
  trending: { name: string; url: string; phrases: string[]; attributes: Attributes; images: string[]; videos: string[] }[];
};
const percent = (n: number) => `${Math.round(n * 100)}%`;
const list = (v: Json | undefined) => (Array.isArray(v) && v.length ? v.map(String).join(", ") : "None found");

function Out({ url, children }: { url: string; children: string }) {
  return <a className="text-accent underline [overflow-wrap:anywhere]" href={safe(url)} target="_blank" rel="noreferrer noopener">{children}</a>;
}

function Detail() {
  const sku = useSearchParams().get("sku") ?? "";
  const { data: p, error } = useApi<Product>(`products/${encodeURIComponent(sku)}`);
  if (!p) return <Page title={sku}><Waiting error={error} what="the audit" /></Page>;
  const leader = p.leader?.name ?? "Leading page";
  return (
    <Page title={p.name} note={p.page_source === "feed"
      ? "Our page could not be read, so its score comes from the text in the inventory feed."
      : "Our score comes from the live product page."}>
      <p><Link className="text-accent underline" href={`/review/?sku=${encodeURIComponent(p.sku)}`}>Review the drafts for this product</Link></p>
      <div>
        <ScoreChart ours={p.ours} theirs={p.theirs} projected={p.projected} leader={leader} />
        {p.projected && <p className="mt-2 max-w-[75ch] text-sm text-soft">The score of the new draft counts only what the page itself can change. AI citations also depend on other sites naming the brand, so that part is not assumed.</p>}
      </div>
      {p.progress.length > 1 && (
        <Section title="Overall score over time">
          <Progress points={p.progress} ours="Our page" leader={leader} />
        </Section>
      )}
      <Section title="What to fix first" note="Gaps to the leading page come first, then what neither page does yet. The gain is in points of the overall score.">
        <Table label="Gap matrix" head={["Gain", "Check", "Ours", leader, "Fix", "Where"]}>
          {p.gaps.map((g) => (
            <tr key={g.check}>
              <td className="whitespace-nowrap tabular-nums">+{g.lift}</td>
              <td className="font-medium">{g.label}</td>
              <td className="tabular-nums">{percent(g.ours)}</td>
              <td className="tabular-nums">{g.leader === null ? "Not measured" : percent(g.leader)}</td>
              <td className="min-w-60">{g.fix}{g.needs_person && <span className="block text-soft">A person has to do this.</span>}</td>
              <td>{CHANNELS[g.channel] ?? label(g.channel)}</td>
            </tr>
          ))}
        </Table>
      </Section>
      {p.leader && (
        <Section title={`What ${leader} does`}>
          <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2">
            {([
              ["Page", <Out key="u" url={p.leader.url}>{p.leader.url}</Out>],
              ["Google position", p.leader.google_rank ?? "Not measured. This needs a Google search key."],
              ["Named by AI engines", p.leader.ai_share === null ? "Not measured" : `${percent(p.leader.ai_share)} of answers`],
              ["Amount per serving", String(p.leader.attributes.dosage_per_serving || "Not stated")],
              ["Seals", list(p.leader.attributes.third_party_seals)],
              ["Phrases it uses", list(p.leader.attributes.key_phrases)],
              ["Doubts it answers", list(p.leader.attributes.objections_answered)],
              ["Its claims (not checked)", list(p.leader.attributes.benefit_claims)],
            ] as const).map(([k, v]) => <div key={k}><dt className="text-soft">{k}</dt><dd>{v}</dd></div>)}
          </dl>
        </Section>
      )}
      <Section title="Trending products" note="Pictures and videos belong to these brands. Use them as reference only.">
        {p.trending.length === 0 ? <p>No trending product page was found.</p> : (
          <Table label="Trending products" head={["Product", "Phrases", "Seals", "Reference media"]}>
            {p.trending.map((t) => (
              <tr key={t.url}>
                <td><Out url={t.url}>{t.name}</Out></td>
                <td className="min-w-56">{list(t.phrases)}</td>
                <td>{list(t.attributes.third_party_seals)}</td>
                <td>
                  <ul>
                    {t.images.slice(0, 3).map((u, i) => <li key={u}><Out url={u}>{`Picture ${i + 1}`}</Out></li>)}
                    {t.videos.map((u, i) => <li key={u}><Out url={u}>{`Video ${i + 1}`}</Out></li>)}
                  </ul>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Section>
      <Section title="Questions shoppers ask">
        <ul className="list-disc space-y-1 pl-5">{p.questions.map((q) => <li key={q}>{q}</li>)}</ul>
      </Section>
    </Page>
  );
}
export default function ProductPage() { return <Suspense><Detail /></Suspense>; }
