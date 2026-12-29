import { type FormEvent, useState } from "react";
import { api } from "../lib";
import { Badge, Button, Choice, Field, Notice, card, input } from "../ui";
import { Release } from "./Studio";

interface Market {
  status: "AVAILABLE" | "UNAVAILABLE";
  simulated?: boolean;
  source?: string;
  our_price_cents?: number;
  category_average_cents?: number | null;
  best_seller_rank?: number | null;
  competitors?: { name: string; price_cents: number }[];
}
interface Kit {
  status: "HELD" | "FAILED";
  problems: string[];
  channels: { channel: string; ready: number; items: number; missing: string[] }[];
  market: Record<string, Market>;
  pages: { item: string; name: string; html: string }[];
  trace_id: string;
}

const money = (cents?: number | null) => (cents ? `$${(cents / 100).toFixed(2)}` : "Unknown");

function Prices({ kit }: { kit: Kit }) {
  const rows = kit.pages.map((p) => ({ ...p, m: kit.market[p.item] })).filter((r) => r.m?.status === "AVAILABLE");
  if (!rows.length) return null;
  const rivals = rows[0].m.competitors ?? [];
  return (
    <div className={`${card} p-5`}>
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="font-semibold">Prices against competitors</h2>
        {rows.some((r) => r.m.simulated) && <Badge tone="warn">Simulated</Badge>}
      </div>
      <div className="mt-3 overflow-x-auto" tabIndex={0} role="region" aria-label="Prices against competitors">
        <table className="w-full min-w-[44rem] text-left text-sm">
          <thead className="text-slate-600">
            <tr>
              <th className="py-2 pr-4 font-medium">Item</th>
              <th className="py-2 pr-4 text-right font-medium">Our price</th>
              {rivals.map((c) => (
                <th key={c.name} className="py-2 pr-4 text-right font-medium">{c.name}</th>
              ))}
              <th className="py-2 pr-4 text-right font-medium">Average</th>
              <th className="py-2 text-right font-medium">Sales rank</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 tabular-nums">
            {rows.map((r) => (
              <tr key={r.item}>
                <th scope="row" className="py-3 pr-4 font-medium">{r.name}</th>
                <td className="py-3 pr-4 text-right font-semibold">{money(r.m.our_price_cents)}</td>
                {rivals.map((c, n) => (
                  <td key={c.name} className="py-3 pr-4 text-right">{money(r.m.competitors?.[n]?.price_cents)}</td>
                ))}
                <td className="py-3 pr-4 text-right">{money(r.m.category_average_cents)}</td>
                <td className="py-3 text-right">{r.m.best_seller_rank?.toLocaleString("en-US") ?? "Unknown"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

const REAL = "real values in place of the mock ones";

const NAMES: Record<string, string> = {
  amazon: "Amazon",
  walmart: "Walmart",
  target_plus: "Target Plus",
  shopify: "Shopify",
  google_merchant: "Google Merchant",
  acp_feed: "ChatGPT shopping feed",
};

/** Drafts of catalog items for every sales channel. This screen can't publish anything. */
export default function Channels({ adminKey }: { adminKey: string }) {
  const [items, setItems] = useState("1344, 1004, 2033, 1095");
  const [demo, setDemo] = useState(true);
  const [kit, setKit] = useState<Kit>();
  const [shown, setShown] = useState(0);
  const [height, setHeight] = useState(900);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const headers = { "X-Admin-Key": adminKey };

  async function make(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = { items: items.split(/[\s,]+/).filter(Boolean), demo_data: demo };
      setKit(await api<Kit>("POST", "/api/studio/kits", body, headers));
      setShown(0);
    } catch (err) {
      setKit(undefined);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const page = kit?.pages[shown];
  return (
    <div className="space-y-8 py-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Sales channels</h1>
        <p className="mt-1 text-slate-600">Make drafts for the website and marketplaces. Nothing is published.</p>
      </div>
      <form onSubmit={make} className={`${card} space-y-5 p-6`}>
        <Field label="Item numbers, up to 20" hint="Separate them with commas">
          <input
            className={input}
            required
            pattern="\s*\d{4}([\s,]+\d{4}){0,19}[\s,]*"
            title="Four-digit item numbers, separated by commas"
            value={items}
            onChange={(e) => setItems(e.target.value)}
          />
        </Field>
        <fieldset>
          <legend className="text-sm font-medium">For a demo</legend>
          <div className="mt-3">
            <Choice multiple selected={demo} onClick={() => setDemo(!demo)}>
              Simulate missing facts
            </Choice>
          </div>
        </fieldset>
        {error && <Notice tone="stop">{error}</Notice>}
        <Button type="submit" disabled={busy}>
          Make the drafts
        </Button>
      </form>

      {kit?.status === "FAILED" && (
        <Notice tone="stop">These drafts failed their check, so they aren't shown. {kit.problems.join(" ")}</Notice>
      )}
      {kit && page && (
        <section className="space-y-6" aria-label="Result">
          <Release key={kit.trace_id} id={kit.trace_id} headers={headers} file="sales-channels.zip" />
          <Prices kit={kit} />
          <div className={`${card} p-5`}>
            <h2 className="font-semibold">What each channel still needs</h2>
            <ul className="mt-2 divide-y divide-slate-200 text-sm leading-6">
              {kit.channels.map((c) => (
                <li key={c.channel} className="grid gap-x-6 gap-y-1 py-3 sm:grid-cols-[22rem_1fr]">
                  <span className="flex flex-wrap items-center gap-2 self-start font-medium">
                    {NAMES[c.channel] ?? c.channel}
                    <Badge tone={c.ready === c.items ? "go" : "warn"}>
                      {c.missing.length === 1 && c.missing[0] === REAL ? "Complete for the demo" : `${c.ready} of ${c.items} ready`}
                    </Badge>
                  </span>
                  <ul className="list-disc pl-5 text-slate-700">
                    {c.missing.map((m) => (
                      <li key={m}>{m.charAt(0).toUpperCase() + m.slice(1)}</li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          </div>
          <fieldset>
            <legend className="text-sm font-medium">Product page to preview</legend>
            <div className="mt-3 flex flex-wrap gap-3">
              {kit.pages.map((p, n) => (
                <Choice key={p.item} selected={n === shown} onClick={() => setShown(n)}>
                  {p.name}
                </Choice>
              ))}
            </div>
          </fieldset>
          <iframe
            title={`Preview of ${page.name}`}
            // No scripts can run in the preview. Same origin only lets us read its height.
            sandbox="allow-same-origin"
            srcDoc={page.html}
            style={{ height }}
            onLoad={(e) => setHeight(e.currentTarget.contentDocument?.documentElement.scrollHeight ?? 900)}
            className="w-full rounded-xl border border-slate-300 bg-white"
          />
        </section>
      )}
    </div>
  );
}
