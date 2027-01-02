import { Leaf, ListChecks, MessageCircle, RotateCcw, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { type Checked, type Option, type Session, api, hasToken, setToken } from "./lib";
import Admin from "./screens/Admin";
import ApprovalDialog from "./screens/ApprovalDialog";
import Chat from "./screens/Chat";
import Checkout from "./screens/Checkout";
import Done from "./screens/Done";
import Products from "./screens/Products";
import Questions from "./screens/Questions";
import Review from "./screens/Review";
import Supplements from "./screens/Supplements";
import Trace from "./screens/Trace";
import Welcome from "./screens/Welcome";
import { Notice } from "./ui";

type Step = "questions" | "products" | "checkout";
type Open = "review" | "approval" | "trace" | "chat" | "supplements" | null;

const AGES = { under_18: "Under 18", "18_to_64": "18 to 64", "65_plus": "65 or older" };

function Summary({ session, onEdit }: { session: Session; onEdit: () => void }) {
  const { intake } = session;
  const list = (known: boolean, values: string[]) =>
    known ? values.join(", ") || "None" : "Not answered";
  const rows = [
    ["Age", intake.age_group ? AGES[intake.age_group] : "Not answered"],
    ["Conditions", intake.conditions.join(", ") || "None"],
    ["Allergies", list(intake.allergies !== null, session.allergies)],
    ["Medicines", list(intake.medications !== null, session.medications)],
    ["Pilot mode", intake.is_pilot ? "On" : "Off"],
  ];
  return (
    <details open className="border-b border-slate-200 bg-white">
      <summary className="mx-auto max-w-6xl cursor-pointer px-5 pt-3 text-sm font-medium text-slate-700">
        Your summary
      </summary>
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-2 px-5 pt-2 pb-3 text-sm">
        {rows.map(([label, value]) => (
          <span key={label} className="rounded-full bg-slate-100 px-3 py-1">
            <span className="text-slate-600">{label}: </span>
            <span className="font-medium">{value}</span>
          </span>
        ))}
        <button
          type="button"
          onClick={onEdit}
          className="min-h-8 px-2 font-medium text-emerald-800 underline underline-offset-4"
        >
          Edit answers
        </button>
      </div>
    </details>
  );
}

export default function App() {
  const [session, setSession] = useState<Session>();
  const [loading, setLoading] = useState(hasToken());
  const [step, setStep] = useState<Step>("questions");
  const [open, setOpen] = useState<Open>(null);
  const [checked, setChecked] = useState<Checked>();
  const [error, setError] = useState("");
  const [admin, setAdmin] = useState(location.hash === "#admin");
  const [chatEdits, setChatEdits] = useState(0);
  const latest = useRef(0);

  useEffect(() => {
    const change = () => setAdmin(location.hash === "#admin");
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);

  useEffect(() => {
    if (!hasToken()) return;
    api<Session>("GET", "/api/session")
      .then(
        (s) => {
          setSession(s);
          if (!s.missing.length) setStep("products");
        },
        () => setToken(""),
      )
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    scrollTo(0, 0); // returns a promise in newer browsers, which an effect must not return
  }, [step, session?.order]);

  async function changeCart(next: Record<string, number>) {
    const items = Object.fromEntries(Object.entries(next).filter(([, n]) => n > 0));
    const request = ++latest.current;
    setError("");
    setSession((s) => s && { ...s, cart: items });
    try {
      const result = await api<Checked>("PUT", "/api/session/cart", { items });
      if (request === latest.current) setChecked(result);
    } catch (e) {
      setError((e as Error).message);
      setSession(await api<Session>("GET", "/api/session").catch(() => session));
    }
  }

  /** Chat can change the cart and the answers, so anything worked out before it is out of date. */
  function fromChat(next: Session) {
    const same = (key: "cart" | "intake") =>
      JSON.stringify(session?.[key]) === JSON.stringify(next[key]);
    if (!same("cart") || !same("intake")) {
      latest.current++;
      setChecked(undefined);
      setChatEdits((n) => n + 1);
      if (step === "checkout") setStep("products");
    }
    setSession(next);
  }

  async function choose(kind: Option["kind"]) {
    setError("");
    try {
      const result = await api<Checked>("POST", "/api/session/choice", { kind });
      latest.current++;
      setChecked(result);
      setSession(await api<Session>("GET", "/api/session"));
      if (kind === "clinician") setOpen("approval");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function review() {
    setError("");
    try {
      setChecked(await api<Checked>("GET", "/api/session/check"));
      setOpen("review");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function restart() {
    setToken("");
    setSession(undefined);
    setChecked(undefined);
    setStep("questions");
    setOpen(null);
    setError("");
    location.hash = "";
  }

  const tool =
    "inline-flex min-h-11 items-center gap-2 rounded-xl px-3 text-sm font-medium text-slate-700 hover:bg-slate-100";

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between px-5 py-2">
          <span className="flex items-center gap-2 text-lg font-semibold tracking-tight">
            <ShieldCheck aria-hidden className="size-6 text-emerald-600" />
            SafeOTC
          </span>
          {session && !admin && (
            <nav className="-mx-3 flex flex-wrap" aria-label="Tools">
              {!session.order && (
                <button type="button" className={tool} onClick={() => setOpen("chat")}>
                  <MessageCircle aria-hidden className="size-4" />
                  Ask
                </button>
              )}
              {!session.order && step !== "questions" && (
                <button type="button" className={tool} onClick={() => setOpen("supplements")}>
                  <Leaf aria-hidden className="size-4" />
                  Supplements
                </button>
              )}
              <button type="button" className={tool} onClick={() => setOpen("trace")}>
                <ListChecks aria-hidden className="size-4" />
                Decision log
              </button>
              <button type="button" className={tool} onClick={restart}>
                <RotateCcw aria-hidden className="size-4" />
                <span className="hidden sm:inline">Start over</span>
                <span className="sr-only sm:hidden">Start over</span>
              </button>
            </nav>
          )}
        </div>
      </header>
      {session && !admin && !session.order && step !== "questions" && (
        <Summary session={session} onEdit={() => setStep("questions")} />
      )}
      <main className="mx-auto w-full max-w-6xl flex-1 px-5">
        {error && open !== "review" && (
          <div className="pt-6">
            <Notice tone="stop">{error}</Notice>
          </div>
        )}
        {admin ? (
          <Admin />
        ) : loading ? null : !session ? (
          <Welcome onStart={setSession} />
        ) : session.order ? (
          <Done session={session} onTrace={() => setOpen("trace")} />
        ) : step === "questions" ? (
          <Questions
            key={chatEdits}
            session={session}
            onChange={setSession}
            onDone={() => setStep("products")}
          />
        ) : step === "checkout" && checked ? (
          <Checkout
            session={session}
            checked={checked}
            onBack={() => setStep("products")}
            onDone={setSession}
          />
        ) : (
          <Products session={session} onCart={changeCart} onReview={review} />
        )}
      </main>
      <footer className="mx-auto w-full max-w-6xl px-5 py-6 text-sm text-slate-600">
        <a className="underline underline-offset-4" href={admin ? "#" : "#admin"}>
          {admin ? "Back to shopping" : "Staff tools"}
        </a>
      </footer>

      {session && open === "review" && checked && (
        <Review
          session={session}
          checked={checked}
          error={error}
          onCart={changeCart}
          onClose={() => setOpen(null)}
          onApproval={() => setOpen("approval")}
          onChoose={choose}
          onCheckout={() => {
            setOpen(null);
            setStep("checkout");
          }}
        />
      )}
      {session && open === "approval" && <ApprovalDialog session={session} onClose={review} />}
      {open === "trace" && <Trace onClose={() => setOpen(null)} />}
      {session && open === "supplements" && (
        <Supplements session={session} onClose={() => setOpen(null)} />
      )}
      {session && open === "chat" && (
        <Chat session={session} onChange={fromChat} onClose={() => setOpen(null)} />
      )}
    </div>
  );
}
