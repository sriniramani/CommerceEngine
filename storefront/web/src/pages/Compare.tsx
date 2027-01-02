import { X } from "lucide-react";
import type { ReactNode } from "react";
import { add, each, toggleCompare, usd, useApi, useShop, type Detail } from "../lib";
import { A, FsaTag, Photo, Stars, Wait } from "../ui";

export default function Compare() {
  const { compare } = useShop(), { data } = useApi<Detail[]>(compare.length ? `/api/compare?skus=${compare.join(",")}` : null);
  if (!compare.length) return <div className="wrap py-20 text-center"><h1 className="text-4xl">Nothing to compare yet</h1><p className="mt-3 text-soft">Press the scales on any product to add it here. You can compare four.</p><A to="/shop" className="btn btn-main mt-6">Go to the shop</A></div>;
  if (!data) return <Wait />;
  const rows = data.filter((d) => compare.includes(d.card.sku));
  const least = Math.min(...rows.map((d) => d.card.per_serving_cents ?? Infinity));
  const line = (t: string, f: (d: Detail) => ReactNode) => <tr className="border-b border-line align-top"><th scope="row" className="sticky left-0 z-10 w-36 bg-canvas py-3 pr-4 text-left font-semibold">{t}</th>{rows.map((d) => <td key={d.card.sku} className="py-3 pr-6">{f(d)}</td>)}</tr>;
  return (
    <div className="wrap py-10"><h1 className="mb-6 text-4xl">Side by side</h1>
      <div className="relative overflow-x-auto" tabIndex={0} role="region" aria-label="Comparison table"><table className="num w-full" style={{ minWidth: 150 + rows.length * 210 }}>
        <thead><tr className="border-b-2 border-ink align-bottom"><th className="sticky left-0 z-10 bg-canvas"><span className="sr-only">Fact</span></th>{rows.map(({ card: c }) => <th key={c.sku} scope="col" className="pr-6 pb-4 text-left font-normal"><div className="relative w-40"><Photo c={c} className="aspect-square w-40 rounded border border-line p-2" /><button className="btn absolute top-1 right-1 !min-h-9 bg-white !px-2" aria-label={`Stop comparing ${c.name}`} onClick={() => toggleCompare(c.sku)}><X aria-hidden className="size-4" /></button></div><A to={c.url} className="mt-3 block leading-snug font-semibold hover:underline">{c.name}</A></th>)}</tr></thead>
        <tbody>
          {line("Price", (d) => <b className="text-lg">{usd(d.card.price_cents)}</b>)}
          {line("Each serving", (d) => each(d.card) ? <>{each(d.card)}{rows.length > 1 && d.card.per_serving_cents === least && <span className="ml-2 rounded bg-mist px-2 py-0.5 text-sm font-semibold text-leaf-deep">Lowest</span>}</> : "Not known")}
          {line("Package", (d) => d.card.size)}
          {line("In one serving", (d) => d.facts.length ? <ul>{d.facts.slice(0, 5).map((f, i) => <li key={i}>{f.name} {f.amount} {f.unit}</li>)}{d.facts.length > 5 && <li className="text-soft">and {d.facts.length - 5} more</li>}</ul> : d.ingredients.join(", ") || "Not listed")}
          {line("Daily limit", (d) => d.limits.length ? <ul>{d.limits.slice(0, 4).map((l) => <li key={l.nutrient}>{l.nutrient}: {l.percent}%</li>)}</ul> : "None applies")}
          {line("Rating", (d) => d.card.rating ? <Stars c={d.card} /> : "None yet")}
          {line("Tested", (d) => d.card.tested.join(", ") || "No seal on file")}
          {line("Diet", (d) => d.card.diets.join(", ") || "Not stated")}
          {line("FSA or HSA", (d) => <FsaTag fsa={d.card.fsa} />)}
          {line("Ask first if you", (d) => d.ask_first.length ? <ul className="list-disc pl-4 text-[15px]">{d.ask_first.slice(0, 4).map((a) => <li key={a}>{a}</li>)}</ul> : "None on file")}
          {line("Buy", (d) => <button className="btn btn-main" onClick={() => add(d.card.sku)}>Add to cart<span className="sr-only">: {d.card.name}</span></button>)}
        </tbody></table></div>
    </div>
  );
}
