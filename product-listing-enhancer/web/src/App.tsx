import { ArrowLeft, ArrowRight, Check, ExternalLink, Monitor, Search, Smartphone, TriangleAlert } from "lucide-react";
import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";
import { type Card, type Detail, type List, type State, get, hasKey, makePage, setKey } from "./api.ts";

const STEPS = ["Research", "Write", "Check claims", "Pictures", "Build page"];
const STATES: Record<State, [string, string]> = {
  none: ["No page yet", "text-dim"], draft: ["To review", "bg-[#fdf0d2] text-[#5c4000]"],
  approved: ["Approved", "bg-brand text-white"], rejected: ["Rejected", "bg-[#fbe9e3] text-alert"],
};
const SHOW = [["all", "All"], ["supplement", "Supplements"], ["otc", "OTC booklet"], ["draft", "To review"], ["approved", "Approved"]] as const;
const primary = "inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-brand px-5 font-semibold text-white hover:bg-[#163726]";
const quiet = "inline-flex h-12 items-center justify-center gap-2 rounded-xl border border-[#93a398] px-5 font-semibold text-brand hover:bg-soft";
const input = "h-12 w-full rounded-xl border border-[#93a398] bg-white px-4";

const Badge = ({ state }: { state: State }) => <span className={`inline-block rounded-md py-0.5 text-sm font-semibold ${state === "none" ? "" : "px-2"} ${STATES[state][1]}`}>{STATES[state][0]}</span>;
const Problem = ({ children }: { children: ReactNode }) => <p role="alert" className="flex gap-3 rounded-xl bg-[#fbe9e3] p-4 font-medium text-alert"><TriangleAlert aria-hidden className="mt-0.5 size-5 shrink-0" /><span>{children}</span></p>;

function Photo({ src, alt = "" }: { src: string; alt?: string }) {
  const [failed, setFailed] = useState(false);
  return <div className="flex aspect-square items-center justify-center overflow-hidden rounded-xl bg-white p-4">{src && !failed ? <img src={src} alt={alt} loading="lazy" onError={() => setFailed(true)} className="max-h-full max-w-full object-contain mix-blend-multiply" /> : <span className="text-sm text-dim">No photo</span>}</div>;
}

/** Where this step sits: the catalog comes before it, every sales channel after it. */
function Flow({ counts }: { counts?: List["counts"] }) {
  const steps = [["Catalog", counts && `${counts.products.toLocaleString()} products`], ["Product pages", counts && `${counts.draft} to review, ${counts.approved} approved`], ["Channel listings", "Uses approved pages"], ["Growth suite", "Own product file"], ["Video ads", "Own product file"]];
  return (
    <nav aria-label="Workflow" className="overflow-x-auto border-b border-line bg-soft">
      <ol className="mx-auto flex max-w-7xl min-w-max items-center gap-4 px-4 py-3 sm:px-6">
        {steps.map(([name, note], i) => (
          <li key={name} aria-current={i === 1 ? "step" : undefined} className="flex items-center gap-4">
            {i > 0 && <ArrowRight aria-hidden className="size-4 text-dim" />}
            <span className={i === 1 ? "rounded-xl bg-brand px-4 py-1.5 text-white" : "px-1"}><span className="block text-sm font-semibold">{name}</span><span className={`block text-xs ${i === 1 ? "text-white" : "text-dim"}`}>{note || "\u00a0"}</span></span>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function Gate({ onKey }: { onKey: () => void }) {
  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); setKey(String(new FormData(e.currentTarget).get("key")).trim()); onKey(); };
  return (
    <main className="mx-auto max-w-sm px-4 pt-[18vh]">
      <h1 className="text-3xl font-bold tracking-tight">Product pages</h1>
      <p className="mt-2 text-dim">Open the address the server printed, or enter the operator key.</p>
      <form onSubmit={submit} className="mt-6 space-y-3"><label className="block font-medium">Operator key<input name="key" type="password" required autoComplete="off" className={`${input} mt-1`} /></label><button className={`${primary} w-full`}>Open</button></form>
    </main>
  );
}

function Catalog({ data, query, setQuery, error }: { data?: List; query: Query; setQuery: (q: Query) => void; error: string }) {
  return (
    <main className="mx-auto max-w-7xl px-4 pt-8 pb-20 sm:px-6">
      <h1 className="text-3xl font-bold tracking-tight">Choose a product</h1>
      <div className="mt-6 flex flex-wrap gap-3">
        <label className="relative min-w-64 flex-1"><span className="sr-only">Search products</span><Search aria-hidden className="absolute top-3.5 left-4 size-5 text-dim" /><input type="search" value={query.q} onChange={(e) => setQuery({ ...query, q: e.target.value, page: 0 })} placeholder="Name, brand, ingredient or SKU" className={`${input} pl-12`} /></label>
        <div role="group" aria-label="Show" className="flex flex-wrap gap-1 rounded-xl bg-soft p-1">
          {SHOW.map(([id, name]) => <button key={id} type="button" aria-pressed={query.show === id} onClick={() => setQuery({ ...query, show: id, page: 0 })} className="h-10 rounded-lg px-3 font-medium text-dim aria-pressed:bg-white aria-pressed:text-ink aria-pressed:shadow-sm">{name}</button>)}
        </div>
      </div>
      {error && <div className="mt-6"><Problem>{error}</Problem></div>}
      {data && <p className="mt-6 text-dim" aria-live="polite">{data.total === 0 ? (query.show === "draft" || query.show === "approved" ? "Nothing here yet. Choose a product and make its page." : "No product matches. Try fewer words.") : `${data.total.toLocaleString()} products`}</p>}
      <ul className="mt-4 grid grid-cols-2 gap-x-4 gap-y-8 sm:grid-cols-3 lg:grid-cols-4">
        {data?.rows.map((p) => <li key={p.sku}><ProductCard p={p} /></li>)}
      </ul>
      {data && data.pages > 1 && (
        <nav aria-label="Pages" className="mt-10 flex items-center justify-center gap-4">
          <button className={quiet} disabled={query.page === 0} onClick={() => { setQuery({ ...query, page: query.page - 1 }); scrollTo(0, 0); }}>Back</button>
          <span className="tabular-nums">{query.page + 1} of {data.pages}</span>
          <button className={quiet} disabled={query.page + 1 >= data.pages} onClick={() => { setQuery({ ...query, page: query.page + 1 }); scrollTo(0, 0); }}>Next</button>
        </nav>
      )}
    </main>
  );
}

const ProductCard = ({ p }: { p: Card }) => (
  <a href={`#/${p.sku}`} className="group block rounded-2xl">
    <div className="rounded-2xl bg-soft p-3 transition-colors group-hover:bg-[#dfeadf]"><Photo src={p.photo} /></div>
    <p className="mt-3 line-clamp-2 font-semibold">{p.title}</p>
    <p className="mt-0.5 text-sm text-dim">{p.price}, {p.sku}</p>
    <div className="mt-1.5">{p.blocked ? <span className="text-sm font-semibold text-alert">On hold</span> : <Badge state={p.state} />}</div>
  </a>
);

const TABS = ["Page", "Pictures", "Claims and sources", "Files"] as const;
const FILES = [["index.html", "The product page for a shopper"], ["product.json", "All data, with Shopify fields and metafields"], ["product.md", "Text for a CMS, email or marketplace"], ["schema.json", "Structured data for search engines"], ["sources.json", "Every claim with its source, and what was left out"], ["images/manifest.json", "How each picture was made"]] as const;

function Product({ sku, changed }: { sku: string; changed: () => void }) {
  const [data, setData] = useState<Detail>();
  const [error, setError] = useState("");
  const [step, setStep] = useState("");
  const [tab, setTab] = useState<(typeof TABS)[number]>("Page");
  const [phone, setPhone] = useState(false);
  const [sent, setSent] = useState("");
  const [waiting, setWaiting] = useState("");
  const load = useCallback(() => get<Detail>(`/api/products/${sku}`).then(setData, (e: Error) => setError(e.message)), [sku]);
  useEffect(() => { void load(); }, [load]);

  const make = async (dryRun: boolean) => {
    setError(""); setSent(""); setStep(STEPS[0]!);
    try { await makePage(sku, dryRun, setStep); } catch (e) { setError((e as Error).message); }
    await load(); setStep(""); setTab("Page"); changed();
  };
  const act = async (name: string, job: () => Promise<unknown>) => {
    setError(""); setWaiting(name);
    try { await job(); } catch (e) { setError((e as Error).message); }
    await load(); setWaiting(""); changed();
  };
  const decide = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const d = new FormData(e.currentTarget), approve = (e.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "approve";
    void act("review", () => get(`/api/products/${sku}/review`, { approve, reviewer: d.get("reviewer"), labelChecked: d.has("label") }));
  };

  if (!data) return <main className="mx-auto max-w-7xl px-4 pt-8 sm:px-6">{error ? <Problem>{error}</Problem> : <p className="text-dim">Opening…</p>}</main>;
  const made = data.made, live = data.missingKeys.length === 0, file = (f: string) => `/pages/${sku}/${f}?v=${encodeURIComponent(made?.at ?? "")}`;
  return (
    <main className="mx-auto max-w-7xl px-4 pt-6 pb-20 sm:px-6">
      <a href="#/" className="inline-flex min-h-11 items-center gap-2 font-medium text-brand hover:underline"><ArrowLeft aria-hidden className="size-4" />All products</a>
      <header className="mt-3 flex flex-wrap items-end justify-between gap-4">
        <div className="max-w-2xl"><h1 className="text-3xl font-bold tracking-tight text-balance">{data.title}</h1><p className="mt-1 flex flex-wrap items-center gap-3 text-dim">{data.sku}, {data.price}<Badge state={data.state} /></p></div>
        {made && !step && <button className={quiet} onClick={() => void make(!live)}>Make it again</button>}
      </header>
      {error && <div className="mt-6"><Problem>{error}</Problem></div>}

      {step ? (
        <section aria-live="polite" className="mx-auto mt-14 max-w-md"><h2 className="text-xl font-semibold">Making the page</h2>
          <ol className="mt-5 space-y-4">{STEPS.map((s, i) => { const at = STEPS.indexOf(step), now = i === at; return <li key={s} aria-current={now ? "step" : undefined} className={`flex items-center gap-4 text-lg ${i > at ? "text-dim" : "font-medium"}`}><span className={`flex size-8 items-center justify-center rounded-full ${i < at ? "bg-brand text-white" : now ? "animate-pulse border-4 border-brand" : "border-2 border-line"}`}>{i < at && <Check aria-hidden className="size-5" />}</span>{s}</li>; })}</ol></section>
      ) : !made ? (
        <section className="mt-8 grid items-center gap-10 rounded-3xl bg-soft p-6 sm:p-10 md:grid-cols-2">
          <Photo src={data.photo} alt={data.title} />
          {data.blocked ? <div><h2 className="text-2xl font-bold tracking-tight">This product is on hold</h2><p className="mt-3 max-w-prose">{data.blocked} It can't be offered, so it gets no page.</p></div> : (
            <div><h2 className="text-2xl font-bold tracking-tight">Make its product page</h2>
              <p className="mt-3 max-w-prose">You get a page for shoppers, three pictures, {data.calculator ? "an order calculator, " : ""}search data and a list of sources. Nothing goes further until you approve it.</p>
              {!data.calculator && <p className="mt-3 max-w-prose text-dim">{data.kind === "otc" ? "The booklet doesn't print directions, so there is no order calculator." : "The label gives no single clear adult amount, so there is no order calculator."}</p>}
              <div className="mt-6 flex flex-wrap gap-3"><button className={primary} onClick={() => void make(!live)}>Make the page</button>{live && <button className={quiet} onClick={() => void make(true)}>Dry run, no cost</button>}</div>
              {!live && <p className="mt-3 text-sm text-dim">Dry run: uses the facts we hold, with no web search or AI. Add {data.missingKeys.join(" and ")} to .env for a live run.</p>}
            </div>
          )}
        </section>
      ) : (
        <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line">
              <div role="group" aria-label="View" className="flex gap-6 overflow-x-auto">{TABS.map((t) => <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)} className="h-12 shrink-0 border-b-2 border-transparent font-medium text-dim aria-pressed:border-brand aria-pressed:text-ink">{t}</button>)}</div>
              {tab === "Page" && <div className="flex gap-1">{([[false, Monitor, "Computer"], [true, Smartphone, "Phone"]] as const).map(([on, Icon, name]) => <button key={name} type="button" aria-pressed={phone === on} aria-label={`${name} width`} onClick={() => setPhone(on)} className="flex size-11 items-center justify-center rounded-lg text-dim aria-pressed:bg-soft aria-pressed:text-brand"><Icon aria-hidden className="size-5" /></button>)}<a href={file("index.html")} target="_blank" rel="noreferrer" aria-label="Open the page in a new tab" className="flex size-11 items-center justify-center rounded-lg text-dim hover:bg-soft"><ExternalLink aria-hidden className="size-5" /></a></div>}
            </div>
            {tab === "Page" && <div className="mt-5 flex justify-center rounded-2xl bg-soft p-3"><iframe key={made.at} title={`Product page for ${data.title}`} src={file("index.html")} sandbox="allow-scripts allow-popups" className={`h-[78vh] w-full rounded-xl bg-white ${phone ? "max-w-[390px]" : ""}`} /></div>}
            {tab === "Pictures" && <div className="mt-6 grid gap-6 sm:grid-cols-2">{[{ file: "images/source.png", alt: `Original photo of ${data.title}`, name: "Original photo", how: "From the catalog" }, ...made.images.map((i, n) => ({ file: i.file, alt: i.alt, name: { "hero-studio": "Studio", "lifestyle-context": "At home", "ingredient-callout": "Ingredients" }[i.kind] ?? i.kind, how: i.generatedByModel ? `Edited by ${made.pictures[n]?.model}` : "The original photo on a drawn background" }))].map((i) => <figure key={i.file}><a href={file(i.file)} target="_blank" rel="noreferrer"><img src={file(i.file)} alt={i.alt} className="aspect-square w-full rounded-2xl bg-soft object-contain" /></a><figcaption className="mt-2"><span className="font-semibold">{i.name}</span><span className="block text-sm text-dim">{i.how}</span></figcaption></figure>)}</div>}
            {tab === "Claims and sources" && <Claims made={made} />}
            {tab === "Files" && <ul className="mt-4">{FILES.map(([f, what]) => <li key={f} className="border-b border-line py-4"><a href={file(f)} target="_blank" rel="noreferrer" className="font-semibold text-brand underline">{f}</a><p className="text-dim">{what}</p></li>)}<li className="py-4 text-sm text-dim">All of these are in product-listing-enhancer/output/{sku}</li></ul>}
          </div>
          <aside className="space-y-6 self-start lg:sticky lg:top-6">
            {data.state === "approved" ? (
              <section className="rounded-2xl bg-soft p-5"><h2 className="text-lg font-semibold">Approved by {data.review?.reviewer}</h2>
                <p className="mt-1 text-dim">Next, draft the listings for other sales channels from this page.</p>
                <button className={`${primary} mt-4 w-full`} disabled={!!waiting} onClick={() => void act("listings", async () => { const r = await get<{ text: string; folder: string }>(`/api/products/${sku}/listings`, {}); setSent(r.folder); })}>{waiting === "listings" ? "Drafting…" : "Draft channel listings"}</button>
                {sent && <p role="status" className="mt-3 text-sm break-words">The drafts are in <strong>{sent}</strong>. They wait for a person too.</p>}
              </section>
            ) : (
              <form onSubmit={decide} className="rounded-2xl bg-soft p-5"><h2 className="text-lg font-semibold">{data.state === "rejected" ? `Rejected by ${data.review?.reviewer}` : "Your review"}</h2>
                <label className="mt-4 flex gap-3"><input type="checkbox" name="label" className="mt-1 size-5 shrink-0 accent-brand" /><span>The photo shows this exact product, and the label is the same in every picture</span></label>
                <label className="mt-4 block font-medium">Your name<input name="reviewer" required minLength={2} autoComplete="name" className={`${input} mt-1`} /></label>
                <div className="mt-4 flex gap-3"><button value="approve" disabled={!!waiting} className={`${primary} flex-1`}>Approve</button><button value="reject" disabled={!!waiting} className={`${quiet} bg-white`}>Reject</button></div>
              </form>
            )}
            <section><h2 className="font-semibold">Checks</h2>
              <ul className="mt-2 space-y-2"><li>{made.claims.filter((c) => c.sourceId).length} statements have a source</li><li>{made.leftOut.length ? <button className="text-left text-brand underline" onClick={() => setTab("Claims and sources")}>{made.leftOut.length} left out or reworded</button> : "Nothing had to be left out"}</li><li className="text-dim">{made.writer === "template" ? "Written from fixed templates, no AI" : `Written by ${made.writer}, checked by rules`}</li></ul>
              {made.notes.map((n) => <p key={n} className="mt-3 text-sm text-dim">{n}</p>)}
            </section>
          </aside>
        </div>
      )}
    </main>
  );
}

function Claims({ made }: { made: NonNullable<Detail["made"]> }) {
  const source = new Map(made.sources.map((s) => [s.id, s]));
  return (
    <div className="mt-6 space-y-10">
      {made.leftOut.length > 0 && <section><h2 className="text-xl font-semibold">Left out or reworded</h2><ul className="mt-3">{made.leftOut.map((c, i) => <li key={i} className="border-b border-line py-3"><p>{c.text}</p><p className="text-sm font-medium text-alert">{c.where}: {c.why}</p></li>)}</ul></section>}
      <section><h2 className="text-xl font-semibold">On the page</h2><ul className="mt-3">{made.claims.map((c, i) => { const s = c.sourceId ? source.get(c.sourceId) : undefined; return <li key={i} className="border-b border-line py-3"><p>{c.text}</p><p className="text-sm text-dim">{c.where}: {s ? (s.url ? <a href={s.url} target="_blank" rel="noreferrer" className="text-brand underline">{s.label}</a> : s.label) : "general advice, not a claim about the product"}</p></li>; })}</ul></section>
    </div>
  );
}

interface Query { q: string; show: (typeof SHOW)[number][0]; page: number }

export function App() {
  const [open, setOpen] = useState(hasKey);
  const [route, setRoute] = useState(location.hash);
  const [query, setQuery] = useState<Query>({ q: "", show: "all", page: 0 });
  const [list, setList] = useState<List>();
  const [error, setError] = useState("");
  const [turn, setTurn] = useState(0);
  useEffect(() => { const on = () => { setRoute(location.hash); scrollTo(0, 0); }; addEventListener("hashchange", on); return () => removeEventListener("hashchange", on); }, []);
  useEffect(() => {
    if (!open) return;
    let old = false;
    const wait = setTimeout(() => get<List>(`/api/products?${new URLSearchParams({ q: query.q, show: query.show, page: String(query.page) })}`).then(
      (l) => { if (!old) { setList(l); setError(""); } }, (e: Error) => { if (old) return; if (hasKey()) setError(e.message); else setOpen(false); }), 150);
    return () => { old = true; clearTimeout(wait); };
  }, [open, query, turn]);
  if (!open) return <Gate onKey={() => setOpen(true)} />;
  const sku = /^#\/([A-Za-z0-9-]+)$/.exec(route)?.[1];
  return <><Flow counts={list?.counts} />{sku ? <Product key={sku} sku={sku} changed={() => setTurn((t) => t + 1)} /> : <Catalog data={list} query={query} setQuery={setQuery} error={error} />}</>;
}
