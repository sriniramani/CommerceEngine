import { Check, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { openAsk } from "../Assistant";
import { Dose } from "../Cart";
import { add, api, each, set, toggleCompare, usd, useApi, useShop, type CartView, type Detail, type Evidence } from "../lib";
import { A, FsaTag, Grid, HeldNote, Oops, Out, Photo, Product as Tile, Stars, Wait } from "../ui";

const BARS: Record<string, number> = { nutrient: 4, some: 3, unclear: 2, not_shown: 1 };

/** The label's own panel, set the way the package prints it. */
function Facts({ d }: { d: Detail }) {
  return (
    <section aria-label="Supplement facts" className="num border-2 border-ink bg-white p-3">
      <h2 className="border-b border-ink pb-1 !font-sans text-[1.9rem] font-black tracking-tight">Supplement Facts</h2>
      <p className="pt-1 text-[15px]">Serving size: {d.serving_size}</p>{d.card.servings && <p className="text-[15px]">Servings per container: {Math.round(d.card.servings * 10) / 10}</p>}
      <table className="mt-1.5 w-full border-t-[10px] border-ink text-[15px]"><thead><tr className="border-b-4 border-ink text-left text-sm"><th scope="col" className="py-1">Amount per serving</th><td className="w-24" /><th scope="col" className="w-20 text-right">% DV</th></tr></thead>
        <tbody>{d.facts.map((i, n) => <tr key={n} className="border-b border-[#8b9299] align-top"><th scope="row" className="py-1.5 pr-2 text-left font-semibold">{i.name}</th><td className="py-1.5">{i.amount ? `${i.amount} ${i.unit}` : "Not listed"}</td><td className="py-1.5 text-right">{i.daily_value ? `${i.daily_value.replace(/%$/, "")}%` : "†"}</td></tr>)}</tbody></table>
      <p className="border-t-4 border-ink pt-1.5 text-sm">† No daily value given on the label.</p>
      {d.other_ingredients && <p className="mt-2 text-sm"><b>Other ingredients:</b> {d.other_ingredients}</p>}
    </section>
  );
}

function Evidence({ rows }: { rows: Evidence[] }) {
  const [all, setAll] = useState(false);
  return (
    <section aria-labelledby="ev"><h2 id="ev" className="text-3xl">What the evidence says</h2><p className="mt-2 max-w-2xl text-soft">NIH's words about each ingredient. The grade is ours, from that wording. It isn't about this brand.</p>
      <ul className="mt-5 divide-y divide-line border-y border-line">{(all ? rows : rows.slice(0, 5)).map((e, i) => (
        <li key={i} className="grid gap-x-8 gap-y-1.5 py-4 md:grid-cols-[15rem_1fr]">
          <div><p className="font-semibold">{e.need}</p><p className="text-[15px] text-soft">{e.ingredient}</p>
            <p className="mt-1.5 flex items-center gap-2 text-sm font-medium"><span aria-hidden className="flex gap-0.5">{[1, 2, 3, 4].map((n) => <span key={n} className={`h-3.5 w-1.5 rounded-sm ${n <= BARS[e.grade]! ? "bg-leaf" : "bg-line"}`} />)}</span>{e.label}</p></div>
          <p>“{e.quote}” <Out href={e.url}>Read it at NIH</Out></p></li>))}</ul>
      {rows.length > 5 && <button className="btn btn-line mt-4" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length}`}</button>}
    </section>
  );
}

/** Checks this one product against the shopper's notes, before it goes in the cart. */
function ForYou({ sku, asks }: { sku: string; asks: string[] }) {
  const { about } = useShop(), [found, setFound] = useState<{ about: string; review: CartView["review"] } | null>(null);
  useEffect(() => { let live = true; if (about) void api<CartView>("/api/cart", { items: { [sku]: 1 }, about_me: about }).then((d) => live && setFound({ about, review: d.review }), () => {}); return () => { live = false; }; }, [sku, about]);
  if (!about) return asks.length ? <div className="rounded-lg bg-hold-bg p-4"><p className="font-semibold text-hold">Ask first if you are someone who:</p><ul className="mt-1.5 list-disc space-y-0.5 pl-5 text-[15px]">{asks.map((a) => <li key={a}>{a}</li>)}</ul><button className="link mt-2 font-medium" onClick={() => set({ panel: "notes" })}>Check it against my medicines</button></div>
    : <p className="text-[15px] text-soft"><button className="link font-medium" onClick={() => set({ panel: "notes" })}>Check it against my medicines</button></p>;
  if (found?.about !== about) return <p className="text-soft">Checking your notes…</p>;
  const { problems, verdict } = found.review;
  return problems.length ? <HeldNote level={verdict === "stop" ? "stop" : "ask"} rows={problems.map((p) => ({ name: "", why: p.text, quote: p.quote, url: p.url }))} />
    : <p className="flex gap-2 rounded-lg bg-mist p-3"><Check aria-hidden className="size-6 shrink-0 text-leaf" />Our checks found no problem with your health notes.</p>;
}

export default function Product({ id }: { id: string }) {
  const { data: d, error } = useApi<Detail>(`/api/product/${encodeURIComponent(id)}`), { cart, compare } = useShop(), [n, setN] = useState(1);
  if (error) return <div className="wrap"><Oops text={error} /></div>;
  if (!d) return <Wait />;
  const c = d.card;
  return (
    <div className="wrap space-y-16 py-8" data-agent-sku={c.sku} data-agent-price={(c.price_cents / 100).toFixed(2)} data-agent-fsa={c.fsa.status} data-agent-fsa-eligible={c.fsa.status === "eligible"}>
      <div className="grid gap-8 lg:grid-cols-[1fr_1.05fr] lg:gap-14">
        <div className="lg:sticky lg:top-24 lg:self-start"><Photo c={c} size={800} eager className="panel aspect-square p-6" /></div>
        <div className="space-y-5">
          <nav aria-label="Breadcrumb" className="text-[15px] text-soft"><A to="/shop" className="link">Shop</A> / <A to={`/shop?brand=${encodeURIComponent(c.brand)}`} className="link">{c.brand}</A></nav>
          <h1 className="text-[clamp(2rem,3.6vw,2.9rem)]">{c.name}</h1>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2"><Stars c={c} /><span className="text-soft">{c.size}</span></div>
          <div className="num flex flex-wrap items-baseline gap-x-4"><span className="text-4xl font-semibold">{usd(c.price_cents)}</span>{each(c) && <span className="text-lg text-soft">{each(c)} a serving</span>}</div>
          <p className="text-[15px]"><FsaTag fsa={c.fsa} /> <span className="text-soft">{c.fsa.why}</span> <Out href={c.fsa.url}>IRS</Out></p>
          <div className="flex flex-wrap gap-2"><label><span className="sr-only">Quantity</span><select className="field num !w-20" value={n} onChange={(e) => setN(Number(e.target.value))}>{[1, 2, 3, 4, 5, 6].map((x) => <option key={x}>{x}</option>)}</select></label>
            <button className="btn btn-main flex-1 !px-8" data-agent-action="add-to-cart" data-agent-target={c.sku} onClick={() => add(c.sku, n)}>Add to cart{cart[c.sku] ? ` (${cart[c.sku]} there now)` : ""}</button>
            <button className="btn btn-line" aria-pressed={compare.includes(c.sku)} onClick={() => toggleCompare(c.sku)}>{compare.includes(c.sku) ? "Comparing" : "Compare"}</button></div>
          <ForYou sku={c.sku} asks={d.ask_first} />
          {d.cheaper[0] && <p className="rounded-lg bg-mist p-4"><b>Same ingredient, lower cost.</b> <A to={d.cheaper[0].url} className="link">{d.cheaper[0].name}</A> is {each(d.cheaper[0])} a serving.</p>}
          {d.limits.length > 0 && <section aria-label="Daily limits"><h2 className="mb-3 text-2xl">One serving against the adult daily limit</h2><ul className="space-y-3">{d.limits.map((l) => <Dose key={l.nutrient} nutrient={l.nutrient} amount={l.text} limit={l.limit} percent={l.percent} />)}</ul></section>}
          {d.facts.length > 0 ? <Facts d={d} /> : <div className="panel p-4"><h2 className="text-2xl">What's in it</h2><p className="mt-1.5">{d.ingredients.length ? `Active ingredient: ${d.ingredients.join(", ")}` : "The catalog lists no active ingredient."}</p><p className="mt-1.5 text-soft">Follow the Drug Facts on the package. We don't hold its full text.</p></div>}
          {d.directions && <section><h2 className="text-2xl">How the label says to use it</h2><p className="mt-2">{d.directions}</p></section>}
          {d.warnings && <section><h2 className="text-2xl">Label warnings</h2><p className="mt-2">{d.warnings}</p></section>}
          {d.california && <p className="rounded-lg border border-ink p-3 text-[15px]"><b>California:</b> {d.california}</p>}
          <button className="btn btn-leaf w-full" onClick={() => openAsk("What is in this, and how do I take it?")}><Sparkles aria-hidden className="size-5" />Ask about this product</button>
          <p className="text-sm text-soft">{d.price_date ? <>Price read on {d.price_date} from <Out href={d.store_url}>{d.store}</Out>. {c.rating && "Ratings are from that page too. "}<Out href={d.label_url}>Label at NIH</Out></> : `From the ${d.store}.`}</p>
        </div>
      </div>
      {d.evidence.length > 0 && <Evidence rows={d.evidence} />}
      {d.similar.length > 0 && <section><h2 className="mb-5 text-3xl">Similar products</h2><Grid>{d.similar.map((s) => <Tile key={s.sku} c={s} />)}</Grid></section>}
    </div>
  );
}
