import { ArrowRight, Mic, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { openAsk } from "../Assistant";
import { add, api, usd, useApi, type Home as Data, type Picks } from "../lib";
import { A, Grid, Oops, Out, Photo, Product } from "../ui";

const TRY = [["Bones", "Bones and teeth"], ["Sleep", "Sleep"], ["Joints", "Joints"], ["Skin", "Skin, hair and nails"]] as const;

/** A working example of the picks, on real products, that changes as the visitor taps. */
function Live() {
  const [n, setN] = useState(0), [picks, setPicks] = useState<Picks | null>(null);
  useEffect(() => { let live = true; void api<Picks>("/api/match", { need: TRY[n]![1] }).then((d) => live && setPicks(d), () => {}); return () => { live = false; }; }, [n]);
  return (
    <section aria-label="Example picks" className="panel overflow-hidden shadow-[0_24px_60px_-20px_rgba(30,58,95,.28)]">
      <div className="flex border-b border-line" role="group" aria-label="Choose a need">{TRY.map(([t], i) => <button key={t} aria-pressed={i === n} onClick={() => setN(i)} className="min-h-12 flex-1 border-b-[3px] border-transparent font-medium text-soft hover:text-ink aria-pressed:border-leaf aria-pressed:text-ink">{t}</button>)}</div>
      <ul className="min-h-64 divide-y divide-line">{(picks?.choices ?? []).map(({ card: c, tag, why }, i) => (
        <li key={c.sku} className="rise flex items-center gap-4 p-4" style={{ animationDelay: `${i * 60}ms` }}><Photo c={c} eager className="size-20 shrink-0" />
          <div className="min-w-0 flex-1"><p className="text-sm font-semibold text-leaf">{tag}</p><A to={c.url} className="line-clamp-2 leading-snug font-semibold hover:underline">{c.name}</A><p className="text-sm text-soft">{why}</p></div>
          <div className="num text-right"><p className="text-lg font-semibold">{usd(c.price_cents)}</p><button className="link text-sm font-medium" aria-label={`Add ${c.name} to cart`} onClick={() => add(c.sku)}>Add</button></div></li>))}</ul>
      {picks?.sources[0] && <blockquote className="border-t border-line bg-sand px-4 py-3 text-[15px]">“{picks.sources[0].quote}” <Out href={picks.sources[0].url}>NIH on {picks.sources[0].name}</Out></blockquote>}
    </section>
  );
}

export default function Home() {
  const { data, error } = useApi<Data>("/api/home"), [q, setQ] = useState("");
  return (
    <>
      <section className="wrap grid grid-cols-[minmax(0,1fr)] items-center gap-10 py-10 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:gap-16 lg:py-16">
        <div>
          <h1 className="text-[clamp(2.6rem,5.6vw,4.5rem)] text-navy">Know what you're taking.</h1>
          <p className="mt-5 max-w-lg text-lg text-soft">Real labels, NIH evidence and your own medicines, checked before anything goes in your cart.</p>
          <form className="mt-7 flex max-w-xl items-center gap-2 rounded-xl border border-[#8b9299] bg-white p-1.5 shadow-sm focus-within:outline-3 focus-within:outline-offset-2 focus-within:outline-[#5a9bd8]" onSubmit={(e) => { e.preventDefault(); openAsk(q); setQ(""); }}>
            <Sparkles aria-hidden className="ml-2 size-5 shrink-0 text-leaf" />
            <input className="min-h-11 min-w-0 flex-1 bg-transparent outline-none" value={q} maxLength={300} onChange={(e) => setQ(e.target.value)} aria-label="What do you need?" placeholder="What do you need? Try “help me sleep”" />
            <button type="submit" className="btn btn-main">{q ? "Ask" : <><Mic aria-hidden className="size-5" /><span>Ask<span className="max-sm:sr-only"> or talk</span></span></>}</button>
          </form>
          <p className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-[15px]"><A to="/match" className="link font-medium">Answer a few questions instead</A><A to="/shop" className="link font-medium">Browse {data ? data.products.toLocaleString() : "all"} products</A></p>
        </div>
        <Live />
      </section>
      {error && <div className="wrap"><Oops text={error} /></div>}
      <section className="border-y border-line bg-white py-12"><div className="wrap">
        <h2 className="text-3xl">Shop by need</h2>
        <ul className="mt-6 grid grid-cols-2 gap-x-8 sm:grid-cols-3 lg:grid-cols-4">{(data?.needs ?? []).map((n) => (
          <li key={n.value}><A to={`/shop?need=${n.value}`} className="group flex min-h-13 items-center justify-between gap-2 border-b border-line py-2.5 font-medium hover:border-ink"><span>{n.label}</span><span className="num text-sm text-soft">{n.count}</span></A></li>))}</ul>
      </div></section>
      <section className="wrap py-14"><div className="mb-6 flex flex-wrap items-end justify-between gap-3"><h2 className="text-3xl">Well rated, across brands</h2><A to="/shop?sort=rating" className="link inline-flex items-center gap-1 font-medium">See all ratings<ArrowRight aria-hidden className="size-4" /></A></div>
        <Grid>{data?.popular.map((c) => <Product key={c.sku} c={c} />)}</Grid></section>
      <section className="bg-navy py-14 text-white"><div className="wrap grid items-center gap-8 lg:grid-cols-[1fr_auto]">
        <div><h2 className="text-4xl">Don't lose your FSA money</h2><p className="mt-3 max-w-2xl text-lg text-[#d5dfea]">For {data?.fsa.year ?? 2027}, up to {usd(data?.fsa.carryover_cents ?? 70000).replace(".00", "")} can carry over if your plan allows it. See what's at risk, and use it on things you need.</p></div>
        <A to="/fsa" className="btn !min-h-13 bg-white !px-7 text-navy hover:bg-mist">Open the planner</A></div></section>
      {data && data.tested.length > 0 && <section className="wrap py-14"><div className="mb-6 flex flex-wrap items-end justify-between gap-3"><div><h2 className="text-3xl">Contents tested by an outside lab</h2><p className="mt-2 text-soft">The label carries a USP or NSF contents seal.</p></div><A to="/shop?tested=true" className="link font-medium">See them all</A></div>
        <Grid>{data.tested.slice(0, 4).map((c) => <Product key={c.sku} c={c} />)}</Grid></section>}
    </>
  );
}
