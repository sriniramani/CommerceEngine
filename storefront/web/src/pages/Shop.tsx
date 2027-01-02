import { SlidersHorizontal, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { go, useApi, type Facet, type Found } from "../lib";
import { A, Grid, Oops, Product, Wait } from "../ui";

const SORTS = [["best", "Best match"], ["serving", "Cost per serving"], ["price", "Lowest price"], ["rating", "Highest rated"]] as const;
const NAMES: Record<string, string> = { supplement: "Supplements", otc: "Medicines and health items", eligible: "Usually eligible", letter: "Letter needed", ask: "Ask your plan" };
const PRICES = [["1000", "Under $10"], ["2000", "Under $20"], ["3000", "Under $30"], ["5000", "Under $50"]] as const;

function Filter({ title, rows, value, choose, most = 7 }: { title: string; rows: Facet[]; value: string; choose: (v: string) => void; most?: number }) {
  const [all, setAll] = useState(false);
  if (!rows.length) return null;
  const list = all ? rows : rows.filter((r, i) => i < most || r.value === value);
  return (
    <fieldset className="border-b border-line py-4"><legend className="float-left mb-2 w-full font-semibold">{title}</legend>
      <div className="clear-both">{list.map((r) => (
        <label key={r.value} className="flex min-h-9 items-center gap-2.5 text-[15px]"><input type="checkbox" className="size-4.5 accent-[#2e6f5e]" checked={value === r.value} onChange={() => choose(value === r.value ? "" : r.value)} /><span className="flex-1">{NAMES[r.label] ?? r.label}</span><span className="num text-sm text-soft">{r.count || ""}</span></label>))}
        {rows.length > most && <button className="link mt-1 text-[15px]" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${rows.length}`}</button>}</div></fieldset>
  );
}

export default function Shop({ place }: { place: string }) {
  const params = new URLSearchParams(place.split("?")[1]), at = (k: string) => params.get(k) ?? "";
  const { data, error } = useApi<Found>(`/api/search?${params}`), [open, setOpen] = useState(false);
  const change = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    if (k !== "page") next.delete("page");
    go(`/shop${next.size ? `?${next}` : ""}`, k !== "page");
  };
  const f = data?.facets ?? {}, page = Number(at("page") || 1), pages = Math.ceil((data?.total ?? 0) / 24);
  const need = f.need?.find((n) => n.value === at("need"))?.label;
  const on: [string, string][] = [["q", at("q") && `“${at("q")}”`], ["need", need ?? ""], ["kind", NAMES[at("kind")] ?? ""], ["brand", at("brand")], ["category", at("category")], ["diet", at("diet")], ["fsa", at("fsa") && `FSA: ${NAMES[at("fsa")]}`], ["max_cents", at("max_cents") && `Under $${Number(at("max_cents")) / 100}`], ["tested", at("tested") && "Contents tested"]].filter((r): r is [string, string] => !!r[1]);
  const filters: ReactNode = <>
    <Filter title="Type" rows={f.kind ?? []} value={at("kind")} choose={(v) => change("kind", v)} />
    <Filter title="Need" rows={f.need ?? []} value={at("need")} choose={(v) => change("need", v)} />
    <Filter title="Price" rows={PRICES.map(([value, label]) => ({ value, label, count: 0 }))} value={at("max_cents")} choose={(v) => change("max_cents", v)} />
    <Filter title="FSA and HSA" rows={f.fsa ?? []} value={at("fsa")} choose={(v) => change("fsa", v)} />
    <fieldset className="border-b border-line py-4"><legend className="sr-only">Testing</legend><label className="flex min-h-9 items-center gap-2.5 text-[15px]"><input type="checkbox" className="size-4.5 accent-[#2e6f5e]" checked={at("tested") === "true"} onChange={() => change("tested", at("tested") ? "" : "true")} />USP or NSF contents seal</label></fieldset>
    <Filter title="Diet, as the label says" rows={f.diet ?? []} value={at("diet")} choose={(v) => change("diet", v)} />
    <Filter title="Brand" rows={f.brand ?? []} value={at("brand")} choose={(v) => change("brand", v)} />
    <Filter title="Form or aisle" rows={f.category ?? []} value={at("category")} choose={(v) => change("category", v)} />
  </>;
  return (
    <div className="wrap py-8">
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div><h1 className="text-4xl">{need ?? (at("q") ? `Results for “${at("q")}”` : "All products")}</h1><p role="status" className="num mt-1.5 text-soft">{data ? `${data.total.toLocaleString()} products` : "Searching…"}</p></div>
        <div className="flex gap-2"><button className="btn btn-line lg:hidden" aria-expanded={open} onClick={() => setOpen(!open)}><SlidersHorizontal aria-hidden className="size-5" />Filters</button>
          <label className="flex items-center gap-2"><span className="sr-only sm:not-sr-only">Sort by</span><select className="field !w-auto" value={at("sort") || "best"} onChange={(e) => change("sort", e.target.value === "best" ? "" : e.target.value)}>{SORTS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label></div>
      </div>
      {on.length > 0 && <ul className="mb-5 flex flex-wrap gap-2" aria-label="Active filters">{on.map(([k, t]) => <li key={k}><button className="chip gap-1.5" onClick={() => change(k, "")} aria-label={`Remove filter: ${t}`}>{t}<X aria-hidden className="size-4" /></button></li>)}{on.length > 1 && <li><A to="/shop" className="link inline-flex min-h-10 items-center px-2">Clear all</A></li>}</ul>}
      <div className="grid gap-8 lg:grid-cols-[15rem_1fr]">
        <aside aria-label="Filters" className={`${open ? "" : "hidden"} lg:block`}>{data && filters}</aside>
        <div>
          {error ? <Oops text={error} /> : !data ? <Wait text="Searching" /> : !data.total ? <div className="panel p-10 text-center"><p className="text-lg">Nothing matches all of that.</p><A to="/shop" className="btn btn-line mt-4">Clear the filters</A></div>
            : <div data-agent-region="product-catalog"><h2 className="sr-only">Products</h2><Grid>{data.items.map((c) => <Product key={c.sku} c={c} />)}</Grid></div>}
          {pages > 1 && <nav aria-label="Pages" className="num mt-8 flex items-center justify-center gap-4"><button className="btn btn-line" disabled={page < 2} onClick={() => change("page", String(page - 1))}>Previous</button><span>Page {page} of {pages}</span><button className="btn btn-line" disabled={page >= pages} onClick={() => change("page", String(page + 1))}>Next</button></nav>}
        </div>
      </div>
    </div>
  );
}
