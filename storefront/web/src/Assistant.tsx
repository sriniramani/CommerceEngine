import { Mic, PhoneOff, Send, Sparkles, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { add, api, get, go, put, set, usd, usePlace, useShop, type Card, type Held } from "./lib";
import { A, HeldNote, Out, Photo } from "./ui";
import { Call, type VoiceState } from "./voice";

type Action = { type: string; sku: string; skus: string[]; quantity: number; text: string };
type Reply = {
  say: string; cards: { card: Card; tag: string; why: string }[]; quotes: { name: string; text: string; url: string; label: string }[];
  held: Held[]; actions: Action[]; chips: string[]; flag: string; last: string; steps: string[];
};
type Line = { id: number; mine?: string; reply?: Reply; problem?: string };

const HELLO = "Hi, I'm the shop's automated assistant. Tell me what you need. I'll find it, check it against your medicines, and add it to your cart.";
const START = ["Help me sleep better", "I have a headache", "Does zinc help with colds?", "How much FSA money can I carry over?"];
const STATES: Record<VoiceState, string> = { off: "", listening: "Listening", hearing: "Hearing you", thinking: "Checking", speaking: "Speaking. Talk any time to interrupt." };

// The conversation outlives the panel, and a message can come from any page.
let lines: Line[] = [], shown: string[] = [], last = "", busy = false, next = 0;
const redraw = new Set<() => void>();
const draw = () => redraw.forEach((f) => f());

function act(actions: Action[]) {
  for (const a of actions) {
    if (a.type === "add") add(a.sku, a.quantity);
    else if (a.type === "remove") put(a.sku, 0);
    else if (a.type === "clear") set({ cart: {} });
    else if (a.type === "open") go(`/product/${a.sku}`);
    else if (a.type === "compare") { set({ compare: a.skus }); go("/compare"); }
    else if (a.type === "about") set({ about: a.text });
    else if (a.type === "fsa") go("/fsa");
    else if (a.type === "cart") go("/checkout");
  }
}

export async function ask(text: string): Promise<string> {
  text = text.trim().slice(0, 600);
  if (!text || busy) return "";
  busy = true;
  lines = [...lines, { id: next++, mine: text }];
  draw();
  try {
    const { cart, about } = get(), viewing = location.pathname.match(/^\/product\/([\w-]+)/)?.[1] ?? "";
    const reply = await api<Reply>("/api/ask", { text, about_me: about, cart, shown, viewing, last });
    if (reply.cards.length) shown = reply.cards.map((c) => c.card.sku);
    last = reply.last;
    lines = [...lines, { id: next++, reply }];
    act(reply.actions);
    return reply.say;
  } catch (e) {
    lines = [...lines, { id: next++, problem: (e as Error).message }];
    return "";
  } finally { busy = false; draw(); }
}
export function openAsk(text = "") { set({ panel: "ask" }); if (text) void ask(text); }

function Pick({ c, tag, why }: { c: Card; tag: string; why: string }) {
  const { cart } = useShop();
  return (
    <li className="panel flex gap-3 p-3" data-agent-sku={c.sku}>
      <Photo c={c} className="size-20 shrink-0 rounded" />
      <div className="min-w-0 flex-1">
        {tag && <p className="text-[13px] font-semibold text-leaf">{tag}</p>}
        <A to={c.url} className="line-clamp-2 leading-snug font-semibold hover:underline">{c.name}</A>
        {why && <p className="text-sm text-soft">{why}</p>}
        <div className="mt-1.5 flex items-center justify-between"><b className="num">{usd(c.price_cents)}</b>
          <button className="btn btn-line !min-h-10 !px-3 text-sm" onClick={() => add(c.sku)}>{cart[c.sku] ? `${cart[c.sku]} in cart` : "Add"}<span className="sr-only">{cart[c.sku] ? `. Add another ${c.name}` : ` ${c.name} to cart`}</span></button></div>
      </div>
    </li>
  );
}

function Answer({ r, newest }: { r: Reply; newest: boolean }) {
  return (
    <li className="rise space-y-3">
      <p className={`max-w-[92%] rounded-2xl rounded-bl-sm px-4 py-3 ${r.flag === "emergency" ? "bg-stop font-semibold text-white" : "bg-white ring-1 ring-line"}`}>{r.say}</p>
      <HeldNote rows={r.held} />
      {r.cards.length > 0 && <ul className="space-y-2">{r.cards.map((c) => <Pick key={c.card.sku} c={c.card} tag={c.tag} why={c.why} />)}</ul>}
      {r.quotes.length > 0 && <details className="group" open={!r.cards.length}>
        <summary className="link text-sm font-medium">What the sources say</summary>
        <ul className="mt-2 space-y-3 border-l-2 border-leaf pl-3 text-[15px]">{r.quotes.map((q, i) => (
          <li key={i}>“{q.text}” <span className="text-sm text-soft"><Out href={q.url}>{q.name}</Out>{q.label && `. ${q.label}`}</span></li>))}</ul>
      </details>}
      {newest && r.chips.length > 0 && <div className="flex flex-wrap gap-2">{r.chips.map((c) => <button key={c} className="chip" onClick={() => void ask(c)}>{c}</button>)}</div>}
    </li>
  );
}

export function Assistant() {
  const { panel, about } = useShop(), open = panel === "ask", place = usePlace();
  const [, tick] = useState(0), [text, setText] = useState(""), [voice, setVoice] = useState<VoiceState>("off"), [problem, setProblem] = useState("");
  const log = useRef<HTMLDivElement>(null), box = useRef<HTMLInputElement>(null), ring = useRef<HTMLSpanElement>(null), call = useRef<Call | null>(null);

  useEffect(() => { const f = () => tick((n) => n + 1); redraw.add(f); return () => void redraw.delete(f); }, []);
  // Put the newest question at the top, so a long answer is read from its first words.
  useEffect(() => {
    const box = log.current, mine = box?.querySelectorAll<HTMLElement>("[data-mine]"), newest = mine?.[mine.length - 1];
    if (box && newest) box.scrollTo({ top: newest.offsetTop - box.offsetTop - 12 });
  }, [lines.length, open]);
  useEffect(() => { if (open) box.current?.focus({ preventScroll: true }); }, [open]);
  // On a small screen the panel covers the page, so make way when an answer opens one.
  useEffect(() => { if (get().panel === "ask" && window.innerWidth < 1024 && lines.length && voice === "off") set({ panel: "" }); }, [place]);
  useEffect(() => () => call.current?.stop(), []);

  const hangUp = () => { call.current?.stop(); call.current = null; };
  const close = () => { hangUp(); set({ panel: "" }); };
  const talk = async () => {
    if (call.current) return hangUp();
    setProblem("");
    const c = new Call(ask, (s, p) => { setVoice(s); if (p) setProblem(p); else if (s === "hearing") setProblem(""); },
      (v) => { if (ring.current) ring.current.style.transform = `scale(${1 + v * 0.9})`; });
    call.current = c;
    try { await c.start(); } catch (e) { hangUp(); setProblem((e as Error).message); }
  };
  const send = (t: string) => { if (busy) return; call.current?.hush(); setText(""); void ask(t).then((say) => call.current?.say(say)); };

  if (!open) return (
    <button className="btn btn-leaf fixed right-4 bottom-4 z-30 !min-h-13 !rounded-full !px-5 shadow-lg print:hidden" onClick={() => set({ panel: "ask" })}>
      <Sparkles aria-hidden className="size-5" /><span className={"max-sm:sr-only"}>Ask or talk</span>
    </button>
  );
  return (
    <aside aria-label="Shopping assistant" onKeyDown={(e) => e.key === "Escape" && close()}
      className="slide fixed inset-0 z-40 flex flex-col bg-canvas sm:inset-y-0 sm:right-0 sm:left-auto sm:w-[26rem] sm:border-l sm:border-line sm:shadow-2xl">
      <header className="flex items-center justify-between bg-leaf px-4 py-3 text-white">
        <div><h2 className="text-xl">Shopping assistant</h2><p className="text-sm">Automated. It follows fixed safety rules.</p></div>
        <button className="btn !px-2.5 hover:bg-leaf-deep" aria-label="Close assistant" onClick={close}><X aria-hidden /></button>
      </header>
      {about && <p className="flex items-center justify-between gap-3 border-b border-line bg-mist px-4 py-2 text-sm"><span className="truncate">Checking against: {about}</span><button className="link shrink-0 font-medium" onClick={() => set({ panel: "notes" })}>Change</button></p>}
      <div ref={log} className="flex-1 overflow-y-auto overscroll-contain p-4" tabIndex={0} role="log" aria-label="Conversation">
        <ul className="space-y-4">
          <li className="max-w-[92%] rounded-2xl rounded-bl-sm bg-white px-4 py-3 ring-1 ring-line">{HELLO}</li>
          {!lines.length && <li className="flex flex-wrap gap-2">{START.map((s) => <button key={s} className="chip text-left" onClick={() => void ask(s)}>{s}</button>)}</li>}
          {lines.map((l, i) => l.mine ? <li key={l.id} data-mine className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-navy px-4 py-2.5 break-words text-white">{l.mine}</li>
            : l.reply ? <Answer key={l.id} r={l.reply} newest={i === lines.length - 1} />
            : <li key={l.id} className="rounded-lg bg-stop-bg p-3 text-stop">{l.problem}</li>)}
          {busy && <li className="text-soft">Checking…</li>}
        </ul>
      </div>
      <footer className="border-t border-line bg-white p-3">
        {voice !== "off" && <div className="mb-3 flex items-center gap-4 rounded-xl bg-mist p-3">
          <span className="relative grid size-12 shrink-0 place-items-center"><span ref={ring} className="absolute inset-1 rounded-full bg-leaf/30 transition-transform duration-75" /><span className={`relative grid size-9 place-items-center rounded-full text-white ${voice === "speaking" ? "bg-navy" : "bg-leaf"}`}><Mic aria-hidden className="size-5" /></span></span>
          <p role="status" className="flex-1 font-medium">{STATES[voice]}</p>
          <button className="btn !min-h-10 bg-stop !px-3 text-white" onClick={hangUp}><PhoneOff aria-hidden className="size-4" />End</button></div>}
        {problem && <p role="alert" className="mb-2 text-sm text-stop">{problem}</p>}
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); send(text); }}>
          <input ref={box} className="field" value={text} maxLength={600} onChange={(e) => setText(e.target.value)} aria-label="Message" placeholder="What do you need?" autoComplete="off" data-agent-input="assistant" />
          {text ? <button className="btn btn-main !px-3" aria-label="Send"><Send aria-hidden className="size-5" /></button>
            : voice === "off" && <button type="button" className="btn btn-leaf !px-3" aria-label="Talk to the assistant" onClick={() => void talk()}><Mic aria-hidden className="size-5" /></button>}
        </form>
        <p className="mt-2 text-[13px] text-soft">General information, not medical advice. In an emergency call 911.</p>
      </footer>
    </aside>
  );
}
