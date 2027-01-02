import { HeartPulse, Menu, Scale, Search, ShoppingBag, X } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Assistant } from "./Assistant";
import { Cart } from "./Cart";
import { api, count, go, set, usd, usePlace, useShop, type Card } from "./lib";
import Home from "./pages/Home";
import { A, Drawer, Photo, Wait } from "./ui";

const PAGES = {
  shop: lazy(() => import("./pages/Shop")), product: lazy(() => import("./pages/Product")), match: lazy(() => import("./pages/Match")),
  fsa: lazy(() => import("./pages/Fsa")), compare: lazy(() => import("./pages/Compare")), checkout: lazy(() => import("./pages/Checkout")),
  trust: lazy(() => import("./pages/Trust")),
};
const LINKS = [["/shop", "Shop"], ["/match", "Find my match"], ["/fsa", "FSA planner"], ["/trust", "How we check"]] as const;
export const NAME = document.title.split(" | ").pop() || "VeritasHealth";

function SearchBox({ done }: { done?: () => void }) {
  const [q, setQ] = useState(""), [hits, setHits] = useState<{ needs: { value: string; label: string }[]; items: Card[] } | null>(null), [at, setAt] = useState(-1);
  const box = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (q.trim().length < 2) return setHits(null);
    let live = true;
    const t = setTimeout(() => void api<typeof hits>(`/api/suggest?q=${encodeURIComponent(q)}`).then((d) => live && (setHits(d), setAt(-1)), () => {}), 110);
    return () => { live = false; clearTimeout(t); };
  }, [q]);
  const rows = hits ? [...hits.needs.map((n) => ({ to: `/shop?need=${n.value}`, text: n.label, card: null as Card | null })), ...hits.items.map((c) => ({ to: c.url, text: c.name, card: c as Card | null }))] : [];
  const leave = (to: string) => { setHits(null); setQ(""); done?.(); go(to); };
  return (
    <form ref={box} role="search" className="relative w-full" onBlur={(e) => !box.current?.contains(e.relatedTarget) && setHits(null)}
      onSubmit={(e) => { e.preventDefault(); if (rows[at]) leave(rows[at]!.to); else if (q.trim()) leave(`/shop?q=${encodeURIComponent(q.trim())}`); }}>
      <Search aria-hidden className="pointer-events-none absolute top-3 left-3 size-5 text-soft" />
      <input className="field !pl-10" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} placeholder="Search a product, ingredient or need" aria-label="Search the shop" autoComplete="off" data-agent-input="catalog-search"
        role="combobox" aria-expanded={rows.length > 0} aria-controls="hits" aria-activedescendant={at >= 0 ? `hit${at}` : undefined}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAt((n) => (rows.length ? (n + (e.key === "ArrowDown" ? 1 : rows.length + (n < 0 ? 1 : 0) - 1)) % rows.length : -1)); }
          if (e.key === "Escape") setHits(null);
        }} />
      <ul id="hits" role="listbox" aria-label="Suggestions" hidden={!rows.length} className="panel absolute inset-x-0 top-full z-50 mt-1.5 overflow-hidden py-1 shadow-xl">{rows.map((r, i) => (
        <li key={r.to} id={`hit${i}`} role="option" aria-selected={i === at} onMouseDown={(e) => { e.preventDefault(); leave(r.to); }} onMouseEnter={() => setAt(i)} className={`flex cursor-pointer items-center gap-3 px-3 py-2 ${i === at ? "bg-mist" : ""}`}>
          {r.card ? <><Photo c={r.card} className="size-10 shrink-0 rounded" /><span className="min-w-0 flex-1 truncate">{r.text}</span><span className="num text-soft">{usd(r.card.price_cents)}</span></>
            : <><Search aria-hidden className="mx-2.5 size-5 text-leaf" /><span>Shop for <b>{r.text.toLowerCase()}</b></span></>}
        </li>))}</ul>
    </form>
  );
}

function Notes() {
  const { panel, about } = useShop(), open = panel === "notes", [text, setText] = useState(about);
  useEffect(() => { if (open) setText(about); }, [open, about]);
  return (
    <Drawer side={false} open={open} close={() => set({ panel: "" })} title="Your health notes">
      <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); set({ about: text.trim(), panel: "", say: text.trim() ? "We'll check every product against your notes" : "Notes cleared" }); }}>
        <label className="block"><span className="font-semibold">Medicines, allergies and conditions</span>
          <textarea className="field mt-1.5 min-h-28" maxLength={500} value={text} onChange={(e) => setText(e.target.value)} placeholder="Example: I take warfarin and levothyroxine. I'm allergic to fish." data-agent-input="health-notes" /></label>
        <p className="text-[15px] text-soft">Your notes stay in this browser tab and go when you close it. We use them only to check products, and we don't store them.</p>
        <div className="flex flex-wrap gap-2"><button className="btn btn-main">Save notes</button>{about && <button type="button" className="btn btn-line" onClick={() => set({ about: "", panel: "", say: "Notes cleared" })}>Clear</button>}</div>
      </form>
    </Drawer>
  );
}

function Toast() {
  const { say } = useShop();
  useEffect(() => { if (!say) return; const t = setTimeout(() => set({ say: "" }), 2600); return () => clearTimeout(t); }, [say]);
  return <div role="status" className="pointer-events-none fixed inset-x-0 bottom-20 z-50 flex justify-center">{say && <p className="rise rounded-full bg-ink px-5 py-2.5 font-medium text-white shadow-lg">{say}</p>}</div>;
}

export function App() {
  const place = usePlace(), { cart, about, panel, compare } = useShop(), [menu, setMenu] = useState(false), n = count(cart);
  const [, page = "", id = ""] = place.split("?")[0]!.split("/");
  const Page = PAGES[page as keyof typeof PAGES];
  const main = useRef<HTMLElement>(null), first = useRef(true);
  useEffect(() => {
    setMenu(false);
    if (first.current) { first.current = false; return; }
    main.current?.focus({ preventScroll: true });
  }, [page, id]);
  // A link inside the cart leaves it.
  useEffect(() => { if (panel === "cart") set({ panel: "" }); }, [place]);
  const docked = panel === "ask";
  return (
    <div className={`flex min-h-dvh flex-col ${docked ? "lg:pr-[26rem]" : ""}`}>
      <a href="#main" className="btn btn-main fixed top-2 left-2 z-50 -translate-y-20 focus:translate-y-0">Skip to content</a>
      <aside aria-label="Notice" className="bg-navy px-4 py-1.5 text-center text-sm text-white">Demonstration shop. Labels and prices are real. Orders are simulated.</aside>
      <header className="sticky top-0 z-30 border-b border-line bg-canvas/95 backdrop-blur">
        <div className="wrap flex h-16 items-center gap-3 lg:gap-6">
          <button className="btn !px-2 lg:hidden" aria-label={menu ? "Close menu" : "Open menu"} aria-expanded={menu} onClick={() => setMenu(!menu)}>{menu ? <X aria-hidden /> : <Menu aria-hidden />}</button>
          <A to="/" className="font-serif text-2xl font-semibold tracking-tight text-navy">{NAME}</A>
          <div className="hidden flex-1 md:block"><SearchBox /></div>
          <nav aria-label="Main" className={`hidden gap-5 font-medium whitespace-nowrap ${docked ? "min-[1500px]:flex" : "lg:flex"}`}>{LINKS.map(([to, t]) => <A key={to} to={to} aria-current={place.startsWith(to) ? "page" : undefined} className="border-b-2 border-transparent py-1 hover:border-line aria-[current]:border-leaf">{t}</A>)}</nav>
          <div className="ml-auto flex items-center gap-1 md:ml-0">
            <button className={`btn !px-2.5 ${about ? "text-leaf" : ""} hover:bg-sand`} aria-label={about ? "Health notes are on" : "Add health notes"} title="Health notes" onClick={() => set({ panel: "notes" })}><HeartPulse aria-hidden />{about && <span aria-hidden className="size-2 rounded-full bg-leaf" />}</button>
            <button className="btn btn-main !px-3" aria-label={`Cart, ${n} item${n === 1 ? "" : "s"}`} data-agent-action="open-cart" onClick={() => set({ panel: "cart" })}><ShoppingBag aria-hidden className="size-5" /><span className="num">{n}</span></button>
          </div>
        </div>
        <div className="wrap pb-3 md:hidden"><SearchBox /></div>
        {menu && <nav aria-label="Menu" className="wrap flex flex-col border-t border-line py-2 lg:hidden">{LINKS.map(([to, t]) => <A key={to} to={to} className="py-3 text-lg font-medium">{t}</A>)}</nav>}
      </header>
      <main id="main" ref={main} tabIndex={-1} className="min-h-dvh flex-1 outline-none">
        <Suspense fallback={<Wait />}>{!page ? <Home /> : Page ? <Page key={page + id} id={id} place={place} /> : <div className="wrap py-20 text-center"><h1 className="text-4xl">That page doesn't exist</h1><A to="/shop" className="btn btn-main mt-6">Go to the shop</A></div>}</Suspense>
      </main>
      {compare.length > 0 && page !== "compare" && page !== "checkout" && <aside aria-label="Comparison" className="fixed bottom-4 left-4 z-30 flex items-center gap-2 rounded-full bg-ink py-1.5 pr-2 pl-5 text-white shadow-lg"><Scale aria-hidden className="size-5" /><span className="num">{compare.length}</span><A to="/compare" className="btn !min-h-10 !rounded-full bg-white !px-4 text-ink">Compare</A><button className="btn !min-h-10 !px-2" aria-label="Clear the comparison" onClick={() => set({ compare: [] })}><X aria-hidden className="size-5" /></button></aside>}
      <footer className="mt-20 border-t border-line bg-white pb-24">
        <div className="wrap grid gap-6 py-10 text-[15px] text-soft md:grid-cols-[2fr_1fr_1fr]">
          <div className="max-w-xl space-y-2"><p>These statements have not been evaluated by the Food and Drug Administration. These products are not intended to diagnose, treat, cure, or prevent any disease.</p><p>This is general information, not medical advice. Ask a doctor or pharmacist before you start a supplement.</p></div>
          <nav aria-label="Footer" className="flex flex-col gap-1">{LINKS.map(([to, t]) => <A key={to} to={to} className="w-fit py-1 hover:underline">{t}</A>)}</nav>
          <div className="flex flex-col gap-1"><span className="py-1 font-semibold text-ink">For AI agents</span><a className="w-fit py-1 hover:underline" href="/llms.txt">llms.txt</a><a className="w-fit py-1 hover:underline" href="/catalog.json">catalog.json</a></div>
        </div>
      </footer>
      <Cart /><Notes /><Toast /><Assistant />
    </div>
  );
}
