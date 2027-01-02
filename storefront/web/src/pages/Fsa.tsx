import { useEffect, useState } from "react";
import { add, api, set, usd, useApi, useShop, type FsaPlan, type Home } from "../lib";
import { Grid, Oops, Out, Product } from "../ui";

const RULES = [
  ["Usually eligible", "Over-the-counter medicines, bandages, and home devices such as thermometers and blood pressure monitors."],
  ["Letter needed", "Vitamins and supplements. They count only to treat a condition a physician has diagnosed, with a practitioner's recommendation."],
  ["Ask your plan", "Everything IRS guidance doesn't clearly cover, such as home aids, braces and toothpaste."],
] as const;
const cents = (s: string, most: number) => Math.min(Math.max(Math.round(Number(s) * 100) || 0, 0), most);

export default function Fsa() {
  const { data: home } = useApi<Home>("/api/home"), { about } = useShop();
  const [balance, setBalance] = useState("1450"), [carries, setCarries] = useState(true), [carry, setCarry] = useState("700"), [needs, setNeeds] = useState<string[]>([]);
  const [plan, setPlan] = useState<FsaPlan | null>(null), [error, setError] = useState("");
  const b = cents(balance, 1_000_000), c = carries ? cents(carry, 70_000) : 0;
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => void api<FsaPlan>("/api/fsa", { balance_cents: b, carryover_cents: c, needs, about_me: about }).then((d) => live && (setPlan(d), setError("")), (e: Error) => live && setError(e.message)), 150);
    return () => { live = false; clearTimeout(t); };
  }, [b, c, needs, about]);
  const safe = Math.min(b, c), used = plan?.spent_cents ?? 0, risk = plan?.still_at_risk_cents ?? 0, wide = (x: number) => `${b ? (x / b) * 100 : 0}%`;
  return (
    <div className="wrap py-10">
      <h1 className="text-[clamp(2.2rem,4.5vw,3.5rem)] text-navy">See what you could lose, then use it well</h1>
      <p className="mt-3 max-w-2xl text-lg text-soft">In {home?.fsa.year ?? 2027} you can put up to {usd(home?.fsa.limit_cents ?? 350000)} in a health FSA. Up to {usd(home?.fsa.carryover_cents ?? 70000)} can carry over, if your plan allows it. {home && <Out href={home.fsa.url}>IRS, section 3.16</Out>}</p>
      <div className="mt-8 grid gap-8 lg:grid-cols-[24rem_1fr]">
        <form className="panel space-y-5 self-start p-5" onSubmit={(e) => e.preventDefault()}>
          <label className="block font-semibold">Money left in your FSA<div className="relative mt-1.5"><span aria-hidden className="absolute top-2.5 left-3 font-normal">$</span><input className="field num !pl-7" inputMode="decimal" value={balance} onChange={(e) => setBalance(e.target.value)} data-agent-input="fsa-balance" /></div></label>
          <label className="flex items-center gap-2.5"><input type="checkbox" className="size-5 accent-[#2e6f5e]" checked={carries} onChange={(e) => setCarries(e.target.checked)} />My plan carries money over</label>
          {carries && <label className="block font-semibold">Most my plan carries over<div className="relative mt-1.5"><span aria-hidden className="absolute top-2.5 left-3 font-normal">$</span><input className="field num !pl-7" inputMode="decimal" value={carry} onChange={(e) => setCarry(e.target.value)} data-agent-input="fsa-carryover" /></div></label>}
          <fieldset><legend className="mb-2 font-semibold">What do you need at home?</legend><div className="flex flex-wrap gap-2">{home?.fsa_needs.map((n) => <button type="button" key={n.key} className="chip" aria-pressed={needs.includes(n.key)} onClick={() => setNeeds(needs.includes(n.key) ? needs.filter((x) => x !== n.key) : [...needs, n.key])}>{n.name}</button>)}</div></fieldset>
        </form>
        <div className="space-y-6">
          {error && <Oops text={error} />}
          {plan && <section aria-label="Your balance" className="panel p-5"><div className="num grid grid-cols-3 gap-3"><div><p className="text-3xl font-semibold text-leaf">{usd(safe)}</p><p className="text-[15px] text-soft">carries over</p></div><div><p className="text-3xl font-semibold text-navy">{usd(used)}</p><p className="text-[15px] text-soft">used by these items</p></div><div><p className={`text-3xl font-semibold ${risk ? "text-stop" : ""}`}>{usd(risk)}</p><p className="text-[15px] text-soft">still at risk</p></div></div>
            <div aria-hidden className="mt-4 flex h-4 gap-0.5 overflow-hidden rounded-full bg-sand"><div className="bg-leaf transition-all" style={{ width: wide(safe) }} /><div className="bg-navy transition-all" style={{ width: wide(used) }} /><div className="bg-stop/75 transition-all" style={{ width: wide(risk) }} /></div>
            <p role="status" className="mt-4">{plan.text}</p>{plan.skipped.map((s) => <p key={s} className="mt-1 text-[15px] text-soft">{s}</p>)}
            {plan.cards.length > 0 && <button className="btn btn-main mt-4" data-agent-action="add-fsa-plan" onClick={() => { plan.cards.forEach((x) => add(x.sku)); set({ panel: "cart" }); }}>Add {plan.cards.length === 1 ? "it" : `all ${plan.cards.length}`} to my cart</button>}</section>}
          {plan && plan.cards.length > 0 && <section><h2 className="mb-3 text-2xl">One item for each need</h2><Grid>{plan.cards.map((x, i) => <Product key={x.sku} c={x} tag={plan.picks[i]!.need} />)}</Grid></section>}
          <section><h2 className="text-2xl">What counts</h2><dl className="mt-3 divide-y divide-line border-y border-line">{RULES.map(([t, d]) => <div key={t} className="grid gap-x-6 py-3 sm:grid-cols-[10rem_1fr]"><dt className="font-semibold">{t}</dt><dd>{d}</dd></div>)}</dl><p className="mt-3 text-[15px] text-soft">Your plan makes the final decision. Some plans give extra time to spend in place of a carryover. <Out href="https://www.irs.gov/individuals/frequently-asked-questions-about-medical-expenses-related-to-nutrition-wellness-and-general-health">IRS questions and answers</Out></p></section>
        </div>
      </div>
    </div>
  );
}
