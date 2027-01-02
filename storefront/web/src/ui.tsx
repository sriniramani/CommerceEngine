import { Check, ExternalLink, Scale, Star, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, type MouseEvent, type ReactNode } from "react";
import { add, each, go, toggleCompare, usd, useShop, type Card, type Fsa, type Held } from "./lib";

export function A({ to, className, children, ...rest }: { to: string; className?: string; children: ReactNode; [k: string]: unknown }) {
  const click = (e: MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    go(to);
  };
  return <a href={to} className={className} onClick={click} {...rest}>{children}</a>;
}

export const Out = ({ href, children }: { href: string; children: ReactNode }) => (
  <a href={href} target="_blank" rel="noopener noreferrer" className="link">{children}<ExternalLink aria-hidden className="ml-1 inline size-3.5 align-[-2px]" /><span className="sr-only"> (opens in a new tab)</span></a>
);

const FSA_STYLE = { eligible: "bg-mist text-leaf-deep", letter: "bg-hold-bg text-hold", ask: "bg-sand text-soft" };
export const FsaTag = ({ fsa }: { fsa: Fsa }) => (
  <span className={`inline-block rounded px-2 py-0.5 text-[13px] font-semibold ${FSA_STYLE[fsa.status]}`} title={fsa.why}>{fsa.label}</span>
);

export const Stars = ({ c }: { c: Card }) => c.rating ? (
  <span className="num inline-flex items-center gap-1 text-sm text-soft">
    <Star aria-hidden className="size-4 fill-[#c98a1b] text-[#c98a1b]" />
    <span><span className="sr-only">Rated </span><b className="font-semibold text-ink">{c.rating}</b> ({c.reviews.toLocaleString()}<span className="sr-only"> reviews</span>)</span>
  </span>
) : null;

export function Photo({ c, size = 320, className = "", eager = false }: { c: Card; size?: 320 | 800; className?: string; eager?: boolean }) {
  return <div className={`photo ${className}`}><img className="min-h-0" src={`${c.image}?w=${size}`} alt="" width={size} height={size} loading={eager ? "eager" : "lazy"} decoding="async" /></div>;
}

/** One product. The data-agent attributes let a browsing agent act without guessing. */
export function Product({ c, tag, why }: { c: Card; tag?: string; why?: string }) {
  const { cart, compare } = useShop();
  const on = compare.includes(c.sku);
  return (
    <article className="panel group relative flex flex-col overflow-hidden transition-shadow hover:shadow-[0_6px_24px_rgba(24,32,38,.10)]"
      data-agent-sku={c.sku} data-agent-price={(c.price_cents / 100).toFixed(2)} data-agent-fsa={c.fsa.status} data-agent-fsa-eligible={c.fsa.status === "eligible"}>
      {tag && <p className="border-b border-line bg-mist px-4 py-2 text-sm font-semibold text-leaf-deep">{tag}</p>}
      <Photo c={c} className="aspect-[5/4] p-4" />
      <div className="flex flex-1 flex-col gap-2 border-t border-line p-4">
        <div className="flex min-h-6 flex-wrap items-center gap-1.5"><FsaTag fsa={c.fsa} />
          {c.tested.map((t) => <span key={t} className="rounded bg-navy px-2 py-0.5 text-[13px] font-semibold text-white">{t}</span>)}</div>
        <h3 className="leading-snug font-semibold"><A to={c.url} className="after:absolute after:inset-0 hover:underline">{c.name}</A></h3>
        {why ? <p className="text-sm text-soft">{why}</p> : <p className="text-sm text-soft">{c.size}</p>}
        <Stars c={c} />
        <div className="mt-auto flex flex-wrap items-end justify-between gap-2 pt-2">
          <div className="num"><div className="text-xl font-semibold">{usd(c.price_cents)}</div>{each(c) && <div className="text-sm text-soft">{each(c)} a serving</div>}</div>
          <div className="relative z-10 flex gap-1.5">
            <button className={`btn btn-line !px-2.5 ${on ? "!border-navy !bg-navy text-white" : ""}`} aria-pressed={on} aria-label={`Compare ${c.name}`} title="Compare" onClick={() => toggleCompare(c.sku)}><Scale aria-hidden className="size-5" /></button>
            <button className="btn btn-main !px-4" aria-label={`Add ${c.name} to cart`} data-agent-action="add-to-cart" data-agent-target={c.sku} onClick={() => add(c.sku)}>{cart[c.sku] ? <><Check aria-hidden className="size-4" />{cart[c.sku]}</> : "Add"}</button>
          </div>
        </div>
      </div>
    </article>
  );
}

export const Grid = ({ children }: { children: ReactNode }) => <div className="grid gap-4" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 14.5rem), 1fr))" }}>{children}</div>;

/** Why something was held back, in the source's words. */
export function HeldNote({ rows, level = "ask" }: { rows: Held[]; level?: "ask" | "stop" }) {
  if (!rows.length) return null;
  return <ul className="space-y-2">{rows.map((h, i) => (
    <li key={i} className={`flex gap-2.5 rounded-lg p-3 text-[15px] ${level === "stop" ? "bg-stop-bg text-stop" : "bg-hold-bg text-hold"}`}>
      <TriangleAlert aria-hidden className="mt-0.5 size-5 shrink-0" />
      <div className="min-w-0 text-ink"><p><b className={level === "stop" ? "text-stop" : "text-hold"}>{h.name ? `${h.name}. ` : ""}</b>{h.why}</p>
        {h.quote && <p className="mt-1 text-soft">“{h.quote}” {h.url && <Out href={h.url}>Source</Out>}</p>}</div>
    </li>))}</ul>;
}

/** A side panel on the native dialog, which keeps the keyboard inside and closes on Escape. */
export function Drawer({ open, close, title, children, side = true }: { open: boolean; close: () => void; title: string; children: ReactNode; side?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = ref.current!;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  return (
    <dialog ref={ref} onClose={close} onClick={(e) => e.target === ref.current && close()} aria-label={title}
      className={side ? "m-0 ml-auto h-dvh max-h-none w-full max-w-md bg-canvas shadow-2xl open:flex open:flex-col slide" : "m-auto max-h-[90dvh] w-[min(34rem,calc(100vw-2rem))] rounded-xl bg-canvas shadow-2xl rise"}>
      {open && <><header className="flex items-center justify-between border-b border-line bg-white px-5 py-3"><h2 className="text-2xl">{title}</h2>
        <button className="btn !px-2.5 hover:bg-sand" aria-label="Close" onClick={close}><X aria-hidden /></button></header>{children}</>}
    </dialog>
  );
}

export const Wait = ({ text = "Loading" }: { text?: string }) => <p role="status" className="py-16 text-center text-soft">{text}…</p>;
export const Oops = ({ text }: { text: string }) => <p role="alert" className="my-8 rounded-lg bg-stop-bg p-4 text-stop">{text}</p>;
