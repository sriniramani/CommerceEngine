import { useState } from "react";
import { api, set, useApi, useShop, type Home, type Picks } from "../lib";
import { A, HeldNote, Oops, Out, Product, Wait } from "../ui";

const DIETS = ["", "Vegan", "Vegetarian", "Gluten free", "Kosher", "Non-GMO"], PRICES = [[0, "Any price"], [1500, "Under $15"], [2500, "Under $25"], [4000, "Under $40"]] as const;

export default function Match() {
  const { data: home } = useApi<Home>("/api/home"), { about } = useShop();
  const [step, setStep] = useState(0), [need, setNeed] = useState(""), [notes, setNotes] = useState(about), [diet, setDiet] = useState(""), [max, setMax] = useState(0);
  const [picks, setPicks] = useState<Picks | null>(null), [error, setError] = useState("");
  const name = home?.needs.find((n) => n.value === need)?.label ?? "";
  const finish = async () => {
    set({ about: notes.trim() }); setStep(3); setPicks(null); setError("");
    try { setPicks(await api<Picks>("/api/match", { need: name, about_me: notes.trim(), diet, max_cents: max || null })); } catch (e) { setError((e as Error).message); }
  };
  const Back = () => <button className="btn btn-line" onClick={() => setStep(step - 1)}>Back</button>;
  return (
    <div className="wrap py-10">
      {step < 3 ? <div className="mx-auto max-w-3xl">
        <p className="num text-soft">Question {step + 1} of 3</p><div className="mt-2 mb-8 h-1.5 rounded-full bg-sand"><div className="h-full rounded-full bg-leaf transition-all" style={{ width: `${((step + 1) / 3) * 100}%` }} /></div>
        {step === 0 && <section className="rise"><h1 className="text-4xl">What would you like help with?</h1>{!home ? <Wait /> : <div className="mt-6 grid grid-cols-1 gap-2.5 min-[420px]:grid-cols-2 md:grid-cols-3">{home.needs.map((n) => <button key={n.value} className="btn btn-line !min-h-14 !justify-start text-left !whitespace-normal" onClick={() => { setNeed(n.value); setStep(1); }}>{n.label}</button>)}</div>}</section>}
        {step === 1 && <section className="rise space-y-5"><h1 className="text-4xl">Is there anything we should check against?</h1>
          <label className="block"><span className="font-semibold">Medicines, allergies and conditions</span><textarea className="field mt-2 min-h-28" maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Example: I take metformin. I'm allergic to soy." /></label>
          <p className="text-soft">These stay in this browser tab. We don't store them.</p>
          <div className="flex flex-wrap gap-2"><Back /><button className="btn btn-main" disabled={!notes.trim()} onClick={() => setStep(2)}>Next</button><button className="btn btn-line" onClick={() => { setNotes("I take no medicines and have no allergies"); setStep(2); }}>None of these</button></div></section>}
        {step === 2 && <section className="rise space-y-6"><h1 className="text-4xl">Any preferences?</h1>
          <fieldset><legend className="mb-2 font-semibold">Diet</legend><div className="flex flex-wrap gap-2">{DIETS.map((d) => <button key={d} className="chip" aria-pressed={diet === d} onClick={() => setDiet(d)}>{d || "No preference"}</button>)}</div></fieldset>
          <fieldset><legend className="mb-2 font-semibold">Price</legend><div className="num flex flex-wrap gap-2">{PRICES.map(([v, t]) => <button key={v} className="chip" aria-pressed={max === v} onClick={() => setMax(v)}>{t}</button>)}</div></fieldset>
          <div className="flex gap-2"><Back /><button className="btn btn-main" onClick={() => void finish()}>Show my picks</button></div></section>}
      </div> : <section>
        <div className="mb-6 flex flex-wrap items-end justify-between gap-3"><div><h1 className="text-4xl">Your picks for {name.toLowerCase()}</h1>{picks && <p className="mt-2 text-lg text-soft">{picks.text}</p>}</div><button className="btn btn-line" onClick={() => { setStep(0); setPicks(null); }}>Start again</button></div>
        {error ? <Oops text={error} /> : !picks ? <Wait text="Checking labels and NIH pages" /> : <div className="space-y-10">
          {picks.choices.length > 0 && <div><h2 className="sr-only">Picks</h2><div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{picks.choices.map((c) => <Product key={c.card.sku} c={c.card} tag={c.tag} why={c.why} />)}</div></div>}
          {picks.missing.map((m) => <p key={m} className="text-soft">{m}</p>)}
          {picks.held.length > 0 && <div className="max-w-3xl"><h2 className="mb-3 text-2xl">Held back for you</h2><HeldNote rows={picks.held} /></div>}
          {picks.sources.length > 0 && <div className="max-w-3xl"><h2 className="mb-3 text-2xl">What NIH says about the ingredients</h2><ul className="divide-y divide-line border-y border-line">{picks.sources.slice(0, 5).map((s, i) => <li key={i} className="py-3"><p className="font-semibold">{s.name} <span className="ml-1 text-sm font-medium text-leaf">{s.label}</span></p><p>“{s.quote}” <Out href={s.url}>NIH</Out></p></li>)}</ul></div>}
          <A to={`/shop?need=${need}`} className="btn btn-line">See everything for {name.toLowerCase()}</A></div>}
      </section>}
    </div>
  );
}
