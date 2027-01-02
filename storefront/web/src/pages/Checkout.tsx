import { useEffect, useState } from "react";
import { Lines, Safety } from "../Cart";
import { api, count, set, usd, useCart, useShop } from "../lib";
import { A, Wait } from "../ui";

const PROMO: Record<string, string> = { unknown: "We don't know that code.", expired: "That code has ended.", members_only: "That code is for members.", below_minimum: "Your cart is below the minimum for that code.", wrong_items: "That code doesn't fit these items." };

export default function Checkout() {
  const { cart, about, promo } = useShop(), { data, error, fresh } = useCart(), n = count(cart);
  const [asked, setAsked] = useState(false), [code, setCode] = useState(promo), [pay, setPay] = useState("card"), [problem, setProblem] = useState(""), [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ order_id: string; total: string; delivery: string } | null>(null);
  useEffect(() => { setAsked(false); setProblem(""); }, [data?.seen]);
  if (done) return <div className="wrap max-w-2xl py-20 text-center"><h1 className="text-5xl text-leaf">Order simulated</h1><p className="num mt-4 text-lg">{done.order_id}, {done.total}. A real order would take {done.delivery}.</p><p className="mt-2 text-soft">Nothing was charged and nothing will be sent.</p><A to="/shop" className="btn btn-main mt-8">Keep shopping</A></div>;
  if (!n) return <div className="wrap py-20 text-center"><h1 className="text-4xl">Your cart is empty</h1><A to="/shop" className="btn btn-main mt-6">Start shopping</A></div>;
  const verdict = data?.review.verdict, q = data?.quote;
  const order = async () => {
    setBusy(true); setProblem("");
    try { setDone(await api("/api/checkout", { items: cart, about_me: about, promo, seen: data!.seen, asked })); set({ cart: {}, promo: "" }); window.scrollTo({ top: 0 }); } catch (e) { setProblem((e as Error).message); } finally { setBusy(false); }
  };
  const Row = ({ t, v, strong }: { t: string; v?: string; strong?: boolean }) => <p className={`flex justify-between gap-4 ${strong ? "border-t border-line pt-3 text-xl font-semibold" : ""}`}><span>{t}</span><span>{v}</span></p>;
  return (
    <div className="wrap py-10"><h1 className="text-4xl">Review your order</h1>
      {error && <p role="alert" className="mt-6 rounded-lg bg-stop-bg p-4 text-stop">{error}</p>}
      {!data ? !error && <Wait /> : <div className="mt-6 grid gap-10 lg:grid-cols-[1fr_24rem]">
        <div className="space-y-8"><section aria-label="Items" className="border-y border-line"><Lines view={data} /></section><section><h2 className="mb-3 text-2xl">Safety check</h2><Safety view={data} /></section></div>
        <div className="panel num space-y-3 self-start p-5 lg:sticky lg:top-24">
          <Row t="Items" v={q!.subtotal} />{q!.discount !== "$0.00" && <Row t={`Code ${q!.promo_code}`} v={`−${q!.discount}`} />}<Row t="Shipping" v={q!.shipping === "$0.00" ? "Free" : q!.shipping} /><Row t="Total before tax" v={fresh ? q!.total : "…"} strong />
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); set({ promo: code.trim().toUpperCase() }); }}><input className="field" aria-label="Promo code" placeholder="Promo code" maxLength={20} value={code} onChange={(e) => setCode(e.target.value)} /><button className="btn btn-line">Apply</button></form>
          {q!.promo_problem && <p role="alert" className="text-[15px] text-stop">{PROMO[q!.promo_problem]}</p>}
          <div className="rounded-lg bg-mist p-3 text-[15px]"><p className="mb-1 font-semibold">If you pay with an FSA or HSA</p><Row t="Usually eligible" v={usd(q!.fsa.eligible)} /><Row t="Needs a letter" v={usd(q!.fsa.letter)} /><Row t="Ask your plan" v={usd(q!.fsa.ask)} /></div>
          <fieldset className="space-y-1"><legend className="mb-1 font-semibold">Payment (simulated)</legend>{[["card", "Demo card"], ["fsa", "Demo FSA or HSA card"]].map(([v, t]) => <label key={v} className="flex min-h-9 items-center gap-2.5"><input type="radio" name="pay" className="size-4.5 accent-[#1e3a5f]" checked={pay === v} onChange={() => setPay(v!)} />{t}</label>)}</fieldset>
          {pay === "fsa" && q!.goods_cents > q!.fsa.eligible && <p className="text-[15px] text-hold">An FSA card would usually cover only {usd(q!.fsa.eligible)} of these items. Use another card for the rest.</p>}
          {verdict === "ask" && <label className="flex gap-2.5 rounded-lg bg-hold-bg p-3 text-[15px]"><input type="checkbox" className="mt-0.5 size-5 shrink-0 accent-[#8a5208]" checked={asked} onChange={(e) => setAsked(e.target.checked)} />I've asked a pharmacist or doctor about the notes here, and they agreed.</label>}
          {problem && <p role="alert" className="text-stop">{problem}</p>}
          <button className="btn btn-main w-full !min-h-13 text-lg" data-agent-action="place-order-human-only" disabled={busy || !fresh || verdict === "stop" || (verdict === "ask" && !asked)} onClick={() => void order()}>{verdict === "stop" ? "Remove an item first" : "Place simulated order"}</button>
          <p className="text-sm text-soft">Never enter a real card here. There is no payment step.</p>
        </div>
      </div>}
    </div>
  );
}
