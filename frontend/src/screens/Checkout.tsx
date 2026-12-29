import { CreditCard, Lock } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { type Checked, type Session, api, money } from "../lib";
import { Button, Field, Notice, card, input } from "../ui";

const CONFIRM = "COMPLETE TRANSACTION";
const STATES =
  "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA PR RI SC SD TN TX UT VT VA WA WV WI WY".split(" ");
type Token = { token: string; label: string };

export default function Checkout({
  session,
  checked,
  onBack,
  onDone,
}: {
  session: Session;
  checked: Checked;
  onBack: () => void;
  onDone: (session: Session) => void;
}) {
  const { quote } = checked;
  const aetna = session.intake.plan === "Aetna_Better_Health_OTC";
  const needsFlex = !aetna && quote.flex_cents > 0;
  const needsCard = !aetna && quote.card_cents > 0;
  const [flex, setFlex] = useState<Token>();
  const [other, setOther] = useState<Token>();
  const [contact, setContact] = useState({
    name: "",
    birth_date: "",
    member_id: "",
    address: "",
    state: session.intake.in_california ? "CA" : "",
  });
  const [partBD, setPartBD] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // A stand-in for the payment provider. No card number is ever typed or stored.
    const get = (kind: string, save: (t: Token) => void) =>
      api<Token>("POST", `/api/payment-token/${kind}`).then(save, (e: Error) => setError(e.message));
    (async () => {
      if (needsFlex) await get("flex", setFlex);
      if (needsCard) await get("card", setOther);
    })();
  }, [needsFlex, needsCard]);

  const paid = (!needsFlex || flex) && (!needsCard || other);
  const ready =
    paid && (!quote.part_b_d.length || aetna || partBD) && phrase.trim().toUpperCase() === CONFIRM;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      onDone(
        await api<Session>("POST", "/api/session/checkout", {
          confirmation: phrase,
          contact,
          part_b_d_confirmed: partBD,
          flex_token: flex?.token ?? null,
          card_token: other?.token ?? null,
          reviewed: checked.reviewed,
        }),
      );
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  const text = (key: keyof typeof contact, label: string, auto: string, type = "text") => (
    <Field label={label}>
      <input
        className={input}
        type={type}
        required
        minLength={type === "text" ? { name: 2, member_id: 4, address: 8, birth_date: 0, state: 2 }[key] : undefined}
        autoComplete={auto}
        value={contact[key]}
        onChange={(e) => setContact({ ...contact, [key]: e.target.value })}
      />
    </Field>
  );
  const row = "flex justify-between gap-4 text-sm";

  return (
    <form onSubmit={submit} className="grid gap-8 py-8 lg:grid-cols-[1fr_22rem]">
      <div className="space-y-8">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
          {aetna ? "Your prescription list" : "Checkout"}
        </h1>
        <section className="grid gap-5 sm:grid-cols-2">
          {text("name", "Full name", "name")}
          {text("birth_date", "Date of birth", "bday", "date")}
          {text("member_id", "Member ID", "off")}
          {text("address", "Address", "street-address")}
          <Field label="State">
            <select
              className={input}
              required
              autoComplete="address-level1"
              value={contact.state}
              onChange={(e) => setContact({ ...contact, state: e.target.value })}
            >
              <option value="">Choose</option>
              {STATES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </Field>
          <p className="flex items-center gap-2 text-sm text-slate-600 sm:col-span-2">
            <Lock aria-hidden className="size-4 shrink-0 text-emerald-600" />
            Encrypted, and never shared with the checks.
          </p>
        </section>
        {!aetna && quote.part_b_d.length > 0 && (
          <label className="flex items-start gap-3 text-sm leading-6">
            <input
              type="checkbox"
              checked={partBD}
              onChange={(e) => setPartBD(e.target.checked)}
              className="mt-0.5 size-5 accent-emerald-700"
            />
            Medicare Part B or Part D doesn't cover item {quote.part_b_d.join(", ")} for me.
          </label>
        )}
        <Field
          label={`Type ${CONFIRM} to finish`}
          hint={
            aetna
              ? "This makes a list to take to your doctor. It isn't an order."
              : "You can place one delivery order a quarter. Items can't be returned or exchanged."
          }
        >
          <input
            className={input}
            autoComplete="off"
            value={phrase}
            onChange={(e) => setPhrase(e.target.value)}
          />
        </Field>
        <div aria-live="polite">{error && <Notice tone="stop">{error}</Notice>}</div>
        <div className="flex flex-wrap gap-3">
          <Button kind="quiet" onClick={onBack}>
            Back
          </Button>
          <Button type="submit" disabled={!ready || busy}>
            {aetna ? "Make my list" : session.simulation ? "Place simulated order" : "Place order"}
          </Button>
        </div>
      </div>

      <aside className={`${card} h-fit space-y-4 p-6`}>
        <h2 className="font-semibold">Summary</h2>
        {checked.cart.map((p) => (
          <div key={p.item_number} className={row}>
            <span>
              {p.name} × {p.quantity}
            </span>
            <span className="tabular-nums">{money(p.price_cents * (p.quantity ?? 0))}</span>
          </div>
        ))}
        <div className={`${row} border-t border-slate-200 pt-4 font-semibold`}>
          <span>{aetna ? "At booklet prices" : "Total before tax"}</span>
          <span className="tabular-nums">{money(quote.subtotal_cents)}</span>
        </div>
        {!aetna && (
          <>
            <div className={row}>
              <span>Sales tax</span>
              <span>{quote.tax_cents === null ? "Added later" : money(quote.tax_cents)}</span>
            </div>
            {[
              { need: needsFlex, token: flex, cents: quote.flex_cents },
              { need: needsCard, token: other, cents: quote.card_cents },
            ].map(
              ({ need, token, cents }, n) =>
                need && (
                  <div key={n} className="rounded-xl bg-slate-100 p-3">
                    <div className={`${row} font-medium`}>
                      <span className="flex items-center gap-2">
                        <CreditCard aria-hidden className="size-4 shrink-0" />
                        {token?.label ?? "Connecting"}
                      </span>
                      <span className="tabular-nums">{money(cents)}</span>
                    </div>
                  </div>
                ),
            )}
          </>
        )}
      </aside>
    </form>
  );
}
