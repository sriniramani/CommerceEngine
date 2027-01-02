import { Minus, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { count, put, set, usd, useCart, useShop, type CartView } from "./lib";
import { A, Drawer, FsaTag, HeldNote, Photo } from "./ui";

export function Lines({ view }: { view: CartView }) {
  const { cart } = useShop();
  return <ul className="divide-y divide-line">{view.cards.filter((c) => cart[c.sku]).map((c) => (
    <li key={c.sku} className="flex gap-3 py-4" data-agent-sku={c.sku}>
      <Photo c={c} className="size-20 shrink-0 rounded border border-line p-1" />
      <div className="min-w-0 flex-1">
        <div className="flex justify-between gap-3"><A to={c.url} className="leading-snug font-semibold hover:underline">{c.name}</A><b className="num">{usd(c.price_cents * cart[c.sku]!)}</b></div>
        <p className="mb-2 text-sm text-soft">{c.size}</p>
        <div className="flex items-center justify-between gap-2"><FsaTag fsa={c.fsa} />
          <div className="flex items-center"><button className="btn btn-line !min-h-10 !rounded-r-none !px-2.5" aria-label={cart[c.sku] === 1 ? `Remove ${c.name}` : `One less ${c.name}`} onClick={() => put(c.sku, cart[c.sku]! - 1)}>{cart[c.sku] === 1 ? <Trash2 aria-hidden className="size-4" /> : <Minus aria-hidden className="size-4" />}</button>
            <span className="num grid h-10 w-10 place-items-center border-y border-[#a9aea9] bg-white font-semibold">{cart[c.sku]}</span>
            <button className="btn btn-line !min-h-10 !rounded-l-none !px-2.5" aria-label={`One more ${c.name}`} onClick={() => put(c.sku, cart[c.sku]! + 1)}><Plus aria-hidden className="size-4" /></button></div></div>
      </div>
    </li>))}</ul>;
}

/** The safety result. "No problem found" is only said about the rules that ran. */
export function Safety({ view }: { view: CartView }) {
  const { about } = useShop(), { verdict, problems, totals, notes, uncounted } = view.review;
  const row = (level: "stop" | "ask") => problems.filter((p) => p.level === level).map((p) => ({ name: "", why: p.text, quote: p.quote, url: p.url }));
  return (
    <section aria-label="Safety check" className="space-y-3">
      {verdict === "ok" && <p className="flex gap-2.5 rounded-lg bg-mist p-3"><ShieldCheck aria-hidden className="size-6 shrink-0 text-leaf" /><span><b>Our checks found no problem</b> with these together{about ? " or with your health notes" : ""}.</span></p>}
      {verdict === "stop" && <p className="font-semibold text-stop">Please don't buy these together.</p>}
      <HeldNote rows={row("stop")} level="stop" />
      {row("ask").length > 0 && <p className="font-semibold text-hold">Ask a pharmacist or doctor first.</p>}
      <HeldNote rows={row("ask")} />
      {!about && <p className="text-[15px] text-soft">Do you take any medicines? <button className="link font-medium" onClick={() => set({ panel: "notes" })}>Add health notes</button> and we'll check those too.</p>}
      {totals.length > 0 && <details><summary className="link font-medium">Daily amounts added up</summary>
        <ul className="mt-3 space-y-2.5">{totals.map((t) => <Dose key={t.nutrient} {...t} />)}</ul>
        <p className="mt-2 text-sm text-soft">{view.review.note}{uncounted.length > 0 && ` ${uncounted.length} ${uncounted.length === 1 ? "item has" : "items have"} an amount we couldn't read.`}</p></details>}
      {notes.map((n) => <p key={n} className="text-sm text-soft">{n}</p>)}
    </section>
  );
}

export const Dose = ({ nutrient, amount, limit, percent }: { nutrient: string; amount: string; limit: string; percent: number }) => (
  <li><div className="num flex justify-between gap-3 text-[15px]"><span className="font-medium">{nutrient}</span><span>{amount} of {limit}</span></div>
    <div className="mt-1 h-2 overflow-hidden rounded-full bg-sand" role="img" aria-label={`${percent}% of the adult daily limit`}><div className={`h-full rounded-full ${percent > 100 ? "bg-stop" : percent > 70 ? "bg-[#c98a1b]" : "bg-leaf"}`} style={{ width: `${Math.min(percent, 100)}%` }} /></div></li>
);

export function Cart() {
  const { panel, cart } = useShop(), { data, error, fresh } = useCart(), n = count(cart);
  const q = data?.quote;
  return (
    <Drawer open={panel === "cart"} close={() => set({ panel: "" })} title="Your cart">
      {!n ? <div className="p-8 text-center"><p className="mb-4 text-soft">Your cart is empty.</p><A to="/shop" className="btn btn-main" onClick={undefined}>Start shopping</A></div> : <>
        <div className="flex-1 overflow-y-auto px-5">
          {error && <p role="alert" className="my-4 rounded-lg bg-stop-bg p-3 text-stop">{error}</p>}
          {data && <>{q && q.to_free_cents > 0 && <p className="mt-4 rounded-lg bg-sand p-3 text-[15px]">Add <b className="num">{usd(q.to_free_cents)}</b> for free shipping.</p>}
            <Lines view={data} /><div className="border-t border-line py-4"><Safety view={data} /></div></>}
        </div>
        <footer className="num space-y-1.5 border-t border-line bg-white p-5">
          {q && q.fsa.eligible > 0 && <p className="flex justify-between text-[15px] text-leaf-deep"><span>FSA or HSA can usually pay</span><b>{usd(q.fsa.eligible)}</b></p>}
          <p className="flex justify-between text-lg"><span>Total before tax</span><b>{fresh ? q?.total : "…"}</b></p>
          <A to="/checkout" className="btn btn-main mt-2 w-full" data-agent-action="open-checkout">Review and check out</A>
        </footer></>}
    </Drawer>
  );
}
