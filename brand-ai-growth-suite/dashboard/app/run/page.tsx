"use client";
import Link from "@/components/link";
import { useState, type FormEvent } from "react";
import { Button, Page, Pick, Problem, field } from "@/components/ui";
import { call, useApi, type Overview } from "@/lib/api";

type Option = { key: string; name: string; start: string; hint?: string; choices?: [string, string][] };
const OPTIONS: Record<string, Option[]> = {
  aeo: [
    { key: "limit-skus", name: "How many best sellers", start: "1", hint: "1 to 10, if no product code is given." },
    { key: "only", name: "Steps", start: "", choices: [["", "Audit and drafts"], ["audit", "Audit only"], ["content", "Drafts only"]] },
  ],
  feeds: [{ key: "engines", name: "Engines", start: "openai,gemini,perplexity" }],
  openai_ads: [
    { key: "goal", name: "Goal", start: "clicks", choices: [["clicks", "Clicks"], ["views", "Views"], ["conversions", "Conversions"]] },
    { key: "budget", name: "Total budget in US dollars", start: "1500" },
    { key: "conversion-event", name: "Conversion event number", start: "", hint: "Only for the conversions goal." },
  ],
  meta_ads: [
    { key: "budget", name: "Total budget in US dollars", start: "900" },
    { key: "ad-account", name: "Ad account", start: "", hint: "Leave empty to use META_AD_ACCOUNT_ID." },
  ],
  google_ads: [
    { key: "budget", name: "Total budget in US dollars", start: "1500" },
    { key: "customer-id", name: "Customer number", start: "", hint: "Leave empty to use GOOGLE_ADS_CUSTOMER_ID." },
  ],
};

export default function Run() {
  const { data } = useApi<Overview>("overview");
  const [program, setProgram] = useState("aeo");
  const [sku, setSku] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ ok: boolean; output: string } | null>(null);
  const [problem, setProblem] = useState("");
  const options = OPTIONS[program];
  const start = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true); setDone(null); setProblem("");
    try {
      setDone(await call("run", {
        program, sku: sku.trim() || "ALL",
        options: Object.fromEntries(options.map((o) => [o.key, values[`${program}.${o.key}`] ?? o.start]).filter(([, v]) => v)),
      }));
    } catch (err) { setProblem((err as Error).message); }
    setBusy(false);
  };
  return (
    <Page title="Run a program" note="Every run ends with drafts in the review queue. No run can publish or send anything.">
      <form onSubmit={start} className="max-w-md space-y-4">
        <Pick name="Program" value={program} onChange={setProgram} options={Object.entries(data?.programs ?? { aeo: "Search and AI visibility" })} />
        <label className="block text-sm"><span className="mb-1 block text-soft">Product code</span>
          <input className={field} value={sku} onChange={(e) => setSku(e.target.value)} placeholder="All ten best sellers" /></label>
        {options.map((o) => {
          const id = `${program}.${o.key}`;
          const set = (v: string) => setValues({ ...values, [id]: v });
          return o.choices ? <Pick key={id} name={o.name} value={values[id] ?? o.start} options={o.choices} onChange={set} /> : (
            <label key={id} className="block text-sm"><span className="mb-1 block text-soft">{o.name}</span>
              <input className={field} value={values[id] ?? o.start} onChange={(e) => set(e.target.value)} />
              {o.hint && <span className="mt-1 block text-soft">{o.hint}</span>}</label>
          );
        })}
        {data?.mode === "live" && <p className="text-sm">This is live mode. The run uses paid search and AI calls.</p>}
        <Button main type="submit" disabled={busy}>{busy ? "Running…" : "Run"}</Button>
      </form>
      <div aria-live="polite" className="space-y-3">
        {problem && <Problem>{problem}</Problem>}
        {done && (
          <>
            <p className="font-medium">{done.ok ? <>The run has finished. <Link className="text-accent underline" href="/review/">Review the drafts</Link></> : "The run stopped with a problem:"}</p>
            <pre className="overflow-x-auto rounded-lg border border-line bg-card p-3 text-xs">{done.output}</pre>
          </>
        )}
      </div>
    </Page>
  );
}
