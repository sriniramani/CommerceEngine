import { Download, Star } from "lucide-react";
import { useState } from "react";
import { type Session, api, day, money } from "../lib";
import { Badge, Button, Field, Notice, card, input } from "../ui";

export default function Done({ session, onTrace }: { session: Session; onTrace: () => void }) {
  const order = session.order!;
  const [rating, setRating] = useState(0);
  const [comment, setComment] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  async function send() {
    try {
      await api("POST", "/api/session/feedback", { rating, comment });
      setSent(true);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="grid gap-8 py-8 lg:grid-cols-2">
      <div className="space-y-6">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
          {order.type === "OTC_ORDER" ? "Order complete" : "Your list is ready"}
        </h1>
        {session.simulation && (
          <Notice tone="warn">
            This was a simulation. Nothing was charged and nothing will be delivered.
          </Notice>
        )}
        <section className={`${card} space-y-4 p-6 text-sm`}>
          <div className="flex justify-between font-semibold">
            <span>{order.order_id}</span>
            <span className="tabular-nums">{order.subtotal}</span>
          </div>
          {order.lines.map((l) => (
            <div key={l.item_number} className="flex justify-between gap-4 text-slate-700">
              <span>
                {l.name} × {l.quantity}
              </span>
              <span className="tabular-nums">{l.total}</span>
            </div>
          ))}
          {order.delivery ? (
            <>
              <p className="border-t border-slate-200 pt-4">
                Expected {day(order.delivery.earliest)} to {day(order.delivery.latest)} (
                {order.delivery.text})
              </p>
              <p className="text-slate-600">
                Flex card {money(order.payment.flex_cents)}
                {order.payment.card_cents > 0 && `, card ${money(order.payment.card_cents)}`}.{" "}
                Authorization {order.payment.auth_codes.join(", ")}
              </p>
            </>
          ) : (
            <p className="border-t border-slate-200 pt-4">
              Take this list to your doctor for a prescription, then to a pharmacy that takes your
              plan.
            </p>
          )}
        </section>

        <section className={`${card} p-6`}>
          <h2 className="font-semibold">How did we do?</h2>
          {sent ? (
            <p className="mt-3 text-sm text-slate-700" role="status">
              Thank you. Your rating was saved.
            </p>
          ) : (
            <div className="mt-3 space-y-4">
              <div role="radiogroup" aria-label="Rating" className="flex gap-1">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button
                    key={n}
                    type="button"
                    role="radio"
                    aria-checked={rating === n}
                    aria-label={`${n} of 5`}
                    onClick={() => setRating(n)}
                    className="grid size-11 place-items-center rounded-full hover:bg-slate-100"
                  >
                    <Star
                      aria-hidden
                      className={`size-6 ${n <= rating ? "fill-emerald-600 text-emerald-600" : "text-slate-500"}`}
                    />
                  </button>
                ))}
              </div>
              <Field label="Comment (optional)">
                <input
                  className={input}
                  maxLength={500}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                />
              </Field>
              {error && <Notice tone="stop">{error}</Notice>}
              <Button disabled={!rating} onClick={send}>
                Send
              </Button>
            </div>
          )}
        </section>
        <Button kind="quiet" onClick={onTrace}>
          See how each decision was made
        </Button>
      </div>

      <section className={`${card} h-fit p-6`}>
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-semibold">Member care card</h2>
          {session.critic.at(-1)?.status === "APPROVED" && (
            <Badge tone="go">
              Critic approved, round {session.critic.length}
            </Badge>
          )}
        </div>
        {session.card.image ? (
          <>
            <img
              src={new URL(session.card.image).pathname + new URL(session.card.image).search}
              alt="Care card with your items, ingredients, flying rules and total. The PDF has the same text."
              className="mt-4 w-full rounded-xl border border-slate-200"
            />
            <a
              href={new URL(session.card.pdf!).pathname + new URL(session.card.pdf!).search}
              download="care-card.pdf"
              className="mt-4 inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-300 px-5 text-sm font-semibold hover:bg-slate-100"
            >
              <Download aria-hidden className="size-4" />
              Download PDF
            </a>
          </>
        ) : (
          <p className="mt-3 text-sm text-slate-700">
            The card didn't pass its final check, so we aren't showing it. Your order isn't
            affected.
          </p>
        )}
      </section>
    </div>
  );
}
